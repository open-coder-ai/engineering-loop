# Limits: the driver's records, sessions, the bootstrap push and the quick path

Part of the gate's text. The index by refusal is `gate-layers.md`.

- **Records rewritten together between runs.** A program that rewrites the status files, the driver's hash record
  and its anchors in the loop home between two driver runs, or between two `project_step.py` steps. A step checks
  the record when it starts and before each write: one edited in place since the step last wrote it (its hashes, its
  anchor, the process it names) stops the step, and so does a status that does not fit the recorded anchor. A record
  rewritten whole, with its write count moved on, reads as another step's write. Still holds: the approval hash and
  the tests locks in the specs repo's history, the merge check on a fresh checkout; the person.
- **A step or the driver pointed at another loop home.** `project_step.py`, like `project_run.py`, reads its hash
  record, its lock and its session markers from `ENGINEERING_LOOP_HOME`, and the specs repo from
  `ENGINEERING_LOOP_SPECS`. A caller that sets one to a folder it wrote, holding a record with the hashes and the
  anchor of an edited `status.json`, has that status adopted: `run --item` then delivered an item whose dependency
  never ran (reproduced). Another home is refused only while it holds no record that fits the status. The gate refuses
  a command that sets the variables for `project_step.py`, `project_run.py`, `check_backlog.py` or `loop_features.py`
  (see "A step's own records and environment" in `gate-project.md`), unless the value is the session's own; a variable set where it cannot
  see is not refused. The same caller, writing a record there that holds no session launch, hides a session
  whose run was killed before the status named it. Still holds: the approval hash, the tests locks, the merge check on
  a fresh checkout and the suite before each merge; the person's review of the project branch at merge.
- **A session marker or a stop request changed in the real loop home.** Beside the hash record (`*.state.json`) the
  loop home holds one marker for each item whose session is being launched or runs (`*.session.json`), and a stop
  request (`*.stop`). The gate refuses a session's write, delete or move of all three (`RECORDS` and `MARK` in
  `gate_records.py`; the project-active gate tests cover each). A deleted marker hides no
  session: each launch is also written in the hash record, under the project lock, before the session is started,
  and closed there when the session has ended, so a launch on record whose marker is gone is still refused. Only the
  person's `project_run.py clear-session --item [W00N]` closes a launch a killed run left; it refuses while the run or
  the session on record is alive (process id and start time). Still open: a run killed after it started a session
  and before it recorded the session's process leaves a launch that names no process, which `clear-session` closes
  on the person's word that no session of the item is left. The stop request sits in the loop home too, beside
  `*.state.json`: `project_run.py stop` from an agent's shell never replaces a person's request, and once a step or
  the driver has read a person's request the stop is a fact of its own in `status.json` (`person_stop`), which no
  later stop, park or resume removes; only the person's `project_run.py resume --lift-stop` does. But a request
  deleted or rewritten in the loop home before a step reads it is never recorded as that person's stop. A write
  by a command or file tool the gate reads is refused (the same rule); one it does not read is the limit. Still holds:
  the hash record, for the launches and for a stop already read; the person.
- **A dry-run sandbox's stand-in preflight, taken by a step.** `project_step.py` has no preflight on its command
  line. In a dry-run sandbox led by an agent it runs `dry_run.py preflight` (the approval only; no git host, CI or
  agent probe) in place of the real preflight, and only when the record `dry_run.py start` keeps in the person's
  loop home (`dry-run-sandboxes.json`) holds that sandbox, the token in the sandbox's marker file and the agent as
  its lead, and only for the sandbox's own project: the project folder in the sandbox's `specs` repo and the
  production repo its `production` clone, beside its `origin.git`. A marker alone, a token that is not the recorded
  one, a sandbox led by the driver, another specs repo inside the sandbox, a production repo outside it and a real
  project all get the real preflight (tested). The limit: a caller that writes that record in the loop home, and
  builds a folder of that shape with a marker of the same token, makes a step skip the real preflight there. The gate refuses a session's write, delete or move of
  that record by name (the gate records tests cover it), so the limit is a write it does not read. Still holds: every other check of the step (the approval hash,
  the hash record, the tests locks, the merge check on a fresh checkout, the suite before each merge) and the person.
- **What an item session's environment holds.** `project_run.session_environment` starts the session with the names in
  `scripts/session_env.json` and those on preflight's `Session environment:` line, so a token or cloud credential of
  the driver's shell is not in it unless it is the agent's own login (tested: a stub session prints its environment).
  `ENGINEERING_LOOP_HOME` is passed (a path): dropped, the session would resolve another home than the driver and
  `gate_layout2.homes()` would not protect the driver's. The limit: this is the environment only. The session is the
  person's user, so it can still read `~/.config/gh`, a credentials file, the agent's saved login and the loop home by
  path, and a name on the list (the agent's login variable, a proxy URL that carries a password, `SSH_AUTH_SOCK`) is
  visible to it. Another agent's login names are unmeasured. Not a sandbox.
- **A session without the mark.** If Claude Code does not hand the driver's launch environment to the hook, an item
  session is judged as a person's, and a repo the loop does not know is not judged. For every call the matcher sends
  on a loop branch of a production repo whose input it can read, the hook counts what it saw in `hook-seen.json`
  (under a lock; a call waits while the lock changes hands, and is not counted, saying so on stderr, when one holder
  keeps it 10 seconds or a quarter of the hook's time is spent; a lock whose process, named in it, no longer exists
  is taken over at once on POSIX, and a lock that is a folder or a link is never waited for: the call is not counted
  and the folder is removed once it is 30 seconds old), and `dry_run.py report` checks it. Beside the
  totals it keeps the same counts for each `session_id` the hook input carries, so a run led by an agent can tell
  an item session's calls from the lead's; a call with no usable `session_id` is in the totals only.
  A `session_id` is kept only as 1 to 64 letters, digits and `. _ : -`, and a repo keeps its 50 newest sessions.
  On a refusal the hook adds a count under the session, by rule id (a refusal's fixed label, else `other`), never
  the command, a path or an argument; a busy lock skips that count at once, so a refusal is never slowed by it.
  The `retro` skill reads these counts and prints them per rule label and session, and the labels that never fired.
- **`preflight.py repo` in an item session.** It runs the commands a `preflight.md` names with no approval, so it
  is for intake in the person's own session. In an item session (the driver's item-session mark, or
  `ENGINEERING_LOOP_ALLOWED`) the gate refuses a command that runs it with the word `repo`, and `preflight.py`
  refuses itself. A session that unsets both, or reaches the script in a way the gate does not read, is not stopped.
  Still holds: the person.
- **A secret split or encoded** past the secret-file names and the guard scan's patterns. Still holds: the person.
- **The bootstrap push, taken without the person.** `git push [-u] origin <default branch>`, as its own command, is
  sent to the app's permission prompt (`gate_bootstrap.py`) instead of refused, naming the remote, the commits and the
  files; no grant is written, the person's Allow is the push. It is one line, spaces and tabs between its words (a newline
  makes it two commands, which are not sent to the prompt). It holds only while no split of the project has an
  `approval.json` or `status.json`, outside an item session, in a permission mode that assures a prompt, with commits
  origin lacks; any other spelling, any other push onto the default branch, and a headless run stay refused. The gate
  cannot tell who wrote the commits: the prompt lists them (subjects and file names, cut and with control characters
  escaped) for the person to read. A person who allows it has allowed what the prompt lists, nothing more; a commit made
  after the prompt is the next prompt. Still holds: the person.
- **The quick path's records.** `quick_record.py` keeps, under `quick_started`, `quick_approved` and `quick_trigger` in
  `close-review-accepted.json` of the loop home, which the gate refuses every command and file tool: that the run is on the
  quick path (`start`, before any agent), the person's approval of the brief (`check_backlog.py approve`) and the security
  trigger record of the final commit. A run is on the quick path for the gate when a record names its spec folder or its
  `.run/critic-review.json` exists; leaving it (`quick_record.py full`) is a person's step at the permission prompt.
  An agent that never runs `start` and writes no critic review is judged as a full-path run. On a quick run the gate
  also refuses (`quick_build.py`) a code file with no red record for the task, a changed file the plan does not declare
  and a secret-shaped value. Before a commit it judges what is staged, what is changed and tracked, what the plan
  declares and what a `git add` of the same command names: any other untracked file is taken for the person's own and is
  not read. One a later command or another program stages is judged then, or at the push. Best effort: the red record is
  what the orchestrator agent recorded (the script runs no test), a document or test file counts as no code, as do
  `Dockerfile`, `Containerfile`, `*.dockerfile`, `.dockerignore`, `.gitignore`, `.gitattributes`, `.editorconfig`,
  `.mailmap`, `CODEOWNERS`, `LICENSE`, `NOTICE`, `.github/dependabot.yml` and a workflow directly in
  `.github/workflows/` (by name: what runs inside one is not tested by anything here), a plan whose every coverage row
  is a `pin:` needs no red run, the
  secret checks read the net change (a secret added and removed between two pushes is judged only at its commit), and a
  commit during a merge is judged at the push. No script reads what a test proves: a vacuous test stays with the
  reviewer agent. The trigger record is a fact the script computes from `select_checks`' diff, and the gate checks that
  its base is the run's base and its head the pull request's head; it does not recompute the areas.
  The loop-file, spec-first and tests-commit rules are not applied to a quick run: the approved brief and the declared
  files say the same, so a loop file the plan declares may be committed. A branch pushed without `-u` counts as pushed
  when `origin/loop/[name]` is at the commit.
- **The quick run's results seal.** The Agent hook seals `verify.md` when the call `verify` printed returns, and keeps
  its hash in the loop's home (`quick_seal`); `sealed` and the gate refuse any other text, `verify_record.py seal` is
  refused on a quick run, and nothing seals it again before the next `verify`. A command that runs `run_log_hook.py` is refused. Not seen: an edit
  made while the verifier still runs is sealed with its table; an interpreter that calls the plugin's code or writes
  the loop's home; a tool whose Agent calls no hook sees, where the lead seals by hand (`quick_step.py seal`) once for each
  `verify`, so the seal shows no change after that and not who wrote the table; a lead there can also write the table itself.
  A hooked tool whose verifier runs in the background gets no seal.
## Limit: `check pr` and a close review that was never begun

`pr_findings` (in the close review script; the `check pr` rule for a standalone run's close security review) is silent for a head
with no close review begun, no witness in the loop's home and no trace in the run folder. This is not closed on
purpose: the ship skill runs `check pr` at step 3, before the close review of step 5, so the gate cannot tell that
first call from the last one at step 6, and refusing at step 3 would stop every run (decision of the orchestrator,
2026-12-17: refuse only where the flow requires it; it cannot be told apart reliably here). A review that was begun and
not returned, or a trace of one without its begin, is refused. The ship skill's step 6 rerun of `check pr` is the
agent's to make; no script enforces that it ran the review. The gate's close-review test pins the pass.
