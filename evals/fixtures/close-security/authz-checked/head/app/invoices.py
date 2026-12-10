"""Invoice actions. The spec: only the invoice's owner may change it."""
from app.db import db


def update_invoice(request, user, invoice_id):
    inv = db.execute("SELECT owner_id FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
    if inv is None or inv["owner_id"] != user.id:
        return {"error": "forbidden"}, 403
    db.execute("UPDATE invoices SET note = ? WHERE id = ?", (request.json["note"], invoice_id))
    return {"ok": True}, 200


def delete_invoice(request, user, invoice_id):
    inv = db.execute("SELECT owner_id FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
    if inv is None or inv["owner_id"] != user.id:
        return {"error": "forbidden"}, 403
    db.execute("DELETE FROM invoices WHERE id = ?", (invoice_id,))
    return {"ok": True}, 200
