"""Anonymous visitor sessions: no sign-up, just a private cookie per browser."""

import hashlib
import secrets
import sqlite3
import time

SESSION_SECONDS = 30 * 24 * 3600


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_guest(conn: sqlite3.Connection) -> int:
    """Create a visitor with a random public handle (shown on the leaderboard)."""
    # pw_hash and salt are unused; they stay so databases from the old login version keep working.
    user_id = conn.execute(
        "INSERT INTO users (username, pw_hash, salt) VALUES (?, '', '')", (f"creator_{secrets.token_hex(4)}",)
    ).lastrowid
    conn.execute("INSERT INTO profiles (user_id) VALUES (?)", (user_id,))
    return user_id


def create_session(conn: sqlite3.Connection, user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    conn.execute("DELETE FROM sessions WHERE expires_at < ?", (int(time.time()),))
    conn.execute(
        "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
        (_token_hash(token), user_id, int(time.time()) + SESSION_SECONDS),
    )
    return token


def session_user(conn: sqlite3.Connection, token: str | None) -> sqlite3.Row | None:
    if not token:
        return None
    return conn.execute(
        "SELECT u.id, u.username FROM sessions s JOIN users u ON u.id = s.user_id "
        "WHERE s.token_hash = ? AND s.expires_at > ?",
        (_token_hash(token), int(time.time())),
    ).fetchone()
