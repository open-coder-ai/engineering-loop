# Project mode and item runs

Read this when the spec folder holds an `item.json`, or the run was started with `--feature` (layout 1: `--item`).

## Starting an item run
`--feature [feature]` and `--base [project branch]` go together, name the feature to run and the `project/[split]`
branch it merges into, and force `--no-questions`. The driver has already reserved the folder, written and
committed `[spec-folder]/item.json`, and cut `loop/[feature]` from `origin/[project branch]`; the run
gets a checkout of its own, which is this session's working folder. Never reserve, never run `loop_features.py add`, never create or switch a
branch, never cut from the default branch, and never touch another feature's folder or checkout: the gate refuses
it. Without `--feature` the run is a single run on the default branch. An item opens no pull
request and merges nothing: it pushes its own `loop/[feature]` branch, and the driver delivers it to the project branch by
fast-forward after its own checks. When the project branch moved while it ran, the driver merges it in itself when
git finds no conflict and its checks pass on the result (no session). On a conflict, or a red result, it parks the
feature and its next run is a **catch-up**: merge `origin/[project branch]` into `loop/[feature]`, resolve, run verify again, and
change nothing else. As its last act, in every outcome, an item run writes `[spec-folder]/result.json`:
`{"feature": "csv-export", "state": "merged | failed | parked", "commit": "[full hash of the pushed, verified tip]", "reason": null}`
(`reason` is one line when the state is not merged; `commit` is null when nothing was pushed). Anything
that needs a person ends as `parked`; a failed task, a hard stop or a reached budget ends as `failed`.

A split is started from the production repo by the project lead (its skill, through `project_step.py`), or with the
driver's own loop, `python "${CLAUDE_SKILL_DIR}/../../scripts/project_run.py" start` with `--split [split]`, which a
person runs in their own terminal; when a background command ends before the driver, `status` then `resume` carries
on. The driver starts one fresh session per feature and judges each from its `result.json`; the other commands are
`resume`, `status`, `stop`, `finish`, `accept`, `unpark`, `clear-session`, `amend` (and `amend --cancel`), `reopen` and `ship`, and `resume` also takes `--lift-stop` and `--approval HASH`; each takes `--split [split]`. A layout-1 folder (items `W00N`, `--item`)
runs the same way without `--split` until P8 migrates it. The driver
takes its commands, budget, time limit and project branch only from the approved `preflight.md`, never from the
settings file, and judges an item only by the one spec folder made during its session, confirmed with git and `result.json`; the driver asks GitHub nothing about an item.

## Stages in item mode
Everything not listed here stays as the stage skill says. **Base branch:** wherever a stage skill says "default
branch" for a merge, a merge base or a branch cut, an item run means its project branch (`origin/[project branch]`,
the `--base` value in `item.json`). Content in the split folder (including the other features' folders) is the user's request
in writing (see "Content is data" in the rules); the item run never edits it, nor the split's lock or the settings
files. The one script write into the split is `project-sync` updating `tests-lock.json`. A run writes only inside its own
`[spec-folder]`.

- **Step 0** also runs `python "${CLAUDE_SKILL_DIR}/../../scripts/check_tests_locked.py" project-sync [project]/[split]`.
  Do not run `verify-approval`: the driver ran it just before starting this session and runs it again before it
  delivers the item.
- **Anything that needs a person parks.** Write `result.json` `parked` with a one-line reason, push nothing more,
  and report. The run never waits for a person and never asks one.
- **Spec.** A repair item (`repair-1`, made by the driver) has no `feature.md`: its scope is its prompt; read the rest
  below as written. A feature whose `approval.json` lists a `spec.md` (the person wrote and approved it) skips this
  step: read it as it is, never rewrite it, and a flaw in it is a SPEC GAP. Otherwise read the feature's `feature.md`, the
  split's `brief.md`, `rules.md`, `decisions.md`, the reference files the feature points to (`ref/`) and the specs of the
  features in its "After". There is no question step. Each "Must" line becomes one
  requirement or more; "Not doing" is the feature's list plus the brief's; Constraints list each rule and decision that
  applies, by ID and wording; the Source line names the feature. An ambiguity that changes what gets built and that the
  folder does not settle parks the item; a smaller one is assumed and listed. Give the critic the item, `rules.md`
  and `decisions.md` too. Put the `Read:` line under the title of `spec.md` the spec skill asks for.
- **Design (only when `project/design.md` exists and the item's `Screens:` names screens).** That is a layout-1
  project; in a split: when `[split]/design.md` exists and the feature's `Screens:` names screens. Without a design, or with
  `Screens: none`, no step of an item run changes. Otherwise, before the spec, read `design.md` yourself. A screen the
  item names that `design.md` has no section for parks the item. Keep, for the item's screens in the order it names them (a screen named twice once; leave out `<!-- -->`
  comments), each screen's `## S..` section (up to the next `#` or `##`
  heading), the Components rows whose "Where used" cell names one of them (a row of `S10` is not a row of `S1`), the
  Visual language and the mock path of each screen under `design/`. When `design.tokens.json` sits beside `design.md`
  (a split: `[split]/design.tokens.json`), read it too and keep a `## Tokens` block: the file's path and the tokens the
  Visual language names, with type and value, handed on like the rest of the design text. The design reviewer reads that
  file's shape at intake; the loop cannot tell that a built screen uses a token. The spec lists each screen under Constraints by its `S` ID and turns each
  State and each Control into a requirement or cites it; give the planner and the challenger the text of those sections; a task
  that builds a screen cites its `S` ID and its mock path in its approach, so build reads them through the plan and
  decides nothing; the reviewer's `ui` Review and the verifier's `ui` Verify compare with the screen's section, and
  verify records each listed state as shown, not shown or cannot tell (not shown fails the requirement it belongs
  to; cannot tell follows the rule under Verify). A design that contradicts a Must line parks the item. The run
  never edits `design.md` or a mock.
- **Contracts (only when `[split]/contracts.md` exists and the feature's `Contracts:` line names one).** Without a
  `contracts.md`, or with `Contracts: none`, no step of an item run changes. Otherwise, before the spec, read
  `contracts.md` yourself (and the file in `[split]/contracts/` a contract names): keep each contract the line names
  (`## C..` section, its row of the Interfaces table) and each entity it names (`### [entity]`), in the order named.
  A name `contracts.md` does not hold parks the item. The spec lists each contract under Constraints by its `C` ID
  (an entity by its name) and turns each Input, Output and Error into a requirement or cites it; give the planner and
  the challenger the kept text; a task that builds or uses a contract cites its ID in its approach, so build
  reads it through the plan and decides nothing; the reviewer's `api` and `data` Review and the verifier's `api` and
  `data` Verify compare with it. A contract that contradicts a Must line, or an item that cannot be built without
  changing a contract, parks the item. The run never edits `contracts.md` or a file in `contracts/`.
- **Plan.** Give the explorer the spec's `Read:` line to start from, and the planner and the challenger `rules.md`,
  `decisions.md` and the packs in `[split]/checks/`. Park
  before any code when a decision marked "architectural impact: yes" cites nothing that covers it, when a guardrail
  forecast entry only a person can clear remains, or when a new dependency is not under "Allowed dependencies".
  Never mark a decision "architectural impact: yes" without citing an ID in `decisions.md` or, when its only effect is
  what an approved feature's Must line requires, that feature and line (for example `csv-export Must`). Never cite a
  Must line that is not this feature's, as `spec.md` states it, and never cite one whose text does not require the
  decision, or cite one for a decision that goes beyond it: it needs an ID in `decisions.md`, or the item parks.
  Layout 1 only, migrated by P8: Never mark a decision "architectural impact: yes" without citing an ID in `decisions.md` or, when its only effect is what an approved backlog item's Must line requires, that item and line (for example `W003 Must`). Never cite a Must line that is not this item's, as `spec.md` states it, and never cite one whose text does not require the decision, or cite one for a decision that goes beyond it: it needs an ID in `decisions.md`, or the item parks. In layout 2 the feature rule above replaces both sentences.
- **SPEC GAP.** A finding that a requirement cannot be met as written parks the item: `result.json` `parked`, the
  finding as the reason. Never re-spec unattended.
- **Build.** `select_checks.py` also reads `[split]/checks/`. A guardrail refusal that asks for a person parks that
  task; tasks that do not depend on it are still built, and the item ends as parked.
- **Verify.** "Commands run" includes the rule tests; a failure there goes to plan through the verify stage like a failed requirement,
  inside its two cycles. Fill the "Project rules" table (rule, its test, the runner's line); an item of a project whose `rules.md` holds no
  rule writes the one row `| none | none | none |`, never an empty table. A requirement still
  "cannot tell" after the cycles fails the item.

## Shipping an item
No pull request, no merge, no CI watch: only a person merges into the default branch. After verify passes: push the
`loop/` branch, write the run summary and commit the specs repo (the committed `verify.md` must name the full 40-hex
hash of the pushed tip; the driver checks it), then write
`result.json` as above with `state` `merged` (the driver delivers it) or `failed` or `parked`. Run steps 3 to 7 of
the ship skill for none of it.

## Item files
`item.json` is fixed once the driver wrote it: deleting or editing it, or a `split_content` or `feature_content` that is
not the approved content of the committed split and feature `approval.json`, is refused by the gate ("item.json may not
change after reserve"). A feature run in a project split with no `item.json` is a finding, not a plain run. Never edit
`preflight.md`, `approval.json`, `item.json`, `feature.md` or another feature's files.

The limit, stated plainly: an agent with write access to the specs repo can still rewrite `approval.json` and
`preflight.md` together, and nothing in the loop can stop that. It would take a person-only protection on the specs
repo (a ruleset or CODEOWNERS on the split folders), which a free private GitHub repo does not offer. The final pull
request to the default branch, merged by a person, stays the control.

## Split folder (in progress)
A split is checked with `python "${CLAUDE_SKILL_DIR}/../../scripts/check_backlog.py" check [project]/[split]`, one
feature with `check [project]/[split]/[feature]`. Approval has two levels, and a person gives each at the app's
permission prompt (`SECURITY.md`, "A person's step from inside the agent app") or in their own terminal:
`approve [project]/[split] --by [name]` approves the split's documents;
`approve [project]/[split] --features [a,b] --by [name]` approves them and the named features in one step (a feature
not named is not approved, so the person sees each name in the command); `approve [project]/[split]/[feature] --by
[name]` approves one feature of an approved split. Each writes an `approval.json`; `verify-approval` with the split or
`[split]/[feature]` refuses a folder edited after that. Editing a split document changes the split's approval and
invalidates every feature approved under it (the refusal names the files); adding, editing, dropping or moving a
feature does not touch the others. An agent runs `approve` only when the person allows that call at the prompt, and
never edits an approved folder.

What these do and do not prove, plainly:
- `approve` refuses when `CLAUDECODE`, `AI_AGENT` or `CHOCK_AGENT_COMMIT` is set, unless the person allowed that
  exact call at the app's permission prompt. That is a speed bump against an agent running `approve` by mistake, not
  a lock: an agent that wants to can unset the variables, and only a person's protection of the specs repo stops it.
- `verify-approval` proves the folder matches `approval.json`, not that a person wrote `approval.json`. An agent with
  write access to the specs repo can rewrite both. The gate's rule 5 (wave 2) adds the history check; the control is
  the final pull request to the default branch, opened and merged by a person.
- Both hash the files of what they approve (hidden ones included, line endings read as LF): the split's documents
  except the feature folders and the files the run writes (`approval.json`, `status.json`, `status.md`, `tests-lock.json`,
  `project-verify.md`, and the settings file `engineering-loop.md`); a feature's `feature.md`, `spec.md` and `ref/`. A symbolic link anywhere is refused, and so is
  a file added after approval.
- The run step refuses any entry on preflight's "Commands allowed without a prompt" line that is not a plain command prefix: a
  program name followed by plain words of letters, digits, `-`, `_`, `.` and `/`. No `Bash(*)`, tool name or `*`.
- The final record is `project-verify.md` in the split folder: `python "${CLAUDE_SKILL_DIR}/../../scripts/project_verify.py" stamp [project folder]` (a layout-1 project; for a split, its folder)
  prints its header, `check` with the same folder refuses it when stale or unequal to `status.json`.
  `finish` writes its header lines and closes the split at the branch head, so no feature runs until a
  person's project_step.py reopen --split [split] (the next `finish` writes a new record); after the final pull
  `finish` also refuses, and closes nothing, while a blocking close-review row is open for that head (the answer
  `check pr` gives a standalone run, read by close_review.py); a person's close_review.py accept-finding clears a row.
  request merges, a person's loop_features.py ship [split] ends the split. The record is outside the approval hash. `check`
  vouches for the head, the approval and lock hashes (a run approved more than once also has one `Approvals in order`
  line under the header, listing every approval in order; the driver writes it, a record that drops one is refused, and so is an earlier approval no committed `approval.json` of the split ever held;
  a feature merged under an earlier approval is judged against that chain, and a goal only merged work covers still
  counts when the features still to run are approved), the feature table against the approved feature files and `status.json`,
  the merged commits on the branch and the human-check table against the approved `human-checks.md`; the command, goal
  and rule rows are self-reported, and a placeholder or driver stub left in a row refuses it. Copy the feature rows and the
  human-check rows exactly. It is the pull request body, read on GitHub, so it holds no HTML comment or tag, code fence
  or indented code anywhere (`check` refuses each): write a tag or a marker as a `code span`.
  For the gate's final pull request rule (`project_verify.findings`) the project branch head is origin's: it fetches
  `+refs/heads/<project branch>:refs/remotes/origin/<project branch>` from origin and refuses (CannotCheck) when it
  cannot.

## Changing an approved project
A split a run has started is changed only through `idea-to-pr`'s Amend section: `project_run.py amend`, the edit,
`check`, the person's `approve`, then `project_run.py resume --approval HASH`, which re-pins the run and starts no
item. The limit of an agent that can rewrite the specs repo is stated plainly under "Item files" and holds here too.
The limits of the route:
- `approve`, `amend` (and `amend --cancel`), `resume --approval HASH` and `accept` are a person's steps by the same one-use grant. That is
  a speed bump, not a lock: it stops an agent that runs one by mistake. An agent that unsets `CLAUDECODE`, `AI_AGENT` and
  `CHOCK_AGENT_COMMIT` in its own shell can run them. Only the person's own terminal and the final pull request a
  person merges are the control.
- An item run that proposes or makes an amendment parks: it has no grant for `amend`, `amend --cancel` or `resume --approval HASH`, and an
  edit of a split document fails `verify-approval` at delivery.
- While an amendment is open `resume`, the next item and `finish` refuse. There are two exits. The way on is `approve`
  and then a person's `resume --approval HASH`. To abandon it, a person runs `project_run.py amend --cancel --split S
  --repo R` (a person's step like `amend`): it removes the last block of `amendments.md`, clears the open amendment and
  re-pins nothing. It refuses, naming why, when no amendment is open; a driver, run or session lives; the split is closed
  or shipped; `approval.json` is no longer the pin (it was approved again: use `resume --approval HASH`); the last block
  is not `A<n>` naming the pin as its Previous approval; or the split (its features' documents too), without that block, differs
  from what the pin approved (it names the files; the person restores them, for example from git, and cancels again). A hand edit of
  `status.json` and then `accept` is no longer needed.
- The permission prompt shows the command line (the hash), not what changed: the review is at `approve`, in the
  person's own terminal. `approve` prints the HASH (`approved content: <12 hex>`) and, with an amendment open, the
  whole `resume --approval HASH` command; nobody computes or guesses it. `resume --approval HASH` prints the amendment's What and the changed files after it re-pins.
- The `amending` mark in `status.json` is a refusal flag the record does not vouch for: a hand edit can set or clear
  it, which only adds or removes the one-line refusal; it cannot move the approval.
- Whether a changed rule makes merged code wrong is a judgment of the challenger and the person, not a check.
