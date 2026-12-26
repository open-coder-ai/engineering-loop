# Decisions

Public decisions behind the design, each with the reason and where it shows. A decision is not a promise to keep it:
a later entry can supersede an earlier one.

| Date | Decision | Why | Where it shows |
| --- | --- | --- | --- |
| 2026-12-15 | The release phase is open: a change under `plugins/engineering-loop/` raises the plugin version (0.2.0) | A desktop app caches the plugin by version, and a version that never changed left the owner on old files; a bump is not a tag or a release | `tools/release_phase.json`, `tools/build_packaging.py --check`, [Installation](installation.md) |
| 2026-11-22 | A pull request is the default way out of a run; verification is bound to the exact commit and tests are locked | A verified record that outlives a new commit proves nothing about that commit | `verify_record.py`, `check_tests_locked.py`, [Changelog](../CHANGELOG.md) |
| 2026-11-22 | A check that GitHub enforces on the verify record was built, then parked | Four independent security reviews each found a new way to leave an undeserved `success`. If revisited it should judge at merge time, not by posting and revoking statuses | Plugin README, "A check GitHub enforces: parked" |
| 2026-11-22 to 2026-11-25 | Only a person merges into the default branch | The loop's own checks cannot fully stop an agent with file access; a person's merge is the control | `loop_gate.py`, [Governance](../GOVERNANCE.md) |
| undated | Nothing of the loop goes into the production repo | The production repo gets code and tests; the gate refuses loop files in it; specs and records live in a specs repo | Plugin README, "Two repos" |
| 2026-12-25 | A small run's specs repo lies in the project by default (`.engineering-loop/`), left out by the project's own git; the full path's stayed beside it until the next row | People expect the notes with the project; as a repository of its own it lands in no commit, and what a small run goes by stays in the loop's home | `records_place.py`, `gate_records_inside.py`, [Installation](installation.md) |
| 2026-12-26 | The full path's specs repo lies in the project by default too, with a copy of its records in the loop's home; a project of several features keeps its own beside it | One place for the notes of every run; a record that a step goes by is held against the copy first, so what a command that goes over the whole project left there is put back and not believed | `records_witness.py`, `records_setup.py`, [Installation](installation.md) |
| undated | No agents named after job titles | The review behind it found that naming a profession changed the length of output and not its correctness, in the studies read. Its figures are vendor numbers and mostly abstract-level reads | Plugin README, "Check packs" |
| undated | The plugin dictates no model; every agent file says `model: inherit` | You must choose the model for each of four groups (explore, write, review, lead), by a flag or at intake; there is no default | [Reference](reference.md), `skills/rules/models.md` |
| undated | The loop's five own rules ship in the plugin and need no Chock | They mean nothing outside the loop, so no Chock policy could already cover them | [Chock integration](chock-integration.md) |
| undated | Chock is optional and chosen by a person; the loop never installs it | Chock refuses an agent changing what it enforces, by design | [Chock integration](chock-integration.md) |
| undated | Scripts use the Python standard library only | Nothing to install beyond Python | `AGENTS.md`, [Standards](STANDARDS.md) |
| 2026-11-27 | Pre-release (superseded 2026-12-15): the plugin version is frozen at 0.1.0 until release preparation | Nothing is released yet, so no change raises the version; the packaging check refuses any other value until the maintainer sets the phase to open | `tools/release_phase.json`, `tools/build_packaging.py --check`, [Installation](installation.md) |
| 2026-11-26 | Item sessions may run in Claude Code's auto permission mode as well as strict | Runs 4 and 5 of one case: strict mode denied item sessions 45 commands and auto mode 1, and session turns for the first two items fell from 127 and 124 to 25 and 12. Two runs, not a controlled comparison ([Live project dry runs](dry-runs.md)) | `Permissions:` line of `preflight.md`, [Changelog](../CHANGELOG.md) |
| 2026-11-26 | The gate's hook matcher includes Write and Edit (superseded 2026-11-27, see below) | So file edits reach the hook. The gate judges them by path and refuses writes to the loop's own state files (#82); MultiEdit and NotebookEdit are not matched | `hooks/claude-hooks.json`, [Roadmap](roadmap.md) |
| 2026-11-27 | Findings grading and EARS spec wording are trials first, off by default | A new format should be compared with the current one in a dry run before it becomes the default | [Roadmap](roadmap.md) |
| 2026-11-27 | The spec importer ships marked experimental | It is new; the mark tells readers not to rely on it yet | [Roadmap](roadmap.md) |
| 2026-11-27 | The name stays `engineering-loop`; the tagline is "From idea to one governed pull request" | The maintainer's choice. The name is open to change later | [README](../README.md) |
| 2026-11-27 | The gate's hook matcher also includes MultiEdit and NotebookEdit | So Write, Edit, MultiEdit and NotebookEdit all reach the hook; this supersedes the 2026-11-26 row's note that the last two were not matched. A tool that is not in the hook matcher is not seen; the steps' hash record is the second layer | `hooks/claude-hooks.json`, [Changelog](../CHANGELOG.md) |
| 2026-11-27 | No file over 250 lines, tests included; new files obey now | Small files are easier to review | [Roadmap](roadmap.md) |
| 2026-11-27 | The internal handoff notes leave the public tree | They were working notes, not documentation | This change |
| 2026-12-10 | Keep the name engineering-loop | The maintainer's decision (G-16) | [README](../README.md) |
| 2026-12-23 | The README's cover says "Agents build it. You merge it." and the README leads with one small task; "From idea to one governed pull request" stays the line for bigger work. The page speaks of coding agents in general; which agents were tried is said in the Quick start | The maintainer's choice | [README](../README.md) |
| 2026-12-24 | The gate's hook matcher also names a code host's MCP write tools, and a second hook asks about the repository's own written rules | A merge or push made through an MCP tool did not reach the gate. The rules hook answers nothing on any doubt and does not stand in for the gate | `hooks/claude-hooks.json`, [Changelog](../CHANGELOG.md) |
| 2026-12-24 | The gate's hook matcher also names `create_pull_request`, `update_pull_request`, `create_merge_request` and `update_merge_request` | A pull request or merge request opened or edited through an MCP tool did not reach the gate, so its text was not judged | `hooks/claude-hooks.json`, [Changelog](../CHANGELOG.md) |

## What a decision here is not

A claim about what the code does belongs in the plugin README or the other pages, with its evidence. This page
records why a choice was made.
