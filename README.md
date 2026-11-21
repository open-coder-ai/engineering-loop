# Open Coder Engineering Loop

The engineering loop is a development lifecycle for coding agents. It takes an idea or a GitHub issue to a merged
pull request on its own: **spec → plan → build → verify → ship**, run by an orchestrator agent with independent
sub-agents.

The loop is the lifecycle; tools plug into it. [Chock](https://github.com/open-coder-ai/chock) is the first: it
supplies the guardrails that every stage runs under.

This repo is the plugin and its own marketplace, for every supported agent: Claude Code (built and validated), and
Cursor, Copilot, Codex and Devin (packaged, not yet tested; see the plugin README). Nothing to pip-install for the loop itself: it is skills and agent
definitions.

In Claude Code:

    /plugin marketplace add open-coder-ai/engineering-loop
    /plugin install engineering-loop@engineering-loop

Then, in any project:

    /engineering-loop:setup                      once per repo
    /engineering-loop:run add CSV export to the reports page
    /engineering-loop:run #42

| Path | What it is |
| --- | --- |
| `plugins/engineering-loop/` | the plugin: one skill per stage (setup, run, spec, plan, build, verify, ship, retro, rules), each stage holding its own agents |
| `plugins/engineering-loop/scripts/` | the check scripts the stages run (Python, standard library only) |
| `tests/` | unit tests for the scripts and the manifests: `python -m unittest discover -s tests` |
| `.claude-plugin/`, `.cursor-plugin/` | the marketplace files (Copilot and Codex read the Claude one) |
| `tools/build_packaging.py` | generates every other agent's manifest from the Claude Code one; `--check` in CI |
| `guardrails/setup_guardrails.py` | adds the recommended Chock policies to a repo; a person runs it once (Python, any OS) |
| `guardrails/recommended.md` | the policy set and why |
| `docs/chock-integration.md` | how the loop and Chock fit together |

See `plugins/engineering-loop/README.md` for how the loop works.
