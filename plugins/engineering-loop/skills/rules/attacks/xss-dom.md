# Page script that turns data into code
xss-dom | CWE-79 | OWASP DOM based XSS Prevention, read 2026-12-23
How they get in: a link, message or API reply carries markup or a `javascript:` address, and page script gives it to `innerHTML`, `eval` or a link.
Build so: put data in with `textContent` or the framework's normal binding. Sanitize where markup is the point, and accept link addresses only with http or https.
Attack test: fragment `#<img src=x onerror=x()>`, `?next=javascript:x()`, a reply field `<svg onload=x()>`: shown as text or refused, nothing runs. `a < b` displays unchanged; a fixed icon string may use `innerHTML`.
Reviewer asks: does every outside value reach the page only as text, sanitized markup or a checked http(s) address?
In plain words: opening a crafted link could let a stranger use your account.
