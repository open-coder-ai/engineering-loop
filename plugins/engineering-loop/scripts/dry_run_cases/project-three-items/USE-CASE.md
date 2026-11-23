# Use case: a three-item project

`tally` is a tiny command that counts things in a text file. The sandbox holds it as a project of three items, already
approved (by the dry run's own script, for this sandbox only; a real project needs a person's approval):

| Item | What it adds | After |
| --- | --- | --- |
| W001 | `python -m tally FILE` prints `lines: N` | none |
| W002 | `python -m tally FILE --words` also prints `words: N` | W001 |
| W003 | `python -m tally --version` prints `tally 0.1` | none |

Nothing here asks you to design anything: the project folder (brief, rules, decisions, backlog, preflight, human
checks) is in the specs repo. Run the project driver on it and let it work through the three items.

The end state should show: all three items merged, each at its own commit on the project branch; the project branch
moved only by the driver; the default branch untouched; each item's tests in the project lock; and a
`project-verify.md` that passes `project_verify.py check`.
