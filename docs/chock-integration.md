# How the engineering loop uses Chock

Reviewed against Chock 1.2.0 and the `chock-catalog` at the same tag.

## The division of work
- The **loop** decides what to build and checks it: spec, plan, tests first, review, verify, ship. Its rules are
  instructions to agents.
- **Chock** refuses wrong actions: deterministic scripts in the agent's pre-tool hook (best effort, fails open), at
  commit (enforced where the hook is installed) and in CI (the guarantee). No model, no tokens when a check passes.
- The loop does not ship hooks of its own. A rule that must hold every time belongs in a Chock policy, where it is
  compiled for every agent and replayed against evals.

## What an agent may and may not do with Chock
Found by running Chock 1.2.0 from an agent's shell:

| Command | From an agent | Used by the loop |
| --- | --- | --- |
| `chock status`, `chock check`, `chock doctor`, `chock sync --check` | allowed | every run, and in verify |
| `chock sync --committed` | allowed when config, lock and policies match HEAD | arms a fresh clone at the start of a run |
| `chock init`, `add`, `remove`, `enable`, `disable`, plain `sync` | **refused**: "only a person changes what chock enforces" | never; the setup skill prints one paste block instead |

## Two levels, chosen by the person
Chock is offered at two levels, as two separate choices. The loop never assumes the repo.

| Level | How it gets there | What holds | Detected by |
| --- | --- | --- | --- |
| Repo | a person runs `guardrails/setup_guardrails.py` (or `chock init` and `chock add`) and commits the result | agent hook, commit gate, CI gate, for every agent and person in the repo | `.chock/` and `chock.lock` in the repo |
| Agent | a person installs Chock plugins in their coding agent, from the `chock-*-plugins` marketplaces or with `chock install --selection` | agent hook only, for that person's agent in every repo; nothing is written to the repo | the tool's plugin list; `chock bundle status` where the `chock` command is present |

- Setup, and the start of every run, check both levels and install nothing to do so.
- Chock at either level: the loop uses it and does not offer the other.
- Chock at neither: setup asks once (repo, agent, both, none), prints the lines for the answer, and records the
  answer in `.engineering-loop.md`. Later runs honor it and do not ask again. "None" is a complete answer.
- The loop never installs Chock at either level itself.
- At the agent level alone there is no commit gate, no CI gate and no `chock check`; the verify and ship stages
  skip those steps, and the run summary records the level.
- Use one route per policy: a policy installed at both levels runs twice.

A repo gets repo-level guardrails in one of two ways:
1. **A template repo with Chock committed.** `/engineering-loop:setup --new <name> --template <owner/template>`
   creates the project and arms it with `chock sync --committed`. No manual step. Build the template once by running
   `guardrails/setup_guardrails.py` in an empty repo and marking it as a template on GitHub.
2. **An existing repo.** A person runs `guardrails/setup_guardrails.py` once in their own terminal and merges the
   result. After that every clone and every run arms itself.

## Loop rule → Chock policy
| What the loop needs | Chock policy | Where it fires | Catalog status |
| --- | --- | --- | --- |
| Never commit or push to the default branch | `protect-main-branch` | commit, push | production |
| Never skip hooks | `block-no-verify`, `block-hook-bypass-in-files` | pre-tool, commit | production |
| Agents do not edit their own guardrails or settings | `protect-agent-config` | pre-tool | production |
| Sub-agents never run with permissions bypassed | `block-unguarded-agent-spawn`, `block-wildcard-agent-permissions` | pre-tool, commit | production |
| The implementer cannot weaken tests to go green | `protect-test-integrity`, `block-test-skips` | commit, agent write | draft |
| No secrets in code, tests or logs | `scan-secrets` | commit, agent write | production |
| No destructive commands | `block-destructive-commands` | pre-tool, commit | production |
| CI checks are not weakened by the thing they check | `protect-ci-workflows`, `pin-github-actions` | pre-tool, commit | production |
| Nothing fetched and executed blind | `block-curl-pipe-sh` | pre-tool | production |
| No hidden instructions in files | `block-invisible-unicode` | commit | production |
| New dependencies are real and approved | `verify-dependency-exists`, `lockfile-integrity`, `compromised-package-ioc`, `package-lifecycle-scripts` | commit | mixed |
| One reviewable commit per task | `limit-diff-size` | commit | draft |
| Security review of the code itself | `java-security`, `block-unsafe-code-execution`, `agentic-code-security`, `dockerfile-compose-security`, `block-wildcard-iam` | commit, agent write | mixed |
| Removed checks, auth or sanitizers get a person | `guard-deletion`, `scan-suppression-markers` | commit | draft |

"Draft" policies work but are still being hardened in the catalog; `chock status` shows the state in each repo.

## How the loop behaves under Chock
- **Start of run:** find Chock at each level; at the repo level arm (`chock sync --committed`), `chock doctor`,
  `chock status`; record the policies or plugins by level.
- **Plan:** the planner agent forecasts which tasks will meet a guardrail. Anything only a person can clear (a new
  dependency on an allowlisted repo, a CI workflow change, a removed test) is asked once at the plan stage.
- **Build:** a refusal names its fix, so its text goes back to the same agent as a fix round. A refusal that needs a
  person parks the task. Nothing is ever committed with hooks skipped.
- **Verify:** at the repo level `chock check` is one of the commands; a failure is a "fail".
- **Ship:** at the repo level the Chock CI gate is one of the pull request checks; it is fixed by changing the code, never the policy.
- **Retro:** refusals per policy, per agent, and how many needed a person.

Where Chock is at neither level the loop still runs on its own rules and says "guardrails: none (instructions only)" in the
run summary.

## Places where the two meet awkwardly
- **`protect-agent-config`** refuses agent writes to `AGENTS.md`, `.claude/`, `.agents/`, `.chock/`, `.mcp.json`.
  The loop keeps its files in `specs/` and `.engineering-loop.md` for that reason. A task that must change agent
  configuration is a question for a person.
- **`protect-test-integrity`** blocks a deleted test file or a net loss of assertions, including in an honest
  refactor. The reviewed escape is the pragma `chock: test-removal-reviewed`, which a person adds.
- **`verify-dependency-exists`** needs `.chock/dependency-allowlist.txt`, which an agent cannot write. It is in the
  strict set, not the core set, so a new project is not blocked on its first dependency.
- **`protect-ci-workflows`** asks a person before an agent changes workflows, so a task marked "config or CI: yes"
  will stop for a person on a repo with this policy.
- In-agent hooks are best effort and fail open; the commit gate and the CI gate are what hold.

## Candidates for new Chock policies (not built)
Rules the loop currently holds only by instruction:
1. **Tests are locked once committed.** On a `loop/` branch, a commit titled "[nnn] T[nn]: …" may not change files
   that the preceding "[nnn] T[nn] tests: …" commit added.
2. **Working files never reach the default branch.** A CI gate that refuses a pull request containing `specs/*/.run/`.
3. **No code without a spec.** On a `loop/` branch, refuse a commit that changes source files when
   `specs/[nnn]-*/spec.md` and `plan.md` are absent.
4. **Verified before merge.** A CI gate that requires `specs/[nnn]-*/verify.md` with no "fail" row; `chock review
   emit` / `require` may already be the right carrier for this evidence.
