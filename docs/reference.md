# Reference

The commands a person runs. `<plugin>` is the installed plugin's folder; the skills print the exact path for the
ones they hand to you. Every script exits 0 when its check passes, 1 when it fails and 2 when it could not check.
`--help` on any script and subcommand is the source for its flags.

## Slash commands

| Command | Does |
| --- | --- |
| `/engineering-loop:setup [--new <name> --template <owner/template>]` | Once per repo: where specs go, the settings file, guardrails found or offered once |
| `/engineering-loop:run <idea \| #issue> [flags]` | To an open pull request: a small task takes the quick path by itself; `--full` takes the whole loop |
| `/engineering-loop:quick <idea \| #issue> [--no-questions]` | One small, low-risk task on the quick path, to an open pull request; the same as `run` for a small task, and as `run --quick` |
| `/engineering-loop:spec`, `plan`, `build`, `verify`, `ship` | One stage. `spec` takes an idea or `#issue`; the others a feature name; `ship` also takes `--pr-only` |
| `/engineering-loop:idea-to-pr [idea \| path \| finish [split] \| amend [split]]` | Project intake, the final record, or an amendment of a started split |
| `/engineering-loop:import-spec <source> --out <folder> [--format speckit\|openspec\|bmad] [--architecture <file>]` | Experimental: draft the intake folder from a Spec Kit, OpenSpec or BMAD document; nothing is approved |
| `/engineering-loop:project-lead [project]/[split] [--repo production repo]` | The lead agent: runs an approved project through `project_step.py` |
| `/engineering-loop:dry-run [--keep] [--case <name>] [--permissions strict\|auto]` | The loop in a sandbox |
| `/engineering-loop:retro [n \| --run <nnn> \| --item <id>]` | Findings per agent across the last n runs (default 10), what repeats across run logs, and the gate's refusals per rule label and session; with `--run` or `--item`, one run from its transcripts |

Without a person at the permission prompt (`claude -p`, `dontAsk`, a schedule) give `--full`: the small path needs an
approval.

Flags of `run`: `--full`, `--quick`, `--specs <folder>`, `--no-questions`, `--pr-only`, `--feature <name> --base <project branch>` (or, in a
layout-1 project, `--item W<nnn> --base <project branch>`; used by the run step), `--model-explore`, `--model-write`,
`--model-review`, `--model-lead` (all four are required; none has a default), `--model-agents <model>` (explore, write and review only).

## Scripts you run yourself

The skills also call some of these (`loop_paths.py`, `loop_gate.py check`, `check_backlog.py check`). The
idea-to-pr session runs the approval for you and the lead agent runs the project's steps; some commands are a person's
(below), and you can run any of these in your own terminal.

### A person's step at the app's permission prompt

These commands are a person's: `check_backlog.py approve`, `quick_record.py full` (leave the quick path), `lean_record.py accept-row` (accept a reader's blocking row), `lean_commands.py accept-commands`, `project_run.py accept`, `amend` (also `amend --cancel`), `unpark`,
`clear-session`, `resume --lift-stop` and `resume --approval`, `project_step.py reopen` and `project_step.py resume --lift-stop`, `loop_features.py ship`, `loop_gate.py accept-config`,
`close_review.py accept-finding`, `onboard.py doctor --fix`, `folder_backend.py snapshot`, `specs_remote.py add`, `dry_run.py clean --failed-too` (remove a dry-run sandbox whose last report failed) and `preflight_accept.py accept-check` (accept one failed preflight check 7, 8 or 11 of an approved split, with a name and a reason; it holds until the approval changes), and `preflight_accept.py accept-settings` (accept the agent settings a repository commits, for exactly that content). In your own terminal
they run as written. In an agent's shell (a cloud session, a desktop app session) the plugin's hook sends the call to
the app's permission prompt, in the default, acceptEdits, auto and plan modes, and the command runs only after your
Allow: the hook records a one-use grant for that exact command line, good for ten minutes. Deny means it never runs.
In bypassPermissions, dontAsk or a mode it does not know the hook denies the call; it never allows one. The limits are in [SECURITY.md](../SECURITY.md).

One more step goes to the same prompt, with no grant: a new project's first push, `git push origin <default branch>`, of
the CI workflow and tests intake drafted, before any split is approved. The prompt names the remote, the commits and
the files; Allow is the push, Deny pushes nothing. Every other push onto the default branch stays refused.

### Fewer permission prompts on a quick run

What you are asked depends on Claude Code's [permission mode](https://code.claude.com/docs/en/permission-modes), which
stays your choice: the quick path never changes it.

- **Auto mode**, where an interactive session in a terminal or VS Code starts since Claude Code 2.1.283 (unless a
  setting, the model or your organization says otherwise): you are asked for the brief's approval and for real
  questions, not for each step. The push and the pull request then run without a question, because you asked for a pull
  request. Measured in two small runs in auto mode: the app's prompt reached the person once in one and twice in the
  other, the approval among them. To be asked before them, add `Bash(git push *)` and `Bash(gh pr create *)` under
  `Ask` with `/permissions`: an ask rule that names a command asks in auto mode too.
- **Manual mode** (the mode named `default`; `claude -p` and the Agent SDK start in it): each step asks. The allow
  rules below are for this mode. One measured run with them offered still asked 62 times.

Under Claude Code, setup's message and its last line say this in short (another agent gets one line and no rule text).
When you say "show me the rules", the session runs `quick_step.py rules`, which works before and after setup, writes
nothing, and prints the rules; the loop never edits your settings.

The first three allow rules cover the plugin's own scripts, which make the loop branch and commit in the specs
repository themselves, and no approval, `git` write, push or `gh` command line. One of them, `quick_step.py`, also runs
the settings file's test and lint commands, so under that rule code the agent wrote runs without a question first; the
gate judges each command, but another plugin's command hooks do not see it.

Further rules are printed apart: `git add` and `git commit`, the test and lint commands when they are plain words, the
read-only `verify_record.py check` and `loop_git.py`, reading the plugin's folder, and reading and editing the project's
planning folder. With them, code the agent wrote runs when the tests run, and commits and planning-file edits are made,
without a question. The edit rules come only with `Ask` rules, listed first, for the baseline, saved replies and
findings, the prompts and the critic's review: the gate lets the file tools write those, so the client's question stays.

In Manual mode the approval, every push and every `gh` command still ask. The rules are Claude Code's; their form on
Windows is untried, and other agents have their own settings. The rules name the plugin version's folder, so add them
again after an update. In one stand-in run of one small task the session typed 14 shell commands: in Manual mode,
without the three rules each one asks, with them 5 still ask. Agents' test runs and file writes may ask too.

### `project_step.py`: the project's steps

Run from the production repo, by the lead agent: the `project-lead` skill runs each step in your session, `run` as a
background command, one item at a time (in a layout-2 split, ready features may run beside each other). You can run a
step in your own terminal instead. Every step ends with exit 0
(done), 1 (a stop, which it names), 2 (refused, or an internal error) or 130 (interrupted), and refuses where a check
fails or the steps come out of order.

| Command | Does |
| --- | --- |
| `start` | Cut the project branch and write the status; runs no item. If the first push of the branch is refused, the status is already saved: fix the cause and run `resume` |
| `tip` | Run the approved suite on the project branch tip; a red tip registers one repair item. `run` starts an item only on a tip a step has checked green |
| `run --item W<nnn>` (layout 1) or `run --feature <name>` (a split) | Run one item or feature: the approval, tests lock and dependency checks, the item's own fresh session (with its dollar and turn caps, time limit and stall stop), the checks on its result, and its delivery by fast-forward into the project branch. An item that is parked, failed or stopped says so in its output |
| `resume` | After a stop or a crash: carry on from `status.json`; it first retries a pending branch push and any pending project tests lock update, and refuses while an earlier item session still runs |
| `finish` | Write `project-verify.md`; a sub-agent's finish report names the record check and the pull request command. Starts no session |
| `reopen` | A person's step, layout 2: reverse a finish of a split so it takes runs again |

Flags: `--repo`, `--specs` and `--split` (a split of a layout-2 project; `start` and `reopen` name it, the others take the only started one), and `--item` or `--feature` for `run`. A stop a person made is lifted by the person first (below).

### `project_run.py`: a person's steps, and the older driver

`project_run.py start` is the driver's own loop, the older way and not the default (described in the plugin README,
[Project steps](../plugins/engineering-loop/README.md#project-steps-project_steppy)). Its other commands are the person's steps and the status and stop requests the lead agent's session also uses, all run from
the production repo. The `project-lead` skill runs the person's steps itself, written out in full, so you allow them at
the permission prompt; you can run each in your own terminal instead.

| Command | Does |
| --- | --- |
| `start` | The older way: cut the project branch and run every item in one process. If the first push of the branch is refused, the status is already saved: fix the cause and `resume` retries the push |
| `resume` | The older way's carry-on from `status.json`. `resume --lift-stop` lifts a stop a person made, and runs no item; the steps refuse until a person has run it. `resume --approval HASH` (`project_run.py` only, layout 2) re-pins a run to an amended approval, only when its six conditions hold, and runs no item, and prints the files the amendment changed; plain `resume` then carries on under the new approval |
| `status` | Print the status: items, spend, last progress |
| `accept` | Accept `status.json`, `status.md` and the project `tests-lock.json` as they are after a hand edit; without it a step (or the driver) stops on a change it did not make. With no plugin pin in `status.json` it pins the plugin files on disk now and names the files changed since the last pin. A person's step |
| `amend` | Layout 2, a person's step: open an amendment of an approved split. It refuses on a layout-1 project, while a driver, a run or a session lives, on a closed or shipped split and while another amendment is open. It appends the skeleton block (number, date, previous approval, features and their states) to the split's `amendments.md`, records the open amendment in `status.json`, and edits no document and starts no session. Until `resume --approval` re-pins, `resume`, the next item and `finish` refuse. `amendments.md` holds one block per re-pin (A1 opens approval 2, A2 opens approval 3), so a feature-only change is not recorded in it. `check_backlog.py check` refuses an `amendments.md` that is malformed or still holds the skeleton's placeholders `amend --cancel --split S` abandons the open amendment, also a person's step: it removes the last block of `amendments.md` (restoring its bytes from before `amend`, or removing the file `amend` made), clears the open amendment and re-pins nothing. It refuses, naming why, when no amendment is open; a driver, a run or a session lives; the split is closed or shipped; `approval.json` is no longer the pin (use `resume --approval HASH`); the last block is not the `A<n>` that `amend` wrote; or the split, its features' documents too, without that block differs from what the pin approved (it names the files, and the person restores them) |
| `unpark --item W<nnn> \| --feature <name>` | Accept a parked item's committed tests lock as a person, so the item is delivered after every check runs again. A person's step |
| `clear-session --item W<nnn> \| --feature <name>` | Close the session launch a killed `run` left on record, once that run and its session have ended. A person's step |
| `stop` | Ask the project to stop after the current item. A convenience, not a control; end the process to be sure |
| `finish` | Write `project-verify.md`; a sub-agent's finish report names the record check and the pull request command. Starts no session |
| `reopen`, `ship` | Layout 2, a person's steps: `reopen` reverses a finish of a split; `ship` records that the split's final pull request merged (also `loop_features.py ship <split>`). Only `project_step.py reopen` and `loop_features.py ship` are in `person_step.STEPS`, so only they can be allowed at the app's permission prompt; the `project_run.py` forms ask for the same grant (`person_check`) but the hook writes none for them, so in an agent's shell they are refused and a person runs them in their own terminal |

Common flags: `--repo`, `--specs`, `--split` (layout 2), `--agent` (default `claude`), `--agent-command` (use your own headless command;
`__PROMPT__` and `__ALLOWED__` stand for the prompt and the allowed tools, and `__MODE__` receives the agent's
permission mode word; a strict run with this override is refused unless the command contains `__MODE__`), `--gh`.
`--preflight`, `--gate-check` and `--backlog-check` replace the real checks and exist for tests and the sandbox only.

### `check_backlog.py`: the project folder

`<project>` is a layout-1 project folder, a split folder or a feature folder of a split.

A split may carry an optional `contracts.md` (with `contracts/`), written at intake only for a data entity or an interface that two or more features share (`skills/rules/templates/project-contracts.md`, intake step 4a). It is a document the person approves, so `approve` hashes it and an edit after approval needs a new approval (`tests/test_backlog_contracts.py`). The backlog challenger reads it (item 10); a run reads the contracts its feature's `Contracts:` line names and parks the item on a name `contracts.md` does not hold (`skills/rules/project-mode.md`, "Contracts"). With none, nothing in the loop changes.

| Command | Does |
| --- | --- |
| `check <project>` | Refuse, naming each: a missing document, a near-miss `Guard scan` line, unsafe or unnamed files and mocks in `design/` or `checks/`, and for a split a malformed `amendments.md` (see `amend`). Format (item size, coverage, order, IDs, `After` order, `Runs on`, design completeness) is read by the backlog challenger and reviewer agents, not refused here |
| `approve --by <name> <project> [--features a,b]` | Check, then refuse an empty document, a missing Budget or Time limit line, a bad budget or command, no goal rows, a goal no item or feature names, and a bad feature name; then write `approval.json`. For a split, it prints `approved content: <12 hex digits>` (the HASH `project_run.py resume --approval` takes) and, while an amendment is open in the split's `status.json`, the next command with `<production repo>` left for the person to fill;  `--features` approves the named features in the same step and the others stay unapproved; `approve <split>/<feature>` approves one later feature of an approved split. A person's step: in your own terminal, or allowed at the app's prompt |
| `verify-approval <project>` | Refuse a folder edited after approval |

The `design` subcommand is gone: an item session reads `design.md` itself and parks the item on a screen it lacks.

### `preflight.py`

`python <plugin>/scripts/preflight.py check <project>`. Thirteen readiness checks, one `pass`, `fail` or `skipped` line
each; it fixes nothing. After the check lines, before the `preflight:` summary, it prints four `rule <branch> ...` lines for the default branch and four more for the project branch (the `project/<name>` branch of `preflight.md`; none when it equals the default branch or is not a `project/` name), report-only (they never change the exit code and are not a verdict): deletion blocked, non-fast-forward blocked, pull request required, and required status checks with each check's `integration_id` (or `no integration_id`). Each is `present` or `absent` (read from both rulesets, `rules/branches/<branch>`, and classic protection, `branches/<branch>/protection`), or `unmeasured` when GitHub was not asked or an answer was denied, missing or unreadable. A project branch not created yet is read the same way: rulesets answer for the name, classic protection answers 404, so a rule it would show is `present (ruleset)` and one nothing shows is `unmeasured`, never `absent`. After the `rule` lines it prints one `token:` line, also report-only (the exit code is unchanged): whether the token preflight runs with is an admin on the repo (`repos/<owner>/<name>`, `.permissions.admin`) and, where GitHub reports it, whether a ruleset's bypass actors (`rules/branches/<default branch>`, then `rulesets/<id>`; GitHub shows them only to admins) cover it: only the repository role admin is matched to the token; apps and teams are counted, and whether the token is one is `unmeasured`. It starts `WARN` when the token is an admin or a bypass covers it, and says why: an admin token can merge past the rules, so the rules alone do not stop the loop's token. It is plain information when admin is false, and `unmeasured` when GitHub was not asked or the answer was denied, missing or lacked `permissions`; admin is never inferred. After the `token:` line, `check` (not `repo`) prints six report-only `state` and `separation` lines (they never change the exit code, never `fail` and are not a verdict): the owner uid and mode bits of the loop home against `os.geteuid()` (`unmeasured (no uid on this platform)` where there is none); one real create-and-delete probe each in the loop home, the project folder and the plugin directory (a uniquely named file made with `O_EXCL`, then removed; never `os.access`), each `writable`, `not writable (<errno name>)` or `unmeasured (<why>)`, a loop home that does not exist being `unmeasured`, and the plugin directory (which a run's pin hashes, dot-files included) being `unmeasured` and not written while a driver lock, a session marker or a run in the loop home is live (a probe file there would change the pin); a probe file that cannot be removed is named, with a warning that the pin no longer matches until it is deleted; a context line with whether `CLAUDE_CODE_REMOTE` is set, the names (never values) of the credential variables in the environment (`suite_clone.dropped`) and whether Landlock is available (`verify_box.available`); and `separation: separated` (every probe `not writable`), `not separated` (any probe `writable`) or `unmeasured`, followed by "detection, not enforcement: this reports the identity preflight runs as, not an item session's". A `separated` line says nothing about an item session, which may run as another identity. Before `separation:`, three `state probe from session launch` lines do measure from a session's launch: preflight starts one small probe child (`sys.executable -c` with a fixed program, never an agent or a model session, ended after 20 seconds) through the same environment builder (`project_run.launch_environment`: the allowlisted names, then the loop's own), working folder and uid as an item session, and it makes and removes one `O_EXCL` file in the loop home and in the plugin directory. Each line `state probe from session launch loop home|plugin directory` reads `writable`, `not writable (<errno name>)` or `unmeasured (<why>)` (a child that cannot start or does not finish is `unmeasured` with the reason); the plugin directory is not written while a run is live, and a probe file that is not removed is named with the pin warning. `state probe from session launch environment (names only)` lists the child's variable names, never values, and `state probe from session launch summary` counts the writable ones, ending "detection, not enforcement". They never change the exit code and do not change the `separation:` verdict. The child is not the agent: a session's own hooks, settings and sandbox are not in it. `preflight.py repo <project>` runs only the repository checks (2, 3, 5 and 6) and needs no
approval or backlog: intake runs it before it writes the backlog. There a command marked to wait for a skeleton item
fails, and the commands must run on the clone's HEAD as it is origin's default branch. Flags: `--repo`, `--specs`, `--gh`, `--agent`, `--agent-command`, `--timeout`. Check 11
starts one real headless session unless no agent tool is on `PATH`.

### `project_verify.py`

| Command | Does |
| --- | --- |
| `stamp <folder>` | Print the header lines the final record must carry (a project approved more than once also gets the `Approvals in order` line) |
| `check <folder>` | Refuse a record that is malformed, stale, or unequal to `status.json` |

### `dry_run.py`

| Command | Does |
| --- | --- |
| `start [--dir <folder>] [--case <name>] [--layout 1\|2] [--permissions strict\|auto] [--lead driver\|agent]` | Build the sandbox (the last two for a project case). `--layout 2` builds the project folder with the `.layout` marker: a `single` split for the one-spec cases, splits of features for a project case; without it a case is layout 1 (until the cutover), except `feature-overlap`, which is layout 2 only. Cases: `word-count` (default), `csv-totals`, `injected-request`, `login-attempts`, `project-three-items`, `feature-overlap` (a split of two features that change the same file) |
| `report [dir]` | Check the end state; prints `dry run: pass` or `dry run: fail` |
| `clean [dir]` | Remove the sandbox; on layout 2 also the feature checkouts its run cloned from the sandbox's origin (`<loop home>/work/<project>/`, the folder itself once empty; `work/` stays) and each split's driver files (`<loop home>/project-run/<key>.*`). Anything else there stays |
| `lead [dir]`, `preflight <folder>`, `notes [dir]` | Sandbox-internal helpers for a project case (the lead run, its preflight and its notes); a person does not run them. `lead --dry` prints the lead session's exact command and its caps (`--usd`, `--hours`, the permission mode) and starts nothing |
| `repeat [--case <name>] --runs K [--variants a,b] [--model <name>] [--usd U] [--hours H] --total-usd T [--dir <folder>] [--dry]` | Run an agent-led project case K times for each wording of the request part of the lead session's prompt (`project-three-items`: named in its `variants.json`; the sandbox's facts in the prompt are fixed), one run at a time, each in a fresh sandbox (start, lead, report); every run's sandbox is kept and needs its own `dry_run.py clean <dir>`. A run is not started when the spend so far plus its `--usd` would cross `--total-usd`. Spend is each session's own `total_cost_usd`, or `unmeasured`. Prints, per check, how many runs passed it (in all and per wording) and saves `repeat-report.json` beside the sandboxes. `--dry` prints every run's command and caps and the sum of the caps, and starts nothing |


### `loop_gate.py`

| Command | Does |
| --- | --- |
| `git-hooks install [--repo <clone>]` | Install the optional git hooks (pre-commit, commit-msg, pre-merge-commit, pre-push) in a production clone |
| `git-hooks status` | Installed, not installed, or a foreign hook present |
| `check commit \| pr \| merge \| push [--base <branch>]` | Run the gate's rules now. The skills call this for you. `check snapshot --folder <folder> --anchor <hash>` is the folder-mode form |
| `accept-config` | A person's step: record the repo's protected git settings as they are now |

A hook that is not the loop's is never replaced, and `core.hooksPath` is never changed.

### `loop_paths.py`

| Command | Does |
| --- | --- |
| `show` | Print the specs repo, project folder, settings file and next spec number |
| `set --specs <folder> [--name <name>] [--default] [--init]` | Save which specs repo a production repo uses |
| `set --folder <folder> [--state <folder>] --specs-folder <folder>` | Folder mode, no git: use a plain folder; best-effort, and it prints a notice. `--specs-folder` is required (a later `set --folder` keeps the recorded one) and names the folder whose state files the hook refuses to write |
| `folder-check [--folder <folder>] [--anchor <hash>]` | Folder mode: check the snapshot store against the head hash you kept |
| `identity` | Check git has an author and committer in both clones |
| `reserve --slug <slug> [--item W<nnn> --base <branch>]` | Layout 1: take the next spec number: create, commit and push its folder. A layout-2 run reserves a feature with `loop_features.py add` |

### `guard_scan.py`

| Command | Does |
| --- | --- |
| `scan --repo <r> --base <sha> --head <sha> --packs <ids> [--format findings\|json] [--no-header] [--index <file>] [--expect-index-sha256 <hex>]` | Report what the change adds. Exit 1 only for a blocker in an `enforce` pack, 2 when it could not run. The one pack, `loop-basics`, is report-only in the index, so this command alone blocks nothing; the run step's `Guard scan: enforce` parks an item on its blocker findings. `--commit <sha>` scans one commit's whole tree in place of `--base`/`--head` |

### Guard scan at merge (the run step)

Two optional lines of the approved `preflight.md`, separate from the older `Guardrails: repo | agent | none` line:

| Line | Values | Does |
| --- | --- | --- |
| `Guard scan:` | `report` (default), `enforce`, `off` | `report` records findings and refuses nothing. `enforce` parks the item on a blocking finding, on a file or submodule the scan did not read, and whenever the scan did not run. `off` runs no scan. Any other value is a preflight error |
| `Guard scan required:` | `no` (default), `yes` | In `report`, `yes` parks an item whose scan did not run; `no` merges it and the records say `guard scan: not run`. In `enforce` the item is parked either way. `yes` with `Guard scan: off` is a preflight error |

A third optional segment, `· Packs: id, id | none`, sits on the `Guardrails:` line and names the packs of `guardrails/packs.json` the scan runs
(absent: every pack; `none`: no scan, recorded as `guardrails: no packs chosen`; an unknown id is a preflight error).

In an item session the build skill (step 5a) and the verify skill (step 5b) also run `guard_scan.py scan --repo . --base
<base> --head HEAD --packs <ids>` on the task's diff, with the packs of the `Packs:` segment (absent: every pack; `none`,
no preflight or `Guard scan: off`: the step is skipped with one line). A `blocking:` row is a blocker finding for a fix
round (in verify, a fail); a `non-blocking:` row (the default `report` mode) is only listed in the report and the pull
request body; a scan error (exit 2, an unknown or data-only pack id) is reported and never counted as clean. This is
advisory: the scan at merge stays the enforcement.

The run step scans each commit of the item and the range as a whole, at most 200 commits and 300 seconds for the pass;
beyond either the result is `not run`. A line that is only a guard scan label and one value, in any other form than `- Guard scan: ...` or
`- Guard scan required: ...` (no dash, other case or spacing), is refused by `check_backlog.py check` before approval and by
the steps, never read as the default. On `resume` the step rewrites an item's missing run-summary block from
status.json. status.json keeps the result under each item as `guard_scan`
(`mode`, `required`, `range`, `outcome`, `packs`, `commits`, `plugin_version`, `index_sha256`, `data_sha256`, `counts`,
`findings`, `fixture_markers`, `not_scanned`, and `reason` and `unscanned_blocks` where they apply). Limits: the scan's data files are hashed before and after a run, which
shows a change during the run and not a plugin copy that was already altered; the pattern checks are best-effort, so
an agent can still commit a secret shape they do not match.

### Others

| Script | Does |
| --- | --- |
| `close_review.py check <spec-folder> --head <sha>` | Name each blocking row of the close-time security review still open for that commit (exit 1 when one is, or no review is recorded for it). The ship skill runs it; no gate rule refuses on an open row yet |
| `loop_features.py split add [--name <n>] [--single]`, `add --name <feature> [--split <s>]`, `list [--open] [--split <s>] [--json]`, `show <name>`, `move <name> --to <s>`, `drop <name>`, `recover`, `ship <split>` | Layout 2: create a split, reserve and list its features, move or drop one that has not run, finish crash leftovers; `ship` (a person's step) records that the split's final pull request merged |
| `verify_record.py stamp \| seal \| check <spec-folder>` (folder mode: `stamp-folder`, `check-folder` with `--folder`) | What the verify stage runs: `stamp` prints the header line for the commit, spec and tests lock; `seal` binds the verifier's results table into that line, so a later row edit is refused; `check` is the one record check (add `--merge` to require every pass) |
| `verify_record.py ci --specs <checkout> --production <clone> --head <sha> (--spec-folder <f> \| --branch loop/<feature> --production-key <key>)` | Judge a verify record from two plain checkouts, for a CI job you write yourself. Nothing runs it for you |
| `guardrails/setup_guardrails.py [--strict] [--dry-run]` | Arm the recommended Chock set at the repo level; run once, by a person. In this repo's root, not in the installed plugin |
| `tools/build_packaging.py [--check] [--base <ref>] [--build antigravity \| goose --out <folder>]` | Regenerate or check the other agents' manifests; build a folder for Antigravity or Goose |

## Settings

The project's settings file is `engineering-loop.md` in its folder in the specs repo. Lines a person sets include
`Merge policy` (`pr-only` by default), `Sensitive paths`, `Budget per run` (setup's first run writes 80 agent runs and a cap of 5000000 tokens; edit the line to change either, `none` for no limit)
and `Models` (`unset` until the person names a model for each of four groups). The steps' budget, time limit, stall limit, stop rule and
permission mode (`strict` or `auto`) and guard scan mode come from the approved `preflight.md` instead. Every setting is described in
the plugin README under "Settings" and "Project steps".

## Your repository's rules

In Claude Code the plugin reads simple written rules from the committed README, CONTRIBUTING, AGENTS.md and CLAUDE.md:
commit sign-off, a file or folder not to edit, no push or force push to a branch, and no new package. A commit without
the sign-off is refused; for the others you are asked first. At the end it tells you what it saw. It reads whole, plain
sentences only and says nothing when unsure.

## Tests

```
python3 -m unittest discover -s tests
python3 tools/build_packaging.py --check --base origin/main
```
