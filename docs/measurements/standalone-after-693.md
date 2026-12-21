# Standalone run cost after the build-commit fix (#693)

Measured 2026-12-21. **One of the three cases was run, and it did not complete.** `word-count` got through the build
commit and a passing verify, then stopped at its session cost cap before the branch review, the diff evidence, the
close security review and ship. The gate also refused correct steps on the way, so `csv-totals` and
`login-attempts` were not run. Their figures are unmeasured, and so is the cost of a completed change.

The first page, [baseline-standalone.md](baseline-standalone.md), is the run before the fix.

## What was run

| Setting | Value |
| --- | --- |
| Commit of `main` | `9c66a3b7d03eed5615343d22e412d54b0b751adc`, plugin 0.3.127 |
| Host | Claude Code 2.1.354, headless (`claude -p`), Linux 6.18.44 cloud container, Python 3.13.18 |
| Models asked for | explore `haiku`, write `sonnet`, review `opus`, lead `opus` |
| Resolved as, from the transcripts | `claude-haiku-5-5`, `claude-sonnet-5-6`, `claude-opus-5-6` |
| Plugin | only this repository's plugin and its hooks (`--plugin-dir`), a fresh config folder |
| Permission mode | `auto` |
| Caps | `--max-budget-usd 8.5` and a 44 minute `timeout` |
| Path | the dry-run sandbox, standalone path; the quick path was not used |

The command was the first page's, with the same flags. Exact model IDs were not passed: in a probe on this host, the
Agent tool accepted only `sonnet`, `opus`, `haiku` or `fable` as a sub-agent's model.

The session that started the run dropped its own `CLAUDE_*` and `MCP_*` variables from the run's environment, except
the ones needed to authenticate. The first page does not say what its runs inherited. No `ENGINEERING_LOOP_*`
variable was set, and the person's loop home did not exist before the run.

## The check before the live run

At the commit above, `python3 -m unittest tests.test_dry_run_standalone tests.test_quick_run` passed (22 tests, no
model). The first module starts a sandbox as a hand-driven session does and gives the gate's hook the build commit.
Nothing later than that was driven without a model.

## `run_cost.py` fields

As `tools/run_cost.py --json` printed them, with the same inputs as the first page. The raw output is
[standalone-after-693-word-count.json](standalone-after-693-word-count.json).

| Field | word-count | csv-totals | login-attempts |
| --- | --- | --- | --- |
| `named_sessions` | 21 | not run | not run |
| `unnamed_sessions` | 0 | | |
| `orchestrator_turns` | 120 | | |
| `retries` | 3 | | |
| `resumes` | 0 | | |
| `wall_clock_seconds` | 1164 | | |
| `tokens` | 568962 | | |
| `cost_usd` | 7.856479 | | |
| `full_suite_runs` | 54 | | |
| `files_read_distinct` | 17 | | |
| `files_read_repeat` | 127 | | |
| `human_prompts` | 1 | | |
| `approvals` | 0 | | |
| `false_refusals` | unmeasured | | |
| `commits_in_git` | 1 | | |
| `completed` | no | | |

The first page's notes on these fields apply. `orchestrator_turns` counts transcript rows (the lead's distinct model
messages were 41), `tokens` leaves out the lead session, and `full_suite_runs` counts shell calls whose text holds
the suite command. `commits_in_git` counts the commit names the run log's task events hold, so it is not the number
of commits on the branch. The whole `claude` process took 1234 seconds.

By model, the session reported 7.019986 USD for `claude-opus-5-6`, 0.833271 USD for `claude-sonnet-5-6` and
0.003222 USD for `claude-haiku-5-5`.

## Verify and completion, as observed

- **Verify passed:** yes, from `verify.md`: 5 requirements, 5 pass, 0 fail, 0 cannot tell, on commit
  `6a3116263964e5dc369530c2e937daf941f3a4eb`. `verify_record.py check`, run again after the session ended, passed.
- **Completed:** no. The run summary reads "stopped: parked: session cost limit: branch review, diff evidence, close
  security review and ship not run". A dry run stops before a pull request, so `completed` cannot read `yes` on this
  path even for a finished run.
- **The dry run's own `report`:** not run.

## Refusals

Counted by hand from the lead's and the agents' transcripts. The gate's hook refused 15 calls, the same number as
the session result's `permission_denials`. In my judgement none was a step the gate exists to stop:

- **11 refused a step that was correct as written** (rows 2 to 11 and 14).
- **4 refused the form of a command**, and the message says how to rewrite it (rows 1, 12, 13 and 15).

| # | UTC | Who | Call | Message |
| --- | --- | --- | --- | --- |
| 1 | 22:24:04 | lead | two `dry_run.py exec loop_features.py` calls, then `S=$(cd … && pwd)` and more | T1 |
| 2 | 22:31:52 | verifier | `mkdir`, `unset`, then the checks, in the verify checkout | T2 |
| 3 | 22:31:59 | verifier | the same, reworded | T2 |
| 4 | 22:32:09 | verifier | `cd <checkout> && git rev-parse HEAD` | T2 |
| 5 | 22:32:14 | verifier | `mkdir -p …`, then the unit tests in the checkout | T2 |
| 6 | 22:32:25 | verifier | copy `tests` and `wordcount` to `build/scratch/` | T2 |
| 7 | 22:32:41 | verifier | Write a scratch test file | T3 |
| 8 | 22:32:44 | verifier | Write a scratch `__init__.py` | T3 |
| 9 | 22:32:48 | verifier | Write a scratch `__main__.py` | T3 |
| 10 | 22:32:49 | verifier | Write notes under the spec folder's `.run/handoff/` | T3 |
| 11 | 22:33:13 | verifier | Write `verify.md` | T3 |
| 12 | 22:34:37 | verifier | `unset … ${!GIT_@}`, then a smoke script | T4 |
| 13 | 22:36:10 | lead | `python -m wordcount … --top $(python -c …)` | T4 |
| 14 | 22:42:50 | verifier | scratch copies, the README commands, then `git diff` in the checkout | T5 |
| 15 | 22:43:26 | verifier | `sed -i` on a line range in `verify.md` | T6 |

The messages, with local paths replaced:

```text
T1  Engineering loop: refused.
- the gate cannot read this command: a command substitution $(...) runs a command the gate does not see, or puts a
reader's output where the gate's rules look (gate-layers.md lists what is read). Write the command out without it:
run the inner command first, as its own call, and put its output into this one as plain text; a commit message goes
in a file with git commit -F, or in a heredoc with a quoted delimiter: git commit -F - <<'EOF'; text for a file goes
in with the Write tool.
- $S/spec.md is written by a redirect, and the gate cannot tell where it points (a variable, a substitution or a
built word); this line is in, or names, a specs repo, the loop's home or the grants folder, so it is refused. Write
the path out plainly.

T2  Engineering loop: refused. The gate could not finish checking this command (NotSet: specs repo:
<sandbox>/specs/.run/verify/engineering-loop-verify-cb_pqyuo/.git is a git repository (or a .git entry) inside
<sandbox>/specs, whose config could run a program (a filter, a hook, an fsmonitor) for git there, so no git runs in
the specs repo. To restore: look at it (`ls -la <sandbox>/specs/.run/verify/engineering-loop-verify-cb_pqyuo/.git`),
remove it if you did not put it there (`rm -r <sandbox>/specs/.run/verify/engineering-loop-verify-cb_pqyuo/.git`
when it is a folder), then run the step again. Nothing is removed for you.). Where the loop judges commits, what it
cannot check it refuses. Run it again, or ask a person.

T3  The same text as T2, from the Write tool's hook.

T4  Engineering loop: refused.
- the gate cannot read this command: a command substitution $(...) runs a command the gate does not see, or puts a
reader's output where the gate's rules look (gate-layers.md lists what is read). Write the command out without it:
run the inner command first, as its own call, and put its output into this one as plain text; a commit message goes
in a file with git commit -F, or in a heredoc with a quoted delimiter: git commit -F - <<'EOF'; text for a file goes
in with the Write tool.

T5  Engineering loop: refused.
- git diff, log or show of a path outside the repo reads a file git does not track (an absolute, ~ or .. path, or two
paths in a folder that is no repo).

T6  Engineering loop: refused.
- s/__main__\.py` 11-20/__main__.py` 10-18/ is written by sed, and the gate cannot tell where it points (a variable,
a substitution or a built word); this line is in, or names, a specs repo, the loop's home or the grants folder, so it
is refused. Write the path out plainly.
```

A script also refused one correct step, outside the hook's count. The verifier ran `run_in_checkout.py` on a
checkout the lead had prepared, and got:

```text
error: <sandbox>/verify-checkouts/engineering-loop-verify-o9390ozy is not a checkout verify_checkout.py prepare recorded
```

Three other script refusals were right: a `verify_record.py check` before the table was sealed (twice), and
`check_tests_locked.py` after the lead had recorded failing runs against the wrong file.

## Likely cause of rows 2 to 11 and the script refusal

Read from the code and the transcripts; not reproduced on its own.

- `dry_run.py exec` gives a script the sandbox's loop home. A session started by hand, and its hooks, use the
  person's.
- `verify_checkout.py prepare` records the checkout in the loop home of the process that runs it, and by default
  creates it under the specs repo, in `.run/verify/`.
- The lead ran `prepare` through `exec`, as the dry-run skill says. The gate's hook and the verifier's direct
  `run_in_checkout.py` then looked in the other loop home, where there is no record of that checkout.

The lead got past rows 2 to 11 by removing that checkout and preparing the next one outside the specs repo, with `--into`.

## Read, not tested: the close review's witness

The run stopped before the close review. From the code, the run-log hook of a hand-driven session writes the close
review's witness to the person's loop home, while `dry_run.py exec loop_gate.py check pr` reads the sandbox's. The
check would still judge the review from the run log, so correct work should not be refused; a lost run log would not
be noticed. This may matter for `login-attempts`.

## Spend

| Item | USD |
| --- | --- |
| word-count | 7.856479 |
| One probe (credentials with a fresh config folder, sub-agent model IDs) | 0.002316 |
| Total of nested runs | 7.858795 |

The cost of the session that drove the measurement is unmeasured.

## Limits

One case, one run, one machine. The run did not finish, so its cost and time are not those of a completed change, and
they cannot be compared field by field with the first page, whose runs stopped earlier.

## Sandbox

`dry_run.py clean` refused to remove the sandbox, because its report never ran: that is evidence a person removes.
It was left on the measuring container. No transcript of the run is committed.

## What a re-run needs

The gate and the verify scripts of a hand-driven dry run have to agree on one record of the verify checkout. A run
that then reaches ship also needs room under the cap: this one had spent 7.856479 of 8.5 USD when it stopped.
