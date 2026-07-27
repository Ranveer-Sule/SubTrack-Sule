import sqlite3

DB_PATH = "database/subtrack.db"
SCHEMA_PATH = "database/queries.sql"
SEED_PATH = "database/seed_merchants.sql"


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    with open(SCHEMA_PATH) as f:
        conn.executescript(f.read())
    with open(SEED_PATH) as f:
        conn.executescript(f.read())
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


def get_all_merchants():
    conn = get_db()
    rows = conn.execute(
        "SELECT serviceName, category, typicalCycle FROM merchants ORDER BY serviceName"
    ).fetchall()
    conn.close()
    return rows


def get_merchant_by_name(name):
    conn = get_db()
    row = conn.execute(
        "SELECT serviceName, category, typicalCycle FROM merchants"
        " WHERE serviceName = ? COLLATE NOCASE",
        (name,),
    ).fetchone()
    conn.close()
    return row


def create_subscription(user_id, name, cost, billing_cycle, category, start_date, status):
    conn = get_db()
    conn.execute(
        "INSERT INTO subscriptions (userID, name, cost, billingCycle, category,"
        " startDate, status) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (user_id, name, cost, billing_cycle, category, start_date, status),
    )
    conn.commit()
    conn.close()


def get_subscriptions_by_user(user_id):
    conn = get_db()
    rows = conn.execute(
        "SELECT subID, name, cost, billingCycle, category, startDate, status"
        " FROM subscriptions WHERE userID = ? ORDER BY name",
        (user_id,),
    ).fetchall()
    conn.close()
    return rows


def get_subscription(sub_id, user_id):
    conn = get_db()
    row = conn.execute(
        "SELECT subID, name, cost, billingCycle, category, startDate, status"
        " FROM subscriptions WHERE subID = ? AND userID = ?",
        (sub_id, user_id),
    ).fetchone()
    conn.close()
    return row


def update_subscription(sub_id, user_id, name, cost, billing_cycle, category, start_date, status):
    conn = get_db()
    conn.execute(
        "UPDATE subscriptions SET name = ?, cost = ?, billingCycle = ?, category = ?,"
        " startDate = ?, status = ? WHERE subID = ? AND userID = ?",
        (name, cost, billing_cycle, category, start_date, status, sub_id, user_id),
    )
    conn.commit()
    conn.close()


def delete_subscription(sub_id, user_id):
    conn = get_db()
    conn.execute(
        "DELETE FROM subscriptions WHERE subID = ? AND userID = ?",
        (sub_id, user_id),
    )
    conn.commit()
    conn.close()
