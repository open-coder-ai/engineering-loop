# Repeating an agent-led project case (`dry_run.py repeat`)

`dry_run.py repeat --case project-three-items --runs K --variants a,b --usd U --total-usd T [--model M]` and the four
`--model-*` flags (as for `start`; every lead is told them, to pass to `project_step.py start`; `--dry` needs none) runs K agent-led
dry runs of each wording of the request part of the lead's prompt, one at a time, each in a fresh sandbox (start, lead, report). The
wordings are data (the case's `variants.json`: templates; `as-written` is the code's own wording, unchanged; the slash
skill name and the sandbox's facts stay fixed in code); a name not in the file is refused. Spend is each session's own `total_cost_usd`, or `unmeasured`, never an estimate. A run is not started when the
spend so far (a run with no figure counts its own `--usd`) plus its `--usd` would cross `--total-usd`. The report counts,
per check, the runs that passed it, in all and per wording, and is saved as `repeat-report.json` beside the sandboxes,
each of which is kept and needs its own `dry_run.py clean <dir>` (a run whose checks did not pass is kept as a failed
report's is: only `clean --failed-too`, a person's step, removes it). `--dry` prints every run's command and caps and the sum of the caps, and starts no
session. It is a person's command, as `lead` is: a session never starts it.
