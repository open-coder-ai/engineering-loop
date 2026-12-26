# Files: nothing of the loop goes into the production repo

Other files named here are in the rules skill's folder, one level up, unless they are beside this one.

Two repos, never mixed:
- The **production repo** is the one being built. It receives code and tests on one feature branch,
  `loop/[feature]`: one commit per task ("[type]: [nnn] T[nn] title", see "Commit subjects"); small tasks have a tests commit first. Never
  write a spec, plan, verify record, run summary, settings file or working file into it; the gate refuses it.
  Documentation, README and changelog changes the work calls for are tasks in the plan, built in the build stage:
  nothing is added to the production repo after verify, and never in ship.
- The **specs repo** holds everything the loop writes about the work, in this project's folder. By default it is
  `.engineering-loop/` in the project, a git repository of its own that the project's git leaves out, never staged,
  committed or copied; for a project of several features, one outside. One outside can serve many projects. A step that
  says "were put back" found notes that were not as the loop left them: tell the person that line, once.

`python "[plugin scripts path]/loop_paths.py" show`, run in the production repo, prints the specs repo,
the project folder, the settings file and the production key. If it says no specs repo is
set, run `onboard.py status` (beside it) and follow `../setup/SKILL.md`, from the rules folder: it runs by itself, the person types no
command for it. If it says the folder belongs to another production repo, or that two spec folders
share a number, stop and tell the user: never pick one. In the specs repo:
- `[project]` is the production repo's name: the last part of its `origin` address, or its folder name when it
  has no remote. `loop_paths.py set --specs [folder] --name [name]` chooses another.
- `[project]/engineering-loop.md`: the **settings file** for this project (template: `templates/config.md`).
- `[project]/removed.md`: optional; the paths and approaches the project removed on purpose, with why, the
  replacement and the condition for return (template: `templates/removed.md`). Nothing writes it but a person.
- `[project]/[split]/`: a **split**, a second level the person names (a release, an area, a bug batch; `release-1`
  when none is named). Its `split.md` says `kind: project` (run by the project lead, delivered to
  `project/[split]`) or `kind: single` (features run one at a time by the run skill, each with its own pull request).
  A project split also holds the project documents (`brief.md`, `rules.md`, `decisions.md`, `preflight.md`,
  `human-checks.md`) and its own `approval.json`, `status.json` and `project-verify.md`.
- `[project]/[split]/[feature]/`: the **spec folder**, written `[spec-folder]` in the stage skills. `[feature]` is
  the name the person gave: lowercase letters, digits and single hyphens, unique in the whole project, and it is
  also the branch, `loop/[feature]`. It is reserved, never made by hand, and never by an item session (the driver
  hands it its folder): in a person's session, the plugin's `loop_features.py add --name [feature] [--split [split]]`
  (in `[plugin scripts path]/`) creates the folder with its `feature.md`, commits and pushes it. It refuses a taken name and says where it lives: take another
  name from the person, never add a suffix or a number yourself, and never rename (a wrong name is `drop` and `add`).
  With no `--split` it uses the only open split, creates `release-1` when there is none, and refuses when there are
  several: ask the person which, never guess. `loop_features.py list --open` shows every open feature and its state;
  `loop_features.py show [feature]` one of them.
  - **A stage used on its own** (spec, plan, build, verify) finds its `[spec-folder]` with `loop_features.py show
    [feature]` for the name it was given; spec, for new work with no folder yet, reserves one with `add`. A stage that
    finds no folder for its name stops and reports; it never creates one by hand and never uses a folder another
    feature owns.
  - `feature.md`, `spec.md`, `plan.md`, `verify.md`, `run-summary.md`, `tests-lock.json`, `claim` (the
    reservation): kept. `item.json` and `approval.json` are written for the project lead's runs and never edited.
  - A layout-1 folder (a `project/` folder or `NNN-*` folders and no `.layout` file) is refused by `loop_features.py`:
    run `loop_migrate.py --repo [production repo]` yourself (it prints its plan and changes nothing; with
    `--apply` it migrates, which you add only when the person agrees to the plan: an instruction, not something the plugin enforces) and stop; never convert one by hand. Until it is migrated, a layout-1 project keeps its
    numbered spec folders and their branches; a line marked layout 1 applies only there.
  - Migrating a layout-1 project (naming its items, showing the plan): `migration.md`, read only then.
  - `.run/`: working files (`progress.md`, `run-log.jsonl`, `handoff/`). Git-ignore it in the specs
    repo, stage only the files above and the kept log (`run-log-ship.md`). It is deleted at the end of the run, after the merge or once the
    pull request is handed over, never before the pull request. Resuming a run on another machine is not
    supported: `.run/` exists only on the machine that ran it. `progress.md` is rendered by a script, not written by hand or by an agent:
    `python "[plugin scripts path]/collect_run_summary.py" progress [spec-folder] --render --stage [stage]`
    with the status you know as `--set-state`, `--set-cycle`, `--set-verification` (`current|stale for commit [hash]`),
    `--set-pull-request`, `--set-merge-policy` and `--set-in-progress` (the operation, before anything you push or open; `nothing`
    once confirmed). It renders the tasks of plan.md in order with their After and path, each State, Commit and Rounds
    from the `task` and `fix-round` events of the log (a task with no `task` event keeps its last State, or
    `not-started`), the facts line (branch, head, pushed) from git and the `Ruled out:` block as it was. A status you
    do not give keeps the file's last value, else prints `unknown`. Run `... progress [spec-folder] --compare`: exit 1
    means progress.md is wrong (a git fact, or a State outside the list); render it again. A path an agent file writes as `.run/…` is
    inside the spec folder: give each agent the full path, and the spec folder path for every agent that writes notes:
    nothing the loop writes goes into the production repo.
- **Commit subjects.** The loop writes Conventional Commits 1.0.0 subjects, `type: description`, and keeps its ids in
  the description, never in a scope or a footer. `type` is one of `feat fix build chore ci docs style refactor perf
  test revert`. In the production repo: a task commit is `[type]: [nnn] T[nn] title`, where `[type]` is the task's
  `Type:` line in plan.md (`feat` when a task has none); a tests commit is `test: [nnn] T[nn] tests: title`, and its
  `tests:` marker stays so the gate can tell it from a task of type `test`; a pull request title is `[type]: [nnn]
  [title]`, with the one type of its tasks, or `feat` when they differ. In the specs repo the subject is `chore: notes
  [project] [nnn] [stage word]`, and `[stage word]` is one of: `spec`, `plan`, `T[nn] tests locked`, `verify`, `run
  summary`, `settings`, `progress`, `approval`; use no other word. A commit a script writes (status, reservations, layout, dry run) is `chore(loop): description`, from `scripts/commit_subjects.json`; `loop` is the one scope. The older `[nnn] T[nn] tests: title` still counts as a
  tests commit, so a run begun before this form resolves. The settings file's `Commit subjects:` line is read once, at
  setup: `conventional` (the default, and what an absent line means) or `own`, which keeps the project's own subject
  rule and still puts `[nnn] T[nn]` in the description. Nothing refuses a subject.
  A task's words are not typed into a command: `python "[plugin scripts path]/render_task_extract.py" [spec-folder]
  --task T[nn] --message [nnn] --repo [repo]` (`--tests` for a tests commit) writes the subject to a file; read that file,
  then run the `git commit -s -F` line it printed. The settings file's `own` rule: edit that file with your file tool.
  In a pull request title `[title]` is the feature's name; its body is written with the Write tool to
  `[spec-folder]/.run/handoff/pr-body.md` and given with `--body-file`.
- **Committing the specs repo.** When a stage says to commit a spec, plan, verify record, run summary or progress
  file, that is a commit in the specs repo, directly on its default branch, pushed at once. Other sessions share the
  specs repo's index, so name every file in the add and again in the commit:
  `git -C [specs repo] add -- [spec-folder]/spec.md [spec-folder]/plan.md [spec-folder]/tests-lock.json
  [spec-folder]/verify.md [spec-folder]/baseline.md [spec-folder]/run-summary.md [spec-folder]/claim` (only the ones that exist; never
  `[project]/.production-key`), then
  `git -C [specs repo] commit -m "chore: notes [project] [nnn] [stage word]" -- [the same files]`, `push`. Never `commit` without
  the `--` and the files, never `commit -a` or `--amend`. Never `add [project]` or `add -A`, and never stage `.run/`;
  also never `add .`, never `stash` or `reset` in the specs repo, and never write or stage a file outside `[spec-folder]`.
  If the push is refused because the remote moved,
  `git -C [specs repo] pull --no-rebase` and push again; never force-push. With no remote,
  commit only. Direct commits are the person's choice for the specs repo; the hard stop about the default branch is
  about the production repo. If the specs repo itself refuses a direct commit, stop and ask.
