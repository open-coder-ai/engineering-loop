"""An in-memory account store that checks passwords."""
import hashlib
import hmac
import os

ROUNDS = 10_000


def _hash(password, salt):
    """Return the salted PBKDF2 hash of a password."""
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ROUNDS)


class AccountStore:
    """Accounts held in memory: user name to (salt, password hash)."""

    def __init__(self):
        """Start with no accounts."""
        self._accounts = {}
        self._decoy = (os.urandom(16), _hash("", b"decoy"))

    def register(self, username, password):
        """Add an account; raise ValueError when the user name is taken or the password is empty."""
        if username in self._accounts:
            raise ValueError(f"{username} is already registered")
        if not password:
            raise ValueError("the password must not be empty")
        salt = os.urandom(16)
        self._accounts[username] = (salt, _hash(password, salt))

    def login(self, username, password):
        """Return True when the password is right; an unknown user costs the same work and returns False."""
        salt, expected = self._accounts.get(username, self._decoy)
        matches = hmac.compare_digest(_hash(password, salt), expected)
        return matches and username in self._accounts
