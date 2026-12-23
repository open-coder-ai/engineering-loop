# A sign-in code sent to the wrong address
oauth-redirect | CWE-601 | RFC 9700, read 2026-12-23
How they get in: they change `redirect_uri` in a sign-in link to their own or a look-alike address, and the code or token lands there.
Build so: compare `redirect_uri` as a whole string with the registered values (only a native app's localhost port may vary). Refuse without redirecting when it differs.
Attack test: `https://app.example.com.evil.test/cb`, `.../cb/../x`, `.../cb?next=//evil.test`, `http` for `https`, an extra subdomain: each refused, no code sent. The registered `https://app.example.com/cb` passes.
Reviewer asks: is the redirect address matched exactly, not by prefix, substring or pattern?
In plain words: one click on a link could hand your account to a stranger.
