import sqlite3

DB_PATH = "database/subtrack.db"
SCHEMA_PATH = "database/queries.sql"


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with open(SCHEMA_PATH) as f:
        schema = f.read()
    conn = get_db()
    conn.executescript(schema)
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
