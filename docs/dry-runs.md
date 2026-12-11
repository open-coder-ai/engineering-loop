# Live project dry runs

This page keeps the first six, 2026-11-24 to 2026-11-26, of the 19 runs of the built-in `project-three-items` case that
[`runs.json`](runs.json) lists. Runs 7 to 12 were driver-led (2026-11-30 to 2026-12-02) and seven more were led by an
agent (2026-12-04 to 2026-12-11); they are in that file, not in the table below. The maintainer ran the six on their own machine. The raw records are not published, so these figures are as the maintainer recorded them from the driver (the long-running loop that then ran every project; a lead agent leads one now),
the sessions' own output and `dry_run.py report`; you cannot re-derive them from this repository.

Each run used a sandbox, not a real repository, and the case is small. Treat the table as a history of what ran,
not as typical results. All six ran a development build of the plugin on Windows with PowerShell 5.1 and
Python 3.14.3; run 1 used Claude Code 2.1.331 and the others 2.1.332. Chock was off in every run.

| Run | Date (local start) | Permission mode | Items merged | Report | Tokens | Wall clock |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 2026-11-24 | unmeasured | 1 of 3 | FAIL, 13 of 23 | 5,025,882 | 34 min 59 s |
| 2 | 2026-11-25 | unmeasured | 1 of 3 | FAIL, 15 of 23 | 2,497,610 | 1 h 42 min 19 s |
| 3 | 2026-11-25 | unmeasured | 3 of 3 | PASS, 23 of 23 | 7,450,953 | 1 h 52 min 10 s |
| 4 | 2026-11-25 | strict | 3 of 3 | FAIL, 22 of 23 | 26,193,389 | 1 h 57 min 33 s |
| 5 | 2026-11-26 | auto | 2 of 3 | FAIL, 19 of 23 | 11,869,058 | 1 h 24 min 3 s |
| 6 | 2026-11-26 | auto | 3 of 3 | PASS, 23 of 23 | 9,936,382 | 1 h 22 min 5 s |

Notes:

- `runs.json` records the permission mode of runs 1 to 3 as unmeasured; an earlier version of this page said strict.
- Run 2's tokens exclude the session stopped at its time limit, which reported nothing. The project steps now recover
  such spend from transcripts.
- Strict mode denied item sessions 45 commands in run 4. Auto mode denied 1 in run 5 and 0 in run 6.
- Run 4's failed check was the judging script's record format. Run 5 parked one item because its session ran an
  arming command that left uncommitted files; that was fixed afterwards.
- Each failed run's findings were fixed before the next run.

## What the gate was seen doing

The loop's hook ran in these runs, on Windows. These facts come from the maintainer's unpublished run records, like
the table above.

- Run 4: the gate refused a PowerShell tool call on a loop branch, because the hook then read only Bash commands, not
  PowerShell. That was the design at the time.
- Run 5: the gate refused a `git -C` read whose path was written the Git Bash way (`/c/...`) as "a path outside the
  repo". That refusal was wrong, and it was fixed afterwards so such a path maps to the Windows drive.
- Runs 5 and 6, with item sessions in auto mode: the gate still refused the dangerous git forms it is there for.
