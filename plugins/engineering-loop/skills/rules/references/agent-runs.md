# Agent runs: starting, logging, fixing, sizing, limits

Other files named here are in the rules skill's folder, one level up, unless they are beside this one.

## Starting agents
- Every other agent is a plugin sub-agent (`engineering-loop:<name>`), started with a fresh context. Give it only
  the inputs the stage skill lists for it. Agents exchange **files**, never conversation; one agent never sees another's reasoning.
- **Do not read agent files.** The host gives each sub-agent its own file; never open `skills/*/agents/*.md` yourself
  to build a prompt (in the fresh-session fallback below, pass the agent file's path without reading it). An agent file that names
  `findings-format.md` or `evidence.md` cannot find it alone: put its full path in the prompt. Before the first agent of a session read `models.md`.
- **Starting an agent, by tool.** The stage skills write the Claude Code name, `engineering-loop:<name>`.
  - Claude Code: the sub-agent `engineering-loop:<name>`.
  - Cursor: the plugin's sub-agent `<name>`.
  - Copilot: it reads the Claude Code plugin; use the sub-agent if your tool lists it.
  - Codex, Devin, Factory Droid, Kimi Code, OpenHands, Grok, Goose, Antigravity, and any tool or session where the named sub-agent is not available: start a fresh
    session of the same tool, non-interactive where it has such a mode, and give it the agent's file
    (`skills/<stage>/agents/<name>.md` in the plugin) as its instructions, with only the inputs that file lists.
    Never continue an agent's work in your own session instead: the separate context is the point.
- An agent gets its own session when it must *not know* something (the test author agent must not see the
  implementation; a reviewer must not see the reasoning behind the code). If nothing needs hiding, do not start an agent.
- No tool has been verified to give agents separate credentials, file permissions or network access: the build and
  review agents share this session's. That is why the driver's delivery of an item needs GitHub's own required checks.

## Run log, fix rounds and spec changes
- **Run log.** Around every agent run, a fix round, a resumed agent, the small path and quick work included, a hook on
  the Agent tool (`run_log_hook.py`) writes the agent's `begin` and `end`; you run neither (a second `begin` by hand
  for an agent the hook recorded is refused, so the start is never counted twice).
  Put one line in the agent's prompt, `RUN-LOG: spec=[spec-folder] stage=[stage] agent=[name] [task=T[nn]]
  [findings=[file]] [head=[commit]]` (`run-log.md`, Agent calls), and give the call its `model`. Before the agent
  starts the hook checks the budget and records the `start` (a reached budget, a call with no `model`, or an
  unreadable run log refuses it: start nothing); when it returns it records the `agent` return with the tokens the tool reported (none reported: "unmeasured"; never
  estimate). It prints one line each time, `[plan] planner started` and `[plan] planner done 12m30s`. A line that says
  a record was not made means you record it by hand, with the same flags (`run-log.md`, Recording by hand). Your own
  check of a return that shows it wrong: `end --amend --wrong-report`. `write` refuses while a `start` has no `agent` or
  `cancelled` record; check that every committed task has a build agent run (`run-log.md`, Before `write`). The
  other record kinds and `collect_run_summary.py save-findings` are in `run-log.md`, read where a stage names it.
- **Fix round.** Give the real output, the findings file or the refusal text to the agent that round belongs to (spec: you, the
  spec's writer, with the critic re-run; plan: the same planner agent; build: the agent build step 7 names; a fresh
  one for the last), with its own RUN-LOG line, and record a `fix-round`.
  Re-run only the check that failed, and have a reviewer re-review only what changed. The limits are under Limits.
- **spec.md changed after the spec stage.** The spec critic agent reads the changed requirements again before any work
  goes on, and `check_coverage.py [spec-folder] --stage plan` runs again.

## Sizing: agents only when the work needs them
Each task in the plan has a sizing block of facts.
- **Small task**: five files or fewer, one module, and "no" to public interface (as `scripts/quick_path.json` defines
  it), data or migration, and config or CI.
  One builder agent writes tests then code; one reviewer agent.
- **Full task**: anything else, and every task the plan marks "Risk: high". Separate test author agent and
  implementer agent; reviewer agent.
- On either path the security reviewer agent also runs, in its own session, when the selection of check packs says
  so (see `check-packs.md`).
- The path is the plan's `→ small` or `→ full`. A diff that exceeds the block or touches an undeclared area is a PLAN
  GAP. Two wrong reports caught by your own check, or the reviewer agent saying a test does not test its requirement,
  report it to the planner as a PLAN GAP (the planner changes the path).
- **Size class** (small, normal, large): the spec's Size line names it and `check_coverage.py` checks it (`--stage spec`, then `--stage plan`; the code is `check_size.py`) against the requirement and task counts (small: up to 3 requirements and 1 task; normal: up to 20 and 8; large: more). Small with its one task `→ small` and not high risk is quick work: it skips the plan challenger agent; the plan reviewer agent checks the plan's existing files (a
  created file's line says "not yet"); you check every untrue document has a task. The class sets only the number of fix rounds in spec and plan (small 1, normal and large 2); it never skips the tests-first rule, red records, the security review when the plan or the diff names it, the plan reviewer or the verifier.
- Start an agent on a trigger, not by default. After a fix, re-review only what changed.

## Limits
- Fix rounds: three per task in build; in spec and plan two, or one for the small class; a round with no blocking finding is the last critic or challenger round; three for CI failures in ship; two build↔verify cycles.
  At most two PLAN GAPs per task; a third marks the task failed and its dependents blocked.
  At most one SPEC GAP (build) per run; a second marks its task failed, with the finding as the reason.
- A task still failing after its rounds and one redirect is marked failed with a diagnosis; it blocks only the tasks
  that depend on it. If any task is failed at the end, do not ship: stop and report.
- **Budget.** Every run has a budget, "Budget per run" in the settings file: a number of agent runs and, where the
  tool reports them, tokens. Before starting each agent, run
  `python "${CLAUDE_SKILL_DIR}/../../scripts/collect_run_summary.py" budget [spec-folder]`. On exit 1 ("budget:
  REACHED") start no more agents and record no `start`: update progress.md (the `progress --render` command), commit the specs repo, and report to the
  user what was used and what is left to do. `begin` makes this check and, on exit 0, records the start in the same
  call; use it in place of the two, then start the agent. Agents started together are each checked and recorded in turn, so the
  count includes the ones still running. A run with a limit of N may start N agents. If you recorded a `start` and
  then did not run the agent, record `cancelled` for it (same stage, agent and task) so the run summary does not
  list it as unfinished. Before a re-dispatch that names the same `--findings-file` as a run that crashed and never returned, record
  `cancelled` for that run first (`begin` refuses the file while that start is open, and prints the command). Never raise the limit yourself, and never stop recording agent runs to stay under it. A run that reported no token count
  is warned of and does not stop the next start: the token limit counts the known tokens, and only the agent-run limit
  holds the rest. The loop never raises or removes a limit itself.
- **Handoff.** When the tool reports this session's own token count and it passes the handoff threshold (150,000
  tokens, unless the user names another), start no agent: write `progress.md` as the `.run/` rule (`specs-repo.md`) says (stage [stage]), commit the
  specs repo, and report `handoff` to the user with what is done and what is left. A new session resumes it (`SKILL.md`, Resume).
  Where the tool reports no token count, do not guess one: the run summary says "unmeasured".
