# Guessing passwords and codes without end
login-guessing | CWE-307 | OWASP Authentication Cheat Sheet, read 2026-12-23
How they get in: a program tries leaked or common passwords, or every one-time code, and learns from the answers which accounts exist.
Build so: count failures per account, not only per address, and slow or lock for a time. Give the same answer for unknown user and wrong password.
Attack test: 20 wrong passwords for one account, the same from changing addresses, and every code of a short OTP: stopped early. Unknown and known email answer alike. One typo then the right password still signs in.
Reviewer asks: does each check of a password or code limit failures for the account it targets?
In plain words: someone could break into your users' accounts by trying until it works.
