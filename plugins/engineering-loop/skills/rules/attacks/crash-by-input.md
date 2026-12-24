# Input that hangs or kills the service
crash-by-input | CWE-674 | CWE-674, CWE-835, CWE-248, OWASP Input Validation, read 2026-12-24
How they get in: they send data nested very deep, pointing back to itself or missing a part, and the process loops or dies.
Build so: limit depth and rounds, and see that each loop moves on. A failed read refuses that one input and the rest carry on.
Attack test: 100,000 nested `[`, a node that is its own parent, a chunk length of 0, a missing field, unparsable bytes: each refused in bounded time, next one served. A tree five deep, or an error the framework answers, passes.
Reviewer asks: is all recursion and looping on outside data bounded, and every bad input kept from stopping other work?
In plain words: one odd message could stop the service for everyone.
