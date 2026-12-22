# Verify [feature]: [title]

<!-- The next line is checked, not read: print it with `verify_record.py stamp [spec-folder]` and paste it. -->
- Commit verified: [full 40-character hash] · Spec: sha256 [hash of spec.md] · Tests lock: sha256 [hash of tests-lock.json, or none] · Hashed: text, LF line endings · Verified by a fresh agent that took no part in the build
- Requirements: [n] · Pass: [n] · Fail: [n] · Cannot tell: [n]

## Commands run (real output)
| Command | Result | Notes |
| --- | --- | --- |
| [unit tests] | [n passed, n failed] | |
| [integration / e2e / lint / types / smoke] | | |

## Every requirement
| ID | Spec wording: write - | Tests that prove it (file, name) | Ran and passed | Code (file, lines) | Result | Reason |
| --- | --- | --- | --- | --- | --- | --- |
<!-- One row per requirement in the spec, no others. Name it by its ID and write `-` in the second column: the spec has
     the wording, and a copy of it is refused. Result is exactly pass, fail or cannot tell. A fail or cannot
     tell gives its reason. For a pass:
"Tests that prove it" names a test file that exists in the production repo (or starts with `command:` when
the requirement was proven by running the program), and "Ran and passed" quotes the runner's own summary line:
at least one test passed, no failure or error, and any exit status 0. Skips are fine beside a pass; a bare `yes`,
`OK` or `BUILD SUCCESSFUL`, `not passed`, `0 passed` and an all-skipped run are refused. A Gradle `BUILD
SUCCESSFUL` alone has no count and is refused: quote the test report's totals. A failed or errored suite, a
timeout, crash, abort or interruption, or any nonzero exit anywhere in the cell refuses it. Several `cargo test`
result lines or Maven `Tests run:` lines are added up. PHPUnit, CTest, Minitest, XCTest, ExUnit, one
`go test -v` `--- PASS:` line and one bats `ok` line are read too.
A pass may be written `**pass**` or `pass (see R1)`. A Rust test inside its source file is named
`src/lib.rs: tests::parses_empty`. Where the plan's coverage row says `none` or `command` under "Tests to write", a
`command:` row's "Ran and passed" holds only the exit status and the exact output between backticks (`exit 0, printed
``--export  write a CSV```), no count; a nonzero status, no output, or output that is itself an error needs `(as required)`.
- Accepted: `tests/export.test.ts: empty report` with `Ran 3 tests in 0.01s OK`; `command: ./app export --empty`
  with `4 passed in 0.12s`.
- Refused: `the export tests` with `yes`; `tests/export.test.ts` with `0 passed, 3 failed` or `tests run: 4, skipped: 4`. -->

## Scope
- Built but not in the plan: [list or "none"] · In "Not doing" but built: [list or "none"] · Constraints broken: [list or "none"]
