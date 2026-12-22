---
name: run
description: Run the whole engineering loop end to end, from an idea or a GitHub issue to a verified pull request for a person to merge. Use when the user says "build this", "run the loop", or gives a feature, fix or issue to deliver.
argument-hint: "[idea in a sentence | #issue-number] [--specs folder-of-the-specs-repo] [--no-questions] [--feature [feature] --base [project branch] | --item W[nnn] --base [project branch] (layout 1)] [--pr-only] [--quick | --full] [--model-explore model] [--model-write model] [--model-review model] [--model-lead model] [--model-agents model]"
---

# Engineering loop: run everything

Input: $ARGUMENTS

## Which path
Decide from the person's first message, before loading any skill or rules. The first line that holds wins:
1. `--feature` or `--item` (project mode): the full path, below.
2. `--full`, or the message asks for the full path or the full loop: the full path, below.
3. An unfinished run of this request on the full path: resume it, below. `python
   "${CLAUDE_SKILL_DIR}/../../scripts/loop_paths.py" show`, run in the production repo, names the project folder (an
   error: nothing to resume); a feature folder there that holds `.run/progress.md` is unfinished. It is a small-path run
   only when its `.run/` holds `request.md` or `critic-review.json` and no `critic-review.left.json`.
4. Everything else, with `--quick` or without: the small path (the quick path); do not load the rules skill or follow
   anything below: read `${CLAUDE_SKILL_DIR}/../quick/SKILL.md` and follow only it. With no setup, the quick path's
   `open` prints the one setup command and message: load no other skill.

You are the **orchestrator agent**. Load the `engineering-loop:rules` skill first and follow it throughout.

0. **Ready?** Run `python "${CLAUDE_SKILL_DIR}/../../scripts/loop_paths.py" show` in the production repo (after
   `... loop_paths.py" set --specs [folder]` when `--specs` was given). If no specs repo is set, or the settings file
   it names is missing, follow the `engineering-loop:setup` skill first (it starts with `onboard.py status`; the person
   types no command for it). Then, for a standalone run (not with `--feature` or `--item`: the project's own checks cover those), run
   `python "${CLAUDE_SKILL_DIR}/../../scripts/check_settings.py" check` before anything is written: exit 1 names each line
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
   read progress.md, run `python "${CLAUDE_SKILL_DIR}/../../scripts/collect_run_summary.py" progress [spec-folder]
   --compare` for its branch and pushed head (it also prints the `Ruled out:` lines to hand to the agent that resumes a task), and check any existing pull request, before repeating anything. Otherwise take the input, and read nothing of it here: for `#n` take only the number and use the name `issue-n`
   (the issue is read only through spec step 1, which checks its author and scrubs
   it first); for an idea, propose a short feature name. When questions are allowed the person confirms the name; with
   `--no-questions` record the proposed name as assumed. Never add a suffix or number to a taken name.
   A standalone run belongs to a single split, never a project split: when none exists, create one with the plugin's
   `loop_features.py split add` and `--single` (in `${CLAUDE_SKILL_DIR}/../../scripts/`). Reserve the feature with
   `loop_features.py add --name [feature] --split single` from the same folder. It creates and pushes the spec
   folder and prints the folder and the branch. Never choose the name silently and never create the folder by hand. Create that branch,
   `loop/[feature]`, in the production repo from its up-to-date default branch (a feature run in a project split: its project branch, `project-mode.md`; the driver has already cut it), and write progress.md for stage spec (the rules' `.run/` entry).
   Working files in `.run/` are never committed and stay on this machine: resuming on another machine is not
   supported.
2. **Spec**: follow the `engineering-loop:spec` skill.
3. **Plan**: follow the `engineering-loop:plan` skill.
4. **Build**: follow the `engineering-loop:build` skill.
5. **Verify**: follow the `engineering-loop:verify` skill. It owns what a failure does (back to plan, then build, then
   a fresh verifier agent) and the two-cycle bound; do not route a failure yourself.
6. **Ship**: follow the `engineering-loop:ship` skill.
7. **Report once.** Read the counts (agent runs, fix rounds, spend, models) from `run-summary.md`, never from
   memory, and say where they differ from what you saw. Tell the user in a few lines: what was built, the pull request link (a feature run in a project split: none, see `project-mode.md`), whether a person has to merge it (the pull request is
   always left open) or why it is not open, what was assumed or decided at low confidence, and anything left open.

Throughout, run `begin` before and `end` after every agent run, and record every refusal and every wrong report your
own check catches, as the rules say (Run log, and the record kinds in `run-log.md`); the run summary counts only what was recorded.

Do not pause between stages. Stop early only for a hard stop, a batch of questions the rules allow, a failed task or the handoff threshold;
then say exactly what is needed to continue, and leave `progress.md` so the run can resume.

Flags: a small task takes the small path by itself; `--quick` names it (the `quick` skill) and `--full` takes the full path. `--specs <folder>` names the specs repo for this production repo and saves it. `--no-questions` never asks (assume and record). `--pr-only` stops at an open, verified pull request whatever the settings file says. Without it the loop still
stops there: `merge-policy.md` says who merges.
`--model-explore <model>`, `--model-write <model>`, `--model-review <model>` and `--model-lead <model>` are the person's answers: the model the sub-agents of that
group (the lead: every feature session) are started with for this run, and `--model-agents <model>` sets the first three, never the lead; `models.md` in the rules skill gives
the groups, the precedence and the orchestrator agent's own model. With no flag and no value on the settings file's
Models line, ask once (`models.md`) and record the answers with `run_models.py record` (`models.md` gives the command);
never edit the settings file's Models line yourself.

Project mode: run `python "${CLAUDE_SKILL_DIR}/../../scripts/preflight.py" check [project folder]` yourself (a layout-1 project;
for a split, its folder `[specs repo]/[project]/[split]`) before the split starts (`project-lead` step 1), and report each `fail`.
