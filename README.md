# Open Coder Engineering Loop

The engineering loop is a development lifecycle for coding agents. It takes an idea or a GitHub issue to a
verified pull request on its own: **spec → plan → build → verify → ship**, run by an orchestrator agent with
independent sub-agents. By default it stops there and a person merges. It merges on its own only where you have
set that, GitHub enforces required checks on the default branch, and the loop's own gate has recently run as a
hook on your machine; see
"Merge policy" in the plugin README.

<p><img src="docs/assets/engineering-loop.png" alt="How the engineering loop works: one outer loop, and an inner loop in every stage. You give the orchestrator agent, your main session, an idea or an issue number. It is the same session for the whole run. In the outer loop, drawn as a coloured line, the run skill takes it through five stages in order: spec, plan, build, verify and ship. Each stage is an inner loop, drawn as a dashed band and run by that stage's own skill: the orchestrator agent starts the stage's agents, checks what they return itself and sends fixes back, at most two rounds in spec and plan and three per task in build. Each stage starts its own agents in fresh sessions: the spec critic agent; the explorer, planner and plan challenger agents; the test author, implementer and reviewer agents for a full task or the builder and reviewer agents for a small one, plus the security reviewer agent when the security or dependencies area is touched; the verifier agent; and the implementer agent for CI fixes. The orchestrator agent checks every result itself. It commits spec.md, plan.md and verify.md to a separate specs repo, and code and tests, one commit per task, to the production repo, where it then opens the pull request. By default the run stops there; the loop merges only when the merge policy comes out auto. A failed verify goes back to build, at most twice. Hollow diamonds mark check scripts; filled diamonds mark the plugin's own gate, before each commit, before the pull request and before the merge." width="100%"></p>

The loop is the lifecycle; tools plug into it. [Chock](https://github.com/open-coder-ai/chock) is the first: it
supplies the guardrails that every stage runs under.

This repo is the plugin and its own marketplace, for every supported agent: Claude Code (built and validated), and
ten more (Cursor, Copilot, Codex, Devin, Factory Droid, Kimi Code, OpenHands, Grok, Goose and Antigravity:
packaged, not yet tested; see the plugin README). Nothing to pip-install for the loop itself: it is skills and agent
definitions.

In Claude Code:

    /plugin marketplace add open-coder-ai/engineering-loop
    /plugin install engineering-loop@engineering-loop

Try it first, without touching any repo of yours: `/engineering-loop:dry-run` runs the whole loop on a built-in
use case in a local sandbox, pushes nothing to a git host and opens no pull request.

Then, in any project:

    /engineering-loop:setup                      once per repo; asks where the specs go
    /engineering-loop:run add CSV export to the reports page
    /engineering-loop:run #42

| Path | What it is |
| --- | --- |
| `plugins/engineering-loop/` | the plugin: one skill per stage (setup, run, spec, plan, build, verify, ship, retro, rules), each stage holding its own agents |
| `plugins/engineering-loop/scripts/` | the check scripts the stages run (Python, standard library only) |
| `plugins/engineering-loop/skills/rules/checks/` | the check packs: one file of checks per area a change can touch |
| `tests/` | unit tests for the scripts and the manifests: `python -m unittest discover -s tests` |
| `.claude-plugin/`, `.cursor-plugin/`, `.factory-plugin/` | the marketplace files (Copilot and Codex read the Claude one) |
| `docs/assets/engineering-loop.*` | the picture above: its text (`.json`), the script that draws it (`.mjs`) and the image |
| `tools/build_packaging.py` | generates the other agents' manifests from the Claude Code one (`--check` in CI), and builds the folder for Antigravity or Goose (`--build`) |
| `guardrails/setup_guardrails.py` | adds the recommended Chock policies to a repo; a person runs it once (Python, any OS) |
| `guardrails/recommended.md` | the policy set and why |
| `docs/chock-integration.md` | how the loop and Chock fit together |

Nothing of the loop is written into the repo being built. Specs, plans, verify records, run summaries and settings
go to a separate specs repo that you point the loop at; the production repo gets code and tests through a pull
request, and nothing else.

The checks each agent applies are chosen by what a change touches (api, ui, data, security, infra, dependencies,
docs), not by a role given to the agent; see "Check packs" in the plugin README.

See `plugins/engineering-loop/README.md` for how the loop works.
