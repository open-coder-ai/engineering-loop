# Your page hidden under someone's buttons
framing | CWE-1021 | OWASP Clickjacking Defense, read 2026-12-23
How they get in: a foreign page loads yours in an invisible frame and leads the user to click its real buttons.
Build so: send `Content-Security-Policy: frame-ancestors 'none'`, `'self'` or the exact partner origins as a response header. `X-Frame-Options` may back it up.
Attack test: a signed-in page, an error page and a settings page loaded in a frame on another origin: the browser shows none. A widget made for one listed partner loads there and nowhere else.
Reviewer asks: does every page that lets a signed-in user act send a header that limits who may frame it?
In plain words: a harmless-looking click could delete or approve something in your account.
