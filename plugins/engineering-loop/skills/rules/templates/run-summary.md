# Run summary [feature]: [title]

- Result: [merged #PR | PR open #PR | stopped: reason] · Started [time] · Finished [time]
- Tool: [filled by collect_run_summary.py write]
- Questions asked of the user: [n] · Decisions made: [n] ([n] low confidence: D..)

| Stage | Agents run | Agents skipped (why) | Findings per agent (blocking / non-blocking) | Wrong reports the orchestrator agent caught | Fix rounds | Spend |
| --- | --- | --- | --- | --- | --- | --- |
| spec | | | | | | |
| plan | | | | | | |
| build | | | | | | |
| verify | | | | | | |
| ship | | | | | | |

- Models: lead [w] · explore [x] · write [y] · review [z]

| Task | Path (small / full / escalated: why) | Files declared / actual | Code lines added / removed | Test lines added / removed | Rounds | Commit(s) |
| --- | --- | --- | --- | --- | --- | --- |

- Guardrails: [repo: policies armed · agent: plugins found, or "none (instructions only)"]

| Policy | Refusals | Agent | Where (pre-tool / commit / CI) | Fixed in rounds | Needed a person |
| --- | --- | --- | --- | --- | --- |

- Non-blocking findings: [n] returned · branch review verdicts on [n]: [n] fix before merge, [n] leave (or: verdicts: none recorded)
- Blocking findings tested: [n] reproduced, [n] security routed without reproduction, [n] sent back to their reviewer once, [n] withdrawn by their reviewer, [n] stood with evidence (or: none recorded)
- PLAN GAPs: [task ×n, ...] (or: none recorded)
- Run log repairs: [line n, n bytes dropped (sha256 first 12)] (or: none recorded)
- Duplicate findings: [none] (or, one row per file and line two agents both raised: [path:line: agent + agent])
- CI: [runs, failures fixed] · Left open (non-blocking): [list]
