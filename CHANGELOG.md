# Changelog

All notable changes to the plugin are in this file, in the form of [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
The version is the plugin's `version` in `plugins/engineering-loop/.claude-plugin/plugin.json`, which the packaging
check requires every plugin change to raise.

**No version has been tagged or released yet.** Each section below is the version the plugin manifest held on
`main` on the date shown, and the pull requests that merged while it was current; the date is when the last of
them merged (UTC). Versions before 0.12.1 were not required to change with each pull request, so a section
holds several pull requests; 0.11.0 and 0.12.0 arrived together in one merge and appear as 0.12.0. Entries are
read from the merged pull request titles, so they name what each changed and not more.

When you change the plugin, add a line under `## Unreleased` in your pull request, and the maintainer moves it
under the version heading when the version is cut.

## Unreleased

### Changed
- The `project` skill is renamed `idea-to-pr`: the command is now `/engineering-loop:idea-to-pr`, and
  `/engineering-loop:project` no longer exists (no alias was kept). The plugin, the repo, project mode, the project
  folder and every script keep their names. The skill's folder, the backlog challenger agent's path, the figure's text
  and picture, the docs and the tests that pin the name follow. Plugin 0.12.22.
- Intake now asks for the design before the stack: the requirements (the brief), then the design when the product has
  screens, then the stack and where it runs, then rules, human checks, backlog and preflight. The step numbers after
  the swap are unchanged.
- A path key that a Write, Edit, MultiEdit or NotebookEdit call carries with the value `null` is treated like an absent
  key by the gate's hook; any other value that is not text is still denied as unreadable.
- The hook matcher now sends MultiEdit and NotebookEdit calls to the gate as well as Bash, PowerShell, Write and Edit
  (a change to the owner-only `hooks/claude-hooks.json`), so a MultiEdit or NotebookEdit to the loop's own state files is
  refused like a Write or Edit. The gate judges every path key a file tool call carries (`file_path` and
  `notebook_path`): it refuses when any of them is a state file, and denies the call as unreadable when one is not text.
  Plugin 0.12.21 aligns the pages that said these two tools were not seen (SECURITY.md, STANDARDS, concepts,
  architecture, decisions, `gate-layers.md`) and adds end-to-end tests for both tools. Still not seen: 8.3 short names,
  creating an alias of a state file, and any tool the matcher does not name; the driver's hash record of `status.json`
  and `status.md` is the second layer.

### Added
- `docs/mapping.md`, "Coming from another framework": the closest equivalent here of Spec Kit, OpenSpec and BMAD
  commands, read on 2026-11-27. A "Two ways to start" table in the README and Getting started says what a direct run
  (`/engineering-loop:run`) has and what only the project flow has.
- Follow-ups to the driver-run guard scan: a preflight line that names the guard scan but is not written exactly as
  `- Guard scan: ...` or `- Guard scan required: ...` (no dash, other case or spacing) is refused by
  `check_backlog.py check`, so before approval, and by the driver, instead of reading as `report`; a forged line in a
  run summary or the record is matched in any case and spacing; findings in different commits on one line are told
  apart by a per-run salted `partialFingerprints` hash that never holds the secret (the salt is read from
  `GUARD_SCAN_FINGERPRINT_SALT`, never from the command line); and `resume` rewrites a missing guard scan block of a run
  summary from status.json, committing it only when the block is the only change and naming a file it cannot fix. Only
  a line that is a guard scan label and one value is a near miss; any line with more words is prose.
- Intake guides the stack and records where the project runs: `decisions.md` gains an optional `## Runs on` section (one row per environment, or one `none: [reason]` line) and a Stack comment that lists the parts to settle; `check_backlog.py check` refuses a row with a cell that is empty, wholly a `[bracketed placeholder]`, or exactly `TBD`, `TODO`, `?` or `-`, a deployer that is none of `person (H..)`, `CI on merge ([workflow name])` and `none ([reason])`, an `H..` not in `human-checks.md`, and a section with both a table and a `none:` line, with neither, or with a `none:` line and no reason (new `backlog_runs_on.py`); the backlog challenger agent gains a blocking check on the stack and the section. A folder without the section checks as before, and the loop deploys nothing.
- An eighth check pack, `ai`, for a product that calls a model: prompts, evaluations, output that varies, cost and
  latency, untrusted text reaching a model that can act, and logging, with OWASP Top 10 for LLM Applications 2025 and
  NIST AI 600-1 as its sources. It is picked by a prompt or evaluation file or a model client's import, call or API URL path.
- The project driver runs the guard scan at merge (G3): after an item's session and its checks, and before it
  fast-forwards the project branch, the driver scans each commit of the item (and the range as a whole) from the
  plugin's own directory with the plugin's own pack index pinned by its sha256, in a scrubbed environment, within
  300 seconds in all and for at most 200 commits. The preflight lines `Guard scan: report | enforce | off` (default
  report) and `Guard scan required: yes | no` (default no) choose what that does: report records and refuses nothing,
  enforce parks the item on a blocking finding, on a file or submodule the scan did not read, and whenever the scan
  did not run; required makes report park an item whose scan did not run. status.json (`guard_scan`), status.md, the
  item's run summary and the project record carry the mode, packs, commits scanned, plugin version, index and data
  hashes, counts, findings (as code spans) with the commit that added them, fixture markers used and files not
  scanned, or `guard scan: not run` or `skipped` and why; `project_verify.py check` requires the record and each run
  summary to equal what status.json makes. `project_guard.py`, `project_guard_run.py` and `project_guard_text.py` are
  new.
- `guard_scan.py` reads blobs through one `git cat-file --batch-check` and one `--batch` process instead of two git
  processes per file (30,000 tiny files: 165 s before, 7 s after), with the same output and the same hardening.
- `check_backlog.py design [project] --item W012`, a read-only subcommand that prints the item's screens' sections, the Components rows they use, the Visual language and the mock paths, and item mode's "Design" step that hands that text to spec, plan, review and verify; a folder with no `design.md` changes no step.
- `import_spec.py` (experimental): starts project intake from a Spec Kit feature folder, an OpenSpec change folder or a
  BMAD PRD and writes the six project files as a draft, with every gap an open question in `brief.md` and what it
  cannot know marked `[to fill in]`. Experimental means the output is a draft a person must review and approve, and the
  parsers follow each tool's documented layout as read on 2026-11-26 and may lag those tools. It never writes
  `approval.json` and refuses a folder that holds one (C1).
- The gate refuses an agent's writes to the loop's own state: a shell write or a Write or Edit call to a project's
  `status.json`, `status.md`, `approval.json` and `tests-lock.json`, a spec folder's `item.json` and
  `.run/run-log.jsonl`, and the driver's hash record; the driver stops when `status.json` or `status.md` changes outside
  it, and `project_run.py accept` records a hand edit (#82). The hook matcher now covers Write and Edit as well as Bash
  and PowerShell (MultiEdit and NotebookEdit followed in 0.12.21, below). A state file is matched by case, with trailing dots
  and spaces dropped, and through a symbolic link or an existing hard link.
- `guard_scan.py` and the first guardrail pack: a scan of a git range that reports only what the change adds, with seven checks (secrets, secret file names, unpinned actions, install scripts, a lockfile changed without its manifest, hidden characters, unconditional test skips) and a pack index; every pack is report-only (G1, G2).

### Fixed
- Verify checkouts are no longer left behind: removing one retries a locked file briefly after clearing a read-only
  one, and `project_run.py finish` removes every checkout of the project that no `verify.md` or `progress.md` cites as
  evidence, naming by path (in its output and in `status.json`) any it cannot remove. New `verify_sweep.py`.
- The run summary's stage row lists an agent once: one that ran is never also listed as skipped.
- The reviewer agent names, for each new or changed test, one plausible wrong implementation that would still pass it.
- The dry-run skill gives the judging session `loop_git.py status` and `diff-stat` in place of the denied `git -C`
  forms; a test refuses a shipped instruction that names one.
- `import_spec.py --help` prints the experimental notice once, and a source file that is not valid UTF-8 is a one-line
  `error:` naming the file, exit 2, not a traceback.
- The sweep keeps a checkout whose id appears in the evidence in any case, wrapped across lines or by id alone, and reports
  a checkout that crashes its removal; the README's Windows claim is backed by a list in `docs/dry-runs.md`.
- The plugin README no longer says the loop ran once or that the hook has not been seen on Windows, points to
  `docs/dry-runs.md`, and drops a reference to a private planning record.

## 0.12.6 - 2026-11-26 (untagged)

### Changed
- Item sessions never arm a clone, and the gate reads Git Bash drive paths such as `/c/...` on Windows (#80).

## 0.12.5 - 2026-11-26 (untagged)

### Added
- A `Permissions: strict` or `Permissions: auto` line in the project preflight, and the mode each session ran in
  recorded in the run status and the project record (#79).

## 0.12.4 - 2026-11-26 (untagged)

### Changed
- Item sessions are allowed the commands that correct item work needs, and `git diff --output` is refused (#77).
- A command census and a Windows audit scan of the scripts (#78).

### Fixed
- Windows console encoding and read-only checkout failures in the scripts (#76).

## 0.12.3 - 2026-11-25 (untagged)

### Fixed
- A stopped session's spend is counted, and stalled sessions are stopped (#75).

## 0.12.2 - 2026-11-25 (untagged)

### Changed
- A plan decision may cite the backlog item that forces it (#74).

## 0.12.1 - 2026-11-25 (untagged)

### Changed
- Every plugin change must raise the plugin's version, checked by `tools/build_packaging.py --check` (#69).

## 0.12.0 - 2026-11-25 (untagged)

The longest section: the project mode, the gate and the fix waves landed here, between 2026-11-22 and 2026-11-25.

### Added
- A dry run of the whole loop on built-in use cases, with its own checks, and model choices for sub-agents (#14, #16).
- Project mode: a run works on a project branch, the project folder and its backlog check, the project driver,
  the project lock, fast-forward delivery, `preflight.py` with its thirteen readiness checks, the `project` skill
  and the backlog challenger agent, a project dry run, and `project_verify.py` with `finish` (#23 to #28, #32 to #38).
- Run records: every run records what it ran, and setup checks what it relies on (#26).
- Gate rule 5, and `approve` writes the settings lines (#27).
- A secret-name rule: the commit check refuses secret-named files, documented at every route (#51, #63).
- Untrusted requests are gated: write access, scrubbing, and the Rule of Two (#49).
- Driver limits: a budget before every launch, per-session caps and a heartbeat (#45).
- A picture of the project mode in the README figure (#48).

### Changed
- The gate checks git hooks against real content and closes the command hook's blind spots it can (#19), then
  closes the wave 2 bypasses, the checkout-then-push route and further follow-ups (#62, #65), refuses shell tools
  it cannot read where the loop judges (#66); the hook's matcher also covers the PowerShell tool (a direct
  commit to `main`).
- Only a person merges into the default branch (#30).
- The auto-merge setting fails closed, verification runs in a fresh checkout, and weak test evidence is refused (#21).
- A verification record is checked from two checkouts and the tests lock is hardened (#17); the tests-lock manifest
  is read strictly (#20).
- The findings agents are read-only again (#15).
- The loop is positioned as an agentic engineering loop (#54).
- Leaner context and fewer repeated steps: scripts do the repeated sequences, the rules skill is split with one
  copy of each text, agents are handed only their pack section, the project runs each step once, and verify runs
  the suite once (#29, #31, #38, #39, #41).
- Build implements the plan and decides nothing, uses what plan and the run log give it, and tests a blocking
  finding before routing it (#40, #47, #53).
- One failure route and one shipping authority; every requirement has a task; the run summary fails closed (#42,
  #43, #44).
- A standalone run keeps going after its pull request is open (#52).
- Specs keep to what was asked, and unmeetable requirements block (#70).
- Item sessions may run what the skills tell them to (#68).
- The run, driver and sandbox work on Windows paths and encodings (#67), and the Gemini review's findings,
  including Windows ones, were fixed (#22).
- Fixes from the pre-run reviews and the live dry runs (#18, #20, #46, #50, #55 to #61, #64, #71, #73).

### Fixed
- A process group whose leader was reaped is never signalled (#73).

## 0.10.0 - 2026-11-22 (untagged)

### Changed
- Verification is bound to the commit, tests are locked, and a pull request is the default way out, from the
  external review (#13).

## 0.9.0 - 2026-11-21 (untagged)

### Added
- Check packs, a security reviewer agent and a run budget (#10).
- An end-to-end test that simulates a whole run (#11).

## 0.8.0 - 2026-11-21 (untagged)

### Changed
- Specs and settings are kept out of the production repo (#7).
- The README picture shows the outer loop and the inner loops (#8); the plugin is packaged for the other agents
  Chock covers (#9).

## 0.7.0 - 2026-11-21 (untagged)

### Added
- The loop enforces its own four rules from the plugin (#5).
- A picture of how the loop works in both READMEs (#6).

## 0.6.0 - 2026-11-21 (untagged)

### Added
- Chock is offered at two levels and never pushed (#4).

## 0.5.0 - 2026-11-21 (untagged)

### Added
- The plugin is packaged for Cursor, Copilot, Codex and Devin (#3).

## 0.4.0 - 2026-11-21 (untagged)

### Added
- Four check scripts, their tests and CI (#2).

## 0.3.0 - 2026-11-21 (untagged)

### Changed
- Each agent moves into the stage skill it belongs to (#1).

## 0.2.0 - 2026-11-21 (untagged)

### Added
- The first commit: the stage skills (setup, run, spec, plan, build, verify, ship, retro), their agents, the rules
  skill with its templates, the Claude Code manifest and marketplace, and the Chock guardrail set.
