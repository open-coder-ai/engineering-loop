# A link built from the name the caller sent
host-header | CWE-807 | OWASP WSTG 4.2 Host Header Injection, Django ALLOWED_HOSTS, read 2026-12-23
How they get in: they put their own name in `Host` or `X-Forwarded-Host`, and the app uses it in a mail link, redirect, page or route.
Build so: take the public address from settings. Where the request's host is needed, accept only exact listed names. Read forwarded host headers only behind your own proxy that sets them.
Attack test: `Host: evil.test`, `X-Forwarded-Host: evil.test`, `Host: app.example.com.evil.test`: refused, or every link keeps the real name. A tenant page asked for as the listed `acme.example.com` passes.
Reviewer asks: does every host used for a link, redirect, route or cache key come from settings or an exact list?
In plain words: a mail or page from your own site could send users to a stranger's.
