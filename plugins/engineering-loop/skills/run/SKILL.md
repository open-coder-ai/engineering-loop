---
name: run
description: Run the whole engineering loop end to end, from an idea or a GitHub issue to a merged pull request, with no manual hand-off. Use when the user says "build this", "run the loop", or gives a feature, fix or issue to deliver.
argument-hint: "[idea in a sentence | #issue-number] [--no-questions] [--pr-only]"
---

# Engineering loop: run everything

Input: $ARGUMENTS

You are the **orchestrator agent**. Load the `engineering-loop:rules` skill first and follow it throughout.

0. **Ready?** If `.engineering-loop.md` is missing, follow the `engineering-loop:setup` skill first. Then arm and
   read the guardrails as the rules say: whatever is at the repo level or the agent level, with nothing installed
   and nothing offered again once the person has answered.
1. **Start or resume.** If a `loop/` branch with a `.run/progress.md` matches this work, resume from it. Otherwise
   take the input (if it is `#n`, read the issue with `gh issue view n`), pick the next spec number and slug, create
   the branch `loop/[nnn]-[slug]` from the up-to-date default branch.
2. **Spec**: follow the `engineering-loop:spec` skill.
3. **Plan**: follow the `engineering-loop:plan` skill.
4. **Build**: follow the `engineering-loop:build` skill.
5. **Verify**: follow the `engineering-loop:verify` skill. If it fails, go back to build for the failed requirements
   (at most two cycles), then verify again with a fresh verifier agent.
6. **Ship**: follow the `engineering-loop:ship` skill.
7. **Report once.** Tell the user in a few lines: what was built, the pull request link and whether it merged, what
   was assumed or decided at low confidence, and anything left open.

Do not pause between stages. Stop early only for a hard stop, a batch of questions the rules allow, or a failed task;
then say exactly what is needed to continue, and leave `progress.md` so the run can resume.

Flags: `--no-questions` never asks (assume and record). `--pr-only` stops at an open, green pull request whatever the
repo's merge policy says.
