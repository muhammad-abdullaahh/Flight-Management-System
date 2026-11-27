import secrets
import time
from .database import db

SESSION_TTL_SECONDS = 86_400  # 24 hours


def create_session(user_id, old_session_id=None):
    """Create a new persistent session in the database and return its token."""
    if old_session_id:
        delete_session(old_session_id)
    sid = secrets.token_urlsafe(32)
    expires_at = time.time() + SESSION_TTL_SECONDS
    with db.transaction() as cur:
        cur.execute(
            "INSERT INTO sessions (session_id, user_id, expires_at) VALUES (?, ?, ?)",
            (sid, user_id, expires_at)
        )
    return sid


def get_session_user_id(session_id):
    """Return user_id if session exists and has not expired; otherwise delete/return None."""
    if not session_id:
        return None
    db.cursor.execute(
        "SELECT user_id, expires_at FROM sessions WHERE session_id = ?",
        (session_id,)
    )
    row = db.cursor.fetchone()
    if not row:
        return None
    if float(row['expires_at']) <= time.time():
        delete_session(session_id)
        return None
    return row['user_id']


def delete_session(session_id):
    if not session_id:
        return
    with db.transaction() as cur:
        cur.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))


def clear_all_sessions():
    with db.transaction() as cur:
        cur.execute("DELETE FROM sessions")
