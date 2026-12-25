# The full path: `--full`, `--feature`, `--item`

Read from `run`'s `SKILL.md` only, which says where `[plugin scripts path]` is. Another skill of this plugin is read by
its path and never asked for by its name (the Skill tool refuses it). A skill folder variable left unfilled in a
`SKILL.md` you read that way means that file's own folder. Fill both in in every command.

You are the **orchestrator agent**. Read `[plugin scripts path]/../skills/rules/SKILL.md` first and follow it throughout.

0. **Ready?** Run `python "[plugin scripts path]/loop_paths.py" show` in the production repo (after
   `python "[plugin scripts path]/loop_paths.py" set --specs [folder]` when `--specs` was given and setup is done; before it, it is a change of setup's card). If the specs repo is `.engineering-loop` in the project (a small run's), run `onboard.py status` beside it, tell the person its words, run its command only on their yes, and until then nothing. If no specs repo is set, or the settings file
   it names is missing, read and follow `[plugin scripts path]/../skills/setup/SKILL.md` first (it starts with `onboard.py status`; the person
   types no command for it). Then, for a standalone run (not with `--feature` or `--item`: the project's own checks cover those), run
   `python "[plugin scripts path]/check_settings.py" check` before anything is written: exit 1 names each line
   the settings file lacks (with the template's own line); stop and tell the person to add them (a run does not change
   its settings file; setup writes a complete one), and exit 2 means the file is missing: follow `setup`. Then read `guardrails.md` and `run-log.md` in the rules
   skill, arm and read the guardrails as `guardrails.md` says, and record `guardrails` once (`run-log.md`). With `--feature` (layout 1: `--item`), also read `project-mode.md` now: it changes step 0, the feature folder,
   the branch, every stage and the end of the run.
0b. **Models chosen?** Read `models.md` in the rules skill. Take each group's model from the flags, then the settings
   file's "Models" line, then the run's recorded answer. A group with none (`unset`, `inherit` or empty is none): ask the
   person once for all missing groups, the lead included (`AskUserQuestion`; the recommendation may be shown, never applied unasked; record the batch, `question` in `run-log.md`), record
   the answers with `run_models.py record` (`models.md` gives the command; a run never writes the settings file's
   "Models" line), and only then go on. With `--no-questions` and a group missing, stop
   with one line: no model chosen for the [group] group. Every agent start of this run passes its group's model.
1. **Start or resume.** If a spec folder with a `.run/progress.md` matches this work, resume it as the rules say:
   read progress.md, run `python "[plugin scripts path]/collect_run_summary.py" progress [spec-folder]
   --compare` for its branch and pushed head (it also prints the `Ruled out:` lines to hand to the agent that resumes a task), and check any existing pull request, before repeating anything. Otherwise take the input, and read nothing of it here: for `#n` take only the number and use the name `issue-n`
   (the issue is read only through spec step 1, which checks its author and scrubs
   it first); for an idea, propose a short feature name. When questions are allowed the person confirms the name; with
   `--no-questions` record the proposed name as assumed. Never add a suffix or number to a taken name.
   A standalone run belongs to a single split, never a project split: when none exists, create one with the plugin's
   `loop_features.py split add` and `--single` (in `[plugin scripts path]/`). Reserve the feature with
   `loop_features.py add --name [feature] --split single` from the same folder. It creates and pushes the spec
   folder and prints the folder and the branch. Never choose the name silently and never create the folder by hand. Create that branch,
   `loop/[feature]`, in the production repo from its up-to-date default branch (a feature run in a project split: its project branch, `project-mode.md`; the driver has already cut it), and write progress.md for stage spec (the rules' `.run/` entry).
   Working files in `.run/` are never committed and stay on this machine: resuming on another machine is not
   supported. In a standalone run whose setup was done before, run `python "[plugin scripts path]/onboard.py" card --again
   --name [feature]` now and tell the person its three lines; ask nothing.
2. **Spec**: read and follow `[plugin scripts path]/../skills/spec/SKILL.md`.
3. **Plan**: read and follow `[plugin scripts path]/../skills/plan/SKILL.md`.
4. **Build**: read and follow `[plugin scripts path]/../skills/build/SKILL.md`.
5. **Verify**: read and follow `[plugin scripts path]/../skills/verify/SKILL.md`. It owns what a failure does (back to plan, then build, then
   a fresh verifier agent) and the two-cycle bound; do not route a failure yourself.
6. **Ship**: read and follow `[plugin scripts path]/../skills/ship/SKILL.md`.
7. **Report once.** Read the counts (agent runs, fix rounds, spend, models) from `run-summary.md`, never from
   memory, and say where they differ from what you saw. Tell the user in a few lines: what was built, the pull request link (a feature run in a project split: none, see `project-mode.md`), whether a person has to merge it (the pull request is
   always left open) or why it is not open, what was assumed or decided at low confidence, and anything left open.

Throughout, run `begin` before and `end` after every agent run, and record every refusal and every wrong report your
own check catches, as the rules say (Run log, and the record kinds in `run-log.md`); the run summary counts only what was recorded.

Do not pause between stages. Stop early only for a hard stop, a batch of questions the rules allow, a failed task or the handoff threshold;
then say exactly what is needed to continue, and leave `progress.md` so the run can resume.

Flags: `--specs <folder>` names the specs repo for this production repo and saves it. `--no-questions` never asks (assume and record). `--pr-only` stops at an open, verified pull request whatever the settings file says. Without it the loop still
stops there: `merge-policy.md` says who merges.
`--model-explore <model>`, `--model-write <model>`, `--model-review <model>` and `--model-lead <model>` are the person's answers: the model the sub-agents of that
group (the lead: every feature session) are started with for this run, and `--model-agents <model>` sets the first three, never the lead; `models.md` in the rules skill gives
the groups, the precedence and the orchestrator agent's own model. With no flag and no value on the settings file's
Models line, ask once (`models.md`) and record the answers with `run_models.py record` (`models.md` gives the command);
never edit the settings file's Models line yourself.

Project mode: run `python "[plugin scripts path]/preflight.py" check [project folder]` yourself (a layout-1 project;
for a split, its folder `[specs repo]/[project]/[split]`) before the split starts (`project-lead` step 1), and report each `fail`.
