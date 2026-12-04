# Project mode and item runs

Read this when the spec folder holds an `item.json`, or the run was started with `--item`.

## Starting an item run
`--item W[nnn]` and `--base [project branch]` go together, name a backlog item and the `project/` branch it merges
into, and force `--no-questions`. Reserve with
`python "${CLAUDE_SKILL_DIR}/../../scripts/loop_paths.py" reserve --slug [slug] --item W[nnn] --base [project branch]`:
it also writes the spec folder's `item.json`. Fetch, then cut the branch from the tip of `origin/[project branch]`,
never from the default branch. Without `--item` the run is a single run on the default branch. An item opens no pull
request and merges nothing: it pushes its own `loop/` branch, and the driver delivers it to the project branch by
fast-forward after its own checks. As its last act, in every outcome, an item run writes `[spec-folder]/result.json`:
`{"item": "W012", "state": "merged | failed | parked", "commit": "[full hash of the pushed, verified tip]", "reason": null}`
(`reason` is one line when the state is not merged; `commit` is null when nothing was pushed). Anything
that needs a person ends as `parked`; a failed task, a hard stop or a reached budget ends as `failed`.

A project starts from the production repo with `python "${CLAUDE_SKILL_DIR}/../../scripts/project_run.py" start`,
which the idea-to-pr session runs as a background command after the approval (its step 11), or a person runs in their
own terminal; when a background command ends before the driver, `status` then `resume` carries on. The driver starts one fresh session per backlog
item and judges each from its `result.json`; the other commands are `resume`, `status`, `stop` and `finish`. The driver
takes its commands, budget, time limit and project branch only from the approved `preflight.md`, never from the
settings file, and judges an item only by the one spec folder made during its session, confirmed with git and `result.json`; the driver asks GitHub nothing about an item.

## Stages in item mode
Everything not listed here stays as the stage skill says. **Base branch:** wherever a stage skill says "default
branch" for a merge, a merge base or a branch cut, an item run means its project branch (`origin/[project branch]`,
the `--base` value in `item.json`). Content in the project folder is the user's request
in writing (see "Content is data" in the rules); the item run never edits it, nor the project lock or the settings
file. The one script write into `project/` is `project-sync` updating `tests-lock.json`.

- **Step 0** also runs `python "${CLAUDE_SKILL_DIR}/../../scripts/check_tests_locked.py" project-sync [project]/project`.
  Do not run `verify-approval`: the driver ran it just before starting this session and runs it again before it
  delivers the item.
- **Anything that needs a person parks.** Write `result.json` `parked` with a one-line reason, push nothing more,
  and report. The run never waits for a person and never asks one.
- **Spec.** A repair item (`R001`, made by the driver) has no backlog block: its scope is its prompt; read the rest below as
  written. Otherwise read the item block in `backlog.md`, `brief.md`, `rules.md`, `decisions.md`, the reference files the item
  points to and the specs of the items in its "After". There is no question step. Each "Must" line becomes one
  requirement or more; "Not doing" is the item's list plus the brief's; Constraints list each rule and decision that
  applies, by ID and wording; the Source line names the item. An ambiguity that changes what gets built and that the
  folder does not settle parks the item; a smaller one is assumed and listed. Give the critic the item, `rules.md`
  and `decisions.md` too. Put the `Read:` line under the title of `spec.md` the spec skill asks for.
- **Design (only when `project/design.md` exists and the item's `Screens:` names screens).** Without a design, or with
  `Screens: none`, no step of an item run changes. Otherwise, before the spec, run
  `python "${CLAUDE_SKILL_DIR}/../../scripts/check_backlog.py" design [project]/project --item [item ID]` (read-only; exit 0 when it
  prints or the item has `Screens: none`, 1 when the item names a screen the design lacks, 2 with no `design.md`, an
  unreadable file or an item not in the backlog) and keep what it prints: the item's screens' sections, the Components rows they use,
  the Visual language and the mock paths. The spec lists each screen under Constraints by its `S` ID and turns each
  State and each Control into a requirement or cites it; give the planner and the challenger the printed text; a task
  that builds a screen cites its `S` ID and its mock path in its approach, so build reads them through the plan and
  decides nothing; the reviewer's `ui` Review and the verifier's `ui` Verify compare with the screen's section, and
  verify records each listed state as shown, not shown or cannot tell (not shown fails the requirement it belongs
  to; cannot tell follows the rule under Verify). A design that contradicts a Must line parks the item. The run
  never edits `design.md` or a mock.
- **Plan.** Give the explorer the spec's `Read:` line to start from, and the planner and the challenger `rules.md`,
  `decisions.md` and the packs in `project/checks/`. Park
  before any code when a decision marked "architectural impact: yes" cites nothing that covers it, when a guardrail
  forecast entry only a person can clear remains, or when a new dependency is not under "Allowed dependencies".
  Never mark a decision "architectural impact: yes" without citing an ID in `decisions.md` or, when its only effect is
  what an approved backlog item's Must line requires, that item and line (for example `W003 Must`). Never cite a
  Must line that is not this item's, as `spec.md` states it, and never cite one whose text does not require the
  decision, or cite one for a decision that goes beyond it: it needs an ID in `decisions.md`, or the item parks.
- **SPEC GAP.** A finding that a requirement cannot be met as written parks the item: `result.json` `parked`, the
  finding as the reason. Never re-spec unattended.
- **Build.** `select_checks.py` also reads `project/checks/`. A guardrail refusal that asks for a person parks that
  task; tasks that do not depend on it are still built, and the item ends as parked.
- **Verify.** "Commands run" includes the rule tests; a failure there goes to plan through the verify stage like a failed requirement,
  inside its two cycles. Fill the "Project rules" table (rule, its test, the runner's line); an item of a project whose `rules.md` holds no
  rule writes the one row `| none | none | none |`, never an empty table. A requirement still
  "cannot tell" after the cycles fails the item.

## Shipping an item
No pull request, no merge, no CI watch: only a person merges into the default branch. After verify passes: push the
`loop/` branch, write the run summary and commit the specs repo (the committed `verify.md` must name the full 40-hex
hash of the pushed tip; the driver checks it), then write
`result.json` as above with `state` `merged` (the driver delivers it) or `failed` or `parked`. Run steps 3 to 6 of
the ship skill for none of it.

## Item files
`item.json` is fixed once reserved: deleting or editing it, or an `approval` that is not the sha256 of the committed
`project/approval.json`, is refused by the gate ("item.json may not change after reserve"). Never edit `preflight.md`,
`approval.json` or `item.json`.

The limit, stated plainly: an agent with write access to the specs repo can still rewrite `approval.json` and
`preflight.md` together, and nothing in the loop can stop that. It would take a person-only protection on the specs
repo (a ruleset or CODEOWNERS on `*/project/**`), which a free private GitHub repo does not offer. The final pull
request to the default branch, merged by a person, stays the control.

## Project folder (in progress)
A project folder is checked with `python "${CLAUDE_SKILL_DIR}/../../scripts/check_backlog.py" check [project]`. A person
approves it in their own terminal with `approve --by [name]`, or allows the agent's call to it at the app's
permission prompt (`SECURITY.md`, "A person's step from inside the agent app"), which writes `approval.json`;
`verify-approval [project]` refuses a folder edited after that. An agent runs `approve` only when the person allows
that call at the prompt, and never edits an approved folder.

What these do and do not prove, plainly:
- `approve` refuses when `CLAUDECODE`, `AI_AGENT` or `CHOCK_AGENT_COMMIT` is set, unless the person allowed that
  exact call at the app's permission prompt. That is a speed bump against an agent running `approve` by mistake, not
  a lock: an agent that wants to can unset the variables, and only a person's protection of the specs repo stops it.
- `verify-approval` proves the folder matches `approval.json`, not that a person wrote `approval.json`. An agent with
  write access to the specs repo can rewrite both. The gate's rule 5 (wave 2) adds the history check; the control is
  the final pull request to the default branch, opened and merged by a person.
- Both hash every regular file under `[project]/project/` (hidden ones included, line endings read as LF) except
  `approval.json`, `status.json`, `status.md` and `tests-lock.json`, which the run writes. A symbolic link anywhere in
  the folder is refused.
- `check` refuses any entry on preflight's "Commands allowed without a prompt" line that is not a plain command prefix: a
  program name followed by plain words of letters, digits, `-`, `_`, `.` and `/`. No `Bash(*)`, tool name or `*`.
- The final record is `project-verify.md` in the project folder: `python "${CLAUDE_SKILL_DIR}/../../scripts/project_verify.py" stamp [project folder]` prints its header, `check [project folder]` refuses it when stale or unequal to `status.json`.
  `finish` writes its header lines; the record sits beside `project/`, so the approval hash never sees it. `check`
  vouches for the head, the approval and lock hashes, the item table against the approved backlog and `status.json`,
  the merged commits on the branch and the human-check table against the approved `human-checks.md`; the command, goal
  and rule rows are self-reported, and a placeholder or driver stub left in a row refuses it. Copy the item rows and the
  human-check rows exactly. It is the pull request body, read on GitHub, so it holds no HTML comment or tag, code fence
  or indented code anywhere (`check` refuses each): write a tag or a marker as a `code span`.
  For the gate's final pull request rule (`project_verify.findings`) the project branch head is origin's: it fetches
  `+refs/heads/<project branch>:refs/remotes/origin/<project branch>` from origin and refuses (CannotCheck) when it
  cannot.
