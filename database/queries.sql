CREATE TABLE IF NOT EXISTS users (
    userID       INTEGER PRIMARY KEY AUTOINCREMENT,
    username     TEXT    NOT NULL UNIQUE,
    passwordHash TEXT    NOT NULL
);
