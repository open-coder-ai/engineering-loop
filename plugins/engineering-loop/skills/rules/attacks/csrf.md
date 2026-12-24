# A foreign site acts in the user's name
csrf | CWE-352 | OWASP CSRF Prevention, read 2026-12-23
How they get in: another site makes the signed-in user's browser send a form or request, and the browser adds the session cookie itself.
Build so: use the framework's CSRF protection, or a session-bound token checked on every change. Change state only by POST, PUT, PATCH or DELETE.
Attack test: a change with no token, another session's token, `Origin: https://evil.example`, or sent as GET: refused, nothing changed. The app's own form passes; an API that accepts only an `Authorization` header needs no token.
Reviewer asks: does every state-changing route that trusts a cookie demand proof the request came from the app itself?
In plain words: just visiting a bad page could change your password or spend your money.
