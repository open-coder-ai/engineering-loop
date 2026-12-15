# Project mode: the split folder and changing an approved project

Read by intake (`idea-to-pr`, `amend` included) and by the project lead, beside `project-mode.md`; an item session does not read it.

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
