## Amend
If the input is `amend [split]`, run only this: it changes the documents or features of a split a run has started
(an approved split nothing has run is edited and approved again, Intake step 10). It starts no session and merges
nothing. The first command is the person's, and so is every approval, and none is typed: you run `project_run.py amend`,
`project_run.py amend --cancel`, `project_run.py resume --approval HASH` and `check_backlog.py approve` each as one
command on its own, every word written out, and the app shows the person the command at its permission prompt: their
Allow is the step, their Deny stops it (a refusal is reported, never worked around). In a session with no person
(`claude -p`) they are refused.
1. **Ask.** What changes and why, and which unstarted features it touches (a parked or failed feature counts as
   unstarted).
2. **What it means for merged work.** Merged work changes only by new features, never by editing a merged feature's
   block, spec or locked tests; a rule that changes is met for merged code by a new feature that covers it, which
   goes under `Merged work` in the record. A locked test changes only by the lock's approved-correction route, as
   `rules/SKILL.md` says; the amendment is not that route. Settle with the person which new features cover what.
3. **Open it.** Run, at the permission prompt (a person's step, `gate-layers.md`):
   `python [plugin scripts path]/project_run.py amend --split [split] --repo [production repo]`. It refuses while a
   driver, a run or a session lives and while an amendment is open, and it writes the skeleton block of
   `[split]/amendments.md` with the number, date, previous approval and feature states: never type a hash. Until the
   amendment is approved and re-pinned, `resume` and the next item refuse with one line.
4. **Fill and edit.** Fill the block's What, Why, Features changed (unmerged features, or none) and Merged work (new
   features that cover it, or none). Edit the documents and feature files; add a new feature as Intake step 7 does.
5. **Check.** Run `check` as Intake step 9 does, then start `engineering-loop:backlog-challenger-agent` with the split
   folder, `amendments.md` and the names of the merged features from `status.json`, so it runs the amendment checks;
   save its reply to `[project]/.intake/[split]/findings-backlog-amend.md` and check its count line with the `findings`
   command of Intake step 9, fix each blocking finding at the folder and
   rerun `check`. Its amendment checks are advisory: the person reads them with the record.
6. **Approve and re-pin.** Show the person the record and what changed. They approve at the permission prompt, as
   Intake step 10 says: `approve [specs repo]/[project]/[split] --features [unstarted features] --by [name]` (each unstarted feature
   needs the person's approval again after a split change). `approve` prints `approved content: HASH` (12 hex digits)
   and, while an amendment is open, the next command; copy `HASH` from that line and run, at the prompt,
   `python [plugin scripts path]/project_run.py resume --approval HASH --split [split] --repo [production repo]`.
   Nobody computes, guesses or tries a hash. It runs no item; the lead then runs plain
   `resume`. Commit the amended folder by file, as Intake step 10 says.
7. **Or cancel.** To abandon the amendment, restore the documents to what the pin approved (for example
   from git) and run, at the permission prompt,
   `python [plugin scripts path]/project_run.py amend --cancel --split [split] --repo [production repo]`. It removes the
   last block of `amendments.md` and clears the open amendment, and it re-pins nothing. It refuses when the documents
   differ from the pin (it names the files) or when they were approved again (then the way on is `resume --approval
   HASH`). Then plain `resume` carries on.

A feature-only change (a new feature, or an edit of an unstarted feature's own files, with no split document
changed) is not an amendment. A feature-only change does not re-pin and is not recorded in `amendments.md`, which
holds one block per re-pin. Record its reason in the new or changed feature's own `spec.md`: its feature approval
covers it, and `check` accepts it with no finding. The person approves that feature with `approve
[specs repo]/[project]/[split]/[feature] --by [name]`.
