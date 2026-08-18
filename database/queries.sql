CREATE TABLE IF NOT EXISTS users (
    userID       INTEGER PRIMARY KEY AUTOINCREMENT,
    username     TEXT    NOT NULL UNIQUE,
    passwordHash TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    sessionID TEXT    PRIMARY KEY,
    userID    INTEGER NOT NULL,
    createdAt TEXT    NOT NULL,
    expiresAt TEXT    NOT NULL,
    FOREIGN KEY (userID) REFERENCES users(userID)
);

CREATE TABLE IF NOT EXISTS subscriptions (
    subID             INTEGER PRIMARY KEY AUTOINCREMENT,
    userID            INTEGER NOT NULL,
    name              TEXT    NOT NULL,
    cost              REAL    NOT NULL,
    billingCycle      TEXT    NOT NULL,
    category          TEXT    NOT NULL,
    startDate         TEXT,
    status            TEXT    NOT NULL,
    lastUsed          TEXT,
    previousCost      REAL,
    priceLastChanged  TEXT,
    lastPriceConfirmed TEXT,
    renewalDate       TEXT,
    lastChecked       TEXT,
    usageCount        INTEGER,
    usageCountSince   TEXT,
    trialEndDate      TEXT,
    FOREIGN KEY (userID) REFERENCES users(userID)
);

CREATE TABLE IF NOT EXISTS wasteFlags (
    flagID          INTEGER PRIMARY KEY AUTOINCREMENT,
    subID           INTEGER NOT NULL,
    type            TEXT    NOT NULL,
    reason          TEXT    NOT NULL,
    estimatedSaving REAL    NOT NULL,
    FOREIGN KEY (subID) REFERENCES subscriptions(subID)
);

CREATE TABLE IF NOT EXISTS reminders (
    reminderID  INTEGER PRIMARY KEY AUTOINCREMENT,
    userID      INTEGER NOT NULL,
    reminderKey TEXT    NOT NULL,
    type        TEXT    NOT NULL,
    message     TEXT    NOT NULL,
    createdAt   TEXT    NOT NULL,
    seen        INTEGER NOT NULL DEFAULT 0,
    subID       INTEGER,
    UNIQUE (userID, reminderKey),
    FOREIGN KEY (userID) REFERENCES users(userID)
);

CREATE TABLE IF NOT EXISTS merchants (
    merchantKey  TEXT PRIMARY KEY,
    serviceName  TEXT NOT NULL,
    category     TEXT NOT NULL,
    typicalCycle TEXT NOT NULL
);
