# Verify [nnn]: [title]

<!-- The next line is checked, not read: print it with `verify_record.py stamp [spec-folder]` and paste it. -->
- Commit verified: [full 40-character hash] · Spec: sha256 [hash of spec.md] · Tests lock: sha256 [hash of tests-lock.json, or none] · Verified by a fresh agent that took no part in the build
- Requirements: [n] · Pass: [n] · Fail: [n] · Cannot tell: [n]

## Commands run (real output)
| Command | Result | Notes |
| --- | --- | --- |
| [unit tests] | [n passed, n failed] | |
| [integration / e2e / lint / types / smoke] | | |

## Every requirement
| ID | Wording (from the spec) | Tests that prove it (file, name) | Ran and passed | Code (file, lines) | Result | Reason |
| --- | --- | --- | --- | --- | --- | --- |
<!-- One row per requirement in the spec, no others. Result is exactly pass, fail or cannot tell. A fail or cannot
     tell gives its reason. For a pass:
"Tests that prove it" names a test file that exists in the production repo (or starts with `command:` when
the requirement was proven by running the program), and "Ran and passed" quotes the runner's own line showing the
tests passed, with no failure or error count and not zero passed.
- Accepted: `tests/export.test.ts: empty report` with `Ran 3 tests in 0.01s OK`; `command: ./app export --empty`
  with `4 passed in 0.12s`.
- Refused: `the export tests` with `yes`; `tests/export.test.ts` with `0 passed, 3 failed`. -->

## Scope
- Built but not in the plan: [list or "none"] · In "Not doing" but built: [list or "none"] · Constraints broken: [list or "none"]
