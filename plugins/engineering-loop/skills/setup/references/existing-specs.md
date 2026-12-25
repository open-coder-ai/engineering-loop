# Setup step 2: where the specs go

Part of `engineering-loop:setup`.

Nothing of the loop is committed to the production repo. Specs, plans, verify records, run summaries, working files
and this project's settings go to a **specs repo** outside it: `<project>-specs` beside the project, unless the person
names another folder. One can serve many projects, each in its own folder. Only a small run's lies in the project
(`.engineering-loop/`), and the full path does not use that one.
1. Run `python [plugin scripts path]/loop_paths.py show` in the production repo. If it prints a
   specs repo, use it.
2. If none is set, `onboard.py run` makes the default; ask nothing. Only when the person named another one, the folder
   of a clone or `owner/name` to clone (beside the production repo, never inside it), save that:
   `python [plugin scripts path]/loop_paths.py set --specs [folder]`; add `--default` if they want it for all their
   projects, `--name` to choose this project's folder name.
3. A project of several features (`idea-to-pr`, `--feature`) needs a specs repo with a remote, outside the project:
   `python [plugin scripts path]/onboard.py card --project` prints where. Say in the report of any other setup that the
   notes exist only on this machine.
4. The link is kept in the person's own folder (`~/.engineering-loop/repos.json`), in neither repo. A session on
   another machine needs it set again, or `ENGINEERING_LOOP_SPECS` in its environment.
