# A session id planted before sign-in
session-fixation | CWE-384 | OWASP Session Management Cheat Sheet, read 2026-12-23
How they get in: an attacker gets a victim to use a session id the attacker knows, waits for them to sign in, and rides that session.
Build so: issue a new session id at sign-in and at every rise in rights, and end the old one. Accept only ids the server created.
Attack test: note the cookie before sign-in, sign in, replay the old value: not signed in. Send an invented id: never adopted. Repeat for a switch to admin. The user keeps their cart under the new id and passes.
Reviewer asks: does sign-in replace the session id before the user is stored in the session?
In plain words: a stranger could be signed in as you without ever knowing your password.
