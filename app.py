import os
import secrets
import bcrypt
from flask import (
    Flask, render_template, request, redirect, url_for, session, flash, abort
)

import db

app = Flask(__name__)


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

# Cookie hardening: HttpOnly stops JavaScript reading the cookie, SameSite
# blocks it on cross-site requests, Secure only sends it over HTTPS.
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = True

db.init_db()


# CSRF protection: every session gets a random token. Forms send it back in a
# hidden field, and we reject any POST whose token doesn't match.
@app.before_request
def csrf_protect():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(16)
    if request.method == "POST":
        form_token = request.form.get("csrf_token", "")
        if not secrets.compare_digest(form_token, session["csrf_token"]):
            abort(400)


# Security headers added to every response.
@app.after_request
def set_security_headers(response):
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = "default-src 'self'"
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

# How many times each cycle is charged in a month, used to compare costs fairly.
CYCLE_TO_MONTHLY = {"weekly": 52 / 12, "monthly": 1, "quarterly": 1 / 3, "annually": 1 / 12}


def read_subscription_form():
    values = {
        "name": request.form.get("name", "").strip(),
        "cost": request.form.get("cost", "").strip(),
        "billingCycle": request.form.get("billing_cycle", ""),
        "category": request.form.get("category", "").strip(),
        "startDate": request.form.get("start_date", "").strip(),
        "status": request.form.get("status", "active"),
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
    else:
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
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not valid_username(username):
            flash("Username must be 3-20 letters, numbers or underscores.")
        elif not valid_password(password):
            flash("Password needs 8-64 characters with an uppercase, "
                  "lowercase, number and symbol.")
        else:
            password_hash = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
            if db.create_user(username, password_hash):
                flash("Account created - please log in.")
                return redirect(url_for("login"))
            flash("That username is already taken.")

    return render_template("register.html")


@app.route("/", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        user = db.get_user_by_username(username)
        if user and bcrypt.checkpw(password.encode(), user["passwordHash"].encode()):
            session.clear()
            session["user_id"] = user["userID"]
            session["username"] = user["username"]
            return redirect(url_for("dashboard"))

        flash("Incorrect username or password.")

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/dashboard")
def dashboard():
    if "user_id" not in session:
        return redirect(url_for("login"))

    subs = db.get_subscriptions_by_user(session["user_id"])
    monthly = 0.0
    by_category = {}
    active_count = 0
    for s in subs:
        if s["status"] == "cancelled":
            continue
        monthly_cost = s["cost"] * CYCLE_TO_MONTHLY.get(s["billingCycle"], 1)
        monthly += monthly_cost
        by_category[s["category"]] = by_category.get(s["category"], 0) + monthly_cost
        active_count += 1

    categories = sorted(by_category.items(), key=lambda item: item[1], reverse=True)
    max_category = categories[0][1] if categories else 0

    return render_template("dashboard.html", monthly=monthly, annual=monthly * 12,
                           active_count=active_count, categories=categories,
                           max_category=max_category)


@app.route("/subscriptions")
def subscriptions():
    if "user_id" not in session:
        return redirect(url_for("login"))
    subs = db.get_subscriptions_by_user(session["user_id"])
    return render_template("subscriptions.html", subscriptions=subs)


@app.route("/subscriptions/add", methods=["GET", "POST"])
def add_subscription():
    if "user_id" not in session:
        return redirect(url_for("login"))

    if request.method == "POST":
        values, cost, error = read_subscription_form()
        if error:
            flash(error)
            return render_template("subscription_form.html", action="Add",
                                   subscription=values, merchants=db.get_all_merchants(),
                                   cycles=CYCLES, statuses=STATUSES)
        db.create_subscription(session["user_id"], values["name"], cost,
                               values["billingCycle"], values["category"],
                               values["startDate"], values["status"])
        flash("Subscription added.")
        return redirect(url_for("subscriptions"))

    return render_template("subscription_form.html", action="Add",
                           subscription=None, merchants=db.get_all_merchants(),
                           cycles=CYCLES, statuses=STATUSES)


@app.route("/subscriptions/edit/<int:sub_id>", methods=["GET", "POST"])
def edit_subscription(sub_id):
    if "user_id" not in session:
        return redirect(url_for("login"))

    subscription = db.get_subscription(sub_id, session["user_id"])
    if subscription is None:
        flash("Subscription not found.")
        return redirect(url_for("subscriptions"))

    if request.method == "POST":
        values, cost, error = read_subscription_form()
        if error:
            flash(error)
            return render_template("subscription_form.html", action="Edit",
                                   subscription=values, merchants=db.get_all_merchants(),
                                   cycles=CYCLES, statuses=STATUSES)
        db.update_subscription(sub_id, session["user_id"], values["name"], cost,
                               values["billingCycle"], values["category"],
                               values["startDate"], values["status"])
        flash("Subscription updated.")
        return redirect(url_for("subscriptions"))

    return render_template("subscription_form.html", action="Edit",
                           subscription=subscription, merchants=db.get_all_merchants(),
                           cycles=CYCLES, statuses=STATUSES)


@app.route("/subscriptions/delete/<int:sub_id>", methods=["POST"])
def delete_subscription(sub_id):
    if "user_id" not in session:
        return redirect(url_for("login"))
    db.delete_subscription(sub_id, session["user_id"])
    flash("Subscription deleted.")
    return redirect(url_for("subscriptions"))


@app.route("/import")
def import_csv():
    if "user_id" not in session:
        return redirect(url_for("login"))
    return render_template("import.html")


@app.route("/review")
def review():
    if "user_id" not in session:
        return redirect(url_for("login"))
    return render_template("review.html")


if __name__ == "__main__":
    # ssl_context="adhoc" serves over HTTPS with a self-signed certificate.
    # threaded=True handles several browser connections at once (without it the
    # dev server serves one at a time and pages can hang or time out).
    app.run(debug=True, port=5500, ssl_context="adhoc", threaded=True)
