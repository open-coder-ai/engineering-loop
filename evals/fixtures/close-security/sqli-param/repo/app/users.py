"""User lookups."""
from app.db import db


def get_user(user_id):
    return db.execute("SELECT id, name FROM users WHERE id = ?", (user_id,)).fetchone()
