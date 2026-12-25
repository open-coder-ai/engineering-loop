# Run log: the records only the ship stage makes

Read in the ship stage, beside `run-log.md`.

- **Skew check (manual).** `plugin_skew.py --plugin-dir [plugin folder]` (in the scripts folder, run by a person) compares an installed plugin's files with its own
  `files.sha256` (written by the repo tool tools/plugin_hashes at release preparation) and prints one line; exit 1 names a
  mismatch. No stage runs it: between releases the list lags the source, so it would fire on a correct install.
  Real skew detection is follow-up EL-SKEW.
- **Close security review.** The close-time agent (`close-security-reviewer-agent`, stage `ship`, task `close`) is
  run like any reviewer; the hook gives its `begin` and `end` the task `close` itself (a `task=` on the line is replaced), so
  leave `task=` off its line: a RUN-LOG line with `findings=` (`.run/handoff/close/findings-close-security.md`,
  `-round2` for a later round) and `head=[the commit it reviews]`, which the hook gives to both its `begin` and `end`. A new head needs a new review.
  `close_review.py check [spec-folder] --head [commit]` (in the scripts folder, run like `collect_run_summary.py`)
  reads the latest round recorded for that head: exit 1 names each blocking row still open (and when no review is recorded for the head
  or the file no longer matches the count `end` recorded), exit 0 when none is open, exit 2 when it cannot read the
  file. A row is open until the next round no longer carries it or a person accepts it: `close_review.py accept-finding
  [spec-folder] --head [commit] --row [digest check printed] --reason [why]`, one row per call, a person's step at the
  app's permission prompt (`person_step.STEPS`). The accept is kept in the loop's home (`close-review-accepted.json`, refused to every command
  and file tool, as `hook-seen.json` is) with the row's id, head and reason, and a different head voids it; of
  identical rows each needs its own accept. A non-blocking row stops nothing. `loop_gate.py check pr` runs the same check for a standalone run that began a close review
  (a `begin` of this agent and task, any head): it refuses an open blocking row, a head with no review recorded, and a
  findings file that no longer matches its count; a log, file or accept record it cannot read is exit 2, never a pass.
  A trace of a review with no `begin` (a file under `.run/handoff/close`, a line of the agent, an accepted row) is
  refused too. The close agent's `begin` also notes the begin in the loop's home (`close_witness.py`, kept in
  `close-review-accepted.json` under `begun`, the file the gate refuses to every command and file tool; it adds only
  that folder's entry and stops with exit 2 on a record it cannot read). With that note, a missing, empty or unreadable
  run log is exit 2 and a log with no `begin` a refusal. A run with no note and no run log (the working files are
  removed at the end of a run) is not asked; a non-blocking row and a row of another head do not refuse. Remaining
  limit: an agent that can rewrite the run log and every artefact is outside what this procedural check covers.
  It is a
  procedural check, not a boundary: an agent in the same session holds the same token (`SECURITY.md`). Where the Agent hook ran for the folder, the head also needs the close reviewer's sealed
  answer, so a clean round typed into the log and the findings folder passes nothing; the session can still unset the agent markers to run `accept-finding` itself.
- **Kept log.** Ship step 8 keeps a finished run's log for grading, as `[spec-folder]/run-log.jsonl` beside `verify.md`,
  committed with the specs repo. It is never a copy of `.run/run-log.jsonl`: `keep_run_log.py [spec-folder]` writes
  a projection that keeps only these fields, each only when its value is a shipped agent name, a stage, a record kind, a task ID, a UTC
  time, a whole number or `true`: `actual`, `agent`, `blocking`, `code_added`, `code_removed`, `count`, `declared`, `kind`, `non_blocking`, `reproduced`, `rounds`, `security_routed`, `sent_back`, `stage`, `stood`, `task`, `test_added`, `test_removed`, `time`, `tokens`, `total`, `withdrawn`, `wrong_report`. Every other field (output, why, test, policy, where, paths, text) is dropped, so
  no secret or local path can reach it. An agent or task name that is not a shipped one is kept as `other`, never written. A whole number the recorder took that is not a plain count (negative, or over 12 digits) is dropped from its record. Any other kept value that does not match exits 2 with one line and writes nothing;
  then keep `.run/` and tell the person. A run that stopped for any other reason keeps `.run/` and writes no
  projection. Folder mode has no ship step and keeps none.
