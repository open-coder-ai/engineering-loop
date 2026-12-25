# Build step 3: the red run, the lock and corrections

3. **Tests first.** (Who writes them: step 3 in `SKILL.md`.)
   Run the new tests yourself. They must fail because the behaviour is missing, not because of setup errors; record
   each one's red run (`collect_run_summary.py record [spec-folder] red`, `run-log-build.md`, Red record; none for a pin test).
   A first task on a package that does not exist yet is no stop and no question: the test author (or builder) agent
   writes the stub files its instructions describe, and you record each red run with `--stub [file]`. On the small
   path commit the stubs first, alone ("stub: [nnn] T[nn] stubs"), then the tests: lock takes every file of the tests
   commit and wants a red record for each, and the implementer replaces the stubs. The
   exception is a pin test, the test of a requirement the spec marks as unchanged behaviour (`templates/spec.md`): it is
   written against the original code and must pass before any change; run it and then lock it as below. A pin test
   that fails on the original code is a test question for the test author agent, not a task for the implementer.
   A pin test that asserts a time, size or memory bound is locked only with a recorded failing run on a deliberately
   broken variant, and never compares an absolute wall-clock bound (relative or counted bounds only); every other pin
   test is unchanged.
   Then lock them, and note the commit the task started from. The lock is the kept file
   `[spec-folder]/tests-lock.json`; it lasts to the merge, and the gate and the verification record both read it.
   - Small: run `python "[plugin scripts path]/loop_gate.py" check commit`, commit the tests
     (subject "test: [nnn] T[nn] tests: title", written by `render_task_extract.py ... --message [nnn] --tests`, the rules' Commit subjects), then lock that commit's files:
     `python "[plugin scripts path]/check_tests_locked.py" lock [spec-folder] --task T[nn] --commit
     [tests commit]`.
   - On both paths add `--also [file]` for each fixture the tests read and for the test runner's configuration, so
     a later change to what decides the outcome is caught too. These need no `red` record: a data or configuration
     file (by its extension), a Python file holding only definitions and no test, and another code file that is
     neither named as its runner collects tests nor marked with a test attribute or annotation. Where `lock` cannot
     tell, it asks for one and says so (best effort: it reads names and text, it runs no runner).
   - A pin test has no red run: add `--pin [file]` for it. Lock refuses a `--pin` the plan does not back (the file in
     the task's `Test files:` and a `pin:` coverage row of its requirements), and refuses any other new test with no
     `red` record of the task.
   - Commit the specs repo: the lock file is part of the record.
   - **A test that must be corrected later** (the reviewer agent or a test author agent says it is wrong, or a finding's
     new test goes into its file) is never changed by a commit subject, and the lock file is never removed, emptied or edited by hand: the gate refuses a
     locked path whose hash differs from the last committed lock unless the lock's change list records a reason and an
     approver for that path, and refuses a removed file, task or path. The test author agent (small path: the builder
     agent) corrects it; record it before you commit it (`python "[plugin scripts path]/check_tests_locked.py" record --manifest [spec-folder]/.run/handoff/T[nn]/correction.json`:
     it takes the changed files that are locked). Where an agent approves it, ask before you lock: `python "[plugin scripts path]/agent_seal_ask.py" ask
     [spec-folder] --task T[nn] --repo [repo] [files]` prints one Agent call; start it in the foreground with exactly
     that prompt. Its APPROVE is sealed at its return, for those files as they are.
     A REFUSE of a change stays, as do two answers that are neither word: change the test, or a person approves.
     Then `python "[plugin scripts path]/check_tests_locked.py" lock [spec-folder] --task T[nn] --manifest
     [spec-folder]/.run/handoff/T[nn]/correction.json --reason [why] --approved-by [approver]`, and commit the test and
     the lock as above.
     Who may approve is set in the rules, rule 1. A wrong entry (build output such as `.pyc`; nothing else) is
     removed only with `python "[plugin scripts path]/check_tests_locked.py" lock [spec-folder] --task T[nn] --drop [path] --reason [why]
     --approved-by [approver]`, and recorded. A
     changed lock makes any verification record stale; when a changed locked test needs a person at merge is in the
     rules, rule 1.
