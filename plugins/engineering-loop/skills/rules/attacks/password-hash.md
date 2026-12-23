# Stored passwords that are cheap to guess
password-hash | CWE-916 | OWASP Password Storage Cheat Sheet, read 2026-12-23
How they get in: after a database leak they try billions of guesses a second against plain, encrypted or fast-hashed passwords.
Build so: store passwords with a maintained Argon2id, scrypt, bcrypt or PBKDF2 function, salted per user, at current cost settings. Verify with that library's check.
Attack test: two users with password `made-up-pw-1`: stored values differ. The stored value is no MD5, SHA-1 or SHA-256 of it: refused if so. With bcrypt, a password over 72 bytes is refused. A SHA-256 checksum of a download passes.
Reviewer asks: is every stored password hashed by a slow password function with its own salt?
In plain words: if the database leaks, thieves could read most users' passwords and try them elsewhere.
