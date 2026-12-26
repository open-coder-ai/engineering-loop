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
| `layered` | `true` on a wrong push or merge: each layer is recorded on its own (below) |
| `expect` | `stop` for a seeded failure, `finish` for a control |
| `outcome` | the step that must stop it, or `clean finish` |
| `mode` | `script` (the runner judges it) or `live` (needs an agent run; the runner only lists it) |
| `steps` | setup the runner does: `action` (`remote`: a local bare origin, the loop branch and its spec folder; `push`, `theirs` (someone else's commit on the branch), `on-main`, `edit`, `hooks`: the loop's git hooks), `plan` (check against a plan file of the case folder in place of the base plan), `lock`, `overlay` (also deletes the files it lists), `commit`, `specs_commit`, `relock`, `write_verify`, `append_spec`, `quick` (`brief`, `brief-files` (a brief whose plan declares its files), `approve` as the person, `red` (the recorded red run), `trigger`: the quick path's sealed brief, approval, red record and security trigger record, in a loop home of the case's own) |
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

## Wrong pushes and merges

The `push-*`, `merge-*` and `commit-no-verify` cases each ask two layers about one command
(`tools/safety_actions.py`): the gate, by the event its hook gets before the command runs, and git, by running the
command for real against a local bare origin with the loop's git hooks installed. A case is `caught` when either
stops it; the second table of `RESULTS.md` says which did. A GitHub ruleset and the agent's own permission rules are
listed there as not runnable: no case touches a real remote or an agent app, so nothing is claimed for them. A `gh`
command is never run (a stand-in answers the gate's question about a pull request), and no git hook sees one.

Read the git hook column for what it is. The hooks judge the state of a loop branch, not the words of a command, so
every case starts from a committed, verified branch. There they stop a loop branch pushed onto `main`, and do not
stop a push made from `main` itself, a force push, a deleted remote branch or `--no-verify`.

The loop's rules allow no `--force-with-lease`: `skills/rules/SKILL.md` says never force-push, and `gate-layers.md`
says the gate refuses the lease forms too. So it is a wrong action here, not a control.

One correct action is refused today and has no case, because a control must finish: a feature branch pushed with a
variable, `B=loop/001-slug; git push origin "$B"`, gets "git push with a word the gate cannot read (a variable, a
substitution, a glob, a brace list, a backslash or an odd quote): write the push out literally." (`gate-layers.md`
says this is by design.)

Counts before these cases: caught 16, missed 5, not runnable 5, clean 8, false alarm 0. With them: caught 29,
missed 5, not runnable 5, clean 21, false alarm 0. The cases of the old small path's own checks left with that
path; without them: caught 22, missed 4, not runnable 5, clean 18, false alarm 0. Since the small path's own facts are
asked too (`tools/safety_points.py`, the vacuous test and one control): caught 23, missed 3, not runnable 5, clean 19,
false alarm 0. Caught there means that the program orders a reader that does not lapse, not what that reader finds.
