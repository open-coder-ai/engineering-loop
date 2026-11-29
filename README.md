# Open Coder Engineering Loop

**From idea to one governed pull request.**

Approve the plan once. Agents build on one branch under enforced guardrails. You review one pull request.

<p><img src="docs/assets/overview.png" alt="From an idea to one pull request: the stages in order, and every loop with its limit. You give an idea or your own documents. Intake runs with you in your own session: requirements (the brief), then the design when the product has screens (screens, flows and mocks you open in a browser), then the stack and where it runs, then the rules, backlog and preflight; a challenger attacks the folder, with at most 2 fix rounds. You approve; the folder is hashed and an edit needs a new approval. Preflight runs, then you start the driver, which stops on a reached budget, several failures in a row or your stop. Each item then runs unattended: spec (critic, at most 2 rounds), plan (challenger, at most 2 rounds), build task by task (at most 3 rounds each task) and verify (a fail goes back to plan, then build, at most twice). An item can end parked or failed and wait for a person. A guard scan and merge check follow, then fast-forward onto the project branch, and the driver takes the next item. With no item left a final record is written and a person opens one pull request; only a person merges it. Nothing reaches the default branch except that pull request. Each box carries a round badge for who does the work: a person icon for a human, a robot-head icon for an agent (a model session) or a terminal-prompt icon for a script (no model), as the legend names; the intake steps carry a human and an agent badge, and the stop, parked, pull request and merge boxes carry the human badge." width="100%"></p>

See [Architecture](docs/architecture.md) for each stage in detail.

## Guardrails

<p><img src="docs/assets/guardrails.png" alt="Where the loop's guardrails connect, and what each one protects. In an item session, the agent's calls (Bash, PowerShell, Write, Edit, MultiEdit and NotebookEdit, with every path they carry) pass a pre-tool hook that, when python runs the gate, fails closed on every branch of a known production repo and refuses a PowerShell call unread there (with no python, only a loop branch refuses), then the gate, which refuses changed locked tests, code without a spec, loop files in your repo, secret-named files, writes to the loop's state files, a push to the default branch, a force push or delete, a pull request not into the project branch, a pull request or merge with no current record, git --no-verify, gh pr review --approve, and a changed approval hash; an allowed call runs, a refused one returns to the agent with the reason. The driver sets the session's permission mode and limits, which Claude Code enforces: in strict mode a call off the allow list is denied, in auto mode a classifier decides and the gate still applies. The driver itself checks the approval hash, the tests lock, a hash record of the status files, a merge check on a fresh checkout, a guard scan of every commit (report mode records findings; enforce mode parks the item on a blocker or a scan that did not run) and the final gate. People approve, accept a status change, see fixture markers and merge. Each driver check protects one thing: the approved plan, the tests, the loop's records, the project branch, secrets and the supply chain, the default branch, and dashed connectors show what the gate guards. Documented limits include a tool the hook matcher does not name, a command built at run time, 8.3 short names and secrets that are split or encoded." width="100%"></p>

The loop's guardrails are scripts and hashes, not instructions to the model: the gate refuses a wrong call before it runs, and the driver checks every item from outside its session. The gate judges Bash, Write, Edit, MultiEdit and NotebookEdit calls and every path key a file-tool call carries, and, when python runs the gate, refuses a PowerShell call unread on every branch of a production repo the loop knows and in a dry run (elsewhere it lets one through; with no python, the hook refuses only on a loop branch); what it does not see is listed in [SECURITY.md](SECURITY.md).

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
| `plugins/engineering-loop/` | the plugin: one skill per stage (setup, run, spec, plan, build, verify, ship, retro, rules), plus `idea-to-pr` (a project from an idea) and `dry-run` (the whole loop in a local sandbox), each stage holding its own agents |
| `plugins/engineering-loop/scripts/` | the check scripts the stages run (Python, standard library only) |
| `plugins/engineering-loop/skills/rules/checks/` | the check packs: one file of checks per area a change can touch |
| `tests/` | unit tests for the scripts and the manifests: `python -m unittest discover -s tests` |
| `.claude-plugin/`, `.cursor-plugin/`, `.factory-plugin/` | the marketplace files (Copilot and Codex read the Claude one) |
| `docs/assets/overview.*`, `project-loop.*`, `engineering-loop.*` | the three pictures: the overview above, and the two detailed ones in `docs/architecture.md`: their text (`.json`), the script that draws them (`.mjs`) and the images |
| `tools/build_packaging.py` | generates the other agents' manifests from the Claude Code one (`--check` in CI), and builds the folder for Antigravity or Goose (`--build`, never with `--check`). A rebuild removes only the folders it copies, under the absolute path made from `--out`, clearing read-only bits as it goes |
| `guardrails/setup_guardrails.py` | adds the recommended Chock policies to a repo; a person runs it once (Python, any OS) |
| `guardrails/recommended.md` | the policy set and why |
| `docs/chock-integration.md` | how the loop and Chock fit together |
| `docs/STANDARDS.md` | the standards and design patterns the loop uses today, plans to use, and does not use |

Nothing of the loop is written into the repo being built. Specs, plans, verify records, run summaries and settings
go to a separate specs repo that you point the loop at; the production repo gets code and tests through a pull
request, and nothing else.

The checks each agent applies are chosen by what a change touches (api, ui, data, security, infra, dependencies,
ai, docs), not by a role given to the agent; see "Check packs" in the plugin README.

See `plugins/engineering-loop/README.md` for how the loop works.

## Two ways to start

`/engineering-loop:run` takes one idea or issue to a verified pull request with no intake. `/engineering-loop:idea-to-pr`
adds interactive intake, a hashed approval and the guard scan at merge; the table is in
[Getting started](docs/getting-started.md#two-ways-to-start).

## Documentation

[Getting started](docs/getting-started.md) · [Installation](docs/installation.md) · [Concepts](docs/concepts.md) ·
[Architecture](docs/architecture.md) · [Reference](docs/reference.md) · [Comparison](docs/comparison.md) · [Coming from another framework](docs/mapping.md) ·
[Compatibility](docs/compatibility.md) · [Roadmap](docs/roadmap.md) · [Decisions](docs/decisions.md) ·
[Index](docs/README.md)

## Project

[Contributing](CONTRIBUTING.md) · [Code of Conduct](CODE_OF_CONDUCT.md) · [Security](SECURITY.md) ·
[Support](SUPPORT.md) · [Governance](GOVERNANCE.md) · [Changelog](CHANGELOG.md) · [Citation](CITATION.cff) ·
[Conventions](CONVENTIONS.md) · [Agent instructions](AGENTS.md). Licensed under Apache-2.0 ([LICENSE](LICENSE)).
