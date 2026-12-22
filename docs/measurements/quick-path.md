# The quick path in a live run

Measured 2026-12-22. **The small task did not take the small path: it stopped at the brief, before any code.** The one
case run, `word-count`, was ruled not small by the writer agent because it adds a command-line option. No spec, code,
commit or pull request was made. This page claims no pass mark. By the rule for this measurement there was no second run, so `csv-totals` was not run, and the cost of a
completed small change is unmeasured.

The earlier pages, [baseline-standalone.md](baseline-standalone.md) and
[standalone-after-693.md](standalone-after-693.md), measured the full path.

## What was run

| Setting | Value |
| --- | --- |
| Commit of `main` | `bc1d855d01758ac2f2517a30df2487de01fc2bc7`, plugin 0.3.134, in a clean checkout |
| Host | Claude Code 2.1.355, headless (`claude -p`), Linux 6.18.44 cloud container, Python 3.13.18 |
| Models asked for | write `sonnet`, review `opus`, lead `opus` |
| Resolved as, from the transcripts | lead `claude-opus-5-6`, writer `claude-sonnet-5-6`; no reviewer ran |
| Plugin | this repository's, `--plugin-dir`, a fresh config folder and a fresh home (but see below) |
| Permission mode | `auto` |
| Caps | `--max-budget-usd 4.50`, then 4.18 on `--resume`; a 44 minute `timeout`; no cap reached |
| Project | a new git repository from the case's start files, no loop setup, a local bare repository as `origin` |
| Request | `/engineering-loop:run quick` followed by the case's `USE-CASE.md` |
| The person's answer to setup | "yes, but sonnet writes and opus reviews" |

Three things differ from the older runs or from a plain local remote:

- **`origin` was an SSH address** (not github.com), served from the bare repository by a stand-in `ssh`. A path remote
  cannot pass setup (below).
- **The session's own `CLAUDE_*` variables were inherited**, unlike in the older runs. Only `HOME`,
  `CLAUDE_CONFIG_DIR` and `PATH` were changed, and `GH_TOKEN` and `GITHUB_TOKEN` were set empty.
- **The account's synced plugins loaded** as a result: `session-verdict`, `design`, `claude-security`,
  `frontend-design`, `github`, `gitkraken`, `engineering`, `productivity`, `cowork-plugin-management`. The lead's first
  request was 49,127 input tokens; the share these plugins add is unmeasured.

**Only one engineering-loop was in use.** The synced folder also held a copy of it, but the init event of both turns
lists one, `engineering-loop@inline` 0.3.134 at `<checkout>/plugins/engineering-loop`. The skill's base directory and
the installed git hooks point there. Each Bash call ran two PreToolUse hooks: this plugin's and `claude-security`'s.

A stand-in `gh` on `PATH` recorded its calls. The run made one, `gh api user --jq .login`. No pull request step was
reached.

## The check before the live run

At the commit above, the recorded stand-in walk and its neighbours passed with no model: the `tests.test_quick_lead*`
modules, `tests.test_quick_run` and `tests.test_first_use`, 57 tests. Setup and `quick_step.py open` were run by hand
in a throwaway copy of the project. Eight hidden checks for the finished work were written from the case's text before
the run.

## `run_cost.py` fields

The raw output is [quick-path-word-count.json](quick-path-word-count.json). It was given the run's spec folder, the
lead's and the agent's transcripts, the second turn's result (its cost covers the whole session), the project and
`--suite-command "-m unittest discover -s tests"`.

| Field | word-count | csv-totals |
| --- | --- | --- |
| `named_sessions` | 1 | not run |
| `unnamed_sessions` | 0 | |
| `orchestrator_turns` | 22 | |
| `retries` | 0 | |
| `resumes` | 0 | |
| `wall_clock_seconds` | 26.0 | |
| `tokens` | 27035 | |
| `cost_usd` | 0.617646 | |
| `full_suite_runs` | 0 | |
| `files_read_distinct` | 10 | |
| `files_read_repeat` | 1 | |
| `human_prompts` | 2 | |
| `approvals` | 0 | |
| `false_refusals` | unmeasured | |
| `commits_in_git` | unmeasured | |
| `completed` | unmeasured | |

The first page's notes on these fields apply. `resumes` reads 0 although the run was continued once with `--resume`:
the session ID stayed the same. Setup ran the test suite once, inside its script.

## Cost and size

| Measure | Value |
| --- | --- |
| Lead | 0.514949 USD, 11 model messages |
| Writer agent | 0.102697 USD, 7 model messages |
| Run total (reported) | 0.617646 USD |
| Wall time, the two `claude` processes | 18 s and 50 s |
| Sub-agents | 1 (writer) |
| Lead's Bash commands | 9 (3 before the setup question, 6 after) |
| Plugin text the lead read | 19,947 characters: the `run` skill 8,008 and `quick-path.md` 11,939 |

Nothing here compares with the older runs' totals: this run stopped before any code.

## Why it stopped

The writer agent's reply, with the local path replaced:

```text
not quick: the request adds a `--top` option, with a new exit status 2 error, to the `python -m wordcount` command
(<project>/wordcount/__main__.py), which changes a public interface; the engineering-loop README (line 201) counts a
public command as one, so this needs the full path even though the code change is small (nothing written)
```

**The stop was right by the written rule, and so was not answering the offer of the full path.** `writer-agent.md` says to write nothing when "the task changes a public
interface, data or a migration, or config or CI", and the rules' sizing says the same. The consequence:

- **The plugin's own small example case cannot take the small path.** `csv-totals` also adds a command-line option, so
  the same rule would apply; that is unmeasured.
- `writer-agent.md` does not say what a public interface is. The writer searched the plugin for it (three `Grep` calls)
  and relied on a table in the README about check packs.

The lead then did what `quick-path.md` says for "Not small": it gave the reason, offered the full path and waited. The
question was not answered, because the measurement gives no help to a stopped run.

## Refusals

Counted from the lead's and the agent's transcripts, and equal to the session results' `permission_denials`: **one, and
it was wrong.** No other plugin's hook refused anything.

| Who | Call | Right? |
| --- | --- | --- |
| lead | a read-only check of the writer's claim: `cat`, a `for` loop of `sed -n` over two READMEs, `grep`, status | no |

The loop at the centre of the command, and the message:

```text
for f in $P/README.md $P/../../README.md; do echo "== $f"; sed -n 195,205p $f; done

Engineering loop: refused.
- <checkout>/plugins/engineering-loop/README.md is in the engineering-loop plugin this gate runs from, or holds it
(for): its scripts, hooks and skills judge every later command, so no agent session changes them; a person updates
the plugin.
```

The command changed nothing. Given to the same gate hook again, with no model: the `for` loop form is refused, while
`sed -n` and `cat` on that README, with the path written out or through `$P`, and `grep -rn` over the plugin folder,
are allowed. The lead did not retry, so it could not confirm the line the writer had cited.

## What the person was asked

- Permission prompts in `auto` mode: none. Questions answered: one (setup). Left open: one (take the full path?).
- **Computed, default permission mode:** 8 of the lead's 12 tool calls would have asked: the 7 Bash commands that run
  `python3` and the 1 `Write` outside the project. The rule used: read-only shell commands, `Read` and `Agent` do not
  ask. With the three allow rules setup prints, 4 would ask; a person cannot have added them before setup.

## Setup findings

**A plain "yes" would not set the models of this table.** The setup message says the session's model "writes the spec,
tests and code" and the same model "reviews and verifies them", so a "yes" makes the lead's model write. The message
names no other choice and does not say how to ask for one.

**A project whose `origin` is a path cannot be set up.** By hand, with no model, the setup command printed by `open`
ended with nothing made:

```text
doctor: fix: fetch: the loop's own git cannot read the project's remote <run>/remote.git: a path or file remote cannot
be read by the loop's own git (its `file` transport is off): `--remote local` is the offline choice (local only: a
single direct run works, a project run needs a specs repo with a remote it can push to), or use an ssh remote
```

Adding `--remote local`, as the message suggests, gave the same refusal.

## Hidden checks and the brief

Not applicable: no code, no pull request and no brief were made. Against the untouched project, 3 of the 8 checks pass
("without `--top` unchanged" and the two refusals, which the old argument parser already meets).

## Spend

| Item | USD |
| --- | --- |
| word-count | 0.617646 |
| One probe (sign-in with a fresh config folder) | 0.004270 |
| Total of nested runs | 0.621916 |

The cost of the session that drove the measurement is unmeasured.

## Limits

One case, one run, one machine, and it stopped before any code, so build, verify, review and ship on the small path are
still unmeasured in a live run. The stand-in `gh` was not exercised by a pull request. No transcript of the run is
committed.

## What a re-run needs

A decision on the sizing rule first: as written, a task that adds a command-line option is never small. A re-run of the
same case then measures the path itself; with the rule unchanged it needs a case that changes no public interface.
