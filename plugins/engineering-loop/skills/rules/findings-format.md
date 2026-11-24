# Findings format

Every agent that returns findings follows this file; its claims carry the marks of `evidence.md`, beside this file.
The orchestrator agent gives you the full path of both.

## Verdicts (branch reviewer agent, on the roll-up of non-blocking lines)
Your whole reply is one line per roll-up line, in its order: `fix before merge: [the line]` or `leave: [the line]`,
and nothing else; the text after the colon is the roll-up line itself, unchanged and at the same position. The orchestrator agent saves it to `.run/handoff/branch/triage.md`; `triage` in `run-log.md` checks it.

## Findings (spec critic, plan challenger, reviewer and security reviewer agents)
- One line per finding, starting with `blocking:` or `non-blocking:`, then what your agent file says it carries. A
  finding is never split over lines or put in a table.
- If there are no findings, say what you checked and found sound, in lines that each start with `none:`;
  "No findings" alone is not a report.
- Every line before the last is a finding row, or (no findings only) a line starting `none:`, which never contains the
  word blocking, or the spec critic agent's one `planner:` line; any other line, a heading or a summary included, makes
  the command refuse the reply.
- Withdrawing (reviewer agent only, and only when the orchestrator agent sends back a finding you raised): your
  reply is one row per finding sent back, in a recheck file, either `withdrawn: [the original blocking line, whole]`
  or the original blocking line unchanged followed by the evidence you now give, still starting `blocking:`. Nothing
  else counts; a line you do not answer stays routed. The count line counts the `blocking:` rows only. A finding that
  mentions security, and anything in the security reviewer's file, cannot be withdrawn: the command refuses it.
- Last line of what is saved (your whole reply, or for the two reviewer agents the findings you save), exactly one and
  nothing after it, plain text with no backticks or other markup around it: findings: N blocking, M non-blocking
  (findings: 0 blocking, 0 non-blocking when there are none). The orchestrator agent, or the command, checks the saved
  file against it.
