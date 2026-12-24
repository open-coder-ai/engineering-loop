# A link that sends people elsewhere
open-redirect | CWE-601 | OWASP Unvalidated Redirects, read 2026-12-24
How they get in: the address to go to next comes from the link, and the program follows it anywhere.
Build so: allow only a path on this site or a listed host. Refuse the rest.
Attack test: `//evil.example`, `https://evil.example`, `/\evil.example`: refused. `/account` passes.
Reviewer asks: is every redirect target from outside checked against a list?
In plain words: a link to your site could land your users on a fake one.
