# Verify step 5: check what the verifier returned

In the commands below, `${CLAUDE_SKILL_DIR}` is the verify skill's own folder: write its path out, as the commands in SKILL.md show it.

## The checkout

When it returns, run `python "${CLAUDE_SKILL_DIR}/../../scripts/verify_checkout.py" status [checkout folder]`. A
non-zero status discards the result ("setup or tests changed candidate files; verify again"): nothing is stamped,
and the checkout is kept as evidence. A zero status still lists the build output it allowed (`build/`, `dist/`,
`target/`, `node_modules/`, a `.pyc` beside its tracked source, and what the commit's own `.gitignore` files
cover); put what it lists in the record as what setup produced. A file a tool loads by name (`.env`, a `conftest` or
`sitecustomize` module, the list in `checkout_ignored.json`) is refused even when ignored, unless installed
dependencies hold it. `clean` removes only a checkout `prepare` recorded.

## The record and the suite

First `python "${CLAUDE_SKILL_DIR}/../../scripts/verify_record.py" seal [spec-folder]`: it binds the verifier's table into the stamp line, and any later edit to a row is refused; never seal a table you did not get from the verifier. Then run `python "${CLAUDE_SKILL_DIR}/../../scripts/verify_record.py" check [spec-folder]` and read
its output; it is the one record check (form, then the stamp: current commit, spec and lock file) and the same
decision the gate makes. Do not read `templates/verify.md`; the check says what is wrong. A refusal goes back to
the same verifier agent as a fix round; a report your check shows wrong is recorded on that return
(`--wrong-report`), and the refusal as a refusal. Then re-run the full suite once yourself, in the checkout
folder, and compare with the output the verifier agent recorded (this and the verifier's run are the only two
suite runs of a verify cycle), and open the tests and code lines it cites; a red test is "pre-existing" in verify.md only when its failing line equals
its failing line in `baseline.md`; any other red test is a regression, and every red test is when `baseline.md` is
absent. A red suite never passes: the requirement a red test proves is a "fail". Then
the hook records that return (`end --amend --wrong-report` as above).
