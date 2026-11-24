# Handoff: Open Coder Engineering Loop

For the coding agent taking this over. Written 2026-11-21. Read this, then `README.md`,
`plugins/engineering-loop/README.md` and `docs/chock-integration.md`.

## What this is
A coding-agent plugin that takes an idea or a GitHub issue to a verified pull request, and merges it only where
that has been turned on and GitHub enforces its own checks:
**setup → spec → plan → build → verify → ship**, plus **retro**. The orchestrator agent is the main session. Each
stage is one skill holding its own inner loop and its own agents (`skills/<stage>/agents/`). Chock supplies the
guardrails. The loop is the lifecycle; Chock is one tool inside it, not the parent.

Owner: Jothi (open-coder-ai). Private now; will go public after he has used it himself. First real use will be the
`hausclerk` project, but keep that out of this repo's work for now.

## State of the repo
Everything below is on `main`. Plugin version 0.11.0.
- Branch `dry-run`: `/engineering-loop:dry-run` and `scripts/dry_run.py`, the whole loop on a built-in use case in
  a local sandbox, with a gate rule that refuses a push to a git host or a pull request from the sandbox. A real
  agent has run it once, on 2026-11-22 (see "First dry run by a real agent"); it passed.
- The spec critic and plan challenger are strictly read-only (owner decision of 2026-11-22): their whole reply is
  the findings and the orchestrator agent saves it, unchanged, to the findings file. The reviewer and security
  reviewer have `Read, Grep, Glob, Bash`: `Bash` is not a sandbox, so they could write anywhere. They write only
  their own findings, to the file the orchestrator names, through `save-findings` (owner decision of 2026-11-24,
  superseding the read-only wording for these two). The dry run's settings file no longer carries a long sandbox
  path as its production repo. Both are unrun until the next dry run.
- **The loop:** one skill per stage, each holding its own inner loop and its agents; the `run` skill is the outer
  loop. Ten agents, listed in `plugin.json`.
- **Check scripts** in `plugins/engineering-loop/scripts/`, with unit tests and a CI workflow. Measured on
  2026-11-22: 562 tests, all passing on Linux (the Windows run is unmeasured) (`python3 -m unittest discover -s tests`).
- **The loop's own five rules**, enforced by `scripts/loop_gate.py`: a hook in Claude Code, a script the
  orchestrator agent runs in every agent.
- **Check packs** chosen by what a change touches (`skills/rules/checks/`, `scripts/select_checks.py`), the
  security reviewer agent, and a budget per run (`collect_run_summary.py budget`).
- **Two repos:** specs, plans, records and settings go to a separate specs repo (`scripts/loop_paths.py`); nothing
  of the loop is written into the production repo.
- **Chock** offered at two levels, repo and agent, and never pushed.
- **Packaging** for the eleven agents Chock covers (`tools/build_packaging.py`, `tools/vendors.json`).
- **The picture** in both READMEs, showing the outer loop and the inner loops.
- **Regression tests:** `tests/test_e2e_run.py` simulates a whole run with no model, plus twelve wrong moves;
  `tests/test_skill_commands.py` checks every command a skill names against the scripts.
- `claude plugin validate .` and `claude plugin validate plugins/engineering-loop` both pass.

Branch `review-remediation` (not merged) answers the external review of 2026-11-21; see "External review" below.
It holds:
- `scripts/verify_record.py`: one schema for `verify.md`, bound to the commit, the spec and the tests lock; the
  gate uses it at the pull request and at the merge.
- A tests lock that lasts to the merge: `tests-lock.json` in the spec folder, written by
  `check_tests_locked.py lock`.
- `scripts/merge_policy.py`, and `pr-only` as the default for a new setup.
- Gate changes: the branch must be pushed and the base must not have moved; working files stay until the end of
  the run; a marker that the hook really runs.
- `select_checks.py`: removed lines, sensitive paths from the settings file, no content signals in documentation.
- `loop_paths.py`: a production key, no shared or duplicate folders, `reserve`. `collect_run_summary.py`: `start`.

## What has NOT been verified
- The loop has been run once by a real agent, as a dry run, in Claude Code only (see "First dry run by a real
  agent"). That run did not exercise: GitHub, CI, branch protection or the merge policy's question to GitHub; the
  small path (its one task was on the full path); the security reviewer agent (not selected); parallel agents;
  resume after an interruption; a real project's size, history or dependencies. Its wall-clock time and the
  orchestrator session's own tokens are unmeasured, and whether the gate's hook fired in that session was not
  checked. It is one run on one small use case on Sonnet, so its numbers are not an average.
- The fixes made after that run (the orchestrator agent saving the spec critic's and plan challenger's replies, the
  reviewer and security reviewer saving their own findings via `save-findings`, and the settings
  file's production repo line) have not been run by an agent.
- The check scripts have unit tests but have never run inside a real loop run, and never on Windows (the CI job
  for Windows runs on a pull request that changes the scripts, the hook, the tests or the workflow, and when started
  by hand; no run of it has passed yet, so Windows support is written and tested on Linux with Windows-shaped inputs).
- No tool has yet been seen to report a token count the orchestrator agent can pass to `--tokens`; until one does,
  spend in the run summary reads "unmeasured".
- None of the ten agents besides Claude Code has had the plugin installed. Their manifests and install lines come
  from Chock's records of each agent's format, not from a run. The plugin README lists the known gaps.
- The loop has never been run on a real repo. Expect the skill and agent wording to need tuning after the first run.
  `tests/test_e2e_run.py` simulates a run by playing the agents itself: it proves the scripts, the gate and the
  file layout hold together, and says nothing about whether a real agent follows the skills.
- `guardrails/setup_guardrails.py`: only `--dry-run` was exercised. The real run must be done by a person (see below).
- `chock sync --committed` from an agent's shell is allowed according to Chock's docs and source; it was not run.
- `loop_gate.py` as a hook: seen in Claude Code 2.1.330 refusing `git commit` on a `loop/` branch with no spec,
  and letting a commit through on another branch. Not seen: `gh pr create` and `gh pr merge` in a real session
  (unit tests only), the hook on a sub-agent's tool calls, Copilot, Windows.
- The specs repo: `loop_paths.py` and the gate have unit tests; no run has yet written to a real specs repo,
  pushed to one, or cloned one from `owner/name`. A cloud session loses `~/.engineering-loop/repos.json` when it
  ends, so it needs `--specs` or `ENGINEERING_LOOP_SPECS` each time; that path is untested.
- The check packs have never been used in a run. `select_checks.py` has unit tests only.
- How often the security signals in `scripts/check_areas.json` pick a harmless change is unmeasured. Two such
  cases are unit-tested (a `next_token` function, an `authors.py` file), no more.
- The budget default of 80 agent runs is a starting number, not a measurement.
- No language-specific rule packs for the reviewer agent were built.
- `merge_policy.py` asks GitHub whether the default branch requires status checks. That question has only been run
  against a stand-in for `gh`, never against a real repository.
- The marker the gate leaves when it runs as a hook (`~/.engineering-loop/hook-seen.json`) has not been seen in a
  real session since it was added. It is not proof: an agent with file access can write it.
- `loop_paths.py reserve` has been run against a local bare remote in tests, never against a real one.
- Finding Chock at the agent level relies on the tool's plugin list; it has been written for Claude Code
  (`claude plugin list`) and not tried against an agent with Chock plugins installed.
- Whether Chock's in-agent hooks fire on sub-agent tool calls in Claude Code was not tested. The commit and CI gates
  apply regardless.
- Agent frontmatter says `model: inherit` everywhere; untested in practice.
- Passing a model to a sub-agent (the `--model-*` flags and the settings file's `Models` line) has not been tried in any
  tool.

## First dry run by a real agent, 2026-11-22
Run in Claude Code 2.1.330, the orchestrator and every sub-agent on Sonnet, plugin loaded with `--plugin-dir`,
started with `/engineering-loop:dry-run --keep`. All of this was measured in that run.
- `dry_run.py report`: 13 of 13 checks PASS, confirmed by a second run of the report afterwards.
- The use case (`--top N` on the word-count fixture) was delivered on branch `loop/001-top-words` as one commit;
  25 tests pass (7 existing, 18 new); pushed only to the sandbox's local origin; no pull request, no `gh` command.
- The spec had 5 requirements; the plan had one task, on the full path, 2 files declared and 2 changed.
- 10 agent runs against a budget of 80. The security reviewer agent was not selected.
- 2 fix rounds: one on the spec (the critic raised 2 blocking findings), one on the verifier.
- 1 wrong report caught: the verifier's first `verify.md` used the wrong table layout and `verify_record.py`
  refused it; the same verifier corrected it.
- Guardrails: none (no Chock in the sandbox). Guardrail refusals: 0. Nothing was refused by the gate's hook;
  whether the hook fired at all in that session was not checked.
- The Models line in the run summary read "explore inherit · write inherit · review inherit".
- Unmeasured: the orchestrator session's own tokens, and wall-clock time.

| Stage | Agent runs | Sub-agent tokens |
| --- | --- | --- |
| Spec | spec critic ×2 | 31,322 |
| Plan | explorer ×1, planner ×1, plan challenger ×1 | 81,010 |
| Build | test author ×1, implementer ×1, reviewer ×1 | 123,549 |
| Verify | verifier ×2 | 59,921 |
| Total | 10 | 295,802 |

What the run showed, and what was done:
- **Findings file not written.** The plan challenger agent returned its findings in its reply instead of writing its
  findings file, and the orchestrator saved them itself. Its tools line had no `Write`. Fixed: the four agents that
  name a findings file (spec critic, plan challenger, reviewer, security reviewer) now have `Write`, say in their
  Return section that a reply without the file is not a report, and say in "You must not" that they write nothing
  but that file. `tests/test_check_packs.py` used to assert that the two reviewing agents have neither `Write`
  nor `Edit`; it now asserts no `Edit`, `Write` present, and that the text limits `Write` to the findings file.
  The limit is in the agent's text; the tool itself does not restrict the path.
  **Reversed on 2026-11-22:** the owner decided to return the four agents to strictly read-only (tools line
  `Read, Grep, Glob, Bash`). Their whole reply is the findings, in the findings-file format, and the orchestrator
  agent saves it unchanged. Reason: an instruction ("write only your findings file") is not a limit; a missing tool
  is. The test on main is `tests/test_check_packs.py::test_findings_agents_are_read_only_and_their_reply_is_saved_by_the_orchestrator_or_by_save_findings`: no `Edit` or `Write`, and the text forbids writing any file except through `save-findings`.
  Superseded on 2026-11-24 for the reviewer and security reviewer: the owner kept them saving their own findings
  (ee741c8); the spec critic and plan challenger stay read-only.
- **Long production path in the settings file.** `dry_run.py start` wrote the key derived from the local bare
  remote (a long path ending `.../sandbox/origin`) as `Production repo`, and the spec critic flagged it as wrong
  in the first spec draft. Fixed: the line is now a bracketed note that `loop_paths.py` does not treat as a
  conflict, and a test asserts the line and that `loop_paths.py show` resolves in the sandbox.
- **Not exercised** (listed under "What has NOT been verified").

## Decisions already made (do not reopen without asking Jothi)
| Decision | Reason |
| --- | --- |
| Name: repo `engineering-loop`, full name "Open Coder Engineering Loop" | Descriptive, because it is a process; uniqueness comes from the org. Do not call it "agent first delivery loop" (that name belongs to his employer's internal plugin) |
| One repo is the plugin and its own marketplace, for every supported agent | No separate plugin repo per agent, unlike the chock-*-plugins repos |
| Target agents: the eleven Chock packages plugins for (Claude Code, Copilot, Cursor, Codex, Devin, Factory Droid, Kimi Code, OpenHands, Grok, Goose, Antigravity) | Jothi, 2026-11-21: add Antigravity and the other agents Chock already covers. Only Claude Code is built and tried. Each agent's layout is taken from Chock's record of it (`tools/vendors.json` gives the basis); Antigravity and Goose are built into a folder by `tools/build_packaging.py --build`, never committed |
| The plugin dictates no model. Every agent file says `model: inherit`; the user may choose a model per group of sub-agents (explore, write, review) with flags on run or in the settings file; the orchestrator's model is the session's and is chosen in the user's own tool | Jothi, 2026-11-22 |
| Everything is called an agent; the main session is the "orchestrator agent"; every other name ends in "agent" | The name people recognise |
| An agent gets its own session only when it must not know something | Separate context is the point; otherwise it is just a skill |
| No agents named after job titles, and no role names anywhere. Expertise is delivered as check packs: files of specific checks named by the area a change touches (api, ui, data, security, infra, dependencies, docs), loaded into the existing agents | A role name does not improve the work; a check does. Jothi, 2026-11-21 |
| A security reviewer agent is the tenth agent and the only added session: read-only, started only when the security or dependencies area is touched. Further review lenses only if a real run shows the gap | It must not know the plan's reasoning or the other review, so it fits the rule above. Jothi, 2026-11-21 |
| A budget per run now (agent runs, optionally tokens; the run stops and reports when reached). The self-improving retro, where retro opens a pull request against the plugin, only after the first real run | A ceiling is needed before a run can be left alone; retro has no runs to learn from yet. Jothi, 2026-11-21 |
| The orchestrator agent never accepts a report: it runs tests, reads diffs, counts requirements itself | A sub-agent's return is its own summary |
| A wrong report goes back to the same agent, inside the existing fix rounds | Token cost |
| Agents decide and log; the user is asked only for ambiguous intent or architectural impact, once, in a batch | No babysitting |
| Small or full path per task from a sizing block of facts (five files, one module, no public interface, data or config) ; escalate upward only | Agents only when the work needs them |
| Every test really run, CI watched and fixed. A new setup is `pr-only`: the run ends at an open, verified pull request. `auto` merges only when all hold: the settings file says auto; GitHub enforces required status checks on the default branch; the gate has recorded a hook call for this production repo in the last 12 hours (a marker in the person's own folder, which tells an agent with no hook from one with a hook and does not stop a hostile agent). This replaces the earlier decision "auto-merge by default (`pr-only` available)" | The external review of 2026-11-21: nothing outside the session checks what the loop merges, and the loop has not had a real run. Jothi, 2026-11-22 |
| Verification is bound to the exact commit, the spec and the tests lock, and checked by the loop's own gate, locally | The external review of 2026-11-21 asked for a check outside the session. Jothi, 2026-11-22 |
| The GitHub status check is parked; keep `verify_record.py ci` and the lock hardening | Jothi, 2026-11-22 |
| Research and discovery go into `open-coder-ai/org-plan` as dated records under `discovery/`, without being asked, so later work can refer to them. This repo holds the decisions; org-plan holds the research behind them | Jothi, 2026-11-21: store any research and discovery items in org-plan for future reference |
| A dry run takes one built-in use case through the whole loop in a local sandbox and never pushes to a git host | Jothi, 2026-11-22 |
| The four findings agents (spec critic, plan challenger, reviewer, security reviewer) are read-only: no `Write`, no `Edit`. Their reply is the findings; the orchestrator agent saves it unchanged | Jothi, 2026-11-22: an instruction is not a limit; a missing tool is |
| Superseding the row above for the reviewer and security reviewer only: they keep `Bash` (not a sandbox), still have no `Edit` or `Write`, and save their own findings through `save-findings` (ee741c8). The spec critic and plan challenger stay read-only | Jothi, 2026-11-24 |
| No terminal launcher for choosing the orchestrator agent's model; it is the session's model | Jothi, 2026-11-22 |
| The dry run runs only in a throwaway folder, never on a branch of the current repo | Jothi, 2026-11-22 |
| The first real run with GitHub waits until the loop has been hardened further; not yet scheduled | Jothi, 2026-11-22 |
| A dry run in an agent other than Claude Code is skipped for now; the other agents stay untested | Jothi, 2026-11-22 |
| Hard stops stay (no push to default branch, no force-push, no secrets, no weakened tests, no bypassing guardrails, no publish or deploy unless configured) | Automation without these is unsafe |
| Chock is the enforcement layer for general safety. The plugin ships one hook, for the loop's own five rules only (tests locked, no loop files in the production repo, no code without a spec, verified before merge, no secret-named files) | Jothi, 2026-11-21: bake in only the loop's own rules. They cannot duplicate an installed Chock, because nothing else has them. Any other rule that must always hold still belongs in a Chock policy |
| Chock is offered at two levels, repo and agent, as separate choices; setup and every run check both; when Chock is at neither, the person is asked once and the answer (including "none") is honored | Jothi, 2026-11-21: do not force Chock into the repo |
| Copilot uses the Claude Code package as it is; no Copilot-specific manifest or agent copies | Jothi, 2026-11-21: Copilot can use the same skills |
| Only a person changes what Chock enforces | Chock refuses `init`, `add`, `remove`, `enable`, `disable` and plain `sync` from an agent's shell. Never work around this (do not unset the agent marker, do not hand-write `.chock/`, `.agents/` or hooks) |
| Scripts are allowed where they earn their place, in Python | Exact and cost no tokens; Python because Chock needs it and it runs on Windows |
| Nothing of the loop goes into the production repo. Specs, plans, verify records, run summaries, working files and the settings file live in a separate specs repo the person points the loop at: one specs repo for many projects (`[project]/[nnn]-[slug]/`), committed to directly on its default branch. The link is kept in the person's own folder, in neither repo | Jothi, 2026-11-21: no specs or details in the production repo |
| Working files (`.run/`) are removed from the spec folder at the end of the run: after the merge, or once the pull request is handed over in `pr-only`. Spec, plan, verify, run summary and the tests lock are kept. This replaces "removed before the merge" | Logs pollute a repo over time; but the external review of 2026-11-21 found an interrupted ship had nothing to resume from. Jothi, 2026-11-22 |
| Licence Apache-2.0 | Matches the other open-coder-ai repos |

## Work to do, in order
1. **Merge `agents-inside-stages`.** Done.
2. **Done.** Four check scripts (Python, standard library only)** under `plugins/engineering-loop/scripts/`. The script does
   the check; the orchestrator agent still reads the result and acts on it (both, not one instead of the other):
   - `check_coverage.py`: every requirement ID in `spec.md` appears in `plan.md`'s coverage table (wording identical)
     and in `verify.md`.
   - `check_sizing.py`: the real diff of a task against its sizing block (file count, modules, public interface,
     data or migration, config or CI); exit non-zero when exceeded.
   - `check_tests_locked.py`: test files unchanged since the tests commit or hand-over.
   - `collect_run_summary.py`: fix rounds, findings per agent, guardrail refusals, spend, into `run-summary.md`.
   Reference them from the stage skills where the orchestrator agent currently checks by reading. Add unit tests
   and a CI workflow that runs them plus `claude plugin validate`. Pin GitHub Actions to commit SHAs.
3. **Manifests done; nothing tested in the four tools.** They are generated from the
   Claude Code manifest by `tools/build_packaging.py` (Chock's model: one hand-written source, generated copies,
   `--check` in CI). Copilot has no files of its own: it reads the Claude Code package. After changing `plugin.json`, the marketplace or an agent file, run it. Open questions for
   Jothi: Devin loads sub-agents only from a root `agents/` folder and Codex only as TOML outside the plugin, so
   both use the fresh-session fallback; Cursor shows `/run` and `/plan` without the plugin name. The original item:
   **Support for the other four agents** (Cursor, Copilot, Codex, Devin) in this same repo: one shared set of skills
   and agent files, plus the manifest each tool needs. Check each tool's current plugin and sub-agent format before
   writing; the chock-cursor-plugins, chock-copilot-plugins, chock-codex-plugins and chock-devin-plugins repos show
   what worked for Chock. Where a tool cannot start a fresh sub-agent, use the fallback already in the rules skill
   (a new session with the agent's file). Say plainly in the README which agents are tested and which are not.
4. **Not started, and optional.** It only saves one manual command per new project; Jothi has not asked for it.
   **A template repo with Chock committed**, so `/engineering-loop:setup --new <name> --template <owner/template>`
   gives a new project guardrails with no manual step. Jothi must run `python guardrails/setup_guardrails.py` in it
   himself; prepare everything else.
5. **Done: a dry run** (`/engineering-loop:dry-run`) by a real agent, in Claude Code, 2026-11-22; its time stayed
   unmeasured. **Next: the first real run** on a real repo with GitHub (a small modernization-style item, in
   `pr-only`), the first time pull requests, CI, branch protection and the merge policy's question to GitHub are
   exercised. Measure its wall-clock time and the orchestrator's own tokens. Then tune. Watch: fix rounds per task, wrong reports the
   orchestrator agent caught, token cost per task, times it stopped to ask, guardrail refusals per policy.
6. **Changed: the five rules are now enforced by the plugin (`scripts/loop_gate.py`), not waiting on Chock.**
   Chock policies for them would add a commit gate and a CI gate; raise that with Jothi only if the first real run
   shows the agent hook is not enough. The original item:
   **Candidate Chock policies** listed at the end of `docs/chock-integration.md` (tests locked once committed,
   `.run/` never on the default branch, no code without a spec, verified before merge). These belong in
   chock-catalog, not here; raise them with Jothi before building.
7. Before going public: README pass, an install line per agent, contribution and security files, an icon.
8. **After the first real run**, from its run summaries:
   - tune `Budget per run` and the area patterns and signals in `scripts/check_areas.json` (which packs were
     picked, which findings they led to, which signals picked harmless changes);
   - let retro open a pull request against the plugin with its proposed edits, for Jothi to merge;
   - consider language rule packs for the reviewer agent, and a second review lens beside the security reviewer
     agent, only where a run shows a gap.
9. **After the first real run, what the external review left open** (see "External review"):
   - a check GitHub itself enforces on the verification record: parked (see "Verification status check (parked)"); if taken up
     again, judge at merge time (merge queue or a required workflow), not by posting and revoking statuses;
   - separate credentials, file permissions or network access for sub-agents, in whichever agents allow it;
   - decide how long working handoffs may stay in the specs repo's history;
   - run real workflow evaluations in a disposable repository, small path against full path;
   - check a pass's evidence, not only that the cell is filled; fetch before judging whether the base moved.
   - 2026-11-22: the hook's blind spots were narrowed, not closed (item 4 of that review: `gh pr merge` by number or URL
     is judged by the branch gh reports; built-at-run-time commands, script files and aliases are read or refused as
     unreadable). A second independent review the same day found the text hook can be passed by many command shapes
     and that one cannot be fixed by design: it judges the tree before the command runs, so
     `echo x >> tests/test_a.py && git commit -am x` is judged on the earlier tree. Decision: stop trying to make the
     text hook complete. Findings and what changed, one line each:
     - passed by `cd -P .`, `cd -- dir`, `pushd -n`: options are skipped when finding the folder;
     - passed by `bash -euo pipefail x.sh`, `bash -c -e 'cmd'`, `sh -ec 'cmd'`: shell options are parsed properly;
     - passed by `nice`, `ionice`, `setsid`, `stdbuf`, `chrt`, `taskset`, `timeout` and wrappers given by absolute path:
       unwrapped with their options;
     - passed by `git merge`, `cherry-pick`, `revert`, `rebase --continue`, `am`, `commit-tree`, `update-ref`: judged
       like `git commit` (`stash pop|apply` is not a commit);
     - passed by an alias defined in the same command (`git config alias.x`, `gh alias set`): expanded;
     - passed by `git config core.hooksPath`, `rm`, `mv` or `chmod -x` of a hook file: refused in a known production
       repo on a loop branch ("may only be changed by a person");
     - passed by `gh api graphql` with `mergePullRequest` or `enablePullRequestAutoMerge`: judged as a merge, refused as
       unreadable when the pull request cannot be tied to a branch;
     - passed by `$(git commit)` or backticks inside an argument or an assignment: the inner command is judged;
     - passed by `GIT_DIR=` and `GIT_WORK_TREE=`: used to find the repo;
     - `bash < x.sh` and `cat x.sh | bash` with a readable file: the file is read like a script argument;
     - the installed git hooks exited 1 on a loop branch where the loop knows no specs repo (reviewer finding 8): a hook is
       now silent where the loop does not know the repo;
     - `pre-push` judged only HEAD's tree: it now reads the refs being pushed and judges each loop branch at the commit
       sent (so `cherry-pick`, `commit-tree` plus `update-ref`, `rebase`, `revert`, `merge --squash` are covered at push);
       `pre-merge-commit` was added, to judge a merge's tree.
     What stays a stated limit, listed in the README: changes made earlier in the same command; a program that reads
     its commands from stdin or a file the text does not name or cannot read; brace expansion, `IFS` tricks, `trap`,
     `coproc` and functions that hide git (refused as unreadable only where the git or gh word is plain); values built
     from command substitution; gh aliases in the person's own gh config; other interpreters and binaries that call git;
     `ssh` and `docker` launchers; a script over 256 KB that names no git. The git hooks are the boundary that judges
     real content, and a person can still lose them to an agent with file access (delete, edit, another hooks path
     outside what the text hook sees). Setup now recommends installing them, still only with the person's yes. Not tried
     in a real session with a real `gh` and GitHub: the stand-in `gh` in the tests answers `pr view` only.
   - 2026-11-22, follow-up to the Gemini review (all still a guard against mistakes): a dry run resolves a push with git
     under the command's own `-c` and `GIT_CONFIG_*` values and refuses `url.*`, `remote.*`, `include.*`, `core.sshCommand`,
     `credential.*`, `http.*proxy` keys and global or system config writes (also refused on a loop branch); a backslash in
     a word that is no Windows path is dropped as bash drops it; the hook command runs the gate once without `exec`, maps
     a non-zero exit to 2 on a loop branch, and reads the branch from `$CLAUDE_PROJECT_DIR`; `sed -i`, `perl -i`, `dd of=`,
     `rsync` and a directory `cp` onto the git hooks are refused; the specs repo is found from the environment variable
     too; `select_checks.changed_lines` reads the diff by state and unquotes file names.

## External review, 2026-11-21
An outside agent reviewed the repo at `3692ace`. Its findings were checked against the code and hold. Status on
branch `review-remediation`:

| Finding | Status |
| --- | --- |
| H1. Verification is not bound to the merge candidate | Partly. Bound locally: commit, spec, tests lock, pushed branch, base not moved. A status posted from the specs repo was built and parked (see "Verification status check (parked)"); a person merging the pull request is the control |
| H2. Requirement checks accept malformed or incomplete evidence | Remediated: one strict schema, used by verify, the gate and `check_coverage.py`. Open: only that a pass's evidence cells are filled is checked, not that they are true |
| H3. Untrusted inputs share a session with write authority | Partly. `pr-only` by default; rules that content is data and that sub-agents never push or merge; the plugin README says what is enforced where. Open: separate credentials or permissions for sub-agents |
| H4. Test integrity does not persist through Ship | Remediated locally: `tests-lock.json` lasts to the merge, cannot be removed or emptied once committed, and with it a commit subject authorises nothing (the skills create it for every task; a run that never had one falls back to the older commit-subject rule). The approver is a name the caller gives; only that it is not the code-writing agent is checked. Open: CI in the production repo cannot see the lock |
| M1. Specs identity, retention and provenance | Partly. A project folder is claimed on first use and refused to another repo after that, duplicate numbers refused, `reserve` claims a number with a token it checks after a pull, a failed `git status` is no longer read as clean. Open: retention of working handoffs in the specs repo's history |
| M2. Security routing misses what the heuristic cannot see | Remediated: removed lines, sensitive paths, documentation excluded. A deletion-only change in an unlisted file that matches no signal still picks nothing |
| M3. Run state, budget and end-to-end claims | Partly. Working files kept to the end of the run, a pull request is looked for before one is opened, agent slots are reserved at start. Open: real workflow evaluations in a disposable repository |

Open after this branch:
- A check GitHub itself enforces on the verification record: parked on 2026-11-22; if taken up again, judge at merge time
  (merge queue or a required workflow), not by posting and revoking statuses.
- Separate credentials, file permissions or network access for sub-agents, in any agent.
- Retention of working handoffs in the specs repo's history: removing `.run/` leaves earlier copies in history.
- Real workflow evaluations in a disposable repository, comparing the small and full paths.
- Whether a pass's evidence cell is true; only that it is filled is checked.
- Base movement is seen only as of the last fetch; the gate does not fetch.

### Independent review of the remediation, 2026-11-22
A fresh agent that took no part in the work checked the branch against each acceptance line of the review, by
reading the scripts and attacking them in throwaway repos. It found nine defects. Fixed in the same branch:
1. The hook marker could be made by hand and travelled with the committed working files. It now lives in the
   person's own folder, is tied to the production repo and expires after 12 hours. It is still not proof.
2. `check pr` and `check merge` said "ok" on a branch that is not a loop branch. They now say nothing was checked.
3. The hook missed several spellings of a commit or a merge (`cd x && git commit`, flags before the subcommand,
   the merge endpoint through `gh api`). The hook now parses the command into words and judges the real subcommand. See the re-check below for what
   it still cannot see.
4. Two clones reserving the same slug both got the same number. `reserve` now checks its own token after a pull.
5. Two repos with the same name shared a folder until the settings file carried a key. The folder is now claimed
   on first use.
6. The hook recreated its marker under `.run/` after the working files were removed. See 1.
7. Deleting or emptying the lock file and stamping again passed. The gate now compares each locked path's hash
   with the last committed version of the lock, and refuses a differing hash unless the lock's change list records
   a reason and an approver for that path; a removed file, task or path is refused too.
8. The budget stopped one agent early. A limit of N now allows N.
9. `merge_policy.py` crashed on unexpected JSON and let `--settings` point at another file. Both fixed; the flag
   is gone.

It also tightened two partly-met lines: a pass must say it passed (a count with a failure or a skip is refused),
and `check pr` refuses a `fail` row and an unpushed branch.

**Re-check, 2026-11-22.** The same reviewer reran each defect after the fixes. Four were fixed outright (4, 5,
6, 8, and 9 with them). Four were narrowed, not closed (1, 2, 3, 7): a marker written by hand with the right
shape still passed; the hook still missed a subshell, `pushd` and `gh pr merge` by number from another branch; a
hand-edited hash in the lock passed; an approver named with its plugin prefix was accepted. It also found three
regressions, all fixed: a pull request whose body contained the word "merge" was refused as a merge; real runner
output (`Ran 3 tests in 0.01s OK`) was refused as evidence while `yes` passed; and command text was split on `;`
and `&&` inside quotes. The approver is now compared without its plugin prefix, case or separators, and the
implementer, builder and orchestrator agents are refused.

**Third check, 2026-11-22.** The regressions were confirmed fixed, and no correct work was found refused through
the hook. It found four more evidence formats refused (JUnit and Gradle lines, a Go package path containing
"errors", a pytest `PASSED` line), `check_coverage.py` accepting a tests cell the gate refused, a heredoc body
read as a command, and `bash -c`, `if … then`, `{ … }` and `!` hiding a commit. All are fixed: evidence is
decided by counts and status words, never by a path's text; the verify stage and the gate give the same decision
for the same record; a heredoc body is data; and the hook reads through a shell `-c`, `eval`, shell keywords and
prefixes. The reviewer's judgement: safe to merge as a pull-request-only default; unattended merge should stay
off until GitHub enforces the record.

What stays as a stated limit: the marker can be written by hand; the lock's change record is written by whoever
calls `lock`, so it records a claim of approval and does not prove one. (The hook's own limits were narrowed on
2026-11-22, after this review; see the next paragraphs.)

**Three layers, 2026-11-22, and what each does.**
1. The PreToolUse hook (Claude Code only) reads the command's text before it runs. It stops the ordinary wrong
   commands early and refuses some it cannot read. It judges the tree as it was before the command and cannot see
   every way of building a command, so it is a guard against mistakes, not a boundary. It reads through `cd` and
   `pushd` options, shell options, wrappers (also by absolute path), `bash -c`, `eval`, `xargs`, `parallel`,
   `find -exec`, variables the command sets, `GIT_DIR` and `GIT_WORK_TREE`, command substitution, git aliases and
   gh aliases (also one defined earlier in the same command), a heredoc's body (as data), a readable script or
   stdin file, and `gh pr merge <number|url>` or a GraphQL merge (tied to its branch by `gh pr view`). It judges
   `git merge`, `cherry-pick`, `revert`, `rebase --continue`, `am`, `commit-tree` and `update-ref` of HEAD or a loop
   branch like `git commit`. `--no-verify`, `-n`, `core.hooksPath`, and removing or `chmod -x` of a hook are refused.
   In a known production repo on a loop branch it refuses as unreadable what it cannot resolve.
2. The git hooks (optional; a person installs them) judge what is actually committed, merged and pushed, by any
   program: `pre-commit`, `commit-msg`, `pre-merge-commit` and `pre-push`. `pre-push` judges each loop branch it
   sends, at the commit sent, against its base. An agent with file access can still remove them or set another hooks
   path outside what the text hook sees.
3. The direct `check pr|merge` calls in the skills, and the person merging a `pr-only` pull request.

What it marked NOT MET and stays open: H3's isolation. No agent has been verified to keep a sub-agent from
pushing or merging; that is instruction only, and it is why unattended merge is off by default.

## Verification status check (parked)
A check that GitHub itself enforces on the verification record was built and parked on 2026-11-22 after four
independent security reviews each found new ways to leave an undeserved `success` (a status stays on its commit, and
what to revoke had to be read from a history the agent writes). The design and the reviews are recorded in org-plan
`discovery/2026-11-22-engineering-loop-github-status-check-parked.md`. The posting, its workflow template and its
tests are removed.
- What stays: `verify_record.py ci` (judges a record from two plain checkouts against a given commit; for a person, or
  a CI job they write themselves) and the stricter tests-lock rules (one strict parser for every lock, a regular file
  at the commit and in the working tree, the lock history read completely, and a hand-written change entry never makes
  a changed locked file acceptable to `ci`).
- Auto-merge remains as before: `pr-only` by default, and a person merging the pull request is the control.
- If it is taken up again: judge at merge time (a merge queue or a required workflow), not by posting and revoking statuses.

The three entries below are history; each describes the posting that was parked.

### Independent security review of the status check, 2026-11-22
(History: the posting was parked the same day; see above.)
Found: F1 a record could name any commit, and `.production-key` (agent-written) chose the repo the token posts to;
F2 the secret was reachable from a workflow on any branch and a manual run skipped the default-branch condition; F3
`spec.md` was not a trigger and an old commit kept its success; F4 a dropped middle run left a record unjudged; F5 a
symlink to `/dev/zero` killed the job, no cap on work; F6 a non-UTF-8 file name ended the run with nothing posted; F7
`merge_policy.py` put an unchecked default branch name in a `gh api` path. Fixed: allow-list variable and the
record judged against the loop branch tip (F1, F4); environment secret and default-branch condition for both events,
`spec.md` and `.production-key` as triggers, old commits marked superseded, unjudgeable tip marked `error` (F2, F3);
symlink, size, time limits (F5); surrogate-escaped git output and a per-target catch (F6); branch name validation and
quoting (F7). All tested against stand-ins only; none run on GitHub.
A second review the same day added: R1 every loop tip always gets a status; R2 revoke every commit any record ever
named, no exemption, no 20-version cap; R3 forced push posts `error` on all tips, history and workflow protection
as prerequisites; R4 a record on someone else's commit still gets `success` (documented); R5 limit 1 reworded; R6
size and version caps on old lock reads, timeouts on every git call; R7 owner and name of the production key
validated in `merge_policy.py`.

### Third independent security review of the status check, 2026-11-22
(History: the posting was parked the same day; see above.)
Its ten findings: (1) `git log` without `--full-history -m` let a merge commit hide a record version (stale success)
and a dropped lock entry; (2) the lock history looked at 50 commits only, so 51 commits later an edited hash got
`success`; (3) it did not follow a `git mv` of the spec folder; (4) `-n2001` counted commits that touch the project,
not record versions, so 2,100 trivial commits pushed an old record out of view; (5) with 205 loop branches the post
cap cut the real tip's post and every revocation while successes went out; (6) the deadline did the same; (7)
`success` was posted before the failure for the same commit, so a 5xx midway left it standing; (8) an edited
`.production-key` or a renamed project folder posted nothing, so the stale success stayed, and `revoke` treated any
4xx as fine; (9) a hand-written `changes` entry with any `approved_by` gave `success` on an edited hash; (10)
`names_evidence` listed the tree once per row and `problems` was quadratic: 18,000 rows took 440 s for one tip.
What changed, as three rules rather than patches. History is read completely or the run fails closed (one listing
of every blob ever at the project's `verify.md` and `tests-lock.json` paths, a lock history by spec number, a 120 s
budget and a 2 MB blob limit instead of windows). Revocations first, successes last, all or nothing (a refused
project gets `error` on tips and `failure` on named commits; only an unknown-commit answer, taken to be 422 and not
checked, may skip a revocation; identical states are not posted again). A changed locked test never got the stricter
of the two statuses from the check, whatever the change record says. Also: the tree is listed once per judgement, a record of more than
500 rows cannot be judged, and the deadline is checked inside a target's work. Residuals: when the history cannot be
read, old successes cannot be revoked in that run and every tip shows `error` until a person acts; when a revocation
post fails the old `success` stays until a later run. Not checked on GitHub: the 422 answer for an unknown SHA, and
the limit I believe GitHub keeps of 1,000 statuses per commit and context. A fourth review found further ways to the same undeserved `success`; the posting was parked.

## Follow-up external review, 2026-11-22
A second outside review (org-plan `discovery/2026-11-22-engineering-loop-follow-up-review.md`, at `47b8842`) left
three findings, all addressed on branch `review-2-remediation`:
- **F1 (auto-merge eligibility):** `merge_policy.py` says `auto` only when the settings say so and name every
  `Verification check` and its `Verification app`, GitHub requires each of them from that app with `strict` (or a
  merge queue of the same ruleset) bound to that requirement, any deciding ruleset is `active` with no bypass actors,
  classic protection applies to administrators, the settings' default branch is the repository's, the hook marker is
  fresh and the repo is on a loop branch; otherwise `pr-only` with a reason. Ship checks the PR with `gh pr view`
  (base is the default branch, head is the verified commit) and merges with `--match-head-commit`. Tested against a
  stand-in `gh` only; never against live GitHub.
- **F2 (verification outside the stamped commit):** `verify_checkout.py prepare|status|clean` runs verification in a
  fresh clone of the exact stamped commit with no `GIT_*` variable; `status` fails when setup or tests changed tracked
  files or left untracked files that are not build output (a `.pyc` only beside its tracked source) and lists the
  build output it allowed; `prepare` refuses submodules and symbolic links that leave the checkout and records each
  checkout with a token; `clean` removes only a recorded checkout with that token, never the source repo; the original
  checkout is never touched; a failed run keeps its checkout as evidence. Verify runs setup with a clean environment.
- **F3 (result parser):** one strict `ran_verdict` judges every "Ran and passed" cell: at least one pass, no failure or
  error (failed suites too), no negation or contradiction, no nonzero exit in any common form, no timeout, crash or
  abort word; cargo and Maven multi-line summaries are summed; a bare `yes`, `PASS`, `OK` and a Gradle `BUILD
  SUCCESSFUL` alone are refused.

2026-11-22, independent review of these fixes: nine defects found, all reproduced and fixed with tests (fake `gh`
only; nothing run on GitHub). F3: a failed jest suite line was stripped; the failure vocabulary was a closed list; real
vitest, cargo, Maven and cached Go summaries were refused. F1: `strict` and `merge_queue` were OR'd across rules and
rulesets; the settings' default branch was never compared with GitHub's; several named checks needed only one and no
app was required. F2: inherited `GIT_DIR` made `status` read the original repo; `clean` trusted a forgeable marker and
a symlink crashed it; code could enter from submodules, symlinks and sourceless `.pyc` files.

Re-review of the fixes (branch `review-2-remediation`): `verify_checkout.py prepare` now only creates a new
`engineering-loop-verify-<random>` folder (`--into` names its existing parent); `clean` refuses any other name, `/`, the
home, the loop home, the current folder and their ancestors. A zero count beside a failure word (`0 crashed`,
`interrupted: 0`) is no longer refused. `.pyo` is treated like `.pyc`; an untracked native module outside build folders
fails `status`. Stated, not done: the real `branches/<b>` answer has no `strict`/`enforce_admins`, so classic protection
read that way always gives `pr-only` (safe); using it needs `branches/<b>/protection`, which needs admin rights.
Untracked files in build/dist/target/node_modules are allowed and listed, and a `.pyc` beside its tracked `.py` is not
compared with it: setup is trusted that far.

Status of the first review's findings, brought forward:

| ID | Status now |
| --- | --- |
| H1 | Partly. Candidate, spec and lock are bound locally; verification runs in a fresh checkout of the stamped commit (F2); auto needs a named check GitHub requires on an up-to-date or queued branch (F1). Open: that GitHub really enforces it on the merge candidate, `--match-head-commit` behaviour and merge queue behaviour, none run live |
| H2 | Remediated locally: one strict schema and one strict verdict (F3). Open: that a pass's evidence is true is not checked |
| H3 | Partly. `pr-only` by default, reviewer tool grants reduced. Open: separate file, credential and network permissions are unverified, and Bash is still available to reviewers |
| H4 | Remediated locally: locks last through Ship. Open: independent approval and remote enforcement |
| M1 | Partly. Open: pushed working handoffs stay in the specs repo's history |
| M2 | Remediated; still a review-routing heuristic |
| M3 | Partly. Open: live GitHub operation, recovery after interruption and cross-host permissions are unvalidated |

## Gemini review, 2026-11-22
External review of 2026-11-21 (reviewed at `47b8842`), answered on branch `gemini-review`. Findings and what changed:
- **B1** hook fails open after stdin is read: the hook command now picks `python3` or `python` first and `exec`s the
  gate once, refuses on a loop branch when no python exists; any error while judging is a refusal on a loop branch,
  in a dry run and in a known repo; the gate's time fits the hook's 60 s timeout.
- **B2** Windows backslashes and `.exe`: paths keep their backslashes, `git.exe` and `gh.exe` match as `git` and `gh`.
- **B3** CRLF hashes: a locked file is hashed through git's own filters, so line endings no longer break a lock.
- **B4** read-only `.git/objects` on clean-up: removal retries after making the file writable (`loop_paths.py`,
  `dry_run.py`).
- **B5** gate and dry-run bypasses: dry-run mark on the specs repo too, git config files, attached `-c` and `-C`,
  config from the environment, hook-file tampering, rebase, pushing a loop branch onto the default branch.
- **B6** budget deadlock: `budget` is asked before `start`; a started agent that is not run is `cancelled`.
- **B7** explorer cannot write: the explorer is read-only and the orchestrator saves its reply.
- **B8** `build/`, `target/`, `dist/` inside a source or test tree: only top-level ones are build output.
- **B9** weak evidence: bare `yes`, all-skipped and `Skipped >= Tests run` already fixed in #21; evidence must now name
  a locked or test-shaped file, and a lock's changes must form a chain.
- **N1** tool grants: every agent declares tools; the three static agents have no `Bash`.
- **N2** specs repo: the gate holds a run to its own spec folder, away from settings, `.production-key` and `.run/`;
  staging is by file; `.run/` is never committed; the spec number is claimed by a committed `claim` file.
- **N3** `select_checks.py` diff headers: fixed prefixes and unquoted names.
- **N4** `check_sizing.py` module check: `src` and `tests` no longer count as one module; an undeclared source file
  fails a small task.
- **N5** code fences skipped when reading sections, state files written atomically, backticks allowed on the findings
  count line, Chock agent list aligned (`claude cursor copilot`).
- **N6** Windows tests and CI: `fake_gh` and the merge-policy stand-ins get `.cmd` launchers and keep `git.exe`,
  `write()` writes LF, the glob test uses `tests/s[1].py`, the non-UTF-8 name test builds its entry in the git
  index, the exec-bit test stages with `git update-index --chmod=+x`, symlink tests skip only where a probe says the
  process cannot symlink; the Windows job runs on a pull request touching the scripts, hook, tests or workflow, with
  a 45 minute timeout (the review measured about 21 minutes on Windows). Not a required check: that is a GitHub
  setting for the owner. Still serial; the suite is not parallelised.

Open design work, not done:
- **D1** one long-lived orchestrator context across all stages; instruction drift is possible on a long run.
- **D2** control flow is prose the orchestrator interprets; the candidate fix is a deterministic runner script that
  drives the stages and saves agent replies itself.
- **D3** a single worktree for build blocks parallel tasks; the candidate fix is one `git worktree` per task.
- **D4** ten packaged agents are untested and have no per-vendor invocation templates.

Owner decisions of 2026-11-22: the plugin's own hook file `claude-hooks.json` may be edited, for B1 only; `.run/`
working files are never committed to the specs repo.

## Research behind the decisions
Research and discovery are kept in `open-coder-ai/org-plan` under `discovery/`, one dated file per sweep, immutable
once committed (supersede with a newer dated file). Write a new one whenever you look something up that a decision
rests on, and name it in the decision's row here. The records behind the decisions above:
- `discovery/2026-11-21-role-based-agent-models.md`: how frontier companies and the known frameworks model
  role-based agents, and the evidence on which splits help. Behind: no role-named agents, check packs, the security
  reviewer agent.
- `discovery/2026-11-21-market-engineering-skills-review.md`: a review of public role-skill collections. Behind:
  the checks added to the agents and the check packs.
- `discovery/2026-11-21-agent-plugin-and-subagent-formats.md`: vendor documentation for each tool's plugin, skill
  and sub-agent format. Behind: `tools/vendors.json`.
- `discovery/2026-11-22-engineering-loop-external-review.md`: the external review itself. Behind: the merge
  policy, the binding of verification, the tests lock and the timing of working-file removal.

## How to check your work
```
claude plugin validate .
claude plugin validate plugins/engineering-loop
python -m unittest discover -s tests
python tools/build_packaging.py --check
python guardrails/setup_guardrails.py --dry-run     # in any git repo
```
`setup_guardrails.py --dry-run` only prints the Chock policies it would add. The loop's own dry run is the
`/engineering-loop:dry-run` skill, which a real agent has to follow.
Try the plugin without installing: `claude --plugin-dir plugins/engineering-loop`.

## The README picture
`docs/assets/engineering-loop.png` is drawn by `docs/assets/engineering-loop.mjs` from the words in
`docs/assets/engineering-loop.json`, the same way Chock's README figures are made. After changing a stage, an agent,
a script or a rule, edit the JSON and run `node docs/assets/engineering-loop.mjs` (needs Playwright and network
access for the two fonts), then look at the image before committing it. `tests/test_figure.py` fails when the JSON
names an agent or script the plugin does not ship, or misses one it does. The image itself is not regenerated in
CI: a PNG renders differently from one machine to the next.

A second figure shows project mode: `docs/assets/project-loop.png`, from `docs/assets/project-loop.json` (its
`"layout": "project"` makes the script draw a vertical flow whose cards and arrows the JSON lists). The script takes
the JSON's name as an optional argument and writes `<name>.png`: `node docs/assets/engineering-loop.mjs` draws the
single-run figure, `node docs/assets/engineering-loop.mjs project-loop` the project one. The project agent and
scripts live only in the project figure; `tests/test_figure.py` checks the two JSON files together against the plugin
(every agent and script, exactly), and that both READMEs show both images.

## Things that will trip you
- org-plan's rules let a new `discovery/` file go to its `main` as a direct commit, but a session's permission
  layer may refuse a push to `main`. Then commit on the session's own branch and open a pull request; do not look
  for another way onto `main`.
- From an agent's shell, Chock allows only `status`, `check`, `doctor`, `sync --check` and `sync --committed`.
- `protect-agent-config` refuses agent writes to `AGENTS.md`, `.claude/`, `.agents/`, `.chock/`, `.mcp.json`. The loop
  writes none of its own files into the production repo; they go to the specs repo.
- `protect-test-integrity` and `block-test-skips` are draft in the catalog.
- `verify-dependency-exists` needs an allowlist only a person can write; it is in the strict set, not the core set.
- The session that created this repo could push branches but could not open pull requests through the API.
- Related but separate: Jothi's "quality pipeline" product idea, and the employer version of this loop. Do not mix
  either into this repo.
