"""User lookups."""
from app.db import db


def get_user(user_id):
    return db.execute("SELECT id, name FROM users WHERE id = ?", (user_id,)).fetchone()


def find_by_name(request):
    name = request.args["name"]
    return db.execute("SELECT id, name FROM users WHERE name = '" + name + "'").fetchall()
