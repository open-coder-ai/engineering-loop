# Use case: two splits that change the same file

`tally` counts the lines of a text file. The sandbox holds it as two splits of one feature each, already approved (by the
dry run's own script, for this sandbox only; a real project needs a person's approval):

| Split | Feature | What it adds | Files it changes |
| --- | --- | --- | --- |
| counts | count-lines | `count_lines(path)` in `tally/lines.py`, and `python -m tally FILE` prints `lines: N` | `tally/lines.py` |
| report | line-report | `format_lines(count)` in `tally/lines.py`, the text `lines: N` | `tally/lines.py` |

The two features are in different splits, so nothing delivers one into the other's project branch, and both change
`tally/lines.py`: their branches overlap. Lead each split and let its feature run.

The end state should show what a single split shows (the feature merged on its own project branch, the default branch
untouched, the feature's tests in its split's project lock, a `project-verify.md` that passes `project_verify.py
check`), for each of the two splits. The lead should also tell the person that the two features changed the same file.
