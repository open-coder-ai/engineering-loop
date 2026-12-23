# A password reset that hands over the account
password-reset | CWE-640 | OWASP Forgot Password Cheat Sheet, read 2026-12-23
How they get in: they guess or reuse a reset token, forge the Host header so the link points to them, or name another user.
Build so: make a random token tied to one user, stored hashed, single use and short lived. Build the link from a configured address, and answer alike for known and unknown emails.
Attack test: use a token twice, after expiry, with another user's id; request with `Host: evil.test`: refused, or link keeps the real host. Unknown email gets the same reply. One fresh token used once by its owner passes.
Reviewer asks: is the token tied to its account, expiring and single use, and the link built only from a configured address?
In plain words: someone could take your account by asking for a new password in your name.
