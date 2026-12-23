# A package whose name only looks right
lookalike-package | CWE-829 | npm threats and mitigations, read 2026-12-23
How they get in: they publish a harmful package under a name close to a popular one and wait for a typing slip or a guessed name.
Build so: add a dependency only under the exact name its own project documents, checked at the official registry. Refuse a name that cannot be traced to that project.
Attack test: `reqeusts` for `requests`, `lodahs` for `lodash`, a name the registry does not have, a name one letter from a known package with another owner: each refused. `requests-oauthlib`, documented by its own project, passes.
Reviewer asks: is every added package name exactly the one of a known project, not a near copy or a guess?
In plain words: one mistyped name could put a stranger's program inside your product.
