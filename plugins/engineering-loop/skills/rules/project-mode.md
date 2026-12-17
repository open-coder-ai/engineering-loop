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
driver's own loop, `python "${CLAUDE_SKILL_DIR}/../../scripts/project_run.py" start` with `--split [split]`, which you
run as a background command once the person says to start; when a background command ends before the driver, `status` then `resume` carries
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

## Split folder and changing an approved project
These two sections are in `project-split.md`, which intake (`idea-to-pr`, with `amend`) and the project lead read; an item
session never needs them.
