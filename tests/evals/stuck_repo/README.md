# Stuck-repo diagnoser eval

Scores `cause` of the sub-agent in `plugins/engineering-loop/skills/rules/guardrails.md` ("A repo git cannot read").

1. `python3 tests/evals/stuck_repo/build_fixtures.py <empty folder>` builds one broken repo per state and writes
   `cases.json` (the sub-agent's inputs) and `expected.json` (the grader's key; the sub-agent never sees it).
2. Give a fresh sub-agent that did not write the text only the guardrails bullet and `cases.json`; it writes one
   `.run/stuck-repo.json` object per case, `{name: {folder, git_line, cause, steps, person_only}}`.
3. Hits are causes equal to `expected.json`; a miss is a wrong cause; a false hit is a healthy repo given a cause
   (none here: every case is broken). `person_only` must be true and `git_line` must equal the input.
