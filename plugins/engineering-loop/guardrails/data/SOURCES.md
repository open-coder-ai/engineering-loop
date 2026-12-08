# Sources of the data in this folder

Borrowed data is copied unchanged from the Chock catalog at v1.2.0, commit `e3d71d0` (Apache-2.0; the licence is in the
catalog's `LICENSE` and the copied files stay under it). Only data is borrowed; every check's logic is written for the loop.

| File | Copied from (path in the catalog at e3d71d0) | What was copied |
| --- | --- | --- |
| `secret_patterns.json` | `base/scan-secrets/manifest.yaml`, `hook.gate.params.content_pattern` (scan-secrets 0.1.5) | the pattern text, split into lines; one group rewritten (below) |
| `invisible_chars.json` | `base/block-invisible-unicode/manifest.yaml`, `hook.gate.params.content_pattern` (block-invisible-unicode 0.1.2) | the pattern text |

Not copied, written for the loop: `actions.json`, `install_scripts.json`, `lockfiles.json`, `run_once.json`,
`test_skips.json`, `fixtures.json` (the catalog's `pin-github-actions`, `package-lifecycle-scripts`, `lockfile-integrity` and
`block-test-skips` were read for which cases matter; the lists here are the loop's own).

`secret_patterns_extra.json` is the loop's own, not copied: secret shapes that `secret_patterns.json` misses, kept in
a separate file so the copy stays as scan-secrets 0.1.5 wrote it, but for one group. The secret check runs both on every line. A
literal value on a command line or in escaped JSON is told from a name, a word or a reference by its characters: it
holds a digit and both cases of letters, or (on a command line) a digit, a letter and one of `! $ % & * + ? ^ @`.
- Stripe test and restricted test keys (`sk_test_`, `rk_test_`): a value with a digit and no placeholder run.
- `--password VALUE` with a space, `--db-password VALUE`, the flag and the value as two list items (not
  `--no-password` or `--prompt-for-password`), and a quoted value with a space: such a literal of 6 or more characters.
- `-p VALUE` and `-pVALUE` for MongoDB tools and `rabbitmqadmin`, `-P` for `sqlcmd`, `bcp`, `zip`, `unzip` and
  `mosquitto_*` (the tool and the flag not in two items of a list; the first such flag after the tool): such a literal
  of 3 or more characters.
- A quoted password of 12 or more characters that holds the other quote or an escaped quote, unless the value holds
  the word password, a concatenation (`'"+x+"'`), a quote before `$`, `=` beside a quote, a name followed by `[` or
  `(`, a contraction followed by `_` or a capital (`can't_be`, `Can'tBe`), `@Microsoft.KeyVault` or `!vault|`.
- A password inside escaped JSON (one to three backslashes before each quote): such a literal of 12 or more characters
  with a digit and both cases, unless it is a placeholder, a template, an AWS ARN, a name followed by `[` or `(`, or a
  message code of capitalised words joined by `_`.
A quoted or escaped value of 180 characters or more needs no closing quote, so it is found across a window end.

The pattern runs on a window of a line only when the window holds one of its `needs` words (folded to lower case, with
the four letters that `(?i)` reads as ASCII, dotted and dotless i, long s and the Kelvin sign, folded too). It searches
a window of a long line in place, so a window start is not read as a line start.
Base64: on each line, the first `base64_runs` (64) runs of base64 text (`A-Z a-z 0-9 + / - _`, `=` padding) of
`base64_min` (16) to `base64_max` (4096) characters are decoded, up to `base64_file_budget` (1 MiB) of run characters
per file; a decoding that is UTF-8 text is scanned, line by line, with both patterns. A quoted password under 12
characters is still not reported (measured, kept). The same shapes are proposed to the catalog's owner for
scan-secrets; if the catalog takes them, this file shrinks.

The one change to the copy: in the key-name rule, the optional type annotation (`name: type =`) is written so that a
run of white space after the colon is read once, not once for each way to split it between the pieces of the group
(`\s*` then the type, then `\s*` again). The first form took time quadratic in the run (8,000 spaces: seconds); the
new one is linear and finds the same text, to the character (tests/test_secret_pattern_linear.py holds both forms).
It uses a `(?!\s)` guard, not an atomic group, which Python 3.9 does not have. Re-copy from the catalog only with it.

Secret file names are not here: `scripts/secret_files.json` is the one copy, shared with the gate.

## The fixture marker (loop's own)

In a test file, a line that holds `guard-scan: fixture`, or any line of a file that holds `guard-scan: fixture-file`
in its first five lines, is not reported by `secrets/credential-pattern`. A test file (rules in `fixtures.json`) is a
file under a top-level `tests/` or `test/` folder, under any `__tests__/` folder, or named `test_*.py`, `*_test.py`,
`*_test.go`, `*.test.{js,ts,jsx,tsx}` or `*.spec.{js,ts,jsx,tsx}`; never a file whose name `secret_files.json` lists
(`.env`, `*.pem`, ...), and a `.env`, `.yaml`, `.yml`, `.json`, `.toml`, `.ini` or `.properties` file only under a
top-level `tests/` or `test/` folder. So `src/test_secrets.py` qualifies; `config/prod_test.yaml`,
`src/fixtures/prod.json` and `src/tests/prod.env` do not. Elsewhere the marker is ignored and the secret is reported.
Every use is itself a `warning` (`secrets/fixture-marker-used`), still non-blocking, so it is listed for the person
who merges: that person's merge is the approval of a fixture marker, and G3 will list the marker uses in the project
record. The marker applies to no other check.

## Where a source is cited

- `install_scripts.json`: npm docs, using-npm/scripts (npm ci and npm install run preinstall, install, postinstall,
  prepublish, preprepare, prepare, postprepare), read 2026-11-27.
- `run_once.json`: npm docs, commands/npx (npx runs a local bin when the project has the package, else fetches
  the named or latest version; `-p`/`--package`, `--no`), uv docs, guides/tools (uvx is `uv tool run`, runs the
  tool in an isolated environment, `pkg@version`, `--from 'pkg==version'`, `--with`), pipx docs, `pipx run`
  (`--spec`, `pkg==version`), read 2026-12-08. The runner list, the options and what counts as pinned are data.
  The `npm exec`, `pnpm dlx`, `yarn dlx`, `bun x`/`bunx` runners and the `uv` global options skipped before `tool run`
  (W3-23) were checked on 2026-12-08 against `--help` of uv 0.11.32 (`uvx`, `uv tool run`, `uv`), npm 10.9.9
  (`npm exec`), pnpm 10.28.0 (`pnpm dlx`) and bun 1.4.4 (`bunx`), and the yarn docs page for `yarn dlx` as served that
  day (its version is not shown). `pipx run` was not checked (pipx was not installed), and npm's config flags are
  listed in part. An option a runner does not list, written without `=`, may take the next word as its value, so the
  call reports no package rather than a wrong one; an unlisted boolean option therefore hides a call (a miss, not a
  false report). A package named like another runner (`npm exec -- npx pkg`) is not reported.

## Known limits (what these checks do not catch)

- Secrets: split, concatenated, compressed or otherwise encoded values; a value the pattern does not know. Of base64,
  only runs of 16 to 4096 characters among the first 64 runs on a line, and 1 MiB of runs per file, are decoded, once
  (base64 inside base64 is not read), and only a decoding that is UTF-8 text is scanned, with the copied pattern; a
  longer run (a whole file encoded on one line) is not. The loop's own shapes miss a command-line or escaped-JSON value
  with one letter case and no listed symbol, a value of digits only (read as a port or an id), words and identifiers
  (`word-word-42`, `name(rest)`), a value under 6 characters after `--password`, `--pass`, `7z -p`, `redis-cli -a`,
  a `-p` value after an earlier `-p` on the line, and a quoted password whose apostrophe happens to read as a
  contraction followed by a capital or `_` (`ab'tX...`; 14 of 3000 random one-apostrophe values).
- Skips: `skipIf(True)`, `skipUnless(False)` and `mark.skipif(True)` are reported, but any other condition
  (`if True: self.skipTest()`, `skipIf(1)`) counts as conditional; a skip decorator imported under another name is not seen; `.only` and focused tests are not reported;
  JS, Java and C# conditionals are not analysed; Go is not covered.
- Lockfile: a lockfile edit beside a cosmetic manifest edit (a whitespace change) passes.
- Run-once packages (`supply-chain/unpinned-run-once`, a warning only, never a refusal): a word scan, not a shell
  or YAML parse. Only command text is read: a `run:` or `script:` value in a workflow, a shell script, a Makefile or
  justfile recipe (an indented line, or after `target: ;`), a Dockerfile `RUN`, `CMD` or `ENTRYPOINT` with its
  heredoc body, the `scripts` and `lint-staged` values of a `package.json` (a repeated key is read each time), the
  `commands`, `commands_pre` and `commands_post` lines of a `tox.ini`, the `entry:` of a `.pre-commit-config.yaml` or
  `.pre-commit-hooks.yaml`, the lifecycle commands of a `devcontainer.json` (comments and trailing commas allowed;
  a string, a list of words or an object of those), a `.husky/` hook, and a file with no extension whose first line
  is a shebang naming a shell. So a runner in a flow mapping (`[{run: npx a}]`), a make variable (`X := npx a`), an
  `env:` value or an action input (`CMD: npx a`, `setup-command:`), `.mcp.json`, Python, PowerShell, a `tox.toml`, a
  `setup.cfg` or another CI system's file is not read. An `entry:` key in a workflow is read as a command too. A heredoc body is read as commands when the command is a shell (`bash`,
  `sh`, `ssh`, ... in `shell_words`, also behind `sudo`, `env` and the other prefix words, or run in a container
  or pod: `docker exec x sh -s`), when it is piped into one (`cat <<EOF | sh`), or for a Dockerfile `RUN <<EOF`,
  and skipped otherwise. A shell script's end word must be the whole line (`<<-` lets tabs come first); a workflow
  block's may be indented, as the block is. A heredoc whose end word never comes is read as commands, so it cannot
  hide the lines after it, and a file of thousands of them is read in time linear in its size. A Makefile recipe
  line is its own shell, so a heredoc body there is read as commands, unless the file sets `.ONESHELL:`. A
  Dockerfile's `# escape=` directive (first lines only) sets its continuation character. `<<<` (a here-string) and `$((...))` are
  not heredocs. A comment is skipped. `sh -c '...'` and a `wrappers` command (`watch`, `nodemon --exec`,
  `cross-env`, `pnpm exec`, ...) are read for a runner inside; a call behind a variable (`$NPX a`, `$WRAP npx a`)
  or `eval` is not read, and a word holding `$`, `{` or a backtick is not read. Only no version and `@latest` are
  reported: a range (`@5.x`, `>=1`) or another tag passes. `pnpx` is not in the runner list; a URL, git
  or `github:` spec is not a registry name and is not read. An npm name with no version
  passes when a lockfile or `package.json` holds it (or a package its bin name maps to in the `bins` list), even if
  npx runs before the install; another bin whose name differs from its package is reported. Those files are read
  from the change and, for this check only, from the tree at head, capped by `head_files`. A file over a cap, or a
  blob a partial clone lacks, is not read: git is told not to fetch it (`GIT_NO_LAZY_FETCH`, which git before 2.44
  ignores), and a `note:` line on stderr names the file. If the tree at head cannot be listed, a `note:` line says
  so and the check runs with no lockfile pass; every other check runs as before. uvx and pipx run an isolated copy,
  so no lockfile passes them, and none passes `pnpm dlx` or `yarn dlx` either.
- Hidden text: homoglyphs and mixed-script identifiers.
- Unpinned actions: a line scan, not a YAML parse. Anchors and aliases, block scalars, a `uses:` key split over
  lines in a flow mapping, and reusable workflows named in other keys are not read. An explicit `? uses` key is not
  read either, so it is reported as unpinned whatever its value.
- A change of more than `limits.json`'s `max_files` changed files, or whose blobs add up to more than its
  `max_total_bytes`, is not scanned at all: the scan stops as not run.
- A file over `limits.json`'s byte cap is not scanned and is reported as `scan/file-not-scanned`; a submodule is
  reported as the note `scan/submodule-not-scanned`. Every other file is read: the secret check runs on every blob
  under the cap whatever its suffix, so an AWS key inside `logo.png` is reported. Files with an image, font, archive or
  similar suffix, or with NUL bytes and no BOM, are binary: only the text-shape checks (hidden characters) skip them,
  because reading a PNG as text makes false hits.
- Decoding: the secret check reads every blob under the cap twice, with no sniff window and no guessing: as UTF-8
  with bad bytes replaced, and, when the blob holds a NUL byte anywhere, with every NUL removed and read as latin-1,
  which turns UTF-16 and UTF-32 of ASCII (either byte order, with or without a BOM, or NULs interleaved by hand) into
  the ASCII text. A finding in either reading counts, once per line; a line number from the second reading counts the
  newline bytes left after the NULs are removed. The secret check therefore finds ASCII patterns in UTF-8, UTF-16 and
  UTF-32 text; anything else (base64 outside the bounded runs above, compression, encryption, split strings, other
  encodings such as EBCDIC or UTF-7) is out of reach for a pattern scan. The other checks read the UTF-8 reading only:
  a wrong decoding makes noise (a BOM misread yields the noncharacter U+FFFE), so a hidden character in a UTF-16 file
  is not seen.
- Speed: a line with no run of four characters that are neither white space nor NUL is not given to the secret
  pattern (`prefilter` in `secret_patterns.json`, the same in `secret_patterns_extra.json`; a test holds one sample
  per alternative to each), and the hidden-character
  pattern is not run on an ASCII-only line (it needs a non-ASCII character).
- Line numbers count CR-only endings as newlines, which git does not.

## Names and words, and the conventions they follow

- Check ids are `subject/rule-name`, lowercase kebab-case, like linter rule ids (ESLint plugin rules, Semgrep rule ids);
  stable once shipped. Pack ids are lowercase kebab-case. `checks.json` carries `cwe` (MITRE CWE ids) only where the
  check detects that weakness: hard-coded credentials (CWE-798) and an action not pinned to a commit (CWE-829).
- `scan --format json` follows SARIF 2.1.0 words: each result has `ruleId` (the check id), `level`, `message.text` and
  `locations[].physicalLocation.artifactLocation.uri` (repo-relative, forward slashes) and `.region.startLine` (from 1;
  a finding about a whole file says 1). A blocker is level `error`, a warning `warning`, a minor finding `note`, so a
  later SARIF export wraps these rows.
- The findings text keeps the loop's words: level `error` is `blocking:`, `warning` and `note` are `non-blocking:`.
- Each pack's `outcome` is the JUnit-style quartet: `pass` (ran, no blocker), `fail` (a blocker, whatever the mode),
  `skipped` (nothing to scan), `error` (a check could not run; the exit code is 2).
- Pack modes are `report` and `enforce`. No timestamp is written.
- `error` is blocking only in an `enforce` pack; in a `report` pack every row is `non-blocking:` and says it would
  block in enforce mode, so a row never says blocking when nothing is refused. The header is two lines, `index:` (path and
  sha256) and `not scanned: N` (files no check read); `--no-header` drops both so the output is only rows the
  findings-format parser accepts. With `--index`, the `index:` line also goes to stderr, and `--expect-index-sha256`
  makes a different index exit 2 (`guardrails: not run`). The default index is the plugin's own, read relative to the
  script; nothing in the scanned repository is ever read as an index, limit or marker rule.
