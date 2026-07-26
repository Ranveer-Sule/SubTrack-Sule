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
    return render_template("dashboard.html")


@app.route("/subscriptions")
def subscriptions():
    if "user_id" not in session:
        return redirect(url_for("login"))
    return render_template("subscriptions.html")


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
    app.run(debug=True, port=5000, ssl_context="adhoc")
