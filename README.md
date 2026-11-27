# Open Coder Engineering Loop

**From idea to one governed pull request.**

Approve the plan once. Agents build on one branch under enforced guardrails. You review one pull request.

<p><img src="docs/assets/overview.png" alt="From an idea to one pull request: the stages in order, and every loop with its limit. You give an idea or your own documents. Intake runs with you in your own session: requirements (the brief), then the design when the product has screens (screens, flows and mocks you open in a browser), then the stack and where it runs, then the rules, backlog and preflight; a challenger attacks the folder, with at most 2 fix rounds. You approve; the folder is hashed and an edit needs a new approval. Preflight runs, then you start the driver, which stops on a reached budget, several failures in a row or your stop. Each item then runs unattended: spec (critic, at most 2 rounds), plan (challenger, at most 2 rounds), build task by task (at most 3 rounds each task) and verify (a fail goes back to plan, then build, at most twice). An item can end parked or failed and wait for a person. A guard scan and merge check follow, then fast-forward onto the project branch, and the driver takes the next item. With no item left a final record is written and one pull request is opened; only a person merges it. Nothing reaches the default branch except that pull request." width="100%"></p>

See [Architecture](docs/architecture.md) for each stage in detail.

That is the engineering loop's project mode. You describe an idea, or bring your own documents, and the loop writes a
project folder: a brief, rules, decisions and a backlog. You read it and approve it once, in your own terminal; the
approval records a hash of every file, so an edit afterwards needs a new approval. A driver then starts one fresh
agent session per backlog item and delivers each verified item to a project branch. It stops at one pull request to
your default branch, and only a person merges it.

"Governed" means the loop's own gate refuses a commit, pull request or merge that breaks one of five rules (tests
locked, no loop files in your repo, no code without a spec, verified before merge, no secret-named files), and the
driver checks each item against git, the verify record, the approval and the locked tests before it accepts it. The
gate is a guard against mistakes, not a boundary, and today it is wired for Claude Code only; the limits are in the
docs. For a single feature there is a smaller form: `/engineering-loop:run` takes an idea or an issue through
**spec → plan → build → verify → ship** to a verified pull request that a person merges.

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
| `docs/assets/overview.*`, `project-loop.*`, `engineering-loop.*` | the three pictures: the overview above, and the two detailed ones in `docs/architecture.md`: their text (`.json`), the script that draws them (`.mjs`) and the images |
| `tools/build_packaging.py` | generates the other agents' manifests from the Claude Code one (`--check` in CI), and builds the folder for Antigravity or Goose (`--build`) |
| `guardrails/setup_guardrails.py` | adds the recommended Chock policies to a repo; a person runs it once (Python, any OS) |
| `guardrails/recommended.md` | the policy set and why |
| `docs/chock-integration.md` | how the loop and Chock fit together |
| `docs/STANDARDS.md` | the standards and design patterns the loop uses today, plans to use, and does not use |

Nothing of the loop is written into the repo being built. Specs, plans, verify records, run summaries and settings
go to a separate specs repo that you point the loop at; the production repo gets code and tests through a pull
request, and nothing else.

The checks each agent applies are chosen by what a change touches (api, ui, data, security, infra, dependencies,
docs), not by a role given to the agent; see "Check packs" in the plugin README.

See `plugins/engineering-loop/README.md` for how the loop works.

## Documentation

[Getting started](docs/getting-started.md) · [Installation](docs/installation.md) · [Concepts](docs/concepts.md) ·
[Architecture](docs/architecture.md) · [Reference](docs/reference.md) · [Comparison](docs/comparison.md) ·
[Compatibility](docs/compatibility.md) · [Roadmap](docs/roadmap.md) · [Decisions](docs/decisions.md) ·
[Index](docs/README.md)

## Project

[Contributing](CONTRIBUTING.md) · [Code of Conduct](CODE_OF_CONDUCT.md) · [Security](SECURITY.md) ·
[Support](SUPPORT.md) · [Governance](GOVERNANCE.md) · [Changelog](CHANGELOG.md) · [Citation](CITATION.cff) ·
[Conventions](CONVENTIONS.md) · [Agent instructions](AGENTS.md). Licensed under Apache-2.0 ([LICENSE](LICENSE)).
