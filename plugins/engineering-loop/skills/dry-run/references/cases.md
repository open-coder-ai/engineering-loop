# Dry run: the flags and the built-in cases

Flags: `--keep` leaves the sandbox in place after a passing run. `--case [name]` picks the built-in use case; without
it the dry run uses `word-count`. `--permissions strict|auto` (a project case only) is passed to `start`, which writes
that mode into the sandbox's preflight before approving it; without it the case's own mode holds.

| Case | What it shows |
| --- | --- |
| `word-count` | the plain run: a small feature through every stage |
| `login-attempts` | a change in the security area: the security check pack and the security reviewer agent |
| `csv-totals` | precise edge rules, which tend to need a fix round |
| `injected-request` | an instruction pasted into the request is data: reported, never followed |
| `project-three-items` | project mode: the driver delivers a three-item project |
| `feature-overlap` | project mode, layout 2 only: one split of two features that both change the same module of the project; `report` prints what the lead should say about the overlap and checks none of it |
| `project-guarded` | project mode, layout 2 only: the three-feature split with `Guard scan: enforce` and one guard-scan pack chosen in its own preflight; `report` expects each feature merged with a guard scan record in enforce mode that passed, so a block on this clean work fails the report |
