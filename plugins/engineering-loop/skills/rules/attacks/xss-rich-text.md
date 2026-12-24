# Formatted text from users that carries script
xss-rich-text | CWE-79 | OWASP XSS Prevention, read 2026-12-23
How they get in: the app accepts HTML or Markdown from a user and shows it as HTML to others, with script or a handler hidden in it.
Build so: pass the finished HTML through a maintained sanitizer with a list of allowed tags, attributes and link schemes. Change nothing in it afterwards.
Attack test: `<img src=x onerror="x()">`, `<a href="javascript:x()">`, `<iframe src=//example.com>`, and the Markdown `[a](javascript:x())`: no handler, frame or script link remains. `<b>bold</b>` and an https link stay.
Reviewer asks: is all user-written HTML cleaned by a maintained sanitizer as the last change before display?
In plain words: a comment or profile could take over the account of whoever reads it.
