# Open Coder Engineering Loop

**From idea to one governed pull request.**

Approve the plan once. Agents build on one branch under enforced guardrails. You review one pull request.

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

The whole flow, from an idea to one pull request that a person merges:

<p><img src="docs/assets/project-loop.png" alt="The whole flow, from idea to one pull request: intake with you, then a backlog of items, one run of the loop for each, delivered by fast-forward, and one pull request that a person merges. You give the project skill an idea or your own documents. Your own session works with you in three steps, inside a band marked as with you: first the idea and the stack, where it asks in batches and writes the brief, runs the feasibility tests and records each stack part with its reason, where it runs and how it ships (the loop deploys nothing); then the design, only when the product has screens, with screens, flows, visual language and static mocks you open in a browser; then the rules, human checks, backlog and preflight, which a check script checks. The backlog challenger agent, in its own fresh session, attacks the folder and writes nothing, at most two rounds. You read the folder and approve it in your own terminal, and the approval hashes every file you review, so an edit after it needs a new approval. A preflight check script then confirms that git and gh work, CI is in place, the commands pass and a test session starts under the gate. You start the project driver in your own terminal. It cuts a project branch from the default branch and, for each backlog item in order, starts one fresh session that runs the single-item loop (spec, plan, build, verify) on a branch named loop, number and slug, cut from the project branch. An item that names screens is handed only its own screens' design, and review and verify compare with it. That run asks you nothing, opens no pull request, and ends as merged, failed or parked. The driver then checks the commit against git, the verify record, the approval and the project's locked tests, runs the test commands on a clean checkout, and asks the gate for a merge check against the project branch. A passing item is delivered by fast-forward of the project branch, with no pull request and no change to the default branch, and the driver goes on to the next item. At merge the driver scans every commit of the item; the preflight sets the guard scan to report, enforce or off, and in enforce a blocker, or a scan that did not run, parks the item. An item that needs a person, finds the project branch moved or changes an earlier item's locked test is parked; one that a check refuses is failed; items after it are blocked. The driver stops when the project budget is reached, when several items in a row are failed or parked, when the branch is still red after one repair run, when a status file was changed outside the driver (agents cannot write the loop's state files, and you run accept after reading the change), or when you ask it to stop. When no item is left, finish writes the final record, project-verify.md, from git and the suite on the branch tip, and prints the command for one pull request to the default branch, which the gate refuses without a current record. Only a person opens and merges that pull request. Hollow diamonds mark scripts; filled diamonds mark the plugin's own gate." width="100%"></p>

Inside one item, one run of the loop. `/engineering-loop:run` can also be started on its own, without a project, and then ends in a verified pull request:

<p><img src="docs/assets/engineering-loop.png" alt="Inside one item, one run of the loop: one outer loop, and an inner loop in every stage. You give the orchestrator agent, your main session, an idea or an issue number. It is the same session for the whole run. In the outer loop, drawn as a coloured line, the run skill takes it through five stages in order: spec, plan, build, verify and ship. Each stage is an inner loop, drawn as a dashed band and run by that stage's own skill: the orchestrator agent starts the stage's agents, checks what they return itself and sends fixes back, at most two rounds in spec and plan and three per task in build. Each stage starts its own agents in fresh sessions: the spec critic agent; the explorer, planner and plan challenger agents; the test author, implementer and reviewer agents for a full task or the builder and reviewer agents for a small one, plus the security reviewer agent when the security or dependencies area is touched; the verifier agent; and the implementer agent for CI fixes. The orchestrator agent checks every result itself. It commits spec.md, plan.md and verify.md to a separate specs repo, and code and tests, one commit per task, to the production repo, where it then opens the pull request. The run stops there and a person merges. A failed verify goes back to plan, then build, at most twice. Hollow diamonds mark check scripts; filled diamonds mark the plugin's own gate, before each commit, before the pull request and before the merge. In project mode a driver runs this loop once for each item of a backlog, with no pull request, and delivers each item by fast-forward; the project figure shows that." width="100%"></p>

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
| `docs/assets/engineering-loop.*`, `project-loop.*` | the two pictures above: their text (`.json`), the script that draws them (`.mjs`) and the images |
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
