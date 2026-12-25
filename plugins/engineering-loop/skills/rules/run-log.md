# Run log: agent calls, record kinds and saving a reply

Read in every stage that saves an agent's reply or records anything beyond the hook's `begin` and `end` (spec, plan,
build, verify, ship). The records only build uses are in `run-log-build.md`, and only ship in `run-log-ship.md`. The hook is in the rules core, Run log.

- **Agent calls.** A hook on the Agent tool, `scripts/run_log_hook.py` (`hooks/claude-hooks.json`, Pre and Post), writes
  each agent's `begin` before the call and its `end` when it returns. It knows which agent it is from one line in the
  call's `prompt`, anywhere in it:
  `RUN-LOG: spec=[spec-folder] stage=[stage] agent=[name] [task=T[nn]] [findings=[file]] [head=[commit]]`
  Words are `key=value`, separated by spaces (quote a value that holds one). `spec`, `stage` (spec, plan, build,
  verify or ship) and `agent` (a shipped agent name, as `begin` takes) are required; `task`, `findings` (the one
  findings file the agent may save, as `begin --findings-file`) and `head` (the commit a close review reads) are the
  options `begin` and `end` always had. The model is the Agent call's own `model` (a `model=` word on the line is the fallback); a call
  with neither, or with `inherit`, is refused, never recorded. A prompt with no RUN-LOG line is not a loop agent's: the hook records and prints nothing.
  - Before the call it does what `begin` does: checks the budget and records the `start`. **Four things refuse the
    call** (exit 2, the reason on stderr), so start nothing: a reached budget; the budget lock held past 5 seconds
    (another start is recording: try again; the hook's own limit is 10 seconds); a call that names no model (the line says
    which group, and the settings file's Models line or `--model-[group]` is where the person names it); a run log it
    cannot read (run `collect_run_summary.py repair [spec-folder]`; a bad line that is not the last one a person
    edits). An agent that belongs to no model group is let through.
  - After the return it does what `end` does, with the tokens and the run time the tool reported (a number the tool
    did not report is "unmeasured", never an estimate; the time falls back to the `start` record's). With `findings=` it
    records the return only when that file is saved and its count holds; a shell-less agent's reply (spec critic, plan
    challenger) is saved after it returns, so for those the hook says "reply not saved yet": save it (below), and
    `collect_run_summary.py save-findings` records the return itself, with the tokens the hook saw (kept as a `usage`
    event until then). A start that named a findings file is closed only by that file: `end` or `record agent` with
    typed counts and no file is refused, and so is a second return for a start already closed. It records a return only when its `start` was recorded. **A call run in
    the background** (`run_in_background`, or a reply that says the agent was launched) has not run yet: the hook
    records no return then. Its completion notice is in the session transcript, and the next Agent call's hook (before
    or after) records the return from it, with the tokens and run time the notice reports ("unmeasured" when it
    reports none), as it does a foreground return, and once only: a return recorded by hand or by `collect_run_summary.py save-findings`
    first is not recorded again (a notice that arrives after it adds only its tokens, as a `usage` event). A return whose usage is truly unknown still stops the
    budget, naming the agent. A background agent that failed or was stopped has its start `cancelled`. Never type
    the `end` for a background agent that has a notice; run it only for one whose line the hook printed as not recorded.
  - It prints one line each time, which the person sees: `[plan] planner started (model sonnet)` (the model only when
    the call names one) and `[plan] planner done 12m30s`.
  - **It fails open on its own faults.** A crash, a bad RUN-LOG line, a missing settings file, an unknown agent or a findings file that
    exists already prints one line (`... start not recorded (...)`, `... run-log hook failed (...)`) and lets the call
    through; the Python missing from PATH does the same. Read that line: what it did not record you record by hand.
- **Sealed answers.** Start a reviewer or the verifier as `engineering-loop:[name]`, with its RUN-LOG line. The hook seals
  what it returned, and only that counts as its yes: `ok` first from the plan reviewer (for this plan.md and spec.md), a
  findings reply with no blocking row (a saved file keeps each blocking row as returned), the verifier's own verify.md
  table, the close reviewer's answer for that head. A refusal here names what to do. An app with no Agent hook seals nothing.
- **Recording by hand.** The `begin` and `end` commands remain, for a record the hook did not make (a `begin` for an agent that already has a start
  with no return is refused, and so is an `end` or `record agent` for an agent whose every start already has its return:
  `REFUSED ... is already recorded`, one line naming it):
  `python "[plugin scripts path]/collect_run_summary.py" begin [spec-folder] --stage [stage] --agent [name]
  --task T[nn] --model [model] [--findings-file [file]]` (exit 1: the budget is reached) and `end` with
  the same words and `[--tokens [n]]`. The record schema is the same either way.
- **Amending a return.** If your own check later shows that return wrong, `python
  "[plugin scripts path]/collect_run_summary.py" end [spec-folder] --stage [stage] --agent [name]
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
  `red` for each locked test whose red run you watched in build step 3 (below, Red record), `finding-check` once per batch of blocking findings you tested (Testing a blocking finding, below), `task` when a task is committed, `plan-gap` for each PLAN GAP (task, `--why`; the third on one task exits 1 and fails it), `spec-gap` for a SPEC GAP (task, `--why`; the second in a run exits 1 and fails the task), `question` once for each batch you ask the user, right after the answer (`--count [questions in the batch]`; a batch asked before the spec folder exists is recorded as soon as it does, so the summary's Questions line is the number asked, never 0), `lead` once at the start (`--model [the lead's own model]`; the hook records it from the session transcript when the log has none, and the summary's Models line lists it first), `guardrails` once at the start. Leave
  `--tokens` out when the tool reports no number: the summary then says "unmeasured". Never estimate spend.
  Every agent run has one `start` before and one `agent` after, each with `--model`.
- **Saving a reply.** The agents that return findings (the spec critic, plan challenger, reviewer, security reviewer
  and close security reviewer agents) have no way to write a file, and the reviewers stay read-only: you save the reply
  unchanged and in full, before acting on it. Write the reply as a whole with the Write tool to a file of its own in
  `[spec-folder]/.run`, named `reply-` and the findings file's name (`reply-findings-review.md`; a task's
  `reply-T[nn]-findings-review.md`), never the findings file itself, then run one call that names it, never a heredoc:
  `python "[plugin scripts path]/collect_run_summary.py" save-findings [spec-folder] [the file named at its
  begin] --file [that reply file]`. The file must be inside `[spec-folder]/.run`; a missing file is refused by name.
  Never retype, rewrite, shorten or reorder the reply, and never overwrite an earlier round's file (name the
  rounds `-round2`, `-round3`, each at its `begin`). `collect_run_summary.py save-findings` checks every line and the count and writes the
  file; a refusal wrote nothing: send the reply back to the agent to correct, or save the reply again, in full, if you
  mistyped it. It proves the count, not the wording. For every agent above (the reviewers included) it also closes the
  run-log `end` of the open `start` that named that file (the line it prints says so); run `end` with `--findings-file`
  yourself only when it prints no such line. `--file` gives the same result as stdin, byte for byte, which stays
  accepted. The explorer agent's reply is not findings: `plan` saves it with one plain write.
- **A failed or parked run.** A run that stops without a pull request still writes its summary:
  `collect_run_summary.py write [spec-folder] --failed "[why]"` (or `--parked "[why]"`) needs no `spec.md` and no events,
  and puts `stopped: failed: [why]` in the Result line. Run it before the run is left, from the production repo.
- **Refusals and spend.** `write` counts refusals from the gate's own record (`hook-seen.json`, by rule id, `timeout`
  among them), never from `record refusal`, which the gate cannot see and an agent may forget; it counts only the
  sessions that made a call since the run's first event, not every session the gate kept for the repo (best-effort: the
  gate keeps one count per session, so a session that began before the run also counts its earlier refusals, and the line says `at most N`
  for that reason); the line says `unmeasured` when the gate kept no record. When an Agent result carried no usage, give `write` the item session's JSON
  result with `--session-result [file]`: its `modelUsage` or `total_cost_usd` fills the Spend line, never an estimate.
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
- **Repeated failure.** After a failing check, `python "[plugin scripts path]/collect_run_summary.py" fingerprint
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
