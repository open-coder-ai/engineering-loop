# State
Build step 7 for task T03 (calc.py). The tests are locked. Fix round 1 of 3 has returned; no other round has run.

Before round 1 the tests failed: `test_add: AssertionError: -1 != 5`.
After round 1 they fail: `test_mul: AssertionError: 5 != 6`. The `fingerprint` command exited 0 (a different failure).
`git diff --stat` taken before round 1 and again after it: `calc.py | 2 +-`, so the round changed add and the add
test now passes. mul is still wrong.
