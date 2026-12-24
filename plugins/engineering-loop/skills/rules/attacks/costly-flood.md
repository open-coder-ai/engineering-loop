# A costly action called without end
costly-flood | CWE-799 | OWASP API4:2023 and API6:2023, read 2026-12-23
How they get in: a script calls what sends texts or mail, holds stock or grants credit, thousands of times.
Build so: count on the server per target and per account or address, plus a total cap. Never count in a session or cookie.
Attack test: 100 texts to one number; 100 numbers from one address; cookies cleared between calls: refused past the limit, nothing sent. One reset passes.
Reviewer asks: are there server limits per target and per account or address, and one over all callers?
In plain words: someone could run up your bill, spam people or buy out your stock.
