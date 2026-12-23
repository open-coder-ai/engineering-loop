# A pattern that runs for ever
slow-pattern | CWE-1333 | CWE-1333 and OWASP ReDoS, read 2026-12-23
How they get in: they send text that makes a regular expression try countless paths and freeze the process.
Build so: no nested or overlapping repeats; limit length before matching. Never build a pattern from outside text.
Attack test: 50,000 "a" then "!" answers within 1 s; input over the limit is refused unmatched; a sent pattern "(a+)+" is not run. An ordinary address passes.
Reviewer asks: does each pattern on outside text stay fast on a long near-match?
In plain words: a few characters could hang the service.
