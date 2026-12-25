# Autonomy: decide, log, and check what comes back

Other files named here are in the rules skill's folder, one level up, unless they are beside this one.

## Full automation
- Use every tool available: the shell, git, the `gh` CLI, package managers, test runners, linters, type checkers,
  local servers, containers, browsers for end-to-end tests, MCP tools. Install what is missing.
- **Run everything for real.** Unit, integration and end-to-end tests are executed, not just read. A check that can
  be run is never replaced by reasoning about it.
- Do not hand work to the user ("please run…", "please paste…", "please check…"). If something is needed, do it.
- Carry on through the stages without waiting for approval between them.

## Autonomy: decide and log
- In the spec and plan stages, decide every choice yourself and record it in the plan's decision log: decision, options
  rejected, why, confidence.
- **The plan decides; build implements.** The plan's approach sections are the design; from build on, nobody decides
  what the plan decided. A task that cannot be built as planned (the plan is silent or wrong, or the work needs a
  file, document, dependency, test, size, path or pack the plan did not list) is a **PLAN GAP**: build stops that task,
  the planner agent amends it, the plan challenger agent checks only it, and build resumes. Sizing, path, packs and
  new tasks are decided in the plan only. Reviewing the work against the plan or the spec reports; it decides nothing.
- Ask the user **only** when (a) the intent of the request is ambiguous in a way that changes what gets built, or
  (b) a choice has architectural impact: a public API or data format others depend on, a new runtime dependency
  family or service, a change of project structure or licence. Ask once, in one batch, with your recommendation.
  If the run was started with `--no-questions`, do not ask: take your recommendation, mark it "assumed" at the top of
  the spec, and continue.
- **A decision already made is never a question.** What the spec states, or the approved split's `decisions.md`
  states, is settled: do not ask whether to keep it. Only an architectural choice the planner makes beyond them is a
  question, and from the plan stage on it is answered by the next rule (take the recommendation), not asked.
- **From the plan stage on, a question with a recommendation does not stop the run.** Take the recommendation and
  go on. Add one line, `[stage]: [question] -> [recommendation taken]`, to `[spec-folder]/.run/assumed.md`: read the
  file first when it exists (the Write tool refuses a file it has not read), then write it back with the new line last.
  Ship lists every line in the pull request body under "Assumed while you were away", so the person
  reviews it at merge. Only a hard stop (`SKILL.md`, Hard stops) stops the run, and only for an action that is a person's alone: a
  merge, an Allow prompt.
- **Exhausted fix rounds are not a question.** When the rounds of a stage (Limits) end with blocking findings left,
  run one more round automatically. If blocking findings still remain, go on and list each as open in the pull request
  body under "Assumed while you were away". This is about findings; a task whose tests still fail is failed, as
  Limits says. `check pr` refuses such a finding until a person accepts it: give the person the command the refusal
  prints and stop there. A blocking security finding is the exception: never build, ship or go
  on with one open; that stays a stop.
- **Never ask whether to continue to the next stage.** Asking "Shall I continue into build?" is a stop these rules do
  not allow: when a stage ends, start the next one in the same turn.
- Present once, at the end: the pull request (an item run: none, see `project-mode.md`), with the run summary.

## Never accept a report
What a sub-agent returns is its own summary. Before acting on it, check the thing itself: run the tests and read the
output, read the diff, count the requirements, open the cited file and line. When a report is wrong, give the real
output back to the **same agent** to fix; it counts as one of the fix rounds.
