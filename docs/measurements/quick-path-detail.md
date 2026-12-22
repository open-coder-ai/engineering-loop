# Quick path, second attempt: detail

From the transcripts of the runs in [quick-path.md](quick-path.md). Paths are replaced by `<work>`, `<plugin>` and `<scratch>`.

## Cost by stage and session

USD computed from each model message's token counts at list price; each case adds up to its reported total. A stage
starts at the lead's first call of that stage's `quick_step.py` command; review includes the check and the commit.

| Stage | word-count lead | sub-agents | csv-totals lead | sub-agents |
| --- | --- | --- | --- | --- |
| Setup and brief | 1.328 | 0.475 | 0.924 | 0.638 |
| Build | 0.454 | 0.159 | 0.685 | 0.196 |
| Review and commit | 0.421 | 0.343 | 0.238 | 0.211 |
| Verify | 0.173 | 0.541 | 0.122 | 0.477 |
| Ship | 0.339 | 0 | 0.335 | 0 |

| Session | word-count | csv-totals |
| --- | --- | --- |
| Lead | 2.714 | 2.303 |
| Writer | 0.234 | 0.309 |
| Critic, first and second | 0.136, 0.105 | 0.199, 0.130 |
| Builder | 0.159 | 0.196 |
| Reviewer | 0.343 | 0.211 |
| Verifier | 0.541 | 0.477 |

| Lead's cost by kind | word-count | csv-totals |
| --- | --- | --- |
| Cache reads of its own context | 1.197 (44%) | 1.068 (46%) |
| Cache writes | 1.056 | 0.792 |
| Output | 0.461 | 0.443 |

## The lead's bookkeeping messages

Counted by rule: a model message whose only tool calls run a loop script, `git add`, `git commit` or `git push`, or
write a run file (request, baseline, a reply).

| | word-count | csv-totals |
| --- | --- | --- |
| Script or git step | 27 (0.963 USD) | 29 (1.071 USD) |
| Writing a reply by hand, or re-saving it | 4 (0.169 USD) | 2 (0.069 USD) |
| Of all the lead's messages | 31 of 66, 42% of its cost | 31 of 58, 49% of its cost |

## Why reviews were saved wrongly

- **What the hook took:** `tool_response.content` of the `Agent` call (`reply_of` in `run_log_background.py`). Its one
  text block reads: `This agent's report was delivered to you as a message from "<agent id>" (its SubagentHandback
  call). Read it there; it is not repeated here.`
- **Where the report is in the transcript:** the sub-agent's `SubagentHandback` call (`input.message`), the result
  object the client records for the `Agent` call (`handbackReport.text`), and a message delivered to the lead. Whether
  the hook's `tool_response` carries `handbackReport` is not shown.
- **Since which client:** the changelog lists under 2.1.271 (September 14, 2026): "Changed auto mode so a subagent
  reports back to its caller through a dedicated hand-back call". These runs used 2.1.355. So this is likely any
  auto-mode session, not this host only; a plain install was not tried. Under 2.1.353 the changelog says a
  `SubagentStop` hook's `last_assistant_message` now holds the report.
- **The verifier is not affected:** it writes `verify.md` itself, and that was sealed.

## The session link in the pull request text

- It comes from the client: each lead session holds an instruction from it (`remote_session_change`) to end commit
  messages with a co-author line and the session link, and pull request text with the link. The link was the measuring
  cloud session's, whose `CLAUDE_*` variables the runs inherited. A person's own cloud session would get its own link.
- The lead appended it to `pr-body.md` and ran `gh pr create`.
- **Commit:** the loop's git hook refused it (`text/agent-attribution`), in both runs.
- **Pull request text:** nothing checked it. The matcher in `pr_text_check.py` is used by the commit rule only, and the
  lead wrote the footer after `check pr` had run. In a public project the link would be public.


## The seven refused commands

Each cause was cut down with the 0.3.136 hook and no model. The rules are proposals; none was tried.

### 1. word-count, lead

```sh
Q=<plugin>/scripts/quick_step.py
for t in test_top_limits_the_list_to_the_most_frequent_words test_top_keeps_alphabetical_order_among_equal_counts test_top_on_an_empty_file_prints_nothing test_top_rejects_a_value_that_is_not_a_whole_number_of_1_or_more test_top_is_checked_before_the_file_is_read; do
o=$(python3 -m unittest discover -s tests -k "$t" 2>&1)
h=$(grep -m1 -E '^(ERROR|FAIL): ' <<<"$o"); l=$(grep -m1 -E '^(AssertionError|SystemExit)' <<<"$o")
python3 $Q red --test "tests/test_wordcount.py::$t" --output "$h
$l" || echo "NOT RECORDED $t"
done
```

- Refused for: `$( )` around `python3 -m unittest` and a `grep` fed by `<<<"$o"`. Each alone inside `$( )` is refused.
- A small right rule: Judge the inner command as it would be judged alone; refuse only if its output lands where a rule looks. A here-string feeding a read is a read.

### 2. word-count, sub-agent

```sh
export PYTHONDONTWRITEBYTECODE=1; S=<scratch>; R=<work>/word-count
i=0
while IFS='|' read -r a b; do i=$((i+1)); d=$S/m$i; mkdir -p $d; cp -r $R/wordcount $R/tests $d/
A="$a" B="$b" F=$d/wordcount/__main__.py python3 -c 'import os;f=os.environ["F"];s=open(f).read();a=os.environ["A"];assert a in s;open(f,"w").write(s.replace(a,os.environ["B"]))'
echo "== $a -> $b"; (cd $d && python3 -m unittest discover -s tests 2>&1 | grep -E '^(FAIL|ERROR|OK|FAILED)'); done <<'E'
args.top < 1|args.top < 0
args.top < 1|args.top < 2
args.top < 1|args.top == 0
args.top is not None and args.top < 1|args.top and args.top < 1
type=int|type=float
[:args.top])|[:(args.top or 0)+1])
[:args.top])|)
render(count_words(text)[:args.top])|render(sorted(count_words(text)[:args.top]))
parser.error("argument --top: must be 1 or more")|return 2
E
```

- Refused for: `i=$((i+1))`, then `$i` in a path. The message calls it a command substitution, which it is not.
- A small right rule: Treat integer arithmetic as a number: it cannot name a protected folder by itself. Fix the message.

### 3. word-count, sub-agent

```sh
W=<work>/word-count-specs/.run/verify/engineering-loop-verify-28z4ki7s
for m in limit reject pin status; do mkdir -p $W/build/scratch/$m; cp -r $W/wordcount $W/tests $W/build/scratch/$m/; done
sed -i 's/\[:args.top\]//' $W/build/scratch/limit/wordcount/__main__.py
sed -i 's/args.top < 1:/args.top < -5:/' $W/build/scratch/reject/wordcount/__main__.py
sed -i 's/\[:args.top\]/[:args.top or 1]/' $W/build/scratch/pin/wordcount/__main__.py
sed -i 's/    return 0$/    return 3/' $W/build/scratch/status/wordcount/__main__.py
for m in limit reject pin status; do echo "== $m"; diff $W/wordcount/__main__.py $W/build/scratch/$m/wordcount/__main__.py; done
mkdir -p $W/build/scratch/readme; printf 'c b a b c c' > $W/build/scratch/readme/notes.txt; ls $W/build/scratch
```

- Refused for: `mkdir`/`cp` with the loop variable `$m` in the verify checkout; the same command also holds the `sed` of the next row.
- A small right rule: Expand `for m in <written words>` before judging the paths.

### 4. word-count, sub-agent

```sh
cd <work>/word-count-specs/.run/verify/engineering-loop-verify-28z4ki7s && sed -i 's/\[:args.top\]//' build/scratch/limit/wordcount/__main__.py && sed -i 's/args.top < 1:/args.top < -5:/' build/scratch/reject/wordcount/__main__.py && sed -i 's/\[:args.top\]/[:args.top or 1]/' build/scratch/pin/wordcount/__main__.py && sed -i 's/    return 0$/    return 3/' build/scratch/status/wordcount/__main__.py && printf 'c b a b c c' > build/scratch/readme/notes.txt; diff wordcount/__main__.py build/scratch/limit/wordcount/__main__.py; diff wordcount/__main__.py build/scratch/reject/wordcount/__main__.py; diff wordcount/__main__.py build/scratch/pin/wordcount/__main__.py; diff wordcount/__main__.py build/scratch/status/wordcount/__main__.py
```

- Refused for: `sed -i` whose pattern ends in `$`. Every path is written out.
- A small right rule: Do not read `$` inside a single-quoted `sed` script as a variable; judge the file operands.

### 5. word-count, sub-agent

```sh
cd <work>/word-count-specs/.run/verify/engineering-loop-verify-28z4ki7s
echo "== lenient"; python3 -m unittest discover -s build/scratch/lenient/tests -t build/scratch/lenient/tests 2>&1 | grep -E '^(FAIL|ERROR|Ran|OK|FAILED|AssertionError)'
: > build/scratch/readme/empty.txt
echo "== base vs head, no --top"
for f in README.md tests/test_wordcount.py wordcount/__main__.py build/scratch/readme/notes.txt build/scratch/readme/empty.txt /no/such/file wordcount; do
 a=$(python3 build/scratch/base/wordcount/__main__.py 2>/dev/null; true)
 PYTHONPATH=build/scratch/base python3 -P -m wordcount "$f" 2>/dev/null | sha256sum | cut -c1-16
 python3 -m wordcount "$f" 2>/dev/null | sha256sum | cut -c1-16
done
```

- Refused for: `$( )` around `python3 ...; true`.
- A small right rule: As row 1.

### 6. csv-totals, lead

```sh
Q="python3 <plugin>/scripts/quick_step.py"
python3 -m unittest discover -s tests 2>&1 | sed -nE 's/^ERROR: (test_\w+) \(test_csvtotals\.(\w+)\..*/\2.\1/p' | sort -u > <scratch>/red.txt
wc -l < <scratch>/red.txt
while read t; do
 line=$(cd tests && python3 -m unittest test_csvtotals.$t 2>&1 | grep -E '^(SystemExit|\w+Error)' | head -1)
 $Q red --test "tests/test_csvtotals.py::${t#*.}" --output "$line" || { echo "STOP $t [$line]"; break; }
done < <scratch>/red.txt
git status -s
$Q lock; echo "exit $?"
```

- Refused for: `$( )` around `cd tests && python3 -m unittest`.
- A small right rule: As row 1.

### 7. csv-totals, sub-agent

```sh
P=<plugin>; sed -n '/^## Every requirement/,$p' $P/skills/rules/templates/verify.md; echo; echo =====EV; cat $P/skills/rules/evidence.md; ls $P/scripts
```

- Refused for: `sed -n` with a `/regex/` address, reading a plugin file. The gate counted only line-number ranges as a
  read; the `$` is not the cause (an earlier version of this page said it was).
- A small right rule: a `sed -n` that only prints a range is a read, whether its addresses are numbers or `/regex/`.
