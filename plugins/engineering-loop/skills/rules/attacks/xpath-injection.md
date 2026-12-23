# Input that rewrites an XML search
xpath-injection | CWE-643 | OWASP XPath Injection Prevention, read 2026-12-23
How they get in: a value holding quotes or brackets is pasted into an XPath expression and changes which nodes it selects.
Build so: keep expressions fixed and bind values as XPath variables. Map a chosen kind of search to a fixed expression and refuse unknown kinds.
Attack test: `' or '1'='1`, `x'] | //* | //x['` and an unknown search kind: no extra node returned; the kind is refused. `O'Brien` is found.
Reviewer asks: does every outside value reach the expression only as a bound variable or a choice from a fixed list?
In plain words: a visitor could read parts of your data that are not theirs.
