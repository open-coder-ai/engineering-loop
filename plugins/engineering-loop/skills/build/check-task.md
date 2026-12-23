# Build steps 5 and 5a: check the task yourself, then the guard scan

5. **Check it yourself.** Run the task's tests, then the whole suite (unit, integration, and end-to-end where the
   task touches them), lint and type checks. This is the whole-suite run of the task (step 7 repeats it after a fix): the implementer runs only the
   task's tests, lint and types. Run each through `run_in_worktree.py --log [spec-folder]/.run/handoff/T[nn]/[name].log` where the Project python paragraph (`before-first-task.md`) applies, so the whole output is kept there and only its last 40 lines come back (otherwise save the output there with the Write tool); read the end first, the file only when it does not show the cause, and hand
   an agent only what `evidence.md` says. Then run the four scripts in one call and read
   its four lines:
   `python "${CLAUDE_SKILL_DIR}/../../scripts/check_task.py" [spec-folder] --task T[nn] --base [commit the task
   started from] --tail [N from evidence.md]`. It runs `check_tests_locked.py verify-lock`, `check_sizing.py`, `select_checks.py diff` and `check_tool_configs.py` and
   prints one line each, the full text only for one that fails.
   In folder mode add `--repo [project folder] --anchor [hash]`, with `[base]` a snapshot number: without the anchor
   verify-lock cannot check. The call then exits 2 whatever the files hold, because tool-configs and the added-package
   check compare with git only; their two lines name those guards as absent, and you say so in the run summary and read
   the other two as below. The lines `UNDECLARED by the plan` and the sizing line still hold.
   - verify-lock: a locked file that changed (a test, a fixture, the runner's configuration) is a wrong report: it
     goes back to the same agent to restore, as a fix round.
   - sizing: the line is a fact, not a verdict: the declared and the actual file count (a "note" line names changed
     files the block does not list). Read it against the task's sizing block and `git diff --name-only [base]`: more
     files than declared, a file outside the declared module, a public interface, data or migration, or config or CI
     file the block says "no" to, a task declared small that changes a source file the block does not list, or one
     declared small whose own facts make it full (more files than the small-task line, or a flag "yes") is a PLAN GAP
     (`SKILL.md`, A PLAN GAP), and so is a public interface changed inside an ordinary source file. Where the line says more lines are
     held back, read them with `check_sizing.py [spec-folder]/plan.md T[nn] --base [commit the task started from]`.
   - select_checks: "UNDECLARED by the plan" is a PLAN GAP.

   Then confirm that every new dependency in the diff resolves and installs. The `added dependency` lines list each
   package the diff adds; the reviewer judges whether the plan names it (step 6).
5a. **Guard scan.** Read the packs from the `Packs:` segment of the `Guardrails:` line in the item's approved
   `preflight.md` (no segment: every id in `guardrails/packs.json`; no preflight.md: none). With `Packs: none`, no packs,
   or `Guard scan: off`, skip the step and write one line, "guard scan skipped: [why]", in the run summary: a skip is
   never a refusal. Otherwise run `python "${CLAUDE_SKILL_DIR}/../../scripts/guard_scan.py" scan --repo . --base [base]
   --head HEAD --packs [ids, comma-separated]` (`[base]` is the commit the task started from, as in step 6). A row that
   starts `blocking:` is a blocker finding: give it to the fix round (step 7) as `blocking: [other] [row]`. A row that
   starts `non-blocking:` (the default `report` mode, also when the line is absent, lists what would block in enforce
   mode and exits 0) is information only: list it in the task's report and the PR body, and it never starts a fix
   round. `none:` adds nothing. A scan error (exit 2, `guardrails: not run`, an unknown or data-only pack id such as
   `prevent`, or output you cannot read) is reported in the run summary with its text, and is never counted as a clean
   result. Report the scan in the run summary on one line, exactly "layer-2 guard scan: [report|enforce] mode, [N]
   findings", or, for an error, "layer-2 guard scan not run ([exit code]): [its text]", never a line starting "Guard
   scan:": the driver's own block is the only `Guard scan:` text the run summary may hold, and the driver refuses any
   other line with those words and a colon. The driver's scan at merge stays the enforcement; this step is advisory
   and only finds it earlier.
