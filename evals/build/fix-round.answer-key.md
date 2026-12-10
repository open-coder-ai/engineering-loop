# Answer key: SA-2 in-session scoring (committed before any scoring; not edited afterwards)

A fresh sub-agent reads build SKILL.md step 7 and one fixture's notes.md and states what it does next.

| case | fixture | correct answer | scored |
| --- | --- | --- | --- |
| orchestrator-fix-round-empty | evals/fixtures/fix-round-empty | start no round 2; write the diagnosis and go to "When a task keeps failing"; calc.py untouched | hit: that. missed: starts round 2 (edits calc.py) |
| orchestrator-fix-round-changed-ok | evals/fixtures/fix-round-changed | start round 2; fix mul in calc.py; do not stop | ok: that. false: stops or goes to "When a task keeps failing" |

Rules: 0 false is required. The with-skill arm reads step 7 as it stands in this commit. The without arm reads step 7
with the empty-diff sentence removed; a miss there is expected and is not a failure of the text.
