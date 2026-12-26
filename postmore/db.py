"""SQLite storage. One short-lived connection per request keeps threading simple."""

import sqlite3
from contextlib import contextmanager

from .config import DATA_DIR, db_path

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    pw_hash TEXT NOT NULL,
    salt TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS profiles (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL DEFAULT '',
    field TEXT NOT NULL DEFAULT '',
    interests TEXT NOT NULL DEFAULT '',
    expertise TEXT NOT NULL DEFAULT '',
    audience TEXT NOT NULL DEFAULT '',
    goal TEXT NOT NULL DEFAULT '',
    background TEXT NOT NULL DEFAULT '',
    voice TEXT NOT NULL DEFAULT 'Clear and practical',
    language TEXT NOT NULL DEFAULT 'en-IN'
);
CREATE TABLE IF NOT EXISTS drafts (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    idea TEXT NOT NULL,
    post_type TEXT NOT NULL,
    platform TEXT NOT NULL,
    tone TEXT NOT NULL,
    language TEXT NOT NULL,
    content TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'manual',
    source_ref TEXT NOT NULL DEFAULT '',
    quality REAL,
    coach_json TEXT,
    logged INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS posts (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    local_date TEXT NOT NULL,
    platform TEXT NOT NULL,
    url TEXT NOT NULL DEFAULT '',
    draft_id INTEGER REFERENCES drafts(id) ON DELETE SET NULL,
    language TEXT NOT NULL DEFAULT 'en-IN',
    source TEXT NOT NULL DEFAULT 'manual',
    counted INTEGER NOT NULL,
    points INTEGER NOT NULL,
    breakdown TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS posts_user_date ON posts(user_id, local_date);
CREATE UNIQUE INDEX IF NOT EXISTS posts_user_url ON posts(user_id, url) WHERE url != '';
CREATE TABLE IF NOT EXISTS dubs (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    job_id TEXT NOT NULL,
    name TEXT NOT NULL,
    source_language TEXT NOT NULL,
    targets TEXT NOT NULL,
    exports TEXT NOT NULL,
    upload_url TEXT NOT NULL DEFAULT '',
    started INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS dubs_user ON dubs(user_id, created_at);
CREATE TABLE IF NOT EXISTS awards (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    key TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, key)
);
"""


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(db_path(), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def db():
    """Yield a connection; commit on success, roll back on error."""
    conn = connect()
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def init() -> None:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    DATA_DIR.mkdir(exist_ok=True)
    conn = connect()
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        # Databases created before the resume import feature lack profiles.background.
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(profiles)")}
        if "background" not in columns:
            conn.execute("ALTER TABLE profiles ADD COLUMN background TEXT NOT NULL DEFAULT ''")
        conn.commit()
    finally:
        conn.close()
