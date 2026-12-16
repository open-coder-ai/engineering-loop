# Open Coder Engineering Loop

<p><img src="docs/assets/hero.png" alt="Open Coder Engineering Loop: from idea to one governed pull request. Agents build, scripts check, you merge. You approve the plan once; a lead agent runs each item of the plan in its own fresh session, and a script checks every item before it merges; you open and merge one pull request. The path of a project, left to right: idea, intake, you approve, run each item, verify, final pull request, you merge; your steps are three: approve the folder, lift a park, open and merge the pull request. Beside it a dotted ring with five numbered nodes shows what one run does for one item of the plan, each in its own fresh session, until the plan is done: 1 checks, 2 item session, 3 merge check, 4 guard scan, 5 deliver." width="100%"></p>

**From idea to one governed pull request: agents build on one branch under enforced guardrails, and a person merges.**

Open Coder Engineering Loop is a plugin for a coding agent. You give it an idea or your own documents and approve the
plan it writes once; a lead agent in your session then runs each backlog item in its own fresh session, and scripts
check every item before it joins one project branch. You review and merge one pull request.

## Quick start

You need `git`, the GitHub CLI signed in (`gh auth login`) and Python 3.9 or later. Which agents get the gate's
pre-action hook, and what checks the others: [Getting started](docs/getting-started.md#which-agents-get-a-hook).

**1. Install, in Claude Code (two lines):**

    /plugin marketplace add open-coder-ai/engineering-loop
    /plugin install engineering-loop@engineering-loop

**2. Start, in the folder of your project (or an empty one):**

    /engineering-loop:idea-to-pr add CSV export to the reports page

To try the loop first without touching any repo of yours, run `/engineering-loop:dry-run` instead.

**3. Answer one message of questions.** The first start sets itself up. Before it makes anything it checks the machine
and asks, in one message: where the specs go (a private GitHub repo `<project>-specs` made with `gh` is the recommended
answer), whether to make the project's own private GitHub repo from the folder (recommended when `gh` is signed in; a
folder that already has an `origin` keeps it), the model of each of the four groups (explore, write, review, lead:
mandatory, never assumed), the budget (default 80 agent runs), Chock guardrails, the git hooks (recommended) and,
for a folder that is not a git repository, `git init` (the `--git-init` flag below; leave it out for a repository). Your session then runs one command, all or nothing: if a step
fails it removes what it made and says what to do.

    python3 <plugin-folder>/scripts/onboard.py run --model-explore <model> --model-write <model> --model-review <model> --model-lead <model> --remote github --project-remote github --git-init --git-hooks yes

It makes the project's private GitHub repo (first commit, push), the specs repo and its clone beside the project, the
settings file and the hooks. The remote is in the form the loop's own git can read (https, else ssh); the last line says
which. To see what a machine needs before anything is made, run its checks (each line is a pass or the one fix):

    python3 <plugin-folder>/scripts/onboard.py doctor

`<plugin-folder>` is where Claude Code installed the plugin; the session fills it in for you.

**4. What you are asked, and when.** You are asked at the start only: the setup message above, then the intake's
questions about the requirements, the design (when there are screens) and the stack, and then your approval of the
folder. After that nothing waits for you except an Allow prompt, a merge, or a hard stop. A question with a recommendation
is not asked after the spec: the run takes the recommendation and lists it in the pull request body under "Assumed while
you were away", for you to read at merge. A decision the spec already states is never asked again. When the fix rounds of
a stage end with blocking findings left, the run does one more round, then goes on and lists each as open in the pull
request body; a blocking security finding stays a stop.

**5. What each Allow prompt means.** Seven steps are yours alone. The app shows each as an Allow or Deny prompt in the
same session, naming exactly what it does; no agent can do one without your Allow, and in a session with no person
(`claude -p`) they are refused. You never type a command in a terminal for them.

| The prompt names | Allow means | Deny means |
| --- | --- | --- |
| `check_backlog.py approve` | You approved the split folder and the features you read; the hash of every file is recorded, and an edit needs a new approval | Nothing is approved |
| `git push origin <default branch>` (the first push, before any split is approved) | The commits the intake drafted (the CI workflow, the test folders, one passing test) go to the project's default branch; the prompt lists the commits and files | Nothing is pushed |
| `loop_gate.py accept-config` | The repo's protected git settings (`core.hooksPath`, `core.fsmonitor` and the like) are recorded as they are now | The change stays refused |
| `preflight_accept.py accept-check` | One named failed preflight check is accepted for this approval, with your name and reason; every other fail still stops the start | The start stops at the fail |
| `project_run.py unpark` | A feature parked on a change to its locked tests is released with the tests lock as committed | It stays parked |
| `close_review.py accept-finding` | One open blocking finding of the close-time security review is accepted at this head | The close stays refused |
| `loop_features.py ship` | You record that the final pull request merged, so the split takes no more runs | The split stays open |

The last step is not a prompt: you open and merge the one pull request (`gh pr create` as printed). Only a person merges.
A few more exist only for a fault or an amendment (`accept`, `amend`, `clear-session`, `resume --lift-stop`,
`resume --approval`, `reopen`); [Reference](docs/reference.md) lists each.

**6. Windows.** Use WSL: its live runs are the ones recorded on Windows machines (see [docs/runs.json](docs/runs.json)). In
PowerShell run `wsl --install` once, then `wsl`, and do the steps above inside it: install Claude Code, `git` and `gh`
there as on any Linux and sign `gh` in. Native Windows is not supported yet: the setup command runs its
platform check first and, where this system cannot run the loop, stops before anything is made and names WSL; where it
passes, setup runs, but the Windows test suite and strict mode are not green yet (see [Compatibility](docs/compatibility.md)).

**Status: pre-release.** Every change to the plugin raises its version (`plugins/engineering-loop/.claude-plugin/plugin.json`). The plugin installs from `main`.
One tag exists, `driver-baseline-2026-12-04`: the last version before the lead agent took over from the driver's own
loop. No release will be made until the first real project has run on the agent-led loop.

Its test suite runs on Linux. Its live runs with Claude Code (17, listed in [docs/runs.json](docs/runs.json)) were witnessed on Windows, on WSL Ubuntu and on Linux, but the
Windows test suite and strict mode are not green, so Windows is not supported yet (see
[Compatibility](docs/compatibility.md)). macOS is untested, and ten other agents are packaged but not tested.

It is for developers who already use a coding agent and want it to take a feature or a small project to a pull request
they review and merge themselves. Its limits are listed in [SECURITY.md](SECURITY.md) and
[`gate-layers.md`](plugins/engineering-loop/skills/rules/gate-layers.md).

<p><img src="docs/assets/overview.png" alt="From an idea to one pull request: the stages in order, and every loop with its limit. You give an idea or your own documents. Intake runs with you in your own session: requirements (the brief), then the design when the product has screens (screens, flows and mocks you open in a browser), then the stack and where it runs, then the rules, the feature files (layout 1: the backlog) and the preflight; a challenger attacks the folder, with at most 2 fix rounds. You approve at the app's permission prompt when your session runs the approval (or in your own terminal); the folder is hashed and an edit needs a new approval. Preflight runs, then a lead agent in your session leads the project: it decides which item runs next (in layout 1 one at a time; in a split, ready features may run beside each other), reads each exit and talks to you, and the gate refuses it moving the project branch itself. It stops and waits for you on a reached budget, several failed or parked items in a row, a red project branch after a repair item, or your stop. For each item it calls a step script, project_step.py run, which checks first, starts the item's own fresh session, judges it from git and alone merges it. Each item then runs unattended: spec (critic, at most 2 rounds), plan (challenger, at most 2 rounds), build task by task (at most 3 rounds each task) and verify (a fail goes back to plan, then build; at most 2 verify cycles). An item can end parked or failed; you lift a tests-lock park at the prompt, and the others go on. The run step's guard scan and merge check follow, then it delivers the item by fast-forward onto the project branch, and its exit goes back to the lead agent. With no item left a final record is written and a person opens one pull request; only a person merges it. Your steps are three: approve the folder, lift a park, and open and merge the one pull request; the gate refuses a push to the default branch, so a person's merge is the way in. Each box carries a round badge for who does the work: a person icon for a human, a robot-head icon for an agent (a model session) or a terminal-prompt icon for a script (no model), as the legend names; the intake steps carry a human and an agent badge, the lead agent an agent badge, the run step a script badge, and the stop, parked, pull request and merge boxes the human badge." width="100%"></p>

The table follows the figure, box by box. Rows 1 to 9 run in your own session (rows 7 and 8 are scripts that session
runs for you, and row 9 is the lead agent running the run step), and rows 10 to 13 run in one fresh session per item that the run step starts.

| # | Box in the figure | Who does it | Command | Agents started, in order | Output |
| --- | --- | --- | --- | --- | --- |
| 1 | You | human | `/engineering-loop:idea-to-pr [idea or documents]` | none | your idea or documents; a Spec Kit, OpenSpec or BMAD source can be drafted into the folder by the `import-spec` skill (experimental) |
| 2 | Requirements | human and agent | same session | none | `brief.md`: goals, users, what is not done; feasibility tests in `preflight.md` |
| 3 | Design, only when the product has screens | human and agent | same session | none | `design.md` and one static mock per screen in `design/`, which you open in a browser |
| 4 | Stack and where it runs | human and agent | same session | none | `decisions.md`, each choice with its reason, and its `## Runs on` section |
| 5 | Rules, features or backlog, preflight | human and agent | same session; `check_backlog.py check` | explorer agent, first, for a repo that has code | in the split folder of the specs repo: `brief.md`, `rules.md`, `decisions.md`, `human-checks.md`, `preflight.md`, one `feature.md` per feature, and `contracts.md` only when features share a data entity or an interface (`skills/rules/templates/project-contracts.md`) |
| 6 | Challenger attacks the folder | agent | same session | backlog challenger agent, plus the design reviewer agent when there are screens and the runs-on reviewer agent when `decisions.md` has a `## Runs on` section; at most 2 fix rounds; none writes anything | `.intake/[split]/findings-backlog.md` (and `findings-design.md`, `findings-runs-on.md`) |
| 7 | Approved folder | human and script | `check_backlog.py approve [project]/[split] --features [a,b] --by [name]`: your session runs it and you approve at the app's permission prompt (Allow is your approval, Deny stops it), or you run it in your own terminal; then `check_backlog.py verify-approval` | none | `approval.json` for the split and one for each feature you name: a hash of every file; an edit needs a new approval |
| 8 | Preflight | script | `preflight.py check [project]`; `project_step.py` runs it again at `start`, `resume` and `finish` | the probe agent (check 11): one headless session in a throwaway clone, asked to run a command the gate refuses, paid and counted like an item session ([budget](plugins/engineering-loop/README.md#project-steps-project_steppy)); skipped at `finish` and when no agent tool is on PATH | one `pass`, `fail` or `skipped` line per check |
| 9 | Lead agent and run step | agent and script | the `project-lead` skill, in your session: `project_step.py start --split [split]`, `tip`, then `run --feature [feature]` as a background command, and `resume` after a stop or a crash (a project folder from before splits has items `W[nnn]` and `run --item`). A park on a tests lock is lifted by `project_run.py unpark`, which you approve at the prompt | one fresh session per item; one repair session when the project branch is red | each item judged from git: on a fresh checkout, the gate's merge check, the guard scan and the suite; `status.json`; the lead stops on the budget, a run of failed or parked items, a red branch after a repair, or your stop |
| 10 | Spec | agent | `/engineering-loop:run --feature [feature] --base [project branch] --no-questions`, started by the run step (`--item W[nnn]` for a folder from before splits) | spec critic agent; at most 2 fix rounds | `spec.md` |
| 11 | Plan | agent | same item session; `check_coverage.py` | explorer agent (skipped for quick work), planner agent, plan reviewer agent, plan challenger agent; at most 2 fix rounds | `plan.md` |
| 12 | Build, task by task | agent | same item session; `check_task.py` after each task, the gate before each commit | small task: builder agent (tests, then code), then reviewer agent. Full task: test author agent, implementer agent, then reviewer agent. The security reviewer agent runs at the same time as the reviewer agent, in its own session, when the security or dependencies area is touched. At most 3 fix rounds per task. With two or more tasks, a reviewer agent on the whole branch at the end | one commit per task |
| 13 | Verify | agent | same item session; `verify_checkout.py`, then `verify_record.py seal` and `check` | verifier agent, fresh each cycle; a fail goes back to plan, then build; at most 2 verify cycles | `verify.md`; then the item's ship step pushes the branch and writes `result.json` for the run step |
| 14 | Project branch | no badge: the run step pushes | none | none | each item by fast-forward, no pull request |
| 15 | Final record | script | `project_step.py finish`, which the lead runs when no item is left | none | `project-verify.md`, each merged commit checked against git, with the packages the items added and the lint, formatter, type-check, coverage or test-runner settings they changed listed as facts for the person who merges; a sub-agent's finish report names the record check and the pull request command |
| 16 | One pull request | human | `gh pr create` as printed, which you run; the gate refuses it without a current record | none | one pull request into the default branch |
| 17 | Default branch | human | you merge | none | the default branch; the gate refuses a push to it, and the repo's own branch protection applies where you set it |

What the figure does not draw:

| Step | Command | Agents started | Output |
| --- | --- | --- | --- |
| Setup (once per repo) | `/engineering-loop:setup` | none | where the specs go, the settings file, guardrails found or offered once |
| A direct run, with no intake | `/engineering-loop:run [idea or #issue]`; each stage also runs on its own (`/engineering-loop:spec`, `plan`, `build`, `verify`) | the agents of rows 10 to 13 | one feature through spec, plan, build and verify, then ship |
| Ship, for a direct run | `/engineering-loop:ship` | implementer agent for CI fixes, then a fresh verifier agent; the close security reviewer agent once, after the last push | an open, verified pull request, with the close review's findings listed in its body; a person merges it (see "Merge policy" in the plugin README) |
| Retro | `/engineering-loop:retro` | none | findings per agent across recent runs |
| A folder with no git (folder mode, best-effort) | `/engineering-loop:setup` offers it for a folder that is not a git repository (git init is its recommended answer) and asks which folder holds the loop's state files and runs `loop_paths.py set --folder [folder] --specs-folder [specs folder]` (the flag is required); then each script's folder form | the same agents | the scripts find a change when a snapshot is compared, and refuse no change to your own files when it is written (in the `--specs-folder` it names, the session hook does refuse a write to the loop's own state files there and a delete of the folder holding them, as in git mode; every guard that needs git is absent); ship writes a handoff folder for a person to read and apply. Setup only records the choice and stops: the specs repo, the settings file and the git hooks are not set up for a plain folder yet. The scripted project driver has a folder form too: see [Folder mode: what is and is not guarded](#folder-mode-what-is-and-is-not-guarded) |
| Dry run | `/engineering-loop:dry-run` | the same agents, on a built-in use case | a pass or fail report; nothing pushed to a git host, no pull request |

See [Architecture](docs/architecture.md) for each stage in detail.

### Folder mode: what is and is not guarded

Folder mode runs the stages on a plain production folder and a plain specs folder, with no git. The scripted project driver (`project_run.py`) has folder forms of its steps, and the hand-run stage skills (spec, plan, build, verify, ship) carry their own folder-mode paragraphs. Each folder-mode cell below was checked against the code at fc8de57, and folder mode has only been run in the tests, never in a real client. The word for it is "staging copy".

| Guard | Git mode | Folder mode |
| --- | --- | --- |
| Changes outside the loop | A commit no driver delivered parks the item (`project_run.foreign_since`) | **Found at the next check.** A hand edit to the staging copy is recorded in `status.json` `outside`, parks the next delivery, and stops `finish` ("staging was changed outside the driver"). `project_run.py accept` takes it in. A change made and undone between two checks is not seen (`project_run_outside.record_outside`). |
| The record of what the loop did | git's own commit history | **Kept** in a snapshot log that whoever can write the folder may be able to rewrite. It proves nothing unless the person keeps the anchor the loop prints (`folder_backend.py head`). `loop_paths.py folder-check` with no `--anchor` exits 2, and a wrong anchor is refused (`loop_paths.check_folder`). |
| The driver's own history entries | Told apart from other commits by the ranges the driver recorded (`project_run.foreign_since`) | **Found at the next check** for an entry with another label, when a catch-up is claimed (`project_run_outside.foreign_since`). A person who writes an entry by hand with the driver's label is not caught. |
| Where each feature started | The item's base commit is recorded in `status.json` | **Found at the next check**, and only against the anchor: a catch-up looks for chain entries after the base in `status.json`. A log rewritten with its base edited to match is seen only by `folder-check` with the anchor. |
| What was delivered | The item's commits, with their authors and history | **Kept** as a snapshot the loop took at delivery (label `delivery`). It has no author, no per-commit history and no per-commit scan. |
| Locked tests | The lock is committed and checked against git history | **Found at the next check** by file content: each snapshot's copy of the lock is read and every locked file is compared with its hash (`check_tests_locked_snapshot.folder_history`). A lock written by hand and snapshotted with the label "tests lock" passes. |
| Two features changing the same file | A delivery onto a branch that moved parks the item ("project branch moved") | **Found at the next check.** The second delivery finds a path both sides changed and parks (`project_folder.apply`, result "moved"). Its catch-up starts from the staging copy with its earlier work laid over it, except files both changed, which it redoes (`project_run_folder.catch_up_copy`). |
| Pull requests, merge rules, `auto` merges | A pull request, merged by a person; `Item merges: auto` is accepted | **Not available.** `Item merges: auto` is refused at preflight (`folder_context.check_merges`). |
| CI | The repo's CI checks the pull request | **Not available.** The loop runs the test commands itself on a copy of the tree, and the record says "Local run, not CI" (`project_verify_folder.LOCAL_RUN`). |
| Who changed what | The commit author, in git's log | **Not available.** A snapshot's log entry holds its number, files, label and time, not an author (`folder_backend.do_snapshot`). |
| Guard scan of commits | The guard scan runs on each item's tip before its merge (`project_run.py`) | **Not available** as a scan of each delivery. `ship` scrubs the handoff diff for secret-named files and secret-shaped added values (`ship_folder.scrub`). The gate's folder check (`gate_snapshot.check_snapshot`) reads file types and unreadable files, never bytes. |
| Off-machine copy | The git remote | **Not available.** The snapshot store stays in the state folder that `loop_paths.py set --folder` prints. |
| Final delivery | A pull request a person merges | **Not available** as a pull request. Each delivery swaps the staging copy for the new tree (`project_folder.delivery_snapshot`). `ship` writes a handoff folder under the specs folder (`ship_folder.write`) for a person to read and apply by hand. |
| Budget, time, stop file, approvals, plugin pin | The driver's checks before each item | **Same as git mode** for sessions the driver starts (`project_step_claim.claimed`; `project_run_folder.deliver` checks the plugin). |
| Approvals | The approval's file hashes, checked before each item | **Kept.** The hash check stays (`check_backlog.py verify-approval`), but anyone who can write the specs folder can rewrite an approval and its files together. |

## Guardrails

<p><img src="docs/assets/guardrails.png" alt="Where the loop's guardrails connect, and what each one protects. An agent's calls, the lead's in your session or an item's in its own fresh session (Bash, PowerShell, Write, Edit, MultiEdit and NotebookEdit, with every path they carry), pass a pre-tool hook that, when python runs the gate, fails closed on every branch of a known production repo and refuses a PowerShell call unread there (with no python, only a loop branch refuses), then the gate, which refuses changed locked tests, code without a spec, loop files in your repo, secret-named files, writes to the loop's state files, a project branch moved by an agent's call, a push to the default branch, a force push or delete, a pull request for a project item, a pull request or merge with no current record, git --no-verify, gh pr review --approve, and a changed approval hash; an allowed call runs, a refused one returns to the agent with the reason. The run step, project_step.py run, checks, launches and merges one item, and sets the item session's permission mode and limits, which Claude Code enforces: in auto mode (recommended) a classifier decides and the gate still applies; in strict mode (experimental) a call no allow rule covers is denied (the session's list adds to the person's own Claude Code allow rules, which still apply). The run step itself checks the approval hash, the tests lock, a hash record of the status files (a change between steps stops the project), a merge check on a fresh checkout, a guard scan of every commit (report mode records findings; enforce mode parks the item on a blocker or a scan that did not run) and the final gate. Your steps are three: you approve at the permission prompt, lift a tests-lock park at the prompt, and open and merge the final pull request; you also accept a status change and see fixture markers. Each run step check protects one thing: the approved plan, the tests, the loop's records, the project branch (verified items only, moved by the run step only), secrets and the supply chain, the default branch, and dashed connectors show what the gate guards. Documented limits include a tool the hook matcher does not name, a command built at run time, 8.3 short names and secrets that are split or encoded." width="100%"></p>

The checks that must hold when an agent is wrong are scripts and hashes, not instructions to the model: the gate refuses a wrong call before it runs, and the run step checks every item from outside its session. Checks of format (a plan's tasks, a backlog's sizes, a findings file's wording) are read by reviewer agents, and no code refuses on what they find. The gate judges Bash, Write, Edit, MultiEdit and NotebookEdit calls and every path key a file-tool call carries, and, when python runs the gate, refuses a PowerShell call unread on every branch of a production repo the loop knows and in a dry run (elsewhere it lets one through; with no python, the hook refuses only on a loop branch); what it does not see is listed in [SECURITY.md](SECURITY.md).

That is the engineering loop's project mode. You describe an idea, or bring your own documents, and the loop writes a
split folder: a brief, rules, decisions, human checks, a preflight and one feature file for each feature. You read it and approve it once, at the app's permission
prompt when your session runs the approval (or in your own terminal); the approval records a hash of every file, so an
edit afterwards needs a new approval. Your session then leads the project (`/engineering-loop:project-lead`): a lead
agent that decides which item runs next and calls `project_step.py run --feature` (layout 1: `run --item`) for it, a script that checks the
item, starts its own fresh agent session, checks the result and alone delivers it to a project branch. The gate refuses the other ways of moving that branch that it can read; what it cannot read is listed in
[SECURITY.md](SECURITY.md). It stops at one pull request to your default branch, and only a person merges it.

Your steps are three: approve the folder at the prompt, lift a park on an item's tests lock at the prompt, and open and
merge that pull request. Four more exist only for a fault or an amendment, as the `project-lead` skill says: lifting a stop you made
(`project_run.py resume --lift-stop`), opening an amendment of the approved split (`project_run.py amend`, or `amend --cancel` to abandon it), re-pinning
the amended approval (`project_run.py resume --approval HASH`, the HASH printed by `approve`) and clearing the launch of a killed run
(`project_run.py clear-session`).

 A new project first needs a one-time setup by you,
before the backlog is written so that you approve the folder once: the production repo on its remote with the default
branch pushed, the specs repo with a remote it can push to, a CI workflow that runs on pull requests into the default
branch (the session reads the workflow files and tells you; `preflight.py` asks GitHub about required checks), and the preflight's commands passing on the default branch. The session checks each with `preflight.py repo`;
for a new repository it drafts that bootstrap (the workflow, the test folders, one passing test) and you commit and
push it.

"Governed" means the loop's own gate refuses a commit, pull request or merge that it reads and that breaks one of five rules (tests
locked, no loop files in your repo, no code without a spec, verified before merge, no secret-named files), and the
run step checks each item against git, the verify record, the approval and the locked tests before it accepts it. The
gate is a guard against mistakes, not a boundary, and today it is wired for Claude Code only; the limits are in the
docs. For a single feature there is a smaller form: `/engineering-loop:run` takes an idea or an issue through
**spec → plan → build → verify → ship** to a verified pull request that a person merges.

The loop is the lifecycle; tools plug into it. [Chock](https://github.com/open-coder-ai/chock) is the first: it
supplies the guardrails that every stage runs under.

This repo is the plugin and its own marketplace, for every supported agent: Claude Code (built and validated), and
ten more (Cursor, Copilot, Codex, Devin, Factory Droid, Kimi Code, OpenHands, Grok, Goose and Antigravity:
packaged, not yet tested; see the plugin README). Nothing to pip-install for the loop itself: it is skills and agent
definitions.

Try it first, without touching any repo of yours: `/engineering-loop:dry-run` runs the whole loop on a built-in
use case in a local sandbox, pushes nothing to a git host and opens no pull request.

For a single feature, with no intake, in any project:

    /engineering-loop:setup                      once per repo; asks where the specs go
    /engineering-loop:run add CSV export to the reports page
    /engineering-loop:run #42

| Path | What it is |
| --- | --- |
| `plugins/engineering-loop/` | the plugin: one skill per stage (setup, run, spec, plan, build, verify, ship, retro, rules), plus `idea-to-pr` (a project from an idea), `import-spec` (experimental: a draft project from a Spec Kit, OpenSpec or BMAD spec), `project-lead` (the lead agent that runs an approved project) and `dry-run` (the whole loop in a local sandbox), each stage holding its own agents |
| `plugins/engineering-loop/scripts/` | the check scripts the stages run (Python, standard library only) |
| `plugins/engineering-loop/skills/rules/checks/` | the check packs: one file of checks per area a change can touch |
| `tests/` | unit tests for the scripts and the manifests: `python3 -m unittest discover -s tests` |
| `.claude-plugin/`, `.cursor-plugin/`, `.factory-plugin/` | the marketplace files (Copilot and Codex read the Claude one) |
| `docs/assets/` | the five pictures: the hero and the overview and the guardrails above, and the project flow and one run of the loop in `docs/architecture.md`: their text (`hero.json`, `overview.json`, `guardrails.json`, `project-loop.json`, `engineering-loop.json`), the script that draws them all (`engineering-loop.mjs`) and the images (`.png`) |
| `tools/build_packaging.py` | generates the other agents' manifests from the Claude Code one (`--check` in CI), and builds the folder for Antigravity or Goose (`--build`, never with `--check`). A rebuild removes only the folders it copies, under the absolute path made from `--out`, clearing read-only bits as it goes |
| `tools/skill_eval.py` | tests what an agent does with a skill, run once without the skill and once with it, graded on the state the run leaves; `check` and `run --dry` start no model (`run --dry` with no `--scenario` prints the 45 sessions of the rule arms: the gate only, the gate with the Never lines, the gate with the raw JSON); the paid arms (`run --confirm-paid`) are the owner's command, so no result is claimed here. See [`docs/SKILL_EVALS.md`](docs/SKILL_EVALS.md) |
| `guardrails/setup_guardrails.py` | adds the recommended Chock policies to a repo; a person runs it once (Python, any OS) |
| `guardrails/recommended.md` | the policy set and why |
| `docs/chock-integration.md` | how the loop and Chock fit together |
| `docs/STANDARDS.md` | the standards and design patterns the loop uses today, plans to use, and does not use |

Nothing of the loop is written into the repo being built. Specs, plans, verify records, run summaries and settings
go to a separate specs repo that you point the loop at; the production repo gets code and tests through a pull
request, and the gate refuses loop files in it.

The checks each agent applies are chosen by what a change touches (api, ui, data, security, infra, dependencies,
ai, docs), not by a role given to the agent; see "Check packs" in the plugin README.

See `plugins/engineering-loop/README.md` for how the loop works.

Linux is supported; macOS is untested; Windows is not supported yet, because its test suite and strict mode are not
green there (see [Compatibility](docs/compatibility.md)).

## Two ways to start

`/engineering-loop:run` takes one idea or issue to a verified pull request with no intake. `/engineering-loop:idea-to-pr`
adds interactive intake, a hashed approval and the guard scan at merge; the table is in
[Getting started](docs/getting-started.md#two-ways-to-start).

## Supported agents

Packaged is not witnessed: a tool counts as witnessed only when someone ran a dry run on it and recorded the result.
Automated tests alone do not count. The table is generated from `tools/vendors.json`; to add a witness, run
`dry_run.py report` and paste its `witness:` line into an issue.

<!-- supported-agents:begin generated by tools/build_packaging.py from tools/vendors.json -->

| Agent | Last witnessed dry run | Record |
| --- | --- | --- |
| Claude Code | PASS on 2026-12-02, Claude Code 2.1.332, native Windows, desktop app, by owner (started by the owner from their own Claude Code desktop session; figures from the script's output) | run `driver-12` in [docs/runs.json](docs/runs.json) |
| Cursor | not witnessed | none |
| Codex | not witnessed | none |
| Devin | not witnessed | none |
| Antigravity | not witnessed | none |
| Factory Droid | not witnessed | none |
| Kimi Code | not witnessed | none |
| Goose | not witnessed | none |
| Gemini CLI | not witnessed | none |
| OpenCode | not witnessed | none |
| GitHub Copilot | not witnessed | none |

<!-- supported-agents:end -->

On 2026-12-13, three things were added for other agents: the gate as a pre-tool hook (seven agents), a reader for six
agents' session files in `run_trace.py summary --file`, and a headless command for Gemini CLI. Each is checked by unit
tests; none has run inside the agent it names, so none is witnessed. The per-agent detail is in
[Compatibility](docs/compatibility.md#other-agents-2026-12-13).

## Measured runs

<!-- measured-runs:begin generated by tools/build_packaging.py from docs/runs.json -->

28 live dry runs of the built-in `project-three-items` case are recorded in [docs/runs.json](docs/runs.json): 12 led by the driver (2026-11-24 to 2026-12-02) and 16 led by an agent (2026-12-04 to 2026-12-12). 8 of the 28 ended pass, 19 ended fail and 1 has no report ("unmeasured"). No average or median is printed: the runs' costs and wall clocks cover different sessions, which each entry's notes say. Each entry names the record it comes from; "unmeasured" means that record does not say.

<!-- measured-runs:end -->

## Documentation

[Getting started](docs/getting-started.md) · [Installation](docs/installation.md) · [Concepts](docs/concepts.md) ·
[Architecture](docs/architecture.md) · [Reference](docs/reference.md) · [Coming from another framework](docs/mapping.md) ·
[Compatibility](docs/compatibility.md) · [Roadmap](docs/roadmap.md) · [Decisions](docs/decisions.md) ·
[Index](docs/README.md)

## Project

[Contributing](CONTRIBUTING.md) · [Code of Conduct](CODE_OF_CONDUCT.md) · [Security](SECURITY.md) ·
[Support](SUPPORT.md) · [Governance](GOVERNANCE.md) · [Changelog](CHANGELOG.md) · [Citation](CITATION.cff) ·
[Conventions](CONVENTIONS.md) · [Agent instructions](AGENTS.md). Licensed under Apache-2.0 ([LICENSE](LICENSE)).
