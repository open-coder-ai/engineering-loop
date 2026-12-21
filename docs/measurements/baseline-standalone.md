# Standalone run cost: the L1 baseline

Measured 2026-12-21. **None of the three runs completed.** Each stopped at the end of the build stage, when the loop's
own gate refused the commit. The figures below are therefore the cost of a run up to that point, not the cost of a
completed change. Verify and ship cost is unmeasured.

A later run, after the build commit was fixed, is in [standalone-after-693.md](standalone-after-693.md).

## What was run

| Setting | Value |
| --- | --- |
| Commit of `main` | `d141f1a6ce38a0ee3c241d210c7e8d4bbc994540`, plugin 0.3.124 |
| Host | Claude Code 2.1.354, headless (`claude -p`), Linux 6.18.44 cloud container, Python 3.13.18 |
| Models | explore `haiku`, write `sonnet`, review `opus`, lead `opus` (the tier rule in `models.md`) |
| Resolved as | `claude-haiku-5-5`, `claude-sonnet-5-6`, `claude-opus-5-6` |
| Plugin | only this repository's plugin and its hooks (`--plugin-dir`), a fresh config folder per run |
| Permission mode | `auto` |
| Caps per run | `--max-budget-usd 8.5` and a 44 minute `timeout`; no run reached either |
| Path | the dry-run sandbox, standalone path; the quick path was not used |

Each run started in an empty folder, with `TMPDIR` inside it so the sandbox was built there:

```
claude -p "/engineering-loop:dry-run --case <case> --keep --model-explore haiku --model-write sonnet \
  --model-review opus --model-lead opus" --plugin-dir <checkout>/plugins/engineering-loop --model opus \
  --max-budget-usd 8.5 --permission-mode auto --output-format stream-json --verbose
```

The cases are `word-count` (small), `csv-totals` (small) and `login-attempts` (medium, security area). Each ran once,
one at a time, with no retry.

The budget cap is checked after a model call returns, not before it: a probe with a 0.01 USD cap ended at 0.29 USD.
That is why each run's cap sat 1.50 USD below the approved 10 USD.

## `run_cost.py` fields

As `tools/run_cost.py --json` printed them; the raw outputs are the `baseline-standalone-<case>.json` files beside
this page. It was given the run log, every transcript of the run (the lead's and its agents'), the session result,
the sandbox's production repository and `--suite-command "-m unittest discover -s tests"`.

| Field | word-count | csv-totals | login-attempts |
| --- | --- | --- | --- |
| `named_sessions` | 9 | 12 | 17 |
| `unnamed_sessions` | 0 | 0 | 0 |
| `orchestrator_turns` | 82 | 102 | 139 |
| `retries` | 2 | 2 | 3 |
| `resumes` | 0 | 0 | 0 |
| `wall_clock_seconds` | 404 | 604 | 727 |
| `tokens` | 190250 | 333200 | 420802 |
| `cost_usd` | 3.621241 | 4.808113 | 6.225126 |
| `full_suite_runs` | 12 | 12 | 16 |
| `files_read_distinct` | 15 | 18 | 25 |
| `files_read_repeat` | 22 | 38 | 46 |
| `human_prompts` | 1 | 1 | 1 |
| `approvals` | 1 | 1 | 1 |
| `false_refusals` | unmeasured | unmeasured | unmeasured |
| `commits_in_git` | unmeasured | unmeasured | unmeasured |
| `completed` | unmeasured | unmeasured | unmeasured |

These figures were made with a counter that counted a repeated tool call again, so `full_suite_runs` and
`files_read_repeat` may be too high, and `orchestrator_turns` and `human_prompts` too if a row was repeated; the
transcripts are gone, so they stand as printed. `cost_usd` and wall time come from the session result and the run
log, not from the transcripts, and are not affected.

Read these fields with care:

- `orchestrator_turns` counts assistant rows in the transcript, one per content block. The lead's distinct model
  messages were 32, 33 and 40.
- `tokens` sums the run log's agent events only, so it leaves out the lead session.
- `full_suite_runs` counts shell calls whose text holds the suite command, whether or not the call ran the suite.
- `wall_clock_seconds` runs from the first to the last run-log event. The whole `claude` process took 459, 664 and
  800 seconds.
- `human_prompts` is the one command that started the run. Nobody answered anything during a run.
- `completed` is unmeasured because no run wrote `verify.md`. By the observation above, none completed. A dry run
  also stops before a pull request by design, so `completed` cannot read `yes` on this path as the tool defines it.

## Did each run complete?

- **word-count:** no. No pull request step reached and verify not run: the gate refused the build commit.
- **csv-totals:** no. Same refusal at the build commit.
- **login-attempts:** no. Same refusal at the build commit.

## Why they stopped

The refusal was `no specs repo is set for <sandbox>/origin`. From the code and the three runs:

- `dry_run.py start` records the sandbox's specs repo in the sandbox's own loop home only.
- A session started by hand has no `ENGINEERING_LOOP_HOME`, so its hook looks in the person's loop home, which had
  no link (no `repos.json`) on this host.
- `dry_run.py lead` and `drive` set that variable for the sessions they start. The standalone path does not.

A host whose loop home already names a default specs repo was not tested.

In each run the agent asked for, or tried, `loop_paths.py set` against the person's loop home. Where it tried, the
`auto` permission mode denied the call. No `repos.json` was written, and no run was helped past the refusal.

The three runs shared one person's loop home, so the later runs' hooks could read the records the earlier ones left
there. The csv-totals session noted refusals from the word-count run.

## Spend

| Item | USD |
| --- | --- |
| word-count | 3.621241 |
| csv-totals | 4.808113 |
| login-attempts | 6.225126 |
| Two probes (credentials, plugin loading, cap) | 0.476164 |
| Total of nested runs | 15.130644 |

The cost of the session that drove the measurement is unmeasured.

## What a re-run needs

The standalone dry run has to get through its build commit first. Fix that, then repeat these three cases with the
same settings to get a baseline for a completed change.
