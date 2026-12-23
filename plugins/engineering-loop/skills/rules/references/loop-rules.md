# The loop's own rules, enforced by the plugin

Other files named here are in the rules skill's folder, one level up, unless they are beside this one.

Five rules exist only because of the loop, so the plugin enforces them itself, on `loop/` branches and in every item session the driver starts (on any branch):
1. **Tests are locked once fixed.** When a task's tests are settled they go into the lock file,
   `[spec-folder]/tests-lock.json`, with the fixtures they read and the test runner's configuration. A locked file
   changes only through a recorded correction with a reason and an approver: the reviewer, security reviewer or verifier agent (`reviewer-agent`, `security-reviewer-agent`,
   `verifier-agent`, compared without plugin prefix, case or separators) or a person (`person:<name>`), never the
   implementer, builder, orchestrator or test author. `lock` refuses `--approved-by person:<name>` while an agent
   marker is set (`CLAUDECODE=1`, a non-empty `AI_AGENT`, or `CHOCK_AGENT_COMMIT`, read as `check_backlog.py approve`
   reads them). That is a check of the environment only: a shell without the markers, or a hand edit of the lock,
   still records the claim. That
   record is written by whoever calls `lock`: it records a claim of approval and does not prove one. Once
   a task's lock file exists, which the build skill creates for every task, a commit subject authorises nothing;
   with no lock file the older commit-subject rule applies. The local merge check accepts a locked test changed with
   a recorded reason and approver; `verify_record.py ci --merge` refuses any such change, because CI cannot trust an
   approval written locally. Locally a changed or hand-edited lock that records a reason and an approver passes
   `verify-lock` and the local merge check. A changed locked test needs a person at merge only where
   `verify_record.py ci --merge` runs, and in project mode, where the driver parks a lock change a person or no one
   approved, a dropped test, any unlocked test and any hash that differs from the one it recorded or the one first
   committed that no agent-approved change explains. A change a reviewing agent approved, whose chain explains every
   hash, is delivered and reviewed at merge instead: the driver lists it in `status.json`, the `finish` output and
   `project-verify.md`, and the person who merges reviews it there (owner decision 2026-12-03, reversing the park
   for agent approvals). For a park, only a person's acceptance moves the item on: a person who has read the item's
   committed lock allows the agent's call to `project_run.py unpark --feature [feature] --repo [repo]` at the app's permission prompt (`SECURITY.md`, "A person's step from inside the agent app"),
   which records it as `tests_accepted` in `status.json` through the driver, and `resume` delivers the item after every check runs again; a change to the lock parks it again.
2. **Loop files never enter the production repo.** Specs, plans, settings and working files live in the specs
   repo; the record is committed there before the merge, and the working files, except the kept log, are deleted
   at the end of the run.
3. **No code without a spec.** The production repo changes only when `spec.md` and `plan.md` exist in the specs repo.
4. **Verified before merge.** `verify.md` is about the exact commit being merged, the spec as it is now and the
   lock file as it is now, has exactly one row per requirement, and every row is "pass". It goes stale on any commit
   to the production branch after verify (a CI fix, an update from the default branch), any change to spec.md and
   any change to the lock file. The only cure is to verify again with a fresh verifier agent and stamp the record
   again; never edit the hash, and never stamp again without verifying. The gate checks the stamp, not who verified:
   that part is yours to keep.
5. **No secret-named files.** A commit, push, pull request or merge that adds or renames to a file named in
   `scripts/secret_files.json` is refused, and so is an untracked file that `git add -A` would pick up. Private key
   names are refused and `.pub` public keys are allowed; a modified tracked file is not refused.
   A person can commit one deliberately outside the loop.

## The gate
`loop_gate.py` checks them. Run `python "${CLAUDE_SKILL_DIR}/../../scripts/loop_gate.py" check commit` before every
commit, `check pr` before opening the pull request and `check merge` before merging. A commit message has no
co-author or session line: where your agent adds one by itself, leave it out. The gate runs in three layers,
each with a limit (`gate-layers.md`: when a refusal's own text does not name its fix, search it for the refusal's first words and read what it names there, never every layer's text).
On a branch that is not `loop/[feature]`, `check pr` and `check merge` answer "not on a loop branch: nothing was
checked" (exit 2): that is not a pass. From any checkout, `check pr --branch loop/[feature]` and
`check merge --branch loop/[feature]` fetch origin and judge that branch as origin holds it (never a pass for a branch
origin lacks). These five
are not Chock policies and need no Chock. The gate is a check in this session, on this machine. Nothing on GitHub
enforces the verification record yet: that is why a person's merge is the control.

What to do after a refusal is in `SKILL.md`, "After a refusal".
