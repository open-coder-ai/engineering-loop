---
name: retro
description: Review how the engineering loop itself is performing across recent runs, from the run-summary.md files, and propose changes to agents, triggers and limits. Use when the user asks how the loop is doing or wants to tune it.
argument-hint: "[number of recent runs, default 10]"
---

# Engineering loop: retro

Read the `run-summary.md` of the most recent feature folders across the project's splits in the specs repo (`loop_paths.py show`
prints the project folder; $ARGUMENTS, default 10) and the matching pull
requests (`gh pr view`): were they merged, reverted, or followed by a fix soon after?

Report:
| Agent | Runs | Skipped | Blocking findings | Findings that led to a fix | Wrong reports it made | Share of spend |
| --- | --- | --- | --- | --- | --- | --- |

Then, briefly:
1. Agents that found nothing across the runs: merge into another agent, or narrow the trigger. Never propose removing
   the verifier agent, the tests-first check, or the orchestrator agent's own checks.
2. Agents whose reports were often wrong: their agent file needs work; say what.
3. Small path: share of tasks, share that escalated and why; should the five-file line move.
4. Questions asked and decisions later regretted (reverts, follow-up fixes): what rule would have prevented them.
5. Cost per run against fix rounds and CI failures.

6. Guardrails: refusals per Chock policy across the runs (from the run summaries and `chock status --only log`):
   which policies fire most, which agents trip them, how many needed a person. A policy that often needs a person
   for routine work is a candidate for an allowlist entry; a mistake no policy caught is a candidate for a new one.

Propose edits to the plugin as a list; change nothing unless the user says so.
