# Ship step 1: write run-summary.md

Write `run-summary.md` in two parts:
(a) run `python "${CLAUDE_SKILL_DIR}/../../scripts/collect_run_summary.py" write [spec-folder]`. It counts what the
log holds, with no model: the heading, Started and Finished, Questions and Decisions, every stage row, the Models,
Guardrails, Non-blocking, Blocking tested, PLAN GAPs and Run log repairs lines, and (from the gate's own record and
the plugin's own version) the Tool and Gate refusals lines. A `start` with no return is listed under Unfinished and
the run is not shown as finished: record it with `end`, or `cancelled` for an agent that did not run, and write
again; fix the log, never the summary. With
`--session-result [file]` (the item session's JSON result, once for each) it fills the Spend line from its
`modelUsage` or `total_cost_usd`; give it whenever an Agent result carried no usage. Give it `--ci-state` (`passed`
only when a CI run passed; `not-run` with the reason when CI did not run, as preflight check 5 reports it; else
`unknown`) and `--ci-detail`: the summary's CI line is never "passing" otherwise.
(b) `write` also renders, from the run log, Git (`--repo`, the line counts over each task's commits),
the findings files a `start` event names and `verify.md`: the Task rows, the refusal table, the Duplicate findings
rows, a Tests line and a Verify line. Anything its records do not hold prints `unknown`; no summary agent runs.
Then read the file against progress.md and what you saw in the run; correct by hand only a fact the log cannot
hold, and say what you corrected. `write` prints the template placeholders still to fill (the CI line, Left open); fill them before the
summary is committed.

Then go back to ship step 1.
