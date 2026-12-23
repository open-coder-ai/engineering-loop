# An important action with no sign-in at all
anonymous-action | CWE-306 | OWASP Authorization Cheat Sheet, read 2026-12-23
How they get in: a visitor calls an endpoint, socket, job trigger or debug route directly, and it acts without asking who they are.
Build so: require sign-in for every entry by default, and list the few public ones by name. Verify the identity on the server before any work or data.
Attack test: no credentials, an expired one, a made-up one, and `X-User-Id: 1` alone, on the new route and on each method it takes: 401, nothing read or written. The listed public pages (health, sign-in) still answer.
Reviewer asks: is every new entry either behind sign-in or deliberately listed as public?
In plain words: anyone on the internet could use a function meant for your users only.
