# Fix rounds, spec changes and their limits

Other files named here are in the rules skill's folder, one level up, unless they are beside this one.

- **Fix round.** Give the path of the file with the real output, the findings or the refusal text (Text goes by file) to the agent that round belongs to (spec: you, the
  spec's writer, with the critic re-run; plan: the same planner agent; build: the agent build step 7 names; a fresh
  one for the last), with its own RUN-LOG line, and record a `fix-round`.
  Re-run only the check that failed, and have a reviewer re-review only what changed. The limits are under Limits.
- **spec.md changed after the spec stage.** The spec critic agent reads the changed requirements again before any work
  goes on, and `check_coverage.py [spec-folder] --stage plan` runs again.

## Limits
- Fix rounds: three per task in build; in spec and plan two, or one for the small class; a round with no blocking finding is the last critic or challenger round; three for CI failures in ship; two build↔verify cycles.
  At most two PLAN GAPs per task; a third marks the task failed and its dependents blocked.
  At most one SPEC GAP (build) per run; a second marks its task failed, with the finding as the reason.
- A task still failing after its rounds and one redirect is marked failed with a diagnosis; it blocks only the tasks
  that depend on it. If any task is failed at the end, do not ship: stop and report.
