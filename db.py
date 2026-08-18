import sqlite3
import secrets
from datetime import datetime, timedelta

import models

DB_PATH = "database/subtrack.db"
SCHEMA_PATH = "database/queries.sql"
SEED_PATH = "database/seed_merchants.sql"

SESSION_HOURS = 12

# Columns added later; SQLite has no "ADD COLUMN IF NOT EXISTS" so we check first.
LATER_COLUMNS = {
    "subscriptions": {
        "lastUsed": "TEXT",
        "previousCost": "REAL",
        "priceLastChanged": "TEXT",
        "lastPriceConfirmed": "TEXT",
        "renewalDate": "TEXT",
        "lastChecked": "TEXT",
        "usageCount": "INTEGER",
        "usageCountSince": "TEXT",
        "trialEndDate": "TEXT",
    },
    "reminders": {
        "subID": "INTEGER",
    },
}


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def add_later_columns(conn):
    for table in LATER_COLUMNS:
        existing = []
        for row in conn.execute("PRAGMA table_info(" + table + ")"):
            existing.append(row["name"])
        for column in LATER_COLUMNS[table]:
            if column not in existing:
                conn.execute("ALTER TABLE " + table + " ADD COLUMN "
                             + column + " " + LATER_COLUMNS[table][column])


# Reminders saved before the subID column existed take it from their key, which is always type-subID-detail.
def fill_reminder_sub_ids(conn):
    rows = conn.execute(
        "SELECT reminderID, reminderKey FROM reminders WHERE subID IS NULL"
    ).fetchall()
    for row in rows:
        parts = row["reminderKey"].split("-")
        if len(parts) < 2 or not parts[1].isdigit():
            continue
        conn.execute("UPDATE reminders SET subID = ? WHERE reminderID = ?",
                     (int(parts[1]), row["reminderID"]))


def init_db():
    conn = get_db()
    with open(SCHEMA_PATH) as f:
        conn.executescript(f.read())
    with open(SEED_PATH) as f:
        conn.executescript(f.read())
    add_later_columns(conn)
    fill_reminder_sub_ids(conn)
    conn.commit()
    conn.close()


def create_session(user_id):
    session_id = secrets.token_hex(32)
    created = datetime.now()
    expires = created + timedelta(hours=SESSION_HOURS)
    conn = get_db()
    conn.execute(
        "INSERT INTO sessions (sessionID, userID, createdAt, expiresAt)"
        " VALUES (?, ?, ?, ?)",
        (session_id, user_id, created.isoformat(), expires.isoformat()),
    )
    conn.commit()
    conn.close()
    return session_id


def is_valid_session(session_id):
    conn = get_db()
    row = conn.execute(
        "SELECT userID, expiresAt FROM sessions WHERE sessionID = ?",
        (session_id,),
    ).fetchone()
    conn.close()
    if row is None:
        return None
    if datetime.fromisoformat(row["expiresAt"]) < datetime.now():
        return None
    return row["userID"]


def destroy_session(session_id):
    conn = get_db()
    conn.execute("DELETE FROM sessions WHERE sessionID = ?", (session_id,))
    conn.commit()
    conn.close()


def clear_expired_sessions():
    conn = get_db()
    conn.execute("DELETE FROM sessions WHERE expiresAt < ?",
                 (datetime.now().isoformat(),))
    conn.commit()
    conn.close()


def create_user(username, password_hash):
    conn = get_db()
    try:
        conn.execute(
            "INSERT INTO users (username, passwordHash) VALUES (?, ?)",
            (username, password_hash),
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False
    finally:
        conn.close()


def get_user_by_username(username):
    conn = get_db()
    row = conn.execute(
        "SELECT userID, username, passwordHash FROM users WHERE username = ?",
        (username,),
    ).fetchone()
    conn.close()
    return row


def get_user(user_id):
    conn = get_db()
    row = conn.execute(
        "SELECT userID, username, passwordHash FROM users WHERE userID = ?",
        (user_id,),
    ).fetchone()
    conn.close()
    return row


# Every row belonging to the user, for the data export.
def get_subscriptions_for_export(user_id):
    conn = get_db()
    rows = conn.execute(
        "SELECT name, cost, billingCycle, category, startDate, status, lastUsed,"
        " previousCost, priceLastChanged, lastPriceConfirmed, renewalDate,"
        " usageCount, usageCountSince, trialEndDate"
        " FROM subscriptions WHERE userID = ? ORDER BY name",
        (user_id,),
    ).fetchall()
    conn.close()
    return rows


# Subscriptions and sessions go first because they reference the user.
def delete_user(user_id):
    conn = get_db()
    conn.execute(
        "DELETE FROM wasteFlags WHERE subID IN"
        " (SELECT subID FROM subscriptions WHERE userID = ?)",
        (user_id,),
    )
    conn.execute("DELETE FROM reminders WHERE userID = ?", (user_id,))
    conn.execute("DELETE FROM subscriptions WHERE userID = ?", (user_id,))
    conn.execute("DELETE FROM sessions WHERE userID = ?", (user_id,))
    conn.execute("DELETE FROM users WHERE userID = ?", (user_id,))
    conn.commit()
    conn.close()


def get_all_merchants():
    conn = get_db()
    rows = conn.execute(
        "SELECT merchantKey, serviceName, category, typicalCycle FROM merchants"
        " ORDER BY serviceName"
    ).fetchall()
    conn.close()
    return rows


# Flags are worked out fresh each time, so the old set is cleared first.
def replace_flags_for_user(user_id, flags):
    conn = get_db()
    conn.execute(
        "DELETE FROM wasteFlags WHERE subID IN"
        " (SELECT subID FROM subscriptions WHERE userID = ?)",
        (user_id,),
    )
    # Clear anything left pointing at a subscription that no longer exists.
    conn.execute(
        "DELETE FROM wasteFlags WHERE subID NOT IN (SELECT subID FROM subscriptions)"
    )
    conn.execute(
        "DELETE FROM reminders WHERE subID IS NOT NULL"
        " AND subID NOT IN (SELECT subID FROM subscriptions)"
    )
    for flag in flags:
        conn.execute(
            "INSERT INTO wasteFlags (subID, type, reason, estimatedSaving)"
            " VALUES (?, ?, ?, ?)",
            (flag.subID, flag.type, flag.reason, flag.estimatedSaving),
        )
    conn.commit()
    conn.close()


# INSERT OR IGNORE with the unique key means a reminder the user has already been given, and possibly dismissed, is never created a second time.
def add_reminders(user_id, reminders, created_at):
    conn = get_db()
    for reminder in reminders:
        conn.execute(
            "INSERT OR IGNORE INTO reminders (userID, reminderKey, type, message,"
            " createdAt, seen, subID) VALUES (?, ?, ?, ?, ?, 0, ?)",
            (user_id, reminder["reminderKey"], reminder["type"],
             reminder["message"], created_at, reminder["subID"]),
        )
    conn.commit()
    conn.close()


def get_unseen_reminders(user_id):
    conn = get_db()
    rows = conn.execute(
        "SELECT reminderID, type, message, createdAt FROM reminders"
        " WHERE userID = ? AND seen = 0 ORDER BY reminderID",
        (user_id,),
    ).fetchall()
    conn.close()
    return rows


def dismiss_reminder(reminder_id, user_id):
    conn = get_db()
    conn.execute(
        "UPDATE reminders SET seen = 1 WHERE reminderID = ? AND userID = ?",
        (reminder_id, user_id),
    )
    conn.commit()
    conn.close()


def dismiss_all_reminders(user_id):
    conn = get_db()
    conn.execute("UPDATE reminders SET seen = 1 WHERE userID = ?", (user_id,))
    conn.commit()
    conn.close()


def get_flags_by_user(user_id):
    conn = get_db()
    rows = conn.execute(
        "SELECT f.flagID, f.subID, f.type, f.reason, f.estimatedSaving, s.name"
        " FROM wasteFlags f JOIN subscriptions s ON s.subID = f.subID"
        " WHERE s.userID = ? ORDER BY f.estimatedSaving DESC",
        (user_id,),
    ).fetchall()
    conn.close()

    flags = []
    for row in rows:
        flags.append(models.WasteFlag(row["subID"], row["type"], row["reason"],
                                      row["estimatedSaving"], row["name"],
                                      row["flagID"]))
    return flags


# COALESCE starts the count at 0 and the counting date at today for rows that have never been used, so an older subscription does not need a separate read first.
def record_usage(sub_id, user_id, used_on):
    conn = get_db()
    conn.execute(
        "UPDATE subscriptions SET lastUsed = ?,"
        " usageCount = COALESCE(usageCount, 0) + 1,"
        " usageCountSince = COALESCE(usageCountSince, ?)"
        " WHERE subID = ? AND userID = ?",
        (used_on, used_on, sub_id, user_id),
    )
    conn.commit()
    conn.close()


# "Yes" records the use as well as the answer; "no" only records the answer.
def record_usage_answer(sub_id, user_id, used, answered_on):
    conn = get_db()
    if used:
        conn.execute(
            "UPDATE subscriptions SET lastUsed = ?, lastChecked = ?,"
            " usageCount = COALESCE(usageCount, 0) + 1,"
            " usageCountSince = COALESCE(usageCountSince, ?)"
            " WHERE subID = ? AND userID = ?",
            (answered_on, answered_on, answered_on, sub_id, user_id),
        )
    else:
        conn.execute(
            "UPDATE subscriptions SET lastChecked = ? WHERE subID = ? AND userID = ?",
            (answered_on, sub_id, user_id),
        )
    conn.commit()
    conn.close()


def update_renewal_date(sub_id, user_id, renewal_date):
    conn = get_db()
    conn.execute(
        "UPDATE subscriptions SET renewalDate = ? WHERE subID = ? AND userID = ?",
        (renewal_date, sub_id, user_id),
    )
    conn.commit()
    conn.close()


def get_merchant_by_name(name):
    conn = get_db()
    row = conn.execute(
        "SELECT serviceName, category, typicalCycle FROM merchants"
        " WHERE serviceName = ? COLLATE NOCASE",
        (name,),
    ).fetchone()
    conn.close()
    return row


def create_subscription(user_id, name, cost, billing_cycle, category, start_date,
                        status, previous_cost=None, price_last_changed=None,
                        trial_end_date=None):
    conn = get_db()
    conn.execute(
        "INSERT INTO subscriptions (userID, name, cost, billingCycle, category,"
        " startDate, status, previousCost, priceLastChanged, trialEndDate)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (user_id, name, cost, billing_cycle, category, start_date, status,
         previous_cost, price_last_changed, trial_end_date),
    )
    conn.commit()
    conn.close()


# The free period is over, so the subscription is now being paid for.
def end_trial(sub_id, user_id):
    conn = get_db()
    conn.execute(
        "UPDATE subscriptions SET status = 'active'"
        " WHERE subID = ? AND userID = ?",
        (sub_id, user_id),
    )
    conn.commit()
    conn.close()


def confirm_price(sub_id, user_id, confirmed_on):
    conn = get_db()
    conn.execute(
        "UPDATE subscriptions SET lastPriceConfirmed = ?"
        " WHERE subID = ? AND userID = ?",
        (confirmed_on, sub_id, user_id),
    )
    conn.commit()
    conn.close()


def get_subscriptions_by_user(user_id):
    conn = get_db()
    rows = conn.execute(
        "SELECT subID, name, cost, billingCycle, category, startDate, status,"
        " lastUsed, previousCost, priceLastChanged, lastPriceConfirmed,"
        " renewalDate, lastChecked, usageCount, usageCountSince, trialEndDate"
        " FROM subscriptions WHERE userID = ? ORDER BY name",
        (user_id,),
    ).fetchall()
    conn.close()

    subscriptions = []
    for row in rows:
        subscriptions.append(models.Subscription(row))
    return subscriptions


def get_subscription(sub_id, user_id):
    conn = get_db()
    row = conn.execute(
        "SELECT subID, name, cost, billingCycle, category, startDate, status,"
        " lastUsed, previousCost, priceLastChanged, lastPriceConfirmed,"
        " renewalDate, lastChecked, usageCount, usageCountSince, trialEndDate"
        " FROM subscriptions WHERE subID = ? AND userID = ?",
        (sub_id, user_id),
    ).fetchone()
    conn.close()
    if row is None:
        return None
    return models.Subscription(row)


def update_subscription(sub_id, user_id, name, cost, billing_cycle, category,
                        start_date, status, trial_end_date=None):
    conn = get_db()
    conn.execute(
        "UPDATE subscriptions SET name = ?, cost = ?, billingCycle = ?, category = ?,"
        " startDate = ?, status = ?, trialEndDate = ?"
        " WHERE subID = ? AND userID = ?",
        (name, cost, billing_cycle, category, start_date, status,
         trial_end_date, sub_id, user_id),
    )
    conn.commit()
    conn.close()


# A duplicate reminder names the other subscriptions in its category, so it goes stale as soon as one of them is removed. Clearing them lets the next dashboard load write them again correctly.
def clear_duplicate_reminders(conn, user_id):
    conn.execute("DELETE FROM reminders WHERE userID = ? AND type = 'duplicate'",
                 (user_id,))


def cancel_subscription(sub_id, user_id):
    conn = get_db()
    conn.execute(
        "UPDATE subscriptions SET status = 'cancelled'"
        " WHERE subID = ? AND userID = ?",
        (sub_id, user_id),
    )
    clear_duplicate_reminders(conn, user_id)
    conn.commit()
    conn.close()


# The flags and reminders point back at this subscription, so they go first.
def delete_subscription(sub_id, user_id):
    conn = get_db()
    conn.execute("DELETE FROM wasteFlags WHERE subID = ?", (sub_id,))
    conn.execute("DELETE FROM reminders WHERE subID = ? AND userID = ?",
                 (sub_id, user_id))
    clear_duplicate_reminders(conn, user_id)
    conn.execute(
        "DELETE FROM subscriptions WHERE subID = ? AND userID = ?",
        (sub_id, user_id),
    )
    conn.commit()
    conn.close()
