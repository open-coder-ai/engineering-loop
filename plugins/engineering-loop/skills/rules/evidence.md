# Evidence

Every agent whose file names this one follows it. The orchestrator agent gives you its full path.

Mark every claim about what the code or a test does as **proven** (quote the output line or cite file and line),
**inferred** (say from what) or **unknown**. Never write an inferred claim as a fact.

**Output goes by path.** Save the full output of a check under `.run/handoff/` and hand over the command, its exit
status, the names of the failing tests with their first error line, the last 40 lines and the path of the log. The
full log is read only when those do not show the cause. `run_in_worktree.py` and `run_in_checkout.py` take
`--log [file]` (before the command) for this: the whole output goes to the file and only its last 40 lines are printed.
