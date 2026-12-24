# Setup step 2: where the specs go

Part of `engineering-loop:setup`.

Nothing of the loop is written into the production repo. Specs, plans, verify records, run summaries, working files
and this project's settings go to a **specs repo** the person names. One specs repo can serve many projects, each
in its own folder.
1. Run `python [plugin scripts path]/loop_paths.py show` in the production repo. If it prints a
   specs repo, use it.
2. If none is set, ask the person once which repo to use: the folder of a clone, or `owner/name` to clone (clone it
   beside the production repo, never inside it). Then save it:
   `python [plugin scripts path]/loop_paths.py set --specs [folder]`; add `--default` if they want it for all their
   projects, `--name` to choose this project's folder name.
3. With `--no-questions`, or if the person names none, stop: never fall back to a local one. A local one only when the
   person chooses it:
   `python [plugin scripts path]/loop_paths.py set --specs ~/.engineering-loop/specs --init`. Say in the report that it
   has no remote and so exists only on this machine.
4. The link is kept in the person's own folder (`~/.engineering-loop/repos.json`), in neither repo. A session on
   another machine needs it set again, or `ENGINEERING_LOOP_SPECS` in its environment.
