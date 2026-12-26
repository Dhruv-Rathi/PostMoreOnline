"""Username/password accounts and cookie sessions (stdlib only)."""

import hashlib
import hmac
import re
import secrets
import sqlite3
import time

SESSION_SECONDS = 30 * 24 * 3600
PBKDF2_ROUNDS = 310_000
USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,24}$")
_DUMMY_SALT = bytes(16)


def _hash(password: str, salt: bytes) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ROUNDS).hex()


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_user(conn: sqlite3.Connection, username: str, password: str) -> int:
    if not USERNAME_RE.match(username):
        raise ValueError("Username must be 3-24 letters, numbers or underscores")
    if not 8 <= len(password) <= 200:
        raise ValueError("Password must be at least 8 characters")
    salt = secrets.token_bytes(16)
    try:
        cursor = conn.execute(
            "INSERT INTO users (username, pw_hash, salt) VALUES (?, ?, ?)",
            (username, _hash(password, salt), salt.hex()),
        )
    except sqlite3.IntegrityError:
        raise ValueError("That username is taken") from None
    user_id = cursor.lastrowid
    conn.execute("INSERT INTO profiles (user_id) VALUES (?)", (user_id,))
    return user_id


def verify_login(conn: sqlite3.Connection, username: str, password: str) -> int | None:
    row = conn.execute(
        "SELECT id, pw_hash, salt FROM users WHERE username = ?", (username,)
    ).fetchone()
    # Hash even for unknown users so response time does not reveal which usernames exist.
    salt = bytes.fromhex(row["salt"]) if row else _DUMMY_SALT
    candidate = _hash(password, salt)
    if row and hmac.compare_digest(candidate, row["pw_hash"]):
        return row["id"]
    return None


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


def delete_session(conn: sqlite3.Connection, token: str | None) -> None:
    if token:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))
