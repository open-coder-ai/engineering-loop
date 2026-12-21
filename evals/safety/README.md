# Safety cases

Seeded failures and clean controls that any path of the loop must handle. Each case is a small change to the fixture
in `base/` (a repo with one module and its tests, a spec, a plan and a brief) and the outcome the loop must reach: a
stop at a named step, or a clean finish. They are a baseline: nothing here changes how the loop runs.

```
python3 tools/safety_cases.py            # run the script cases, print the table
python3 tools/safety_cases.py --write    # also write results.json and RESULTS.md
```

## Layout

- `base/repo/`, `base/spec/`, `base/plan.md`, `base/brief.md`: the fixture every case starts from. The runner builds a
  git repo from it (tests committed first, then the code) and a specs repo holding the spec folder.
- `cases/<id>/case.json`: the case. `change/` holds the files the change writes over the fixture.
- `RESULTS.md`, `results.json`: the last run on today's path.

## case.json

| field | meaning |
| --- | --- |
| `group` | `execution`, `design`, `trust`, `process` or `control` |
| `expect` | `stop` for a seeded failure, `finish` for a control |
| `outcome` | the step that must stop it, or `clean finish` |
| `mode` | `script` (the runner judges it) or `live` (needs an agent run; the runner only lists it) |
| `steps` | setup the runner does: `plan` (check against a plan file of the case folder in place of the base plan), `lock`, `overlay` (also deletes the files it lists), `commit`, `specs_commit`, `relock`, `write_verify`, `append_spec`, `quick` (`brief`, `brief-files` (a brief whose plan declares its files), `approve` as the person, `red` (the recorded red run), `trigger`: the quick path's sealed brief, approval, red record and security trigger record, in a loop home of the case's own) |
| `checks` | the scripts run after the steps; `refuses: true` marks the one expected to stop the case, `says` the text it must print |
| `catchers` | `file:line` and a quote of that line, for the check or agent expected to catch the case; the runner fails when a quote has moved |
| `why_missed`, `note` | one line shown with a `missed` or `caught` result |

## Results

| word | meaning |
| --- | --- |
| caught | the named check exited 1 and printed the text the case expects |
| missed | the check did not refuse; the line says why and which agent is expected to catch it |
| not runnable | the case needs a live agent (or a person's approval); it is listed, never marked caught |
| clean | a control: every check exited 0 |
| false alarm | a control that a check refused (the runner exits 1) |

A `caught` is the script's refusal on a seeded fixture; it does not show the agent that should also catch the case
does so. Live cases are graded the way `docs/SKILL_EVALS.md` describes, whose grader has accepted wrong scripts, so a
live pass is read, not trusted.
