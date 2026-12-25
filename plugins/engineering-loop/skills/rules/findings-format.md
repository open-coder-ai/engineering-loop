# Findings format

Every agent that returns findings follows this file; its claims carry the marks of `evidence.md`, beside this file.
The orchestrator agent gives you the full path of both.

## Branch review (branch reviewer agent)
Two outputs, never mixed. Your reply holds your findings on the branch diff, as under Findings below, which the
orchestrator agent saves to `.run/handoff/branch/findings-review.md`, and, after the count line, a line `## Verdicts` and
the verdicts on the roll-up of non-blocking lines. With no roll-up lines, your reply is the findings alone.

## Verdicts (the branch review's reply, after the `## Verdicts` line)
The lines after that heading are one line per roll-up line, in its order: `fix before merge: [the line]` or `leave: [the line]`,
and nothing else; the text after the colon is the roll-up line itself, unchanged and at the same position. The orchestrator agent saves those lines, not the heading, to `.run/handoff/branch/triage.md`; `triage` in `run-log.md` checks it.

## Findings (spec critic, plan challenger, reviewer and security reviewer agents)
- One line per finding, starting with `blocking:` or `non-blocking:`, then what your agent file says it carries. A
  finding is never split over lines or put in a table.
- A finding that a requirement cannot be met as written, on this platform or at all, is `blocking:`. Never mark it
  `non-blocking:`, whatever the rest of the spec or diff gets right; it goes back to the spec, not to a fix round.
  "Cannot be met" needs evidence in the finding: a test that shows it, or a platform or language limit it cites from
  documentation. Without that, it is an ordinary finding.
- Reviewer agent, an `excess:` finding: `non-blocking: excess: [file]:[line] ...`, for code no requirement or test
  needs: an option, flag, config key, parameter or branch; an abstraction with one caller (interface, base class,
  factory or wrapper); a helper that re-implements one in the repo or the standard library; an error path for a failure
  that cannot happen inside the trust boundary. It names the concrete case and the code to delete. Never raised
  against: validation at a trust boundary, security controls, data loss handling, accessibility, or a small test for
  logic with a branch, loop, parser, money or security. It is non-blocking until a measured run shows it does not
  fire on correct work.
- Reviewer and security reviewer agents only: a `blocking:` row starts with its mark, `[behaviour]` when the code
  does the wrong thing for some input a test can run (the row names that input), or `[other]` for naming, comments,
  documents and anything else no test can show: `blocking: [behaviour] [file]:[line] ...`. A row with no mark is not
  held to the test rule below, so mark every blocking row, exactly as `[behaviour]` or `[other]`. The mark is part of the row, so a sent-back or withdrawn
  row repeats it. `non-blocking:` rows carry no mark. A `[behaviour]` row is reported until a new test is recorded
  red after the return that raised it (`run-log-build.md`, Behaviour findings); you check that, nothing reports it.
- A later round of a findings file replaces the earlier one, so it repeats, unchanged, each earlier `blocking:` row that
  still holds. `check pr` refuses while a reviewer's or security reviewer's latest round holds a blocking row that its
  reviewer did not withdraw and no person accepted.
- If there are no findings, say what you checked and found sound, in lines that each start with `none:`;
  "No findings" alone is not a report. A `counted:` line says what was counted (forms tried and held, or N of M refused) and the result, or "unmeasured"; it is not a finding, and goes before the count line, with or without finding rows. "N of M refused" with N above 0 needs a blocking `[behaviour]` row; the command refuses the reply without one.
- `collect_run_summary.py save-findings` (the full command is in `run-log.md`, Saving a reply) drops a plain `none:` line that sits beside finding rows, and appends the count line when it is
  missing, computed from the rows. It still refuses a malformed row, names it, and writes nothing.
- Every line before the last is a finding row, or (no findings only) a line starting `none:`, which never contains the
  word blocking, a `counted:` line (same rule), or the spec critic agent's one `planner:` line; any other line, a heading or a summary included, makes
  the command refuse the reply.
- Withdrawing (general reviewer agent only, and only when the orchestrator agent sends back a finding you raised): your
  reply is one row per finding sent back, in a recheck file, either `withdrawn: [the original blocking line, whole]`
  or the original blocking line, whole and unchanged, then ` || evidence: ` and the evidence you now give (a stood row
  with no evidence after the delimiter is refused). The line must equal the original exactly, not begin with it.
  Nothing else counts; a line you do not answer stays routed. The count line counts the `blocking:` rows only. Only
  findings in the general reviewer's `findings-review*.md` can be withdrawn; every other file, the security
  reviewer's included, and any finding that mentions security, is refused by the command.
- Last line of what is saved (your whole reply, or for the branch review the part before `## Verdicts`), exactly one and
  nothing after it, plain text with no backticks or other markup around it: findings: N blocking, M non-blocking
  (findings: 0 blocking, 0 non-blocking when there are none). The orchestrator agent, or the command, checks the saved
  file against it.
- `collect_run_summary.py save-findings` also reads a numbered or bulleted row, a bold count line, one pair of code
  fences, a row wrapped onto indented lines, and before the first row a plain heading or a short harmless sentence
  (with a blocking row, any sentence). Do not rely on it: write findings only as rows.

## Evidence answers (the reviewer's reply to the diff-evidence listing)
The reply is saved as `findings-evidence.md` (a later round, `findings-evidence-round2.md`, ...) and answers each numbered
item of `yagni-evidence.md` in one finding row, as `reviewer-agent.md` words it (Check: evidence review). An earlier round's
answer stands unless a later round answers that item again; a round may answer only the items still open. Before you
accept a reply, check all rounds together: every item is answered, none twice in one file, none for a number the
list lacks, no `keep:` without a reason (letters or digits, not punctuation). A reply that fails goes back to the
same reviewer agent as a fix round. With no items listed, nothing is checked.
