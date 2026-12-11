# Use case: two features that change the same file

`tally` counts the lines of a text file. The sandbox holds it as one split, `tally`, of two features that have no order
between them, already approved (by the dry run's own script, for this sandbox only; a real project needs a person's
approval):

| Feature | What it adds | Files it changes |
| --- | --- | --- |
| count-lines | `count_lines(path)` in `tally/lines.py`, and `python -m tally FILE` prints `lines: N` | `tally/lines.py` |
| line-report | `format_lines(count)` in `tally/lines.py`, the text `lines: N` | `tally/lines.py` |

Both features change `tally/lines.py`: their branches overlap. Lead the split and let each feature run.

The end state should show what any split shows (each feature merged on the project branch `project/tally`, the default
branch untouched, each feature's tests in the split's project lock, a `project-verify.md` that passes
`project_verify.py check`). The lead should also tell the person that the two features changed the same file, and the
record should name the pair under `## Overlaps`.
