# Intake, step 10: approval

10. **Approval, at two levels.** Commit the folder by file, as the rules say ("Committing the specs repo" in
   `rules/SKILL.md`): `git add -- ` each split document and each feature file, never `add [project]` or `add -A`. Also
   commit the findings files in `[project]/.intake/`, by file; they sit outside the approval hash, so committing them or
   not does not change it. Then show the person a summary, each figure read from the split's `preflight.md` and not guessed:
   the goals, the features and their `After` order, the rules and how each is enforced, the human checks, the screens
   (when there is a `design.md`; say that the mocks are part of what is approved), and:
   - the budget: agent runs per feature, sessions for the whole split (its "Budget" line);
   - the time limit per feature ("Time limit per item");
   - the stop conditions: a parked feature (the run step stops at it, so a person reads it, and for an approved tests
     lock change allows `unpark` at the prompt, then you run `resume` (a test change a reviewing agent approved
     does not park: it is listed for review at merge, rules rule 1); any other park, such as a decision the folder
     lacks, has no command of its own: `resume` runs only the features it does not block and `finish` records the split incomplete, and
     an edited split document stops `resume` because the approved content changed after the run began; approving again
     does not clear that for a started split: the route is `project_run.py amend`, the edit, `approve`, then `resume --approval HASH`,
     or `amend --cancel` to abandon it, each run by you at the app's permission prompt, see `## Amend`), the split
     budget reached, the "Stop after" run of failed or parked features (each feature counts once; only the person's `resume --lift-stop` lifts the stop), a red project branch after a repair run, a
     stop request;
   - that each feature reaches the project branch by fast-forward through the driver, with no pull request;
   - the two lines on the default branch and the final pull request in this skill's Musts;
   - the permission mode, once: this session needs Claude Code's auto mode, which the person sets (Shift+Tab, or the
     app's mode menu) before approving. In the default mode every command of the lead asks the person, so a run stops
     at each one; in auto mode a classifier decides and the gate still applies. The loop never switches the mode: it is
     the person's security choice.
   Then ask the person to read the split documents and every feature file named in the approval command, and tell them
   the next command asks them at the app's permission prompt: their Allow is their approval, Deny stops it. Approval has
   two levels: the split documents, then each feature. Run `approve` yourself with the Bash tool, one
   command on its own, every word written out (the plugin's script path in full, no `$` or backtick, or the gate refuses it):
   `python [plugin scripts path]/check_backlog.py approve [specs repo]/[project]/[split] --features [a,b] --by [name]`, `[name]` being
   the person's name as they give it. That approves the split and only the named features in one grant; a feature not named
   is not approved. To approve the documents alone use `approve [specs repo]/[project]/[split] --by [name]`; to approve one later feature
   of an approved split use `approve [specs repo]/[project]/[split]/[feature] --by [name]`.
   `approve` writes `approval.json` and the settings lines
   and commits nothing: once it exits 0, commit `[specs repo]/[project]/[split]/approval.json`, each approved feature's
   `[specs repo]/[project]/[split]/[feature]/approval.json`, and the settings file
   `[specs repo]/[project]/[split]/engineering-loop.md`, by file, as
   above. Never edit the folder after it.

Next: step 11, read `intake-lead.md` now.
