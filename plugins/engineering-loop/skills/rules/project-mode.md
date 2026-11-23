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

A person starts a project from the production repo, in their own terminal, with
`python "${CLAUDE_SKILL_DIR}/../../scripts/project_run.py" start`. The driver starts one fresh session per backlog
item and judges each from its `result.json`; the other commands are `resume`, `status`, `stop` and `finish`. The driver
takes its commands, budget, time limit and project branch only from the approved `preflight.md`, never from the
settings file, and judges an item only by the one spec folder made during its session, confirmed with GitHub and git.

## Shipping an item
The item's base branch is the `base` in `item.json`, not the default branch. Pass `--base [that branch]` to every
`loop_gate.py check pr` and `check merge`, open the pull request with `gh pr create --base [that branch]`, and read
"the default branch" in the ship skill as that branch. The pull request's title is "[nnn] W[nnn]: [title]" and its
body names the item. The gate refuses a pull request whose base is another branch, and a merge of one. The merge
policy line is "auto" only under the approved preflight's `Item merges: auto`, never the settings; "pr-only" ends the
run as parked: leave the pull request open and write `result.json` with its reason, never merge by hand.

## Item merges
A run whose spec folder has an `item.json` in the specs repo's history is an item
of a project. Its pull request goes into the `project/` branch `item.json` names, never into the default branch, and
the gate refuses any other base, a base named twice with different values, and any later change of the pull
request's base (`gh pr edit --base`, `gh api -X PATCH`). `item.json` is fixed once reserved: deleting or editing it,
or an `approval` that is not the sha256 of the committed `project/approval.json`, is refused ("item.json may not
change after reserve"). The merge policy for an item is read only from the approved project folder, never from the
settings file: it is "auto" only when `project/preflight.md` says `Item merges: auto`, `approval.json` lists
`preflight.md` with the sha256 of the committed file, GitHub requires status checks on that project branch, the
loop's git hooks are installed exactly as `git-hooks install` writes them, and the gate has recorded a hook call
in the last 12 hours. Otherwise it prints "pr-only" and the item is parked. The default branch keeps the three
conditions in `merge-policy.md`. Never edit `preflight.md`, `approval.json` or `item.json`.

The limit, stated plainly: an agent with write access to the specs repo can still rewrite `approval.json` and
`preflight.md` together, and nothing in the loop can stop that. It would take a person-only protection on the specs
repo (a ruleset or CODEOWNERS on `*/project/**`), which a free private GitHub repo does not offer. The final pull
request to the default branch, merged by a person, stays the control.

## Project folder (in progress)
A project folder is checked with `python "${CLAUDE_SKILL_DIR}/../../scripts/check_backlog.py" check [project]`. A person
approves it in their own terminal with `approve --by [name]`, which writes `approval.json`; `verify-approval [project]`
refuses a folder edited after that. An agent never runs `approve` and never edits an approved folder.

What these do and do not prove, plainly:
- `approve` refuses when `CLAUDECODE`, `AI_AGENT` or `CHOCK_AGENT_COMMIT` is set. That is a speed bump against an agent
  running `approve` by mistake, not a lock: an agent that wants to can unset the variables, and only a person's
  protection of the specs repo stops it.
- `verify-approval` proves the folder matches `approval.json`, not that a person wrote `approval.json`. An agent with
  write access to the specs repo can rewrite both. The gate's rule 5 (wave 2) adds the history check; the control is
  the final pull request to the default branch, merged by a person.
- Both hash every regular file under `[project]/project/` (hidden ones included, line endings read as LF) except
  `approval.json`, `status.json`, `status.md` and `tests-lock.json`, which the run writes. A symbolic link anywhere in
  the folder is refused.
- `check` refuses any entry on preflight's "Commands allowed without a prompt" line that is not a plain command prefix: a
  program name followed by plain words of letters, digits, `-`, `_`, `.` and `/`. No `Bash(*)`, tool name or `*`.
- The final record is `project-verify.md` in the project folder: `python "${CLAUDE_SKILL_DIR}/../../scripts/project_verify.py" stamp [project folder]` prints its header, `check [project folder]` refuses it when stale or unequal to `status.json`.
