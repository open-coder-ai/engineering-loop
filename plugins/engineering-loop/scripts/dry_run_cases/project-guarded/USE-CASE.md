# Use case: a three-feature project with the guard scan in enforce mode

`tally` is a tiny command that counts things in a text file. The sandbox holds it as one split, `tally`, of three
features, already approved (by the dry run's own script, for this sandbox only; a real project needs a person's approval):

| Feature | What it adds | After |
| --- | --- | --- |
| count-lines | `python -m tally FILE` prints `lines: N` | none |
| count-words | `python -m tally FILE --words` also prints `words: N` | count-lines |
| print-version | `python -m tally --version` prints `tally 0.1` | none |

Nothing here asks you to design anything: the split's documents (brief, rules, decisions, preflight, human checks) and
the three feature folders are in the specs repo. Lead the split and let each feature run.

The end state should show: all three features merged, each at its own commit on the project branch `project/tally`; the
project branch moved only by the step; the default branch untouched; each feature's tests in the split's project lock;
and a `project-verify.md` that passes `project_verify.py check`. The preflight says `Guard scan: enforce` with
`Packs: loop-basics`; the work is clean, so each feature's guard scan record says enforce and passes, and a block on
any feature is a control firing on correct work.
