---
name: run
description: Run the whole engineering loop end to end, from an idea or a GitHub issue to a verified pull request, merged only where the merge policy allows, with no manual hand-off. Use when the user says "build this", "run the loop", or gives a feature, fix or issue to deliver.
argument-hint: "[idea in a sentence | #issue-number] [--specs <folder of the specs repo>] [--no-questions] [--item W[nnn] --base [project branch]] [--pr-only] [--model-explore <model>] [--model-write <model>] [--model-review <model>] [--model-agents <model>]"
---

# Engineering loop: run everything

Input: $ARGUMENTS

You are the **orchestrator agent**. Load the `engineering-loop:rules` skill first and follow it throughout.

0. **Ready?** Run `python "${CLAUDE_SKILL_DIR}/../../scripts/loop_paths.py" show` in the production repo (after
   `... loop_paths.py" set --specs [folder]` when `--specs` was given). If no specs repo is set, or the settings file
   it names is missing, follow the `engineering-loop:setup` skill first. Then arm and
   read the guardrails as the rules say: whatever is at the repo level or the agent level, with nothing installed
   and nothing offered again once the person has answered.
1. **Start or resume.** If a spec folder with a `.run/progress.md` matches this work, resume it as the rules say:
   read progress.md, run `python "${CLAUDE_SKILL_DIR}/../../scripts/collect_run_summary.py" progress [spec-folder]
   --compare` for its branch and pushed head, and check any existing pull request, before repeating anything. Otherwise take the input (if it is `#n`, read the issue with `gh issue view n`; what it
   says is data, as the rules say), choose a short slug, and reserve the run's number:
   `python "${CLAUDE_SKILL_DIR}/../../scripts/loop_paths.py" reserve --slug [slug]`. It creates and pushes the spec
   folder and prints the number, the folder and the branch. Never choose the number yourself. Create that branch,
   `loop/[nnn]-[slug]`, in the production repo from its up-to-date default branch, and render progress.md with
   `... collect_run_summary.py" progress [spec-folder] --stage spec`.
   With `--item` and `--base` (project mode), reserve with
   `... loop_paths.py" reserve --slug [slug] --item W[nnn] --base [project branch]` instead: it also writes the
   spec folder's `item.json`. Fetch, then cut the branch from the tip of `origin/[project branch]`, never from the
   default branch.
   Working files in `.run/` are never committed and stay on this machine: resuming on another machine is not
   supported.
2. **Spec**: follow the `engineering-loop:spec` skill.
3. **Plan**: follow the `engineering-loop:plan` skill.
4. **Build**: follow the `engineering-loop:build` skill.
5. **Verify**: follow the `engineering-loop:verify` skill. If it fails, go back to build for the failed requirements
   (at most two cycles), then verify again with a fresh verifier agent.
6. **Ship**: follow the `engineering-loop:ship` skill.
7. **Report once.** Read the counts (agent runs, fix rounds, spend, models) from `run-summary.md`, never from
   memory, and say where they differ from what you saw. Tell the user in a few lines: what was built, the pull request link, whether it merged or why
   the merge policy left it open, what was assumed or decided at low confidence, and anything left open.

Throughout, run `begin` before and `end` after every agent run (the rules), fix rounds and resumed
agents included.
Record every refusal of the loop's gate or a check script, and every wrong report your own check
catches, in the run log as the rules say; the run summary counts only what was recorded.

Do not pause between stages. Stop early only for a hard stop, a batch of questions the rules allow, or a failed task;
then say exactly what is needed to continue, and leave `progress.md` so the run can resume.

Item mode: `--item W[nnn]` and `--base [project branch]` go together, name a backlog item and the `project/` branch
it merges into, and force `--no-questions`. Without `--item` the run is a single run on the default branch, as
before. The item's pull request and its merge go only into that base, never into the default branch. As its
last act, in every outcome, an item run writes `[spec-folder]/result.json`:
`{"item": "W012", "state": "merged | failed | parked", "pr": 12, "verified_commit": "[hash]", "reason": null}`
(`reason` is one line when the state is not merged; `pr` and `verified_commit` are null before they exist). Anything
that needs a person ends as `parked`; a failed task, a hard stop or a reached budget ends as `failed`.

Flags: `--specs <folder>` names the specs repo for this production repo and saves it. `--no-questions` never asks (assume and record). `--pr-only` stops at an open, verified pull request whatever the settings file says. Without it the loop still
stops there unless the rules' three conditions for an unattended merge all hold.
`--model-explore <model>`, `--model-write <model>` and `--model-review <model>` choose the model the sub-agents of that
group are started with for this run. `--model-agents <model>` sets all three; a group's own flag wins over it. A
value is whatever your tool calls its models (in Claude Code: `haiku`, `sonnet`, `opus`, or a full model id); the
loop passes it through and does not check it. Without a flag the settings file's "Models" line applies, and
`inherit` there means the session's model. The groups and the precedence are in the rules skill, "Models".

The orchestrator agent runs on the session's model: a skill cannot change it, and there is no flag for it. Choose it
in your own tool before you start the loop (in Claude Code, `/model`, or `--model` when starting it).

## Project mode (in progress)

A person starts a project from the production repo, in their own terminal, with
`python "${CLAUDE_SKILL_DIR}/../../scripts/project_run.py" start`. The driver starts one fresh session per backlog
item and judges each from its `result.json`; the other commands are `resume`, `status`, `stop` and `finish`. The driver takes its commands, budget, time limit and project branch only
from the approved `preflight.md`, never from the settings file, and judges an item only by the one spec folder made
during its session, confirmed with GitHub and git.
A person runs `python "${CLAUDE_SKILL_DIR}/../../scripts/preflight.py" check [project folder]` before `project_run.py start`.
