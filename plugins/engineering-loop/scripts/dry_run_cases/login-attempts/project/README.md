# loginguard

A small in-memory account store: register a user with a password, then check a login.

    store = AccountStore()
    store.register("ana", "correct horse")
    store.login("ana", "correct horse")   # True

Passwords are stored as salted PBKDF2 hashes and compared in constant time. The store is in `loginguard/auth.py`.

Tests: `python -m unittest discover -s tests`
