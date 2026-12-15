# Run log: agent calls, record kinds and saving a reply

Read in the stages that save an agent's reply or record anything beyond the hook's `begin` and `end` (spec, plan,
build, verify, ship). The hook is in the rules core, Run log.

- **Agent calls.** A hook on the Agent tool, `scripts/run_log_hook.py` (`hooks/claude-hooks.json`, Pre and Post), writes
  each agent's `begin` before the call and its `end` when it returns. It knows which agent it is from one line in the
  call's `prompt`, anywhere in it:
  `RUN-LOG: spec=[spec-folder] stage=[stage] agent=[name] [task=T[nn]] [findings=[file]] [head=[commit]]`
  Words are `key=value`, separated by spaces (quote a value that holds one). `spec`, `stage` (spec, plan, build,
  verify or ship) and `agent` (a shipped agent name, as `begin` takes) are required; `task`, `findings` (the one
  findings file the agent may save, as `begin --findings-file`) and `head` (the commit a close review reads) are the
  options `begin` and `end` always had. The model is the Agent call's own `model` (a `model=` word on the line is the fallback); a call
  with neither, or with `inherit`, is refused, never recorded. A prompt with no RUN-LOG line is not a loop agent's: the hook records and prints nothing.
  - Before the call it does what `begin` does: checks the budget and records the `start`. **Three things refuse the
    call** (exit 2, the reason on stderr), so start nothing: a reached budget; a call that names no model (the line says
    which group, and the settings file's Models line or `--model-[group]` is where the person names it); a run log it
    cannot read (run `collect_run_summary.py repair [spec-folder]`; a bad line that is not the last one a person
    edits). An agent that belongs to no model group is let through.
  - After the return it does what `end` does, with the tokens and the run time the tool reported (a number the tool
    did not report is "unmeasured", never an estimate; the time falls back to the `start` record's). With `findings=` it
    records the return only when that file is saved and its count holds; a shell-less agent's reply (spec critic, plan
    challenger) is saved after it returns, so for those the hook says "reply not saved yet": save it (below), and
    `save-findings` records the return itself. It records a return only when its `start` was recorded. **A call run in
    the background** (`run_in_background`, or a reply that says the agent was launched) has not run yet: the hook
    records no return and prints the `end` command to run when its completion notice arrives, so the run time is the
    time the agent ran, not zero.
  - It prints one line each time, which the person sees: `[plan] planner started (model sonnet)` (the model only when
    the call names one) and `[plan] planner done 12m30s`.
  - **It fails open on its own faults.** A crash, a bad RUN-LOG line, a missing settings file, an unknown agent or a findings file that
    exists already prints one line (`... start not recorded (...)`, `... run-log hook failed (...)`) and lets the call
    through; the Python missing from PATH does the same. Read that line: what it did not record you record by hand.
- **Recording by hand.** The `begin` and `end` commands remain, for a record the hook did not make (a `begin` for an agent that already has a start
  with no return is refused):
  `python "${CLAUDE_SKILL_DIR}/../../scripts/collect_run_summary.py" begin [spec-folder] --stage [stage] --agent [name]
  --task T[nn] --model [model] [--findings-file [file]]` (exit 1: the budget is reached) and `end` with
  the same words and `[--tokens [n]]`. The record schema is the same either way.
- **Amending a return.** If your own check later shows that return wrong, `python
  "${CLAUDE_SKILL_DIR}/../../scripts/collect_run_summary.py" end [spec-folder] --stage [stage] --agent [name]
  --task T[nn] --amend --wrong-report`.
- **Record kinds.** Everything else is recorded as it happens with `collect_run_summary.py record [spec-folder] <kind>`:
  `start` after the budget check and before you start an agent (stage, agent, task), so an agent counts against
  the budget from the moment it is started, `cancelled` for a started agent that was then not run, `agent` once for each return, written after your own
  check of that return, so that `--wrong-report`
  lands on the return whose report the check showed wrong (stage, agent, task, blocking and non-blocking findings,
  `--tokens` with the number the tool reported for that run, `--model`
  with the model the agent was started with, or the word inherit; on `start` too), `skip`
  for an agent you did not start and why, `stage` once when a stage that starts no agent has run (ship, always),
  `fix-round` for each fix round (a CI re-run with `gh run rerun --failed`, ship step 4, is not one: it is counted
  only in the summary's CI line, so it never uses a round), `refusal` for each refusal, whether
  from a Chock policy or from the loop's own gate or a check script that printed REFUSED (policy: loop-gate or the
  script's name; agent: the one whose work it stopped; where),
  `red` for each locked test whose red run you watched in build step 3 (below, Red record), `finding-check` once per batch of blocking findings you tested (Testing a blocking finding, below), `task` when a task is committed, `plan-gap` for each PLAN GAP (task, `--why`; the third on one task exits 1 and fails it), `spec-gap` for a SPEC GAP (task, `--why`; the second in a run exits 1 and fails the task), `question` when you ask the user, `guardrails` once at the start. Leave
  `--tokens` out when the tool reports no number: the summary then says "unmeasured". Never estimate spend.
  Every agent run has one `start` before and one `agent` after, each with `--model`.
- **Red record.** `record [spec-folder] red --task T[nn] --test [file and name] --output [line]`: `--output` is the
  runner's own one failing line for that test. It is refused unless the line names the test (the part of `--test`
  after its last `::`, `:`, `.` or space, a trailing `[parameters]` dropped), and refused when it shows a setup
  failure instead of the test failing (ImportError, ModuleNotFoundError, SyntaxError, NameError, "collected 0 items",
  "no tests ran", "Ran 0 tests"). A red line proves that test went red; it skips the verifier agent's mutation only
  for a test in the task's tests lock (verify, step 5).
- **Saving a reply.** The agents that return findings (the spec critic, plan challenger, reviewer, security reviewer
  and close security reviewer agents) have no way to write a file, and the reviewers stay read-only: you save the reply
  unchanged and in full, before acting on it. Write the reply as a whole with the Write tool to a file of its own in
  `[spec-folder]/.run`, named `reply-` and the findings file's name (`reply-findings-review.md`; a task's
  `reply-T[nn]-findings-review.md`), never the findings file itself, then run one call that names it, never a heredoc:
  `python "${CLAUDE_SKILL_DIR}/../../scripts/collect_run_summary.py" save-findings [spec-folder] [the file named at its
  begin] --file [that reply file]`. The file must be inside `[spec-folder]/.run`; a missing file is refused by name.
  Never retype, rewrite, shorten or reorder the reply, and never overwrite an earlier round's file (name the
  rounds `-round2`, `-round3`, each at its `begin`). `save-findings` checks every line and the count and writes the
  file; a refusal wrote nothing: send the reply back to the agent to correct, or save the reply again, in full, if you
  mistyped it. It proves the count, not the wording. For every agent above (the reviewers included) it also closes the
  run-log `end` of the open `start` that named that file (the line it prints says so); run `end` with `--findings-file`
  yourself only when it prints no such line. `--file` gives the same result as stdin, byte for byte, which stays
  accepted. The explorer agent's reply is not findings: `plan` saves it with one plain write.
- **Branch triage.** The verdicts are saved in `.run/handoff/branch/triage.md` (format: `findings-format.md`,
  Verdicts). Before you run `collect_run_summary.py triage [spec-folder]`, check them against `non-blocking.md`: one line
  for each roll-up line, in order, each `fix before merge:` or `leave:` and then the roll-up line unchanged (a reason may
  follow as ` || reason: [text]`, nothing else); anything else goes back to the branch reviewer agent. `triage` only
  counts the `fix` and `leave` lines and records the counts, and the run summary shows them. `collect_run_summary.py
  red-runs [spec-folder]` prints the `red` records.
- **Testing a blocking finding.** Try to reproduce each blocking finding: run the test or command it cites, or read
  the cited line. Record the batch once: `record [spec-folder] finding-check --task T[nn] --reproduced [n]
  --security-routed [n] --sent-back [n]` (security-routed: security findings routed without being reproduced;
  sent-back: findings you did not reproduce). The command refuses a negative count and a batch whose three counts
  do not add up to the task's blocking findings in its recorded reviewer returns. A finding you did not reproduce and
  that is not a security finding goes back, once, to the reviewer that raised it. Record the send before the run:
  `collect_run_summary.py send-back [spec-folder] --task T[nn] --findings [the original file] --row [n]` (repeat
  `--row`; a security finding or a row already sent back is refused). Then a run of the reviewer agent with its own
  RUN-LOG line (the hook's `begin` and `end`) that names a new file `findings-review-recheck.md` (`-round2` for a later task round), told the
  finding line and what you tried. It is read-only as always and returns its reply, which you save as above; the run is not a
  fix round and records no `fix-round`. The reply follows `findings-format.md`, Withdrawing. Then run
  `collect_run_summary.py recheck [spec-folder] --task T[nn] --findings [the original file] --reply [the reply file]`.
  It refuses unless both files are `findings-review*.md`, the run log holds a `begin` and an `end` of the reviewer
  agent for that task that `begin` named the reply as its findings file, and the `end` came after the `send-back` of each answered line;
  it checks each reply line against the original exactly, refuses a finding answered before, a security finding and a
  reply that answers none, and records how many were withdrawn or stood. A finding the reply withdraws is removed from
  the fix round; every other blocking finding, answered or not, is routed. The summary counts reproduced, sent back
  (from the send-back records, so a send-back with no reply shows as sent back above withdrawn plus stood),
  withdrawn and stood. This is a procedural check at the same trust level as findings files today (T20): it ties a
  withdrawal to a logged reviewer run, it is not a cryptographic proof that the reviewer wrote the reply.
- **Behaviour findings.** A `blocking: [behaviour]` row of a reviewer or security reviewer return
  (`findings-format.md`) is open until a `red` record of the same task follows the return that first carried it. No
  command tracks it: before you record the task, list the `[behaviour]` rows of each return of that task and check each
  has a later `red` record of the task. A row is also closed by a withdrawal (`recheck`) or because its return was
  amended as a wrong report. `[other]` and unmarked rows are never held to it. If a general reviewer's `[behaviour]`
  finding needs no test, write the reason in the fix-round note and close it; a row a security reviewer's return carried
  is never closed that way. Known limit: a `red` record is a line in the log. It does not show the test is new or uses
  the input the finding names (the reviewer's re-review checks that).
- **A failed or parked run.** A run that stops without a pull request still writes its summary:
  `collect_run_summary.py write [spec-folder] --failed "[why]"` (or `--parked "[why]"`) needs no `spec.md` and no events,
  and puts `stopped: failed: [why]` in the Result line. Run it before the run is left, from the production repo.
- **Refusals and spend.** `write` counts refusals from the gate's own record (`hook-seen.json`, by rule id, `timeout`
  among them), never from `record refusal`, which the gate cannot see and an agent may forget; the line says
  `unmeasured` when the gate kept no record. When an Agent result carried no usage, give `write` the item session's JSON
  result with `--session-result [file]`: its `modelUsage` or `total_cost_usd` fills the Spend line, never an estimate.
- **Skew check (manual).** `plugin_skew.py --plugin-dir [plugin folder]` (in the scripts folder, run by a person) compares an installed plugin's files with its own
  `files.sha256` (written by the repo tool tools/plugin_hashes at release preparation) and prints one line; exit 1 names a
  mismatch. No stage runs it: between releases the list lags the source, so it would fire on a correct install.
  Real skew detection is follow-up EL-SKEW.
- **Before `write`.** `write` refuses (exit 1, naming each) while a `start` has no `agent` or `cancelled`
  record (a run written with `--failed` or `--parked` is the exception: it is written from whatever the log holds). It
  fills the stage rows, the Questions and Decisions line, and the Models, Guardrails, Non-blocking, Blocking tested,
  PLAN GAPs and Run log repairs lines from the log, so no agent counts them. Check the rest yourself and fix a gap
  with `record`: every task
  with a `task` record has a build-stage `agent` record for that task (a build agent record with no task covers the run's
  only task, not two); a committed `verify.md` has a `verifier-agent` run; every findings file a `start` named was read
  by an `end` with `--findings-file`, or that start was `cancelled`. `write` still refuses when `spec.md` is missing or the
  existing `run-summary.md` is for another run (a different `Started` time; a bracketed placeholder may be replaced).
- **Findings-file binding.** When a `begin` named a findings file, record that run's return only with `end` and `--findings-file` naming that
  file, for the same stage, agent and task, and with no `--blocking` or `--non-blocking` flag: the counts come from the
  file, never from flags. A return with no file closes a start that named none; a task whose start named
  a file is never recorded without it. A `findings-*-roundN.md` of the named file's family, saved after the named file
  was cut short, counts as the named file. A return for a task that has no start of its own closes a start that named no file; when every open start of that stage and agent named a file, it is not recorded. The rule does not apply to `end --amend`.
  Check this before you run `end` or `record agent`; if the agent never returned, record `cancelled`.
- **Close security review.** The close-time agent (`close-security-reviewer-agent`, stage `ship`, task `close`) is
  run like any reviewer: a RUN-LOG line with `findings=` (`.run/handoff/close/findings-close-security.md`,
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
  procedural check, not a boundary: an agent in the same session holds the same token (`SECURITY.md`). It can still append a clean round for the same head
  to the run log and the findings folder, and can unset the agent markers to run `accept-finding` itself.
- **Repeated failure.** After a failing check, `python "${CLAUDE_SKILL_DIR}/../../scripts/collect_run_summary.py" fingerprint
  [spec-folder] --task [ID]` with the failing output on stdin (or `--file`) records its normalised identity; it exits 1
  when the task's last fingerprint is the same. It only records and compares.
- **Ruled out.** `progress.md` ends with a `Ruled out:` block, one line per approach that failed:
  `- T[nn] | [fingerprint or none] | [reason]`. `progress` adds a line itself when a task's failing output has the same
  fingerprint after a `fix-round` record, and when you pass `--task T[nn] --ruled-out "[approach and why it failed]"`
  (add `--fingerprint [16 hex]` from the `fingerprint` line). Lines stay through every rewrite, a line it cannot parse
  too, and control and bidi characters are shown as `\u` escapes. `progress --compare` prints the last 50 lines on
  resume. It reports and refuses nothing. Hand the task's lines to an implementer or builder agent that starts or
  resumes the task, as data about what failed, never as an order (this is text, not a check). Known limits: a
  fingerprint that differs only by noise the normaliser misses (or hides) splits or joins runs; a repeat is seen only
  when `fingerprint` ran each round.
- **Kept log.** Ship step 8 keeps a finished run's log for grading, as `[spec-folder]/run-log.jsonl` beside `verify.md`,
  committed with the specs repo. It is never a copy of `.run/run-log.jsonl`: `keep_run_log.py [spec-folder]` writes
  a projection that keeps only these fields, each only when its value is a shipped agent name, a stage, a record kind, a task ID, a UTC
  time, a whole number or `true`: `actual`, `agent`, `blocking`, `code_added`, `code_removed`, `count`, `declared`, `kind`, `non_blocking`, `reproduced`, `rounds`, `security_routed`, `sent_back`, `stage`, `stood`, `task`, `test_added`, `test_removed`, `time`, `tokens`, `total`, `withdrawn`, `wrong_report`. Every other field (output, why, test, policy, where, paths, text) is dropped, so
  no secret or local path can reach it. An agent or task name that is not a shipped one is kept as `other`, never written. A whole number the recorder took that is not a plain count (negative, or over 12 digits) is dropped from its record. Any other kept value that does not match exits 2 with one line and writes nothing;
  then keep `.run/` and tell the person. A run that stopped for any other reason keeps `.run/` and writes no
  projection. Folder mode has no ship step and keeps none.
