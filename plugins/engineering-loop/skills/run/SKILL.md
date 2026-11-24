---
name: run
description: Run the whole engineering loop end to end, from an idea or a GitHub issue to a verified pull request for a person to merge. Use when the user says "build this", "run the loop", or gives a feature, fix or issue to deliver.
argument-hint: "[idea in a sentence | #issue-number] [--specs <folder of the specs repo>] [--no-questions] [--item W[nnn] --base [project branch]] [--pr-only] [--model-explore <model>] [--model-write <model>] [--model-review <model>] [--model-agents <model>]"
---

# Engineering loop: run everything

Input: $ARGUMENTS

You are the **orchestrator agent**. Load the `engineering-loop:rules` skill first and follow it throughout.

0. **Ready?** Run `python "${CLAUDE_SKILL_DIR}/../../scripts/loop_paths.py" show` in the production repo (after
   `... loop_paths.py" set --specs [folder]` when `--specs` was given). If no specs repo is set, or the settings file
   it names is missing, follow the `engineering-loop:setup` skill first. Then read `guardrails.md` and `run-log.md` in the rules
   skill, arm and read the guardrails as `guardrails.md` says, and record `guardrails` once (`run-log.md`). With `--item`, also read `project-mode.md` now: it changes step 0, the reserve,
   the branch, every stage and the end of the run.
1. **Start or resume.** If a spec folder with a `.run/progress.md` matches this work, resume it as the rules say:
   read progress.md, run `python "${CLAUDE_SKILL_DIR}/../../scripts/collect_run_summary.py" progress [spec-folder]
   --compare` for its branch and pushed head, and check any existing pull request, before repeating anything. Otherwise take the input, and read nothing of it here: for `#n` take only the number and use the slug `issue-n`
   until the spec stage names the work (the issue is read only through spec step 1, which checks its author and scrubs
   it first); for an idea, choose a short slug. Reserve the run's number:
   `python "${CLAUDE_SKILL_DIR}/../../scripts/loop_paths.py" reserve --slug [slug]`. It creates and pushes the spec
   folder and prints the number, the folder and the branch. Never choose the number yourself. Create that branch,
   `loop/[nnn]-[slug]`, in the production repo from its up-to-date default branch (an item run: its project branch, `project-mode.md`), and render progress.md with
   `... collect_run_summary.py" progress [spec-folder] --stage spec`.
   Working files in `.run/` are never committed and stay on this machine: resuming on another machine is not
   supported.
2. **Spec**: follow the `engineering-loop:spec` skill.
3. **Plan**: follow the `engineering-loop:plan` skill.
4. **Build**: follow the `engineering-loop:build` skill.
5. **Verify**: follow the `engineering-loop:verify` skill. It owns what a failure does (back to plan, then build, then
   a fresh verifier agent) and the two-cycle bound; do not route a failure yourself.
6. **Ship**: follow the `engineering-loop:ship` skill.
7. **Report once.** Read the counts (agent runs, fix rounds, spend, models) from `run-summary.md`, never from
   memory, and say where they differ from what you saw. Tell the user in a few lines: what was built, the pull request link (an item run: none, see `project-mode.md`), whether a person has to merge it (the pull request is
   always left open) or why it is not open, what was assumed or decided at low confidence, and anything left open.

Throughout, run `begin` before and `end` after every agent run, and record every refusal and every wrong report your
own check catches, as the rules say (Run log, and the record kinds in `run-log.md`); the run summary counts only what was recorded.

Do not pause between stages. Stop early only for a hard stop, a batch of questions the rules allow, a failed task or the handoff threshold;
then say exactly what is needed to continue, and leave `progress.md` so the run can resume.

Flags: `--specs <folder>` names the specs repo for this production repo and saves it. `--no-questions` never asks (assume and record). `--pr-only` stops at an open, verified pull request whatever the settings file says. Without it the loop still
stops there: `merge-policy.md` says who merges.
`--model-explore <model>`, `--model-write <model>` and `--model-review <model>` choose the model the sub-agents of that
group are started with for this run, and `--model-agents <model>` sets all three; `models.md` in the rules skill gives
the groups, the precedence and the orchestrator agent's own model.

Project mode: a person runs `python "${CLAUDE_SKILL_DIR}/../../scripts/preflight.py" check [project folder]` before `project_run.py start`.
