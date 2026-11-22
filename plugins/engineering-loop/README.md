# Open Coder Engineering Loop

A coding-agent plugin for personal projects: one command takes an idea or a GitHub issue to a verified pull
request, and merges it where you have turned that on and GitHub enforces its own checks.
Built for Claude Code; the same skills and agent files are packaged for ten more agents: Cursor, Copilot, Codex,
Devin, Factory Droid, Kimi Code, OpenHands, Grok, Goose and Antigravity (see
"Supported agents" for what has and has not been tested).

    /engineering-loop:run add rate limiting to the public API
    /engineering-loop:run #42 --pr-only

## Try it first: a dry run

    /engineering-loop:dry-run

A dry run is a real run of the real loop on one small built-in use case, so you can watch every stage before
pointing the loop at a repo of your own.
- **Where:** in a throwaway sandbox on this machine or cloud session: a tiny project, a local specs repo, and a
  bare repository on disk as the only remote. Your current repo is not touched: no file, no branch, no commit.
- **What happens:** your agent writes the spec and the plan, starts the sub-agents, builds, runs the tests and
  the checks, verifies, and stops where the pull request would be opened.
- **What never happens:** nothing is pushed to a git host and no pull request is opened. The loop's gate refuses
  both inside the sandbox.
- **At the end:** `dry_run.py report` checks the end state line by line and prints `dry run: PASS` or `FAIL`, and
  the sandbox is removed (pass `--keep` to keep it; a failed dry run is always kept).
- **How long, and how many agent runs:** measured once, on 2026-11-22, in Claude Code 2.1.330 with the orchestrator
  and every sub-agent on Sonnet: one small use case (`--top N` on the word-count fixture), 13 of 13 checks passed,
  10 agent runs against the budget of 80, 2 fix rounds, 1 wrong report caught, and 295,802 tokens reported for the
  sub-agents. That is one run on one small use case, not an average. The orchestrator's own tokens and the
  wall-clock time were not measured.

It shows that an agent can follow the skills end to end in your tool and that the scripts and the gate work there.
It shows nothing about GitHub (pull requests, CI, branch protection, the merge policy's question to GitHub) or
about a real project's size.

**spec → plan → build → verify → ship**, run by an orchestrator agent (your main session) that starts independent
sub-agents, each in its own fresh session, so no session checks its own work.

There is one orchestrator agent and two levels of loop. The **outer loop** is the `run` skill: it takes the
orchestrator agent through the stages in order, and back from verify to build when a requirement fails. Each stage
is an **inner loop**, run by that stage's own skill: start the stage's agents, check what they return yourself,
send fixes back, commit. A skill is never an agent; it is the set of instructions the same orchestrator agent
follows at that point, which is also why a stage can be run on its own.

<p><img src="../../docs/assets/engineering-loop.png" alt="How the engineering loop works: one outer loop, and an inner loop in every stage. You give the orchestrator agent, your main session, an idea or an issue number. It is the same session for the whole run. In the outer loop, drawn as a coloured line, the run skill takes it through five stages in order: spec, plan, build, verify and ship. Each stage is an inner loop, drawn as a dashed band and run by that stage's own skill: the orchestrator agent starts the stage's agents, checks what they return itself and sends fixes back, at most two rounds in spec and plan and three per task in build. Each stage starts its own agents in fresh sessions: the spec critic agent; the explorer, planner and plan challenger agents; the test author, implementer and reviewer agents for a full task or the builder and reviewer agents for a small one, plus the security reviewer agent when the security or dependencies area is touched; the verifier agent; and the implementer agent for CI fixes. The orchestrator agent checks every result itself. It commits spec.md, plan.md and verify.md to a separate specs repo, and code and tests, one commit per task, to the production repo, where it then opens the pull request. By default the run stops there; the loop merges only when the merge policy comes out auto. A failed verify goes back to build, at most twice. Hollow diamonds mark check scripts; filled diamonds mark the plugin's own gate, before each commit, before the pull request and before the merge." width="100%"></p>

| Stage | Command | Agents the orchestrator agent starts | Output |
| --- | --- | --- | --- |
| Setup (once per repo) | `/engineering-loop:setup` | none | where the specs go, the settings file, guardrails found or offered once |
| Spec | `/engineering-loop:spec` | spec critic agent | `spec.md`, in the specs repo |
| Plan | `/engineering-loop:plan` | explorer agent, planner agent, plan challenger agent | `plan.md` |
| Build | `/engineering-loop:build` | small task: builder agent, reviewer agent. Full task: test author agent, implementer agent, reviewer agent. Either: security reviewer agent, when the security or dependencies area is touched | one commit per task |
| Verify | `/engineering-loop:verify` | verifier agent | `verify.md` |
| Ship | `/engineering-loop:ship` | implementer agent (CI fixes) | an open, verified pull request; merged only when the merge policy comes out `auto` (see "Merge policy") |
| Retro | `/engineering-loop:retro` | none | findings per agent across recent runs |
| Dry run | `/engineering-loop:dry-run` | the same agents, on a built-in use case | a pass or fail report; nothing pushed to a git host, no pull request |

## Two repos: nothing of the loop goes into the production repo
The loop writes to two places and never mixes them.

| Repo | What goes there |
| --- | --- |
| **Production repo**, the one being built | code and tests only, on the branch `loop/[nnn]-[slug]`, then a pull request |
| **Specs repo**, the one you point the loop at | every spec, plan, verify record and run summary, the working files of a run, and the project's settings file |

- One specs repo can serve many projects. Each gets a folder named after its production repo:
  `[specs repo]/[project]/engineering-loop.md` for the settings and `[specs repo]/[project]/[nnn]-[slug]/` per spec.
- Setup asks once which repo to use (a clone's folder, or `owner/name` to clone). You can also pass
  `--specs <folder>` to `/engineering-loop:run`, or set `ENGINEERING_LOOP_SPECS`. If you name none, the loop uses a
  local one at `~/.engineering-loop/specs`, which has no remote and exists only on that machine.
- The link from a production repo to its specs repo is kept in your own folder (`~/.engineering-loop/repos.json`),
  in neither repo.
- The loop commits to the specs repo directly on its default branch as it goes, and pushes. The production repo is
  only ever changed through a pull request.
- The pull request links to its spec folder; a spec, plan or settings file found in the production repo is refused.

## Layout
Each stage is one skill folder holding its own inner loop: the stage's instructions for the orchestrator agent, and
the agents that stage starts.

```
skills/
  run/      SKILL.md                      the outer loop: runs the stages in order
  rules/    SKILL.md  templates/  checks/ rules, file templates and check packs shared by every stage
  setup/    SKILL.md
  spec/     SKILL.md  agents/ spec-critic-agent.md
  plan/     SKILL.md  agents/ explorer-agent.md  planner-agent.md  plan-challenger-agent.md
  build/    SKILL.md  agents/ test-author-agent.md  implementer-agent.md  builder-agent.md  reviewer-agent.md
                              security-reviewer-agent.md
  verify/   SKILL.md  agents/ verifier-agent.md
  ship/     SKILL.md                      borrows the implementer agent from build
  retro/    SKILL.md
  dry-run/  SKILL.md                      the whole loop on a built-in use case, in a local sandbox
scripts/    loop_paths.py  check_coverage.py  check_sizing.py  check_tests_locked.py  select_checks.py
            verify_record.py  collect_run_summary.py  loop_gate.py  merge_policy.py
            dry_run.py  dry_run_cases/    the sandbox for a dry run, and its built-in use cases
hooks/      claude-hooks.json             runs loop_gate.py before git commit, gh pr create and gh pr merge
```
`plugin.json` lists the agent files so Claude Code registers them as sub-agents.

## Check scripts
Checks that are exact are done by a script (Python, standard library only), and the orchestrator agent still reads
the result and does its own check: both, not one instead of the other.

| Script | What it checks | Run in |
| --- | --- | --- |
| `check_coverage.py` | every requirement ID in `spec.md` is in `plan.md`'s coverage table with identical wording; at the verify stage it reads `verify.md` with the same schema as `verify_record.py` | plan, verify |
| `check_sizing.py` | a task's real diff against its sizing block: file count, module, public interface, data or migration, config or CI | build |
| `check_tests_locked.py` | test files unchanged since the tests commit (small task) or since they were handed over (full task). `lock` writes the task's test files, with any fixtures and test runner configuration named, into `tests-lock.json` in the spec folder, which is kept; `verify-lock` names every locked file that has changed | build; `verify-lock` through the gate up to the merge |
| `verify_record.py` | the one schema for `verify.md`. `stamp` prints its header line: the full commit, the sha256 of `spec.md` and of `tests-lock.json`. `check` refuses a malformed record and a stale one; `check --merge` also needs every requirement to pass. `ci` judges a record from two plain checkouts, and `ci-status` posts that judgement as two commit statuses (see "A check GitHub enforces") | verify; ship, again after any later commit; the workflow in the specs repo |
| `select_checks.py` | picks the check packs for a task: from the plan, and again from the task's real diff; an area the diff touches that the plan did not declare is a finding (see "Check packs") | plan, build, verify |
| `collect_run_summary.py` | records agent runs, findings, fix rounds, guardrail refusals and spend as they happen, and writes `run-summary.md`. `record ... start` is written before an agent is started; `budget` counts the larger of starts and finished runs, so agents started together count before they finish | every stage, ship; `start` then `budget` before each agent is started |
| `loop_paths.py` | not a check: prints where this production repo's specs go (specs repo, project folder, settings file, production key, next spec number) and saves the link. `reserve --slug` claims the next spec number, creates the spec folder, and commits and pushes it. It refuses a project folder whose settings name another production repo, and two spec folders with one number | setup, start of every run |
| `loop_gate.py` | the loop's own four rules (see "Rules the loop enforces itself") | before every commit, pull request and merge; also a hook in Claude Code |
| `merge_policy.py` | not a check: prints `merge policy: auto` or `merge policy: pr-only (<reason>)` (see "Merge policy") | ship, before any merge |
| `dry_run.py` | not a check: `start` builds the sandbox for a dry run, `report` checks its end state and prints `dry run: PASS` or `FAIL`, `clean` removes it | the dry-run skill |

Each exits 0 when the check passes, 1 when it fails and 2 when it could not check. `check_sizing.py` judges public
interface, data and config changes by file path only (patterns in `scripts/sizing_patterns.json`); a change inside
an ordinary source file is left to the orchestrator agent's reading of the diff. Spend is the token count the tool
reports for each agent run; where it reports none the summary says "unmeasured".

## Check packs: checks chosen by what the change touches
A check pack is a file of specific checks for one kind of change. It holds no persona and no biography: nothing in
it says who the agent is, only what must be stated, tested, written, flagged and shown. There are seven, one per
area a change can touch, in `skills/rules/checks/`.

| Area | A task gets this pack when it touches |
| --- | --- |
| `api` | something another program or module calls: an endpoint, a public function or command, an interface description file; or the sizing block says "public interface: yes" |
| `ui` | what a person sees or operates: pages, components, views, styles, templates |
| `data` | stored data: a schema, a migration, SQL; or the sizing block says "data or migration: yes" |
| `security` | sign-in or permissions, secrets, cryptography, or outside input reaching a query, command, path or template |
| `infra` | how the project is built, tested, configured or deployed: CI workflows, build and container files; or the sizing block says "config or CI: yes" |
| `dependencies` | a manifest or lockfile: a library, tool or base image added, removed or changed |
| `docs` | a README, documentation, a changelog, or other text a reader is told |

Each pack has the same five sections, and each section is applied by the agents working at that point:

| Section | Applied by | What it holds |
| --- | --- | --- |
| Plan | planner agent, plan challenger agent | what the plan must state before any code: the contract, the existing data, the way back, who may do it |
| Tests | test author agent, builder agent | the cases that must be tested |
| Code | implementer agent, builder agent | what the code must and must not do |
| Review | reviewer agent (security reviewer agent for the security pack) | "Flag" lines: each is a check to run against the diff |
| Verify | verifier agent | what must be run for real and recorded |

**How a pack is chosen.** `scripts/select_checks.py` does it, twice, from `scripts/check_areas.json`:
- from the plan: the task's sizing flags and the files it declares;
- from the task's real diff: the paths that changed, plus a short list of signals in the lines the diff adds or
  removes, for `security` (for example `os.system(`, `shell=True`, `password`) and `data` (for example
  `DROP TABLE`). Removed lines count, so a change that only deletes a permission check still picks `security`.
- from the settings file: `Sensitive paths: [glob, glob, ...]` lists the components you consider sensitive. Any
  change to a matching file, a deletion included, picks `security`, on the plan side and the diff side.
- Content signals are not applied to documentation files, so a README that mentions a password does not start a
  security review. Path patterns still apply to every file.

One limit: a change that only deletes lines, in a file that is not listed and whose removed lines match no signal,
still picks nothing.

It prints each area, why it was picked ("adds:", "removes:" or "sensitive path (settings file):"), and the pack file. An area the diff touches that the plan did not declare
is a finding: the script exits 1 and names it. A plain change picks no pack and costs nothing extra.

**The security reviewer agent** is the tenth agent and the only session this adds. It is read-only, runs in its
own session beside the reviewer agent, and is started only when the `security` or `dependencies` area is touched.
It is given the diff, the spec's requirements and constraints and the security pack (the dependencies pack too,
when a dependency changed); it does not see the plan's reasoning, the implementation notes or the other review.

**What changed in the other nine agents.** The spec critic agent has a list of answers a plan cannot start
without. The planner agent marks each task's risk and answers the packs' Plan sections. The plan challenger agent
flags anything built beyond what the spec needs. The test author agent names tests after the behaviour and asserts
what the caller sees. The reviewer agent asks of each changed function: the worst input, what if the thing it
calls fails, what if it runs twice. The verifier agent proves a test can fail. A reviewer that finds nothing must
say what it checked. Every claim is marked proven, inferred or unknown.

**Why no agents named after job titles.** That is the owner's decision. The review done for it found that prompts
naming a profession changed the length of the output and not its correctness in the studies read, and that
frameworks built as a team of job titles showed 41% to 87% failure in one analysis. Treat those figures with care:
vendor numbers are self-reported, and most of the papers were read at abstract level only.

Not tested: the packs have never been used in a run. How often the security signals pick a harmless change is
unmeasured; two such cases are unit-tested, no more. There are no language-specific rule packs.

## Rules the loop enforces itself
Four rules exist only because of the loop, so they ship with the plugin and need nothing else installed. They apply
on `loop/` branches only; on any other branch the plugin says and does nothing.

| Rule | Refused |
| --- | --- |
| Tests are locked, and stay locked to the merge | a commit, pull request or merge where a file in the spec folder's `tests-lock.json` no longer matches its recorded content. A locked file changes only through `check_tests_locked.py lock` with a reason and an approver that did not write the code. The approver's name is compared without its plugin prefix, case or separators; the implementer, builder and orchestrator agents are refused. The gate compares each locked path's hash with the last committed version of the lock and refuses a differing hash unless the lock's change list records a reason and an approver for that path. That record is written by whoever calls `lock`: it records a claim of approval and does not prove one. Once a lock file exists a commit subject authorises nothing, and the skills create one for every task; a lock file that was committed cannot be removed or emptied. Only where a run never had a lock file does the older rule apply: a file from a "[nnn] T[nn] tests: …" commit must still match it |
| Loop files never enter the production repo | a commit, pull request or merge that puts a spec, plan, verify record, run summary, settings file or working file in the production repo; and a merge while the specs repo's record is not committed |
| No code without a spec | a commit, pull request or merge that changes the production repo with no `spec.md` and `plan.md` in the specs repo |
| Verified before merge | a pull request without a well-formed, current `verify.md`, with a `fail` row, or from a branch that is not pushed or differs from its upstream; a merge where any requirement is not `pass`, the branch is not pushed or differs from its upstream, or the default branch has moved since the branch was last brought up to date |

What "current" means for `verify.md`: it names the full commit that was verified, the sha256 of `spec.md` and the
sha256 of `tests-lock.json`. If the branch gains a commit, the spec changes or the tests lock changes, the record
is stale and the gate refuses until the record is stamped again for the new commit. The skills require a fresh
verifier agent to verify again before that stamp; nothing checks who wrote it. So a CI fix or a base update after
verify always means another verify. What "well-formed" means: exactly one row per requirement, a result of `pass`,
`fail` or `cannot tell` and nothing else, a reason for anything but a pass, and for a pass a test file that exists in
the production repo (or `command:` and the command that was run) and a "Ran and passed" cell quoting the runner's
line that shows the tests passed, with no failure or error count and not zero passed. That the cells are true is not checked. A
`cannot tell` may open a pull request; the loop never merges it.

Working files (`.run/`) stay until the run is over, after the merge or once the pull request is handed over, so
an interrupted ship can resume and find its pull request instead of opening a second one. They are then removed.

`scripts/loop_gate.py` does the checking. The orchestrator agent runs it before each commit, pull request and merge
in every tool. In Claude Code it also runs as a plugin hook on `git commit`, `gh pr create` and `gh pr merge` and
refuses the command (seen refusing a commit, and staying silent on a non-loop branch, in Claude Code 2.1.330).
It is a hook in the agent, not a commit or CI gate: it judges the shell commands the agent runs, in the repo the
agent is working in, and a commit made outside the agent is not checked. It does not fetch: it compares with the
remote as last fetched, so someone else's push since then is not seen. It checks that a pass's evidence cells are
filled, not that what they say is true.

Everything else, general safety such as secrets, destructive commands and force-pushes, is Chock's, and optional.

## Merge policy
A new setup is `pr-only`: the run ends at an open, verified pull request, and a person merges it.
`scripts/merge_policy.py` decides, and prints one line with its reason. It says `auto` only when all three hold:
1. the settings file says `Merge policy: auto`;
2. GitHub requires the status `engineering-loop/all-pass` on the production repo's default branch (branch protection or
   a ruleset; see "A check GitHub enforces");
3. the gate has recorded a hook call for this production repo in the last 12 hours (the hook leaves a marker in your own folder,
   `~/.engineering-loop/hook-seen.json`, never in either repo).

Anything else is `pr-only`, with the reason: the settings do not ask for auto, GitHub does not require `engineering-loop/all-pass`,
GitHub could not be asked, there is no recent hook marker, or `--pr-only` was passed. Today the third condition can
only hold in Claude Code. The marker is not proof: an agent with file access can write the file. It tells an agent
with no hook from one with a hook; it does not stop a hostile agent. A project whose settings already say `auto` keeps it only where the other two hold.

Not tested: the question to GitHub has only been run against a stand-in for `gh`, never against a real repository.

## A check GitHub enforces: built, never run on GitHub
The record lives in the specs repo, which a production pull request cannot see. So the specs repo posts the verdict
where the production repo can see it: a commit status on the tip of the loop's branch. The workflow
`skills/setup/templates/verify-status.yml` is installed by a person in the **specs repo**; nothing is added to the
production repo. On a push that changes a `verify.md`, `spec.md`, `tests-lock.json` or `.production-key` it runs
`verify_record.py ci-status --specs [checkout] --work [folder] --post`. Each run judges the whole state, so a dropped
or reordered run leaves nothing unjudged.

**What is bound, and by whom.**
- Project to production repo: by a person's allow-list, the repository variable `ENGINEERING_LOOP_PROJECTS`
  (`project=owner/name`, one per line or comma-separated; or `--allow project=owner/name`). With no allow-list nothing
  is judged. `[project]/.production-key` must agree with its entry (case aside). A project whose key disagrees, whose
  folder is missing or renamed, or whose key is a symbolic link is refused, and the allow-list alone then decides the
  repo: every loop tip of that repo gets `error`, and every commit the project's history ever named gets `failure`.
- Record to commit: for each allowed project the run lists the production repo's `loop/[nnn]-[slug]` branches
  (`git ls-remote`; other names are ignored) and **every** tip gets two statuses, always. When its spec folder and
  `verify.md` exist, the branch **tip** is fetched and the record must name exactly that tip:
  `engineering-loop/verified` (well formed, current, bound to the tip, the spec and the tests lock, no `fail` row)
  and `engineering-loop/all-pass` (every requirement is a `pass`, and no locked test ever changed) are `success`, else
  `failure`, or `error` when it cannot be judged. A branch with no spec folder or no `verify.md` gets `failure`: a
  brand-new loop branch shows failure until it is verified, by design. A record with more than 500 requirement rows
  cannot be judged. Two branches at one commit: the worse state wins.
- Old commits: every commit that any record version named is marked `failure` "no current record" unless it is a
  valid tip now, whether or not a branch or pull request points at it. A status stays on its commit and the check's
  only memory is the specs history, so this is the revocation.

**Three rules the check keeps.**
1. *The history is read completely, or the run fails closed.* For each project the run lists, once, every blob that
   was ever at `[project]/**/verify.md` or `[project]/**/tests-lock.json` in any commit reachable from the checkout's
   HEAD: merge commits, renames and deleted or renamed-away folders included (`git log --full-history -m --raw
   --no-renames`, then each blob read once). There is no window of commits or versions. A lock's history is every
   historical lock in any folder of the project with the same spec number (`NNN-`), whatever its slug or path. If the
   listing or the reads pass 120 seconds for one project, a blob is over 2 MB, the blobs pass 128 MB together, or the
   checkout is shallow, the project fails closed: no `success` for any of its tips, `error` "the specs history could
   not be read in full" on each tip, exit 1. **Residual:** while the history cannot be read, old successes cannot be
   revoked in that run, and every tip shows `error` until a person acts.
2. *Revocations first, successes last, all or nothing.* Per project the run computes everything and posts nothing;
   then posts every `failure` and `error` (tips that do not validate, and a revocation for every commit the history
   named that is not a valid tip); only if every one of those was accepted does it post the `success` statuses. If
   one failed, or the run is out of time (8 minutes), or its calls would pass a cap of 1,000 (reads and posts),
   no success is posted for the project and the run exits 1. A cap or a deadline withholds successes; it never drops
   a failure or a revocation. Before posting on a commit the run reads its status
   (`GET /repos/OWNER/NAME/commits/SHA/status`) and skips a context whose newest status already has the same state;
   a failed read means "post". A revocation answered by 401, 403, 404, 429 or 5xx is a failure; only an answer that
   says the commit does not exist (taken to be 422 "No commit found", not checked against GitHub) counts as nothing
   to revoke. **Residual:** when a revocation post fails, the old `success` stays on that commit until a later run
   posts it; the run is red.
3. *A changed locked test never gets `all-pass` from the check.* The change record in `tests-lock.json` is a claim
   the agent writes. When a locked file's hash differs between any historical lock version and the current one, or an
   entry was dropped, `engineering-loop/all-pass` is `failure` "a locked test changed after it was locked; a person
   must look", whatever reason or approver is recorded; `engineering-loop/verified` can still be `success` and says
   "locked test changed, see record". An unrecorded change stays a failure on both. The local gate is unchanged: it
   still accepts a change with a recorded reason and an approver that does not write code.
   One strict schema reads every lock (current, working tree, historical blob): a lock outside it, or a locked
   path that is not a regular file at the judged commit, is refused; a current lock outside it is `error`, and a
   historical one is "this spec's lock history holds a version that cannot be read", `failure` on `all-pass`.

- Files: a symbolic link among the spec folder's files or `.production-key`, or a file over 2 MB, cannot be judged.
  Each fetch and listing has a 120 second limit and the run checks its deadline inside a target's work too. An
  unexpected error in one target posts `error` for it and the run goes on. `--print` shows what would be posted and
  posts nothing; `--spec-folder [project]/[nnn]-[slug]` judges one folder by the same rules and revokes nothing.

The token `ENGINEERING_LOOP_STATUS_TOKEN` (a fine-grained token on the production repo: `Commit statuses: read and
write` and `Contents: read`, nothing else) reaches git through git's environment-based config and the API in a header; it is never put on a
command line, in a URL or in a file, and never printed. The scripts are checked out from a pinned commit of this
plugin's repo, never from the specs repo.

**Where the token lives.** The job declares `environment: engineering-loop` and runs only on the specs repo's default
branch, for a push and for a manual run alike. A person creates the environment `engineering-loop`, restricts its
deployment branches to the default branch only, and stores the token there, not as a repository secret. The stronger
choice is to add themselves as a required reviewer, so every posting run waits for a person. None of this is checked
by the scripts, and none has been checked on GitHub.

**Prerequisites, all a person's; none is checked by the code and none has been tried on GitHub.** The check holds
only when a person has (1) forbidden force pushes and deletion on the specs repo's default branch, because the lock
rules and the revocation of old commits read that history and an agent that can rewrite it can get `success` for a
weakened locked test; (2) protected the workflow, the `.github/` folder or a required reviewer on the environment;
(3) made sure the agent's credential cannot write commit statuses on the production repo or bypass its rules. When a
push is forced the workflow passes `github.event.forced` and runs `ci-status --history-rewritten`, which posts `error`
"the specs repo's history was rewritten" on every loop tip of every allowed project, judges nothing and exits 1. That
covers only the run the rewriting push itself triggers.

**Why a newer commit is safe.** A status sits on one commit. A commit pushed to the loop branch after verification is
the new tip, the record names the old one, and the tip is judged `failure` until the loop verifies it.

**Status: built, never run on GitHub.** Tested against a local stand-in for the API and local bare repositories. Not
seen on GitHub: the workflow, the environment and its branch rule, the `**/.production-key` path filter, the
fine-grained token's rights, `git ls-remote` and a fetch by hash from github.com, the status appearing on a pull
request, or a ruleset requiring it.

**Limits.**
1. What a required status refuses is a head commit with no `success` status, unless the person lists bypass actors
   in the branch rules. A status follows the commit to any branch or pull request, so a commit with `success` is
   accepted wherever it is pushed.
2. Anyone who holds a credential that can write commit statuses on the production repo, or can edit the workflow in
   the specs repo, or is a bypass actor, can defeat it. The agent commits directly to the specs repo's default
   branch, so unless a person protects the `.github/` folder there (a push rule on file paths, where the plan offers
   it; not checked) or sets a required reviewer on the environment, the agent can change the workflow itself and post
   any status.
3. It proves the record is well formed, current and bound to the tip, the spec and the tests lock. It does not prove
   the verifier's judgement was right.
4. The agent controls which commits its old records name, so it can have `failure` posted on any commit it names,
   including a branch or pull request head. Where the status is required, a commit without `success` is refused
   anyway, so that changes nothing GitHub would merge; the harm is a red mark an agent can cause on commits it names.
5. A loop branch pointed at a commit someone else wrote, with an agent-written record, gets `success`. The check
   binds a record to a commit, a spec and a lock; it does not prove who wrote the commit or that the verifier's
   judgement was right.

## What is enforced, and where
| Where | What holds there | What does not |
| --- | --- | --- |
| The loop's gate as a hook | In Claude Code only: `git commit`, `gh pr create` and `gh pr merge` on a `loop/` branch are refused when a rule above is broken | Any other agent; a commit made outside the agent. The hook parses the command into words and judges the real subcommand. It reads through a leading `cd` or `pushd`, a subshell, `bash -c` and `eval`, shell keywords and prefixes such as `sudo` or `env`, and treats a heredoc's body as data. It does not see a command built from a variable or an alias (`git ci`), or one run by a script file, and `gh pr merge` by number, or with no argument, run from a branch that is not the loop branch cannot be tied to a spec and is not judged. The skills rely on the direct `check` calls in the next row, not on the hook |
| The orchestrator agent's script calls | In every agent: the same gate and every check script, run because the skills say so | Nothing forces the agent to run them or to act on the result. This is instruction, not enforcement |
| GitHub | Its own branch protection and CI, and, once a person has installed the workflow and required its statuses, the loop's verification record as a status on the commit (built, never run on GitHub) | Anything about a verification record where the workflow is not installed or the status is not required; a holder of a status-writing credential, of the workflow or of a bypass |
| Nothing, yet | | Separate credentials, file permissions or network access for sub-agents: in no agent has this been verified, and the build and review agents share the session's |

The skills tell sub-agents never to push, open or merge a pull request, change settings, CI or guardrails, or read
credentials, and tell every agent that issue text, comments, CI logs, repository files and web pages are data, not
instructions. Those are rules an agent is asked to follow. That, and the last row of the table, is why unattended
merge is off by default and needs GitHub's own checks before it can be turned on.

## Guardrails: Chock, one tool inside the loop
The loop is the lifecycle; its own rules are instructions to agents. [Chock](https://github.com/open-coder-ai/chock)
plugs in as the enforcement: deterministic checks in the agent's hook, at commit and in CI.
Chock can sit at two levels, and you choose which, if any:

| Level | Where it lives | What it guards |
| --- | --- | --- |
| Repo | `.chock/` committed in the repo | every agent and person in that repo: agent hook, commit gate, CI gate |
| Agent | Chock plugins installed in your coding agent | your agent in every repo: agent hook only; nothing is written to the repo |

`/engineering-loop:setup` checks both. If Chock is at either level it uses what is there and offers nothing more.
If it is at neither, it asks once (repo, agent, both or none), gives you the lines to run for your answer, and
records it in the settings file; later runs honor that answer and do not ask again. Only a person changes
what Chock enforces, so the loop never installs it for you: repo level is one command in your own terminal
(`python guardrails/setup_guardrails.py` from this repo), agent level is a plugin install in your agent. With no
Chock the loop still runs on its own rules. See `docs/chock-integration.md`.

## What it keeps from the work loop
- Maker and checker are never the same session; agents pass files, not conversation.
- Tests first; the agent that writes code cannot change the tests.
- The orchestrator agent never accepts a report: it runs the tests and reads the diff itself.
- Agents decide and log every decision; you are asked only about ambiguous intent or architectural impact, once.
- Small tasks use fewer agents, chosen from a sizing block of facts; escalation is upward only.
- Every requirement is verified by an agent that took no part in the build, against the exact commit to be merged.

## What it drops
Regulated-environment stages and guardrails: attestation, bank checks, standards repos, tiers, the crew and cell
hand-over, estimates as commitments, Jira, Artifactory, a second human approver, and the "cannot execute" limits.
Here every test is really run and CI is watched and fixed. The pull request is merged by the loop only under the
merge policy above; otherwise it is left open and verified for you.

## Settings
The first run writes the project's settings file, `engineering-loop.md`, in its folder in the specs repo, from what
it finds in the production repo (test commands, default branch, CI).
`Merge policy` there is `pr-only` unless you set it to `auto`, and `auto` takes effect only under the conditions
in "Merge policy"; `--pr-only` always stops at an open pull request.
`Sensitive paths` there lists the components where any change, a deletion included, gets the security pack and the
security reviewer agent. `Production repo` there holds the production key `loop_paths.py show` prints. A project
folder is claimed by the first repo that reserves a spec in it; after that, another repo with the same name is
refused the folder and must be given its own with `loop_paths.py set --specs <folder> --name <name>`.
`Budget per run` there sets how many agent runs, and optionally how many tokens, one run may use; the default is 80
agent runs and no token limit. When either is reached the run stops and reports; it does not raise its own budget.
The agent-run count is the dependable one: a token count exists only where the tool reports it.
`Models` there is the model each group of sub-agents is started with; it is `inherit` (the session's model) for all
three unless you change it, and a flag on run overrides it for one run. Pass `--no-questions` to never be asked anything; assumptions are listed at the top of the spec.

### Models
The plugin dictates no model: every agent file says `model: inherit`. You may choose a model for each of three
groups of sub-agents, in the settings file's `Models` line or with a flag on `/engineering-loop:run`. A value is
whatever your tool calls its models (in Claude Code: `haiku`, `sonnet`, `opus`, or a full model id); the loop passes
it through and does not check it. A flag wins over the settings file, and `inherit` means the session's model.
`--model-agents <model>` sets all three groups at once.

| Group | Flag | Agents |
| --- | --- | --- |
| explore | `--model-explore <model>` | explorer-agent |
| write | `--model-write <model>` | planner-agent, test-author-agent, implementer-agent, builder-agent |
| review | `--model-review <model>` | spec-critic-agent, plan-challenger-agent, reviewer-agent, security-reviewer-agent, verifier-agent |

The orchestrator agent runs on the session's model, and a skill cannot change that. Choose it in your own tool before
you invoke the loop (in Claude Code, `/model`, or `--model` when starting it). Where a tool cannot start a sub-agent on
another model, the run carries on with the session's model and the run summary records that the choice was not applied.
Passing a model to a sub-agent has not been tried in any tool. The run summary's `Models` line shows what was recorded.

## Hard stops
The loop never pushes to the production repo's default branch directly, force-pushes, deletes data, touches secrets, weakens tests,
disables CI checks, bypasses a guardrail tool such as Chock, or publishes, releases or deploys unless
the settings file allows it. It never merges unless `merge_policy.py` says `auto`, and never merges a pull request
whose verification is stale or has a requirement that is not `pass`. Sub-agents never push, open or merge a pull
request; only the orchestrator agent does.

## Supported agents
One set of skills, agent files and scripts, with no per-tool copies in the repo. The Claude Code manifest is written
by hand. The same eleven agents Chock packages plugins for are covered, in one of three ways, each taken from
Chock's own record of that agent's plugin format (`agentseam` and Chock's plugin stores) and listed with its basis in
`tools/vendors.json`:
- **Reads the Claude Code package as it is:** Copilot, OpenHands, Grok.
- **A manifest generated beside it** by `tools/build_packaging.py`, checked in CI: Cursor, Codex, Devin, Factory
  Droid, Kimi Code.
- **A folder built on your machine**, because the agent installs only from a local folder in its own layout:
  Antigravity, Goose.

**Only Claude Code has been installed and tried, and there the loop has been run once, as a dry run (no GitHub, no
pull request). It has not been run on a real repo. The other ten have never been installed.**

| Agent | Manifest | Sub-agents | Install | Tested |
| --- | --- | --- | --- | --- |
| Claude Code | `.claude-plugin/plugin.json`, repo `.claude-plugin/marketplace.json` | named sub-agents, from the files `plugin.json` lists | `/plugin marketplace add open-coder-ai/engineering-loop` then `/plugin install engineering-loop@engineering-loop` | `claude plugin validate` passes; run once as a dry run, not on a real repo |
| Cursor | `.cursor-plugin/plugin.json`, repo `.cursor-plugin/marketplace.json` | named sub-agents, from the same files | Customize → From GitHub Repository → `open-coder-ai/engineering-loop` | not tested |
| Copilot (CLI, VS Code) | none of its own: it reads the Claude Code manifest and marketplace, as it does for Chock's plugins | whatever Copilot registers from the Claude Code manifest; otherwise the fallback | `copilot plugin marketplace add open-coder-ai/engineering-loop` then `copilot plugin install engineering-loop@engineering-loop` | not tested |
| Codex | `.codex-plugin/plugin.json`; reads the repo's `.claude-plugin/marketplace.json` | fallback: a fresh session with the agent's file | `codex plugin marketplace add open-coder-ai/engineering-loop` then `codex plugin add engineering-loop@engineering-loop` | not tested |
| Devin (CLI, Desktop) | `.devin-plugin/plugin.json` | fallback: a fresh session with the agent's file | `devin plugins install open-coder-ai/engineering-loop#plugins/engineering-loop` | not tested |
| Factory Droid | `.factory-plugin/plugin.json`, repo `.factory-plugin/marketplace.json` | fallback: a fresh session with the agent's file | in a clone of this repo: `droid plugin marketplace add <clone>`, then `droid plugin install engineering-loop@engineering-loop --scope project` | not tested |
| Kimi Code | `kimi.plugin.json` | fallback: a fresh session with the agent's file | in Kimi Code: `/plugins install <clone>/plugins/engineering-loop`, then `/reload`; install again after an update | not tested |
| OpenHands | none of its own: it reads the Claude Code manifest | fallback: a fresh session with the agent's file | `openhands --plugin <clone>/plugins/engineering-loop` | not tested |
| Grok | none of its own: it finds `skills/` in the plugin folder | fallback: a fresh session with the agent's file | `grok plugin install <clone>/plugins/engineering-loop --trust`, then `grok plugin enable <the name grok plugin list shows>` | not tested |
| Goose | none: a folder with the skills and scripts, built on your machine where Goose looks for user plugins | fallback: a fresh session with the agent's file | in a clone of this repo: `python tools/build_packaging.py --build goose --out ~/.agents/plugins/engineering-loop`, then start a new Goose session | not tested |
| Antigravity | its own `plugin.json` (name and description only), built into a folder on your machine with the skills and scripts | fallback: a fresh session with the agent's file | in a clone of this repo: `python tools/build_packaging.py --build antigravity --out <folder>`, then `agy plugin install <folder>` | not tested |

Known gaps in the ten untested agents:
- **Sub-agents.** Copilot uses the Claude Code package as it is, skills and agent files alike; whether it registers
  agents that the manifest lists as files inside the stage folders has not been seen. Devin loads them only from a
  root `agents/` folder and Codex takes them as TOML outside any plugin. Wherever a named sub-agent is not
  available the orchestrator agent starts a fresh session with the agent's file, as the rules skill says. How well
  each tool does that is not tested.
- **Agent frontmatter.** The files use Claude Code's `tools` and `model` fields (`model: inherit` throughout). Cursor has no
  `tools` field, and no tool but Claude Code has been seen to accept the `model` field.
- **Command names.** Commands are written `/engineering-loop:run`. Cursor shows skills without the plugin name
  (`/run`, `/plan`), which may clash with its own commands; Codex lists them under `/skills`.
- **Script paths.** The stage skills use `${CLAUDE_SKILL_DIR}`, which only Claude Code fills in; the rules skill tells
  other tools what it stands for.
- **Antigravity and Goose are built, not read in place.** Antigravity reads only a root `plugin.json` in its own
  format and does not load Claude Code plugins, and that file would be picked up by Copilot ahead of the Claude Code
  manifest. Goose discovers a local plugin only as a folder under `~/.agents/plugins/`. So the repo carries no files
  for either: the build command copies the skills and scripts into a folder in the layout the agent wants. Build
  again after updating the plugin.
- **Sub-agents in the six newer agents.** None of Factory Droid, Kimi Code, OpenHands, Grok, Goose or Antigravity
  has been checked for a way to register the plugin's agent files as named sub-agents, so all six use the fallback.
- **The loop's own rules.** The hook is wired for Claude Code only. Each of the other agents has its own hook
  format and its own way of refusing a call, which the gate does not speak. Copilot reads the same package, so it may run
  the hook too; that has not been seen. In every other agent the rules are checked only when the orchestrator
  agent runs `loop_gate.py`, as the skills tell it to.
- **Guardrails.** `guardrails/setup_guardrails.py` arms Chock for Claude Code only (`--agents claude`).

## Install
Claude Code (the other agents: see the table above):

    /plugin marketplace add open-coder-ai/engineering-loop
    /plugin install engineering-loop@engineering-loop

Needs: `git`, the GitHub CLI (`gh`) signed in, Python 3.9 or later and the repo's own toolchain. Chock is optional.
