import sqlite3
from pathlib import Path
from datetime import datetime, timezone

DB = Path.home() / ".mopx_control_users.db"
MAX_USERS = 5

def connect():
    return sqlite3.connect(DB)

def init_db():
    with connect() as db:
        db.execute("""
        CREATE TABLE IF NOT EXISTS users (
            telegram_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            status TEXT DEFAULT 'pending',
            created_at TEXT
        )
        """)
        db.execute("""
        CREATE TABLE IF NOT EXISTS activity (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            telegram_id INTEGER,
            action TEXT,
            created_at TEXT
        )
        """)

def register(uid, username, first_name):
    with connect() as db:
        old = db.execute(
            "SELECT status FROM users WHERE telegram_id=?", (uid,)
        ).fetchone()

        if old:
            return old[0]

        db.execute(
            """INSERT INTO users
            VALUES (?, ?, ?, 'pending', ?)""",
            (uid, username, first_name, datetime.now(timezone.utc).isoformat())
        )
        return "pending"

def approved(uid):
    with connect() as db:
        row = db.execute(
            "SELECT status FROM users WHERE telegram_id=?", (uid,)
        ).fetchone()
        return bool(row and row[0] == "approved")

def approve(uid):
    with connect() as db:
        count = db.execute(
            "SELECT COUNT(*) FROM users WHERE status='approved'"
        ).fetchone()[0]

        row = db.execute(
            "SELECT status FROM users WHERE telegram_id=?", (uid,)
        ).fetchone()

        if not row:
            return "not_found"
        if row[0] == "approved":
            return "already"
        if count >= MAX_USERS:
            return "full"

        db.execute(
            "UPDATE users SET status='approved' WHERE telegram_id=?", (uid,)
        )
        return "ok"

def remove(uid):
    with connect() as db:
        db.execute(
            "UPDATE users SET status='blocked' WHERE telegram_id=?", (uid,)
        )

def get_users():
    with connect() as db:
        return db.execute(
            "SELECT telegram_id, username, first_name, status FROM users"
        ).fetchall()

def log_activity(uid, action):
    with connect() as db:
        db.execute(
            "INSERT INTO activity (telegram_id, action, created_at) VALUES (?, ?, ?)",
            (uid, action, datetime.now(timezone.utc).isoformat())
        )

def get_activity():
    with connect() as db:
        return db.execute(
            "SELECT telegram_id, action, created_at FROM activity ORDER BY id DESC LIMIT 30"
        ).fetchall()
