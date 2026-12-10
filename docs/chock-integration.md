# How the engineering loop uses Chock

Reviewed against Chock 1.2.0 and the `chock-catalog` at the same tag.

## The division of work
- The **loop** decides what to build and checks it: spec, plan, tests first, review, verify, ship. Its rules are
  instructions to agents.
- **Chock** refuses wrong actions: deterministic scripts in the agent's pre-tool hook (best effort, fails open), at
  commit (enforced where the hook is installed) and in CI (the guarantee). No model, no tokens when a check passes.
- The plugin ships one hook, which runs `scripts/loop_gate.py`. Five of its rules exist only because of the loop
  (tests locked once committed, no loop files in the production repo, no code without a spec, verified before merge,
  no secret-named files). They are checked on `loop/` branches and need no Chock. The gate also refuses git and `gh`
  commands such as a push to the default branch and an agent's approval of a pull request (`gate-layers.md`). Every other rule that must hold every time belongs
  in a Chock policy, where it is compiled for every agent and replayed against evals.

## What an agent may and may not do with Chock
Found by running Chock 1.2.0 from an agent's shell:

| Command | From an agent | Used by the loop |
| --- | --- | --- |
| `chock status`, `chock check`, `chock doctor`, `chock sync --check` | allowed | every run, and in verify |
| `chock sync --committed` | a person's: they run it in their own terminal; no skill or item session runs it | to arm a fresh clone before a run or a project; the loop only checks the result and prints the command |
| `chock init`, `add`, `remove`, `enable`, `disable`, plain `sync` | **refused**: "only a person changes what chock enforces" | never; the setup skill prints one paste block instead |

## Two levels, chosen by the person
Chock is offered at two levels, as two separate choices. The loop never assumes the repo.

| Level | How it gets there | What holds | Detected by |
| --- | --- | --- | --- |
| Repo | a person runs `guardrails/setup_guardrails.py` (or `chock init` and `chock add`) and commits the result | agent hook, commit gate, CI gate, for every agent and person in the repo | `.chock/` committed in the repo (`git ls-files .chock` lists a file) |
| Agent | a person installs Chock plugins in their coding agent, from the `chock-*-plugins` marketplaces or with `chock install --selection` | agent hook only, for that person's agent in every repo; nothing is written to the repo | the tool's plugin list; `chock bundle status` where the `chock` command is present |

- Setup, and the start of every run, check both levels and install nothing to do so.
- Chock at either level: the loop uses it and does not offer the other.
- Chock at neither: setup asks once (repo, agent, both, none), prints the lines for the answer, and records the
  answer in the project's settings file in the specs repo. Later runs honor it and do not ask again. "None" is a complete answer.
- The loop never installs Chock at either level itself.
- At the agent level alone there is no commit gate, no CI gate and no `chock check`; the verify and ship stages
  skip those steps, and the run summary records the level.
- Use one route per policy: a policy installed at both levels runs twice.

A repo gets repo-level guardrails in one of two ways:
1. **A template repo with Chock committed.** `/engineering-loop:setup --new <name> --template <owner/template>`
   creates the project with Chock committed. A person then arms the clone with `chock sync --committed` in their own
   terminal. Build the template once by running `guardrails/setup_guardrails.py` in an empty repo and marking it as a
   template on GitHub.
2. **An existing repo.** A person runs `guardrails/setup_guardrails.py` once in their own terminal and merges the
   result. After that a person arms each fresh clone with `chock sync --committed`; the loop checks it and never syncs.

## Loop rule → Chock policy
| What the loop needs | Chock policy | Where it fires | Catalog status |
| --- | --- | --- | --- |
| Never commit or push to the default branch | `protect-main-branch` | commit, push | production |
| Never skip hooks | `block-no-verify`, `block-hook-bypass-in-files` | pre-tool, commit | production |
| Agents do not edit their own guardrails or settings | `protect-agent-config` | pre-tool | production |
| Sub-agents never run with permissions bypassed | `block-unguarded-agent-spawn`, `block-wildcard-agent-permissions` | pre-tool, commit | production |
| A change that weakens tests to go green is refused | `protect-test-integrity`, `block-test-skips` | commit, agent write | draft |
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
- **Start of run:** find Chock at each level; at the repo level run `chock doctor` and `chock status`, never a sync
  (the person arms the clone before a project); record the policies or plugins by level.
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
  The loop writes none of its own files into the production repo (they go to the specs repo), so it never meets
  this policy for its own work. A task that must change agent
  configuration is a question for a person.
- **`protect-test-integrity`** blocks a deleted test file or a net loss of assertions, including in an honest
  refactor. The reviewed escape is the pragma `chock: test-removal-reviewed`, which a person adds.
- **`verify-dependency-exists`** needs `.chock/dependency-allowlist.txt`, which an agent cannot write. It is in the
  strict set, not the core set, so a new project is not blocked on its first dependency.
- **`protect-ci-workflows`** asks a person before an agent changes workflows, so a task marked "config or CI: yes"
  will stop for a person on a repo with this policy.
- In-agent hooks are best effort and fail open; the commit gate and the CI gate are what hold.

## The loop's own rules and Chock
The five rules below were candidates for Chock policies. They are now enforced by the plugin itself
(`scripts/loop_gate.py`, a hook in Claude Code and a script the orchestrator agent runs in every tool), because
they mean nothing outside the loop and so cannot already be installed anywhere:
1. **Tests are locked, and stay locked to the merge.** The spec folder's `tests-lock.json` records each task's
   test files and their content. A locked file changes only through `check_tests_locked.py lock` with a reason
   and an approver (the reviewer, security reviewer or verifier agent, or a person). Where a run has no lock file, a file from a
   "[nnn] T[nn] tests: …" commit changes only in another tests commit on the branch.
2. **Loop files never enter the production repo.** Specs, plans, verify records, run summaries, settings and
   working files live in the specs repo, and the record is committed there before the merge. The working files
   (`.run/`) stay on the machine, are never committed, and are removed at the end of the run.
3. **No code without a spec.** On a `loop/` branch, the production repo changes only when `spec.md` and `plan.md`
   exist in that branch's spec folder in the specs repo.
4. **Verified before merge.** `verify.md` in the spec folder is well-formed, names the exact commit, the spec
   and the tests lock it verified, and its table is the one `verify_record.py seal` sealed; every requirement is `pass`; the branch is pushed and the default branch has
   not moved. Only a person merges into the default branch; `scripts/merge_policy.py` says `auto` only for an item into its
   project branch, and the loop stops at the pull request.
5. **No secret-named files.** A commit, push, pull request or merge that adds or renames to a file named in
   `scripts/secret_files.json` is refused, and so is an untracked file that `git add -A` would pick up. Private key
   names are refused and `.pub` public keys are allowed.

What the plugin's gate is not: a commit gate or a CI gate. It judges commands the agent runs. If these rules are
ever wanted at commit and in CI, for people as well as agents, that is a Chock policy in chock-catalog; when one
exists, the plugin's hook for that rule must stand down where the policy is installed, or the rule fires twice.
