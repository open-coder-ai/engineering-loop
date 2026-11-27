# Sources of the data in this folder

Borrowed data is copied unchanged from the Chock catalog at v1.2.0, commit `e3d71d0` (Apache-2.0; the licence is in the
catalog's `LICENSE` and the copied files stay under it). Only data is borrowed; every check's logic is written for the loop.

| File | Copied from (path in the catalog at e3d71d0) | What was copied |
| --- | --- | --- |
| `secret_patterns.json` | `base/scan-secrets/manifest.yaml`, `hook.gate.params.content_pattern` (scan-secrets 0.1.5) | the pattern text, split into lines |
| `invisible_chars.json` | `base/block-invisible-unicode/manifest.yaml`, `hook.gate.params.content_pattern` (block-invisible-unicode 0.1.2) | the pattern text |

Not copied, written for the loop: `actions.json`, `install_scripts.json`, `lockfiles.json`, `test_skips.json`,
`fixtures.json` (the catalog's `pin-github-actions`, `package-lifecycle-scripts`, `lockfile-integrity` and
`block-test-skips` were read for which cases matter; the lists here are the loop's own).

Secret file names are not here: `scripts/secret_files.json` is the one copy, shared with the gate.

## The fixture marker (loop's own)

A line that holds `guard-scan: fixture` (in a comment, any syntax) is not reported by the secret-pattern check, and
neither is any line of a file that holds `guard-scan: fixture-file` in its first five lines. Use it only for a made-up
value in a test. The marker is visible in the diff, so a person reading it sees the claim. It does not apply to the
other checks: hidden characters, unpinned actions and the rest are reported whether marked or not.

## Names and words, and the conventions they follow

- Check ids are `subject/rule-name`, lowercase kebab-case, like linter rule ids (ESLint plugin rules, Semgrep rule ids);
  stable once shipped. Pack ids are lowercase kebab-case. `checks.json` carries `cwe` (MITRE CWE ids) only where the
  check detects that weakness: hard-coded credentials (CWE-798) and an action not pinned to a commit (CWE-829).
- `scan --format json` follows SARIF 2.1.0 words: each result has `ruleId` (the check id), `level`, `message.text` and
  a location `uri` (repo-relative, forward slashes) and `startLine` (from 1; a finding about a whole file says 1).
  A blocker is level `error`, a minor finding `warning`, so a later SARIF export wraps these rows.
- The findings text keeps the loop's words: level `error` is `blocking:`, `warning` and `note` are `non-blocking:`.
- Each pack's `outcome` is the JUnit-style quartet: `pass` (ran, no blocker), `fail` (a blocker, whatever the mode),
  `skipped` (nothing to scan), `error` (a check could not run; the exit code is 2).
- Pack modes are `report` and `enforce`. No timestamp is written.
