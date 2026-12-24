# A password or key written into the code
hardcoded-secret | CWE-798 | OWASP Secrets Management Cheat Sheet, read 2026-12-23
How they get in: anyone who can read the repository, a build or a shipped app copies the key and uses it as their own.
Build so: read each secret at run time from a secret store or protected setting. Refuse to start when it is missing. Put only plainly made-up placeholders in code, examples and tests.
Attack test: a setting left unset or empty: start refused, no built-in fallback used. `password = "not-a-real-secret-123"` used as a fallback: refused in review. `PASSWORD_FIELD = "password"` passes.
Reviewer asks: does every password, key and token the program uses come from outside the source, with no fallback value?
In plain words: a stranger who sees the code could sign in as your service and take your users' data.
