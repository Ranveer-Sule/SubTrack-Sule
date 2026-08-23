import os
import csv
import io
import secrets
from datetime import date
import bcrypt
from flask import (
    Flask, render_template, request, redirect, url_for, session, flash, abort,
    g, Response
)
from werkzeug.serving import WSGIRequestHandler

import db
import detect
import models
import waste

app = Flask(__name__)

# Refuse uploads bigger than 2 MB, which is far larger than a year of statements.
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024


# Read the session secret key from a file, or make one the first time.
def get_secret_key():
    key_file = "instance/secret_key"
    if os.path.exists(key_file):
        with open(key_file) as f:
            return f.read()
    os.makedirs("instance", exist_ok=True)
    key = secrets.token_hex(32)
    with open(key_file, "w") as f:
        f.write(key)
    return key


app.secret_key = get_secret_key()

# Cookie hardening: HttpOnly stops JavaScript reading the cookie, SameSite blocks it on cross-site requests, Secure only sends it over HTTPS.
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = True

db.init_db()


# CSRF protection: every session gets a random token. Forms send it back in a hidden field, and we reject any POST whose token doesn't match.
@app.before_request
def csrf_protect():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(16)
    if request.method == "POST":
        form_token = request.form.get("csrf_token", "")
        if not secrets.compare_digest(form_token, session["csrf_token"]):
            abort(400)


# The cookie holds only a random session ID; the user is looked up each request.
@app.before_request
def load_user():
    g.user_id = None
    session_id = session.get("session_id")
    if session_id:
        g.user_id = db.is_valid_session(session_id)


# Unseen reminders are shown on every page, so every template gets them.
@app.context_processor
def inject_reminders():
    if g.get("user_id") is None:
        return {"reminders": []}
    return {"reminders": db.get_unseen_reminders(g.user_id)}


# Security headers added to every response.
@app.after_request
def set_security_headers(response):
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    # base-uri, form-action and frame-ancestors do not fall back to default-src, so they have to be stated or they are left unset.
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; base-uri 'self'; form-action 'self';"
        " frame-ancestors 'none'"
    )
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


def valid_username(username):
    if len(username) < 3 or len(username) > 20:
        return False
    for char in username:
        if not (char.isalnum() or char == "_"):
            return False
    return True


def valid_password(password):
    if len(password) < 8 or len(password) > 64:
        return False
    has_upper = any(c.isupper() for c in password)
    has_lower = any(c.islower() for c in password)
    has_digit = any(c.isdigit() for c in password)
    has_symbol = any(not c.isalnum() for c in password)
    return has_upper and has_lower and has_digit and has_symbol


CYCLES = ["weekly", "monthly", "quarterly", "annually"]
STATUSES = ["active", "cancelled", "trial"]

# The only pages this app is ever allowed to redirect to.
SAFE_PAGES = ["/", "/dashboard", "/subscriptions", "/import", "/account", "/privacy"]


# Checks a redirect target is a page of this app before sending the user there, so a target that is not on the list, such as a link to another website, cannot redirect the user off SubTrack.
def safe_redirect(target):
    if target in SAFE_PAGES:
        return redirect(target)
    return redirect(url_for("login"))


# Sorts the category totals by the amount, which is the second item in each pair.
def category_total(item):
    return item[1]


def read_subscription_form():
    values = {
        "name": request.form.get("name", "").strip(),
        "cost": request.form.get("cost", "").strip(),
        "billingCycle": request.form.get("billing_cycle", ""),
        "category": request.form.get("category", "").strip(),
        "startDate": request.form.get("start_date", "").strip(),
        "status": request.form.get("status", "active"),
        "trialEndDate": request.form.get("trial_end_date", "").strip(),
    }
    try:
        cost = float(values["cost"].replace("$", "").replace(",", ""))
    except ValueError:
        cost = None

    error = None
    if not values["name"]:
        error = "Name is required."
    elif cost is None or cost <= 0:
        error = "Cost must be a number greater than 0."
    elif values["billingCycle"] not in CYCLES:
        error = "Choose a billing cycle."
    elif values["status"] not in STATUSES:
        error = "Choose a status."
    elif values["status"] == "trial" and not values["trialEndDate"]:
        error = "Trial end date is required."
    elif values["status"] == "trial" and models.parse_date(values["trialEndDate"]) is None:
        error = "Trial end date is not a valid date."
    else:
        # A date left over from when it was a trial should not stay on a subscription that isn't one.
        if values["status"] != "trial":
            values["trialEndDate"] = ""
        # If the category is blank, fill it from the merchant dictionary.
        if not values["category"]:
            merchant = db.get_merchant_by_name(values["name"])
            if merchant:
                values["category"] = merchant["category"]
        if not values["category"]:
            error = "Category is required."
    return values, cost, error


@app.route("/register", methods=["GET", "POST"])
def register():
    # Already logged in, so there is nothing to register.
    if g.user_id is not None:
        return safe_redirect(url_for("dashboard"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        privacy_policy = request.form.get("privacy_policy")

        if not valid_username(username):
            flash("Username must be 3-20 letters, numbers or underscores.")
        elif not valid_password(password):
            flash("Password needs 8-64 characters with an uppercase, "
                  "lowercase, number and symbol.")
        elif privacy_policy != "yes":
            flash("Please accept the privacy policy.")
        else:
            password_hash = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
            if db.create_user(username, password_hash):
                flash("Account created - please log in.")
                return safe_redirect(url_for("login"))
            flash("That username is already taken.")

    return render_template("register.html")


@app.route("/", methods=["GET", "POST"])
def login():
    # A valid session already exists, so go straight to the dashboard instead of showing the login form again.
    if g.user_id is not None:
        return safe_redirect(url_for("dashboard"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        user = db.get_user_by_username(username)
        if user and bcrypt.checkpw(password.encode(), user["passwordHash"].encode()):
            db.clear_expired_sessions()
            session.clear()
            session["session_id"] = db.create_session(user["userID"])
            return safe_redirect(url_for("dashboard"))

        flash("Incorrect username or password.")

    return render_template("login.html")


@app.route("/logout")
def logout():
    session_id = session.get("session_id")
    if session_id:
        db.destroy_session(session_id)
    session.clear()
    return safe_redirect(url_for("login"))


@app.route("/dashboard")
def dashboard():
    if g.user_id is None:
        return safe_redirect(url_for("login"))

    subs = db.get_subscriptions_by_user(g.user_id)
    monthly = 0.0
    by_category = {}
    active_count = 0
    trial_count = 0
    for s in subs:
        # A free trial costs nothing yet, so it is counted separately rather than added to the spend.
        if s.status == "trial":
            trial_count += 1
            continue
        if s.status == "cancelled":
            continue
        monthly_cost = s.monthly_cost()
        monthly += monthly_cost
        by_category[s.category] = by_category.get(s.category, 0) + monthly_cost
        active_count += 1

    categories = sorted(by_category.items(), key=category_total, reverse=True)
    max_category = categories[0][1] if categories else 0

    today = date.today()

    # Keep each renewal date up to date so it can be shown and reminded on.
    for s in subs:
        renewal = s.next_renewal(today)
        if renewal is not None and s.renewalDate != renewal.isoformat():
            db.update_renewal_date(s.subID, g.user_id, renewal.isoformat())

        # A trial whose end date has passed is now a paid subscription.
        if s.status == "trial":
            ends = models.parse_date(s.trialEndDate)
            if ends is not None and ends < today:
                db.end_trial(s.subID, g.user_id)
                s.status = "active"

    new_flags = waste.generate_flags(subs, today)
    db.replace_flags_for_user(g.user_id, new_flags)
    db.add_reminders(g.user_id, waste.generate_reminders(subs, new_flags, today),
                     today.isoformat())
    flags = db.get_flags_by_user(g.user_id)
    renewals = waste.upcoming_renewals(subs, today)
    checks = waste.due_for_check(subs, today)

    total_saving = 0.0
    for flag in flags:
        total_saving += flag.estimatedSaving

    return render_template("dashboard.html", monthly=monthly, annual=monthly * 12,
                           active_count=active_count, categories=categories,
                           max_category=max_category, flags=flags,
                           renewals=renewals, total_saving=total_saving,
                           checks=checks, trial_count=trial_count)


@app.route("/subscriptions")
def subscriptions():
    if g.user_id is None:
        return safe_redirect(url_for("login"))
    subs = db.get_subscriptions_by_user(g.user_id)
    return render_template("subscriptions.html", subscriptions=subs)


@app.route("/subscriptions/add", methods=["GET", "POST"])
def add_subscription():
    if g.user_id is None:
        return safe_redirect(url_for("login"))

    if request.method == "POST":
        values, cost, error = read_subscription_form()
        if error:
            flash(error)
            return render_template("subscription_form.html", action="Add",
                                   subscription=values, merchants=db.get_all_merchants(),
                                   cycles=CYCLES, statuses=STATUSES)
        db.create_subscription(g.user_id, values["name"], cost,
                               values["billingCycle"], values["category"],
                               values["startDate"], values["status"],
                               trial_end_date=values["trialEndDate"])
        flash("Subscription added.")
        return safe_redirect(url_for("subscriptions"))

    return render_template("subscription_form.html", action="Add",
                           subscription=None, merchants=db.get_all_merchants(),
                           cycles=CYCLES, statuses=STATUSES)


@app.route("/subscriptions/edit/<int:sub_id>", methods=["GET", "POST"])
def edit_subscription(sub_id):
    if g.user_id is None:
        return safe_redirect(url_for("login"))

    subscription = db.get_subscription(sub_id, g.user_id)
    if subscription is None:
        flash("Subscription not found.")
        return safe_redirect(url_for("subscriptions"))

    if request.method == "POST":
        values, cost, error = read_subscription_form()
        if error:
            flash(error)
            return render_template("subscription_form.html", action="Edit",
                                   subscription=values, merchants=db.get_all_merchants(),
                                   cycles=CYCLES, statuses=STATUSES)
        db.update_subscription(sub_id, g.user_id, values["name"], cost,
                               values["billingCycle"], values["category"],
                               values["startDate"], values["status"],
                               values["trialEndDate"])
        flash("Subscription updated.")
        return safe_redirect(url_for("subscriptions"))

    return render_template("subscription_form.html", action="Edit",
                           subscription=subscription, merchants=db.get_all_merchants(),
                           cycles=CYCLES, statuses=STATUSES)


@app.route("/reminders/dismiss/<int:reminder_id>", methods=["POST"])
def dismiss_reminder(reminder_id):
    if g.user_id is None:
        return safe_redirect(url_for("login"))
    db.dismiss_reminder(reminder_id, g.user_id)
    return safe_redirect(url_for("dashboard"))


@app.route("/reminders/dismiss-all", methods=["POST"])
def dismiss_all_reminders():
    if g.user_id is None:
        return safe_redirect(url_for("login"))
    db.dismiss_all_reminders(g.user_id)
    return safe_redirect(url_for("dashboard"))


@app.route("/subscriptions/confirm-price/<int:sub_id>", methods=["POST"])
def confirm_price(sub_id):
    if g.user_id is None:
        return safe_redirect(url_for("login"))
    db.confirm_price(sub_id, g.user_id, date.today().isoformat())
    flash("Price confirmed - you will not be reminded about that rise again.")
    return safe_redirect(url_for("dashboard"))


@app.route("/subscriptions/check", methods=["POST"])
def check_usage():
    if g.user_id is None:
        return safe_redirect(url_for("login"))

    try:
        total = int(request.form.get("total", "0"))
    except ValueError:
        total = 0
    if total < 0 or total > 200:
        abort(400)

    today = date.today().isoformat()
    answered = 0
    for index in range(total):
        # A row left blank is skipped, so it gets asked about again next time.
        answer = request.form.get("answer_" + str(index), "")
        if answer not in ["yes", "no"]:
            continue
        try:
            sub_id = int(request.form.get("sub_" + str(index), ""))
        except ValueError:
            continue

        db.record_usage_answer(sub_id, g.user_id, answer == "yes", today)
        answered += 1

    if answered > 0:
        flash("Saved " + str(answered) + " answer" + ("" if answered == 1 else "s") + ".")
    return safe_redirect(url_for("dashboard"))


@app.route("/subscriptions/used/<int:sub_id>", methods=["POST"])
def record_usage(sub_id):
    if g.user_id is None:
        return safe_redirect(url_for("login"))
    db.record_usage(sub_id, g.user_id, date.today().isoformat())
    flash("Marked as used today.")
    return safe_redirect(url_for("subscriptions"))


@app.route("/subscriptions/delete/<int:sub_id>", methods=["POST"])
def delete_subscription(sub_id):
    if g.user_id is None:
        return safe_redirect(url_for("login"))
    db.delete_subscription(sub_id, g.user_id)
    flash("Subscription deleted.")
    # Deleting from a waste alert should land back on the dashboard, and safe_redirect refuses any target that is not a page of this app.
    return safe_redirect(request.form.get("next", url_for("subscriptions")))


@app.route("/import", methods=["GET", "POST"])
def import_csv():
    if g.user_id is None:
        return safe_redirect(url_for("login"))

    if request.method == "POST":
        upload = request.files.get("csv_file")
        if upload is None or upload.filename == "":
            flash("Choose a CSV file to upload.")
            return render_template("import.html")
        if not upload.filename.lower().endswith(".csv"):
            flash("That file is not a CSV.")
            return render_template("import.html")

        # Read into memory only - the transactions are never saved.
        try:
            file_text = upload.read().decode("utf-8-sig")
        except UnicodeDecodeError:
            flash("That file could not be read as text.")
            return render_template("import.html")

        transactions, error = detect.read_transactions(file_text)
        if error:
            flash(error)
            return render_template("import.html")
        if not transactions:
            flash("No transactions could be read from that file.")
            return render_template("import.html")

        spending = detect.spending_only(transactions)
        found = detect.detect_recurring(spending, db.get_all_merchants())

        # Leave out anything the user already tracks.
        already_tracked = []
        for sub in db.get_subscriptions_by_user(g.user_id):
            already_tracked.append(sub.name.lower())
        candidates = []
        for candidate in found:
            if candidate["name"].lower() not in already_tracked:
                candidates.append(candidate)

        if not candidates:
            flash("No new recurring charges were found in that file.")
            return render_template("import.html")

        return render_template("review.html", candidates=candidates,
                               checked=len(transactions), cycles=CYCLES)

    return render_template("import.html")


@app.route("/review", methods=["GET", "POST"])
def review():
    if g.user_id is None:
        return safe_redirect(url_for("login"))
    # Nothing is held between requests, so there is no review page to return to.
    if request.method == "GET":
        return safe_redirect(url_for("import_csv"))

    try:
        total = int(request.form.get("total", "0"))
    except ValueError:
        total = 0
    if total < 0 or total > 200:
        abort(400)

    saved = 0
    for index in range(total):
        if request.form.get("include_" + str(index)) != "yes":
            continue

        name = request.form.get("name_" + str(index), "").strip()
        category = request.form.get("category_" + str(index), "").strip()
        cycle = request.form.get("cycle_" + str(index), "")
        start_date = request.form.get("start_" + str(index), "").strip()
        try:
            cost = float(request.form.get("cost_" + str(index), ""))
        except ValueError:
            continue

        if not name or cost <= 0 or cycle not in CYCLES:
            continue
        if not category:
            category = "Uncategorised"

        # A price rise the import spotted in the statement, kept so the waste rules can report it later.
        price_changed = request.form.get("price_changed_" + str(index), "").strip()
        try:
            previous_cost = float(request.form.get("previous_cost_" + str(index), ""))
        except ValueError:
            previous_cost = None
        if previous_cost is None or previous_cost <= 0:
            previous_cost = None
            price_changed = None

        db.create_subscription(g.user_id, name, cost, cycle, category,
                               start_date, "active", previous_cost, price_changed)
        saved += 1

    if saved == 0:
        flash("Nothing was saved.")
    else:
        flash("Saved " + str(saved) + " subscription" + ("" if saved == 1 else "s") + ".")
    return safe_redirect(url_for("subscriptions"))


# Served from the root so the service worker can control every page. From /static/ it could only control /static/.
@app.route("/sw.js")
def service_worker():
    response = app.send_static_file("js/sw.js")
    response.headers["Content-Type"] = "application/javascript"
    return response


@app.route("/privacy")
def privacy():
    return render_template("privacy.html")


@app.route("/account")
def account():
    if g.user_id is None:
        return safe_redirect(url_for("login"))
    user = db.get_user(g.user_id)
    subs = db.get_subscriptions_by_user(g.user_id)
    return render_template("account.html", username=user["username"],
                           sub_count=len(subs))


@app.route("/account/export")
def export_data():
    if g.user_id is None:
        return safe_redirect(url_for("login"))

    # Build the CSV in memory and send it straight to the browser as a download.
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["name", "cost", "billingCycle", "category", "startDate",
                     "status", "lastUsed", "previousCost", "priceLastChanged",
                     "lastPriceConfirmed", "renewalDate", "usageCount",
                     "usageCountSince", "trialEndDate"])
    for sub in db.get_subscriptions_for_export(g.user_id):
        writer.writerow(list(sub))

    filename = "subtrack-export-" + date.today().isoformat() + ".csv"
    return Response(output.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition":
                             "attachment; filename=" + filename})


@app.route("/account/delete", methods=["POST"])
def delete_account():
    if g.user_id is None:
        return safe_redirect(url_for("login"))

    if request.form.get("confirm") != "yes":
        flash("Tick the box to confirm you want your account deleted.")
        return safe_redirect(url_for("account"))

    # Password required again so a left-open browser can't delete the account.
    password = request.form.get("password", "")
    user = db.get_user(g.user_id)
    if user is None or not bcrypt.checkpw(password.encode(),
                                          user["passwordHash"].encode()):
        flash("Password incorrect - your account has not been deleted.")
        return safe_redirect(url_for("account"))

    db.delete_user(g.user_id)
    session.clear()
    flash("Your account and all of its data have been permanently deleted.")
    return safe_redirect(url_for("login"))


@app.errorhandler(413)
def file_too_large(error):
    flash("That file is too large. Export a shorter date range.")
    return safe_redirect(url_for("import_csv"))


# The development server otherwise replies with its exact Werkzeug and Python version, which tells an attacker which known weaknesses to try.
class QuietRequestHandler(WSGIRequestHandler):
    def version_string(self):
        return "SubTrack"


if __name__ == "__main__":
    # ssl_context="adhoc" serves over HTTPS with a self-signed certificate.
    # threaded=True handles several browser connections at once (without it the dev server serves one at a time and pages can hang or time out).
    app.run(debug=False, port=5500, ssl_context="adhoc", threaded=True,
            request_handler=QuietRequestHandler)
