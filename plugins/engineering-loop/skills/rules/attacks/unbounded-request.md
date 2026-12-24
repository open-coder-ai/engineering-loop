# A request with no ceiling
unbounded-request | CWE-770 | OWASP API4:2023, read 2026-12-23
How they get in: they ask for a million rows or send a huge body or list, and the server runs out.
Build so: set a fixed maximum on body size, list length, page size and run time. Refuse or cap above it.
Attack test: limit=1000000, a 1 GB body, 100000 ids in one call: refused or capped before loading. limit=20 passes.
Reviewer asks: does every outside number or body that sizes work have a ceiling?
In plain words: one visitor could make the service stop for everyone.
