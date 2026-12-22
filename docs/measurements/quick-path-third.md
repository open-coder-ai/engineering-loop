# The quick path: three live runs

Measured 2026-12-22 with headless Claude Code, one run per case, a stand-in person, `gh` and remote. The first two
attempts are in [quick-path.md](quick-path.md). One run each is not a rate: these numbers say what happened.

| | First | Second | Second | Third | Third |
| --- | --- | --- | --- | --- | --- |
| Case | word-count | word-count | csv-totals | word-count | csv-totals |
| Plugin | 0.3.134 | 0.3.136 | 0.3.136 | 0.3.143 | 0.3.145 |
| Permission mode | auto | auto | auto | Manual | auto |
| Settings rules of ours | none | none | none | the offered rules | none |
| Stage reached | stopped at the brief | pull request | pull request | pull request | pull request |
| Cost, USD | 0.618 | 4.232 | 3.825 | 4.337 | 3.748 |
| Time in `claude`, seconds | 68 | 629 | 649 | 693 | 704 |
| Lead's model messages | 11 | 66 | 58 | 60 | 43 |
| Sub-agents | 1 | 6 | 6 | 8 | 7 |
| Permission prompts | 0 | 2 | 1 | 62 | 1 |
| Hidden checks | not applicable | 8 of 8 | 11 of 11 | 8 of 8 | 11 of 11 |

Models in the second and third runs: `sonnet` writes, `opus` reviews and leads.

## The third run

- **Manual mode asks about nearly every step.** 62 prompts with the offered rules in the settings, 45 of them for
  commands an agent wrote itself. `claude -p` starts in Manual; an interactive session on a current Claude Code starts
  in auto, where the one prompt is the brief's approval.
- **The auto mode classifier blocked nothing** in the third csv-totals run, and no separate classifier usage showed.
- **0.3.143 word-count: one fault of the loop's** (a table cell naming no file) cost a second verifier; fixed in 0.3.144.
- **0.3.145 csv-totals: a verifier slower than two minutes was not sealed** where `CLAUDE_AUTO_BACKGROUND_TASKS` is
  set, which the run inherited from its cloud session. Claude Code moved the sub-agent to the background, the loop's
  hook never saw it return, and a second verifier was run (0.699 USD of the 3.748). Open.
- **Refusals by the gate** in the third csv-totals run: a session link in the pull request text (right), and a
  verifier's own scratch script writing to `build/$1` (honest work, refused because the target cannot be read).

## Against the bars set for the third csv-totals run

Met: pull request with all checks; at most 5 questions beside setup (one); below 3.825 USD. Not met: at most 25 lead
messages with no fix round (43); no honest work refused (one).

## Limits

The runs inherited the cloud session's `CLAUDE_*` variables. Costs are what Claude Code reported at list price. The
third word-count run was in Manual mode, so its prompt count does not compare with the others.
