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

## Second attempt: 0.3.136

Measured 2026-12-22, after the sizing rule was corrected so that a pure addition may take the small path. **Both cases
went from the request to a pull request on the small path**, verified, at a stand-in `gh`. A stand-in for the person
approved each brief, at a permission host, with the owner's yes "in the test only". This page claims no pass mark.

### What differed from the first attempt

| Setting | Value |
| --- | --- |
| Commit of `main` | `b1fe91d1b6e726361bf32d3f84baa0094ec669c5`, plugin 0.3.136, in a clean checkout |
| Models | as above; resolved as lead and reviewing agents `claude-opus-5-6`, writing agents `claude-sonnet-5-6` |
| Permission host | `--mcp-config` and `--permission-prompt-tool`, with a 900 s timeout on that server |
| Caps | `--max-budget-usd` 4.50 (`word-count`; 3.98 on one resume) and 4.13 (`csv-totals`) |
| The person's answers | setup as above; to the brief "yes, go on" (`csv-totals`: with the name in the same message) |

The `ssh` remote, the inherited `CLAUDE_*` variables and the synced plugins are as in the first attempt, and the init
events again list one engineering-loop, 0.3.136 from the checkout.

**Why a host was needed.** The plugin sends the brief approval to the person's permission prompt. From the Claude Code
documentation, a `claude -p` run with no permission host denies a call that would prompt, so it would have stopped
there; that was not tried. The host is a small script of the measurement, not part of the plugin and not committed. It
allows only the exact `check_backlog.py approve` line the plugin printed for that run, once, after the measurer checked
the brief, and denies and logs everything else. Before the runs it was tried against the recorded walk (12 cases) and
once in a capped probe. With a host, the run is also offered the question and plan-approval tools; neither was called.
The inherited `MCP_TOOL_TIMEOUT` of 60 s would have cut the host off while a brief was checked.

### Stage reached, cost and time

| | word-count | csv-totals |
| --- | --- | --- |
| Stage reached | pull request, verify 3 of 3 pass | pull request, verify 3 of 3 pass |
| CI | not run (none in the project) | not run (none in the project) |
| Cost, reported, USD | 4.232064 | 3.825165 |
| of it the lead (computed) | 2.714 | 2.303 |
| of it the sub-agents (computed) | 1.518 | 1.522 |
| Write model, USD | 0.392482 | 0.505528 |
| Lead and review model, USD | 3.839582 | 3.319637 |
| Time in the `claude` processes | 629 s | 649 s |
| Lead's model messages | 66 | 58 |
| Sub-agents started | 6 | 6 |
| Lead's Bash commands | 55 | 52 |
| Plugin text the lead read, characters | 19,981 (`run` skill 8,015, `quick-path.md` 11,966) | 24,087 (the same two, 8,390 and 11,966, and 3,731 of script source) |

The six sub-agents in each run: a writer, two critics (the first found gaps), a builder, a reviewer and a verifier. The
`run` skill's text includes the request. Time between turns, where the person's side was answering, is left out.

### `run_cost.py` fields

The raw outputs are [word-count](quick-path-second-word-count.json) and [csv-totals](quick-path-second-csv-totals.json).
`quick_step.py done` removes `.run/`, so the tool was given a copy of the spec folder with the kept run log put back
there.

| Field | word-count | csv-totals |
| --- | --- | --- |
| `named_sessions` | 6 | 6 |
| `unnamed_sessions` | 0 | 0 |
| `orchestrator_turns` | 131 | 111 |
| `retries` | 1 | 1 |
| `resumes` | 0 | 0 |
| `wall_clock_seconds` | 651.0 | 606.0 |
| `tokens` | 157939 | 161650 |
| `cost_usd` | 4.232064 | 3.825165 |
| `full_suite_runs` | 13 | 16 |
| `files_read_distinct` | 18 | 21 |
| `files_read_repeat` | 17 | 17 |
| `human_prompts` | 4 | 3 |
| `approvals` | 0 | 0 |
| `false_refusals` | unmeasured | unmeasured |
| `commits_in_git` | unmeasured | unmeasured |
| `completed` | no | no |

**`completed` reads `no` although both runs finished.** The quick path writes the summary's result as
`PR open #1, merge policy: ...`, and the tool's pattern matches only `PR open #1` with nothing after it.

### Refusals by the gate's hook

Counted from the lead's and the agents' transcripts: **7, five in `word-count` and two in `csv-totals`.**

| Count | Who | What was refused | Judgement |
| --- | --- | --- | --- |
| 4 | lead twice, reviewer, verifier | a command with `$(...)` | the form; the message says how to rewrite |
| 1 | verifier | `mkdir` and `cp` with a loop variable `$m` in its verify checkout | the form |
| 1 | verifier | `sed -i 's/    return 0$/    return 3/'` on a scratch copy, path written out | wrong |
| 1 | verifier | `sed -n '/^## Every requirement/,$p'`, reading a plugin template | wrong |

**The two wrong ones have different causes.** The `sed -i` script word was taken for a path, so the `$` in it looked
like a variable. The `sed -n` was refused because the gate counted only line-number ranges as a read, not a `/regex/`
address; an earlier version of this page blamed its `$`. Given to the 0.3.136 hook with no model, a `/regex/` range with
no `$` is refused too, and `'10,$p'` is allowed.

Other refusals:

- **The project's commit hook** refused an AI attribution line, once in each run. That was right.
- **The loop's scripts** refused 5 saves of a review in `word-count` and 4 in `csv-totals` (below).
- **The permission host** denied one prompt, in `word-count`:
  `git config user.name; python3 <checkout>/plugins/engineering-loop/scripts/check_backlog.py approve --help`. It is
  a harmless read, and a person would probably have allowed it.

### What the person was asked

- **word-count: 3 answers.** The lead asked "do you approve, and what name should I record?" in one question. The answer
  "yes, go on" had no name; the lead then tried the lookup above and, when denied, asked for the name. A second answer,
  `Test Person`, was given so that the run could go on. It is one answer more than planned.
- **csv-totals: 2 answers.** The name was given with "yes, go on".
- **Computed, default permission mode** (a script's rule: read-only shell commands do not ask; other commands, loops,
  redirects and every `Write` do):

| Bash and `Write` calls that would ask | word-count | csv-totals |
| --- | --- | --- |
| Lead | 54 of 58 | 52 of 56 |
| Sub-agents | 30 of 43 | 24 of 36 |
| Lead, with the three allow rules setup prints | 30 | 27 |

### Hidden checks and the brief

| | word-count | csv-totals |
| --- | --- | --- |
| Hidden checks on the pull request's commit | 8 of 8 | 11 of 11 |
| The brief's addition line | ``Adds: `--top N` `` | ``Adds: `--totals` `` |
| Brief true to the request | yes | yes |

The checks were written before each attempt. The `csv-totals` ones were written after the measurer had seen the case
file's expected outputs, and one of them (`1_000` is refused) is a strict reading that the brief also took. Both briefs
declared what they assumed beyond the request.

### Findings from the finished runs

- **Reviews were not captured, and the lead wrote them into the loop's records by hand.** In both runs, each critic and
  the reviewer handed its report back through a delivery tool, and the plugin's hook saved the delivery notice instead
  of the report. The lead asked for it again and wrote the file itself. Every hand-written reply equals what the agent
  handed back, but nothing enforces that. The client reports this way in auto mode since 2.1.271, so it is likely not
  only this host; see [quick-path-detail.md](quick-path-detail.md), which also holds cost by stage, the seven refused
  commands and where the session link came from.
- **The run summary leaves things out.** In both runs it shows 0 critic findings, although the first critic found gaps,
  and "Left open: none", although the pull request lists the reviewer's two non-blocking notes.
- **A plain "yes" at setup still names the session's model for writing and reviewing**, in the same words. The path
  remote was not tried again on 0.3.136.
- **An artifact of this host:** with the variables inherited, the lead added an attribution with the measuring
  session's link to a commit (the hook refused it) and to the pull request text at the stand-in.

### Spend, both attempts

| Item | USD |
| --- | --- |
| First attempt: `word-count` and one probe | 0.621916 |
| Permission host probe | 0.010375 |
| `word-count` | 4.232064 |
| `csv-totals` | 3.825165 |
| Total of nested runs | 8.689520 |

The approved limit was 10 USD. The cost of the session that drove the measurement is unmeasured.

### Limits

One run of each case, one machine, two small additions to two tiny Python projects, no CI and a stand-in for the git
host. No run without the permission host or with a person was tried. No transcript is committed.
