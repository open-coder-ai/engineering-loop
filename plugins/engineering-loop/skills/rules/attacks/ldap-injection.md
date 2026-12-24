# Input that rewrites a directory search
ldap-injection | CWE-90 | OWASP LDAP Injection Prevention, read 2026-12-23
How they get in: a value holding `*`, brackets or commas is pasted into a search filter or entry name and changes what matches.
Build so: pass values as filter arguments, or encode them with the library's encoder for filters or for names. Refuse an empty password before signing in to the directory.
Attack test: user `*`, `x)(uid=*`, `a\b` and a name with a comma used in an entry name: matched only as text, or refused; an empty password is refused. `Mary O'Neil` passes.
Reviewer asks: is every outside value bound or encoded for the exact place it enters, and an empty password refused?
In plain words: someone could sign in as another person or list your staff directory.
