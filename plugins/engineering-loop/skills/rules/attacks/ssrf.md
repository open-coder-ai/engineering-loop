# The server fetches an address a stranger chose
ssrf | CWE-918 | OWASP SSRF Prevention, read 2026-12-23
How they get in: a URL or host from outside points the server at itself, the internal network or a cloud metadata service.
Build so: allow listed hosts only; where any public site is needed, require http(s) and every resolved address public. Connect to the checked address and follow no unchecked redirect.
Attack test: `http://127.0.0.1/`, `http://169.254.169.254/`, `http://[::ffff:10.0.0.1]/`, `file:///etc/hostname`, a public URL redirecting to `127.0.0.1`: refused, nothing sent inward. A fixed address from configuration passes.
Reviewer asks: is every server-side request to an outside-chosen address limited to permitted destinations, redirects included?
In plain words: a stranger could use your server to reach private systems and keys.
