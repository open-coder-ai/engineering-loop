# What the engineering loop follows

This page says which standards and design patterns the loop uses today, which it plans to use, and which it
deliberately does not use. It describes the code at the commit you are reading. A row under "In use today" names the
file or test that shows it, and says what the row does not cover. If a row has no basis, it is not listed there.

None of this is a certification. Using a standard's format is not a claim of conformance to it, unless a row says so.
The gate's own limits are in [`plugins/engineering-loop/skills/rules/gate-layers.md`](../plugins/engineering-loop/skills/rules/gate-layers.md);
read them before relying on any row about enforcement.

## In use today

| Standard or practice | What the loop does | Basis | What it does not cover | Look for |
| --- | --- | --- | --- | --- |
| Agent Skills (`SKILL.md`) | Each stage is a skill folder with a `SKILL.md` that has `name` and `description` frontmatter. | `plugins/engineering-loop/skills/*/SKILL.md`, `tests/test_frontmatter.py` | No test checks the files against the Agent Skills specification. The test checks only that the frontmatter reads as YAML. CI also runs `claude plugin validate` (`.github/workflows/ci.yml`). | `description:` |
| Plugin manifests | One Claude Code manifest is the source; the manifests for the other agents are generated from it and checked to be current. | `plugins/engineering-loop/.claude-plugin/plugin.json`, `tools/build_packaging.py`, `tests/test_manifests.py` | Only Claude Code is built and validated. The other agents are packaged, not tested. | `SHARED` |
| Pre-tool hook as the enforcement point | A hook runs the gate before every shell command and every Write or Edit call (it matches Bash, PowerShell, Write and Edit calls) and refuses a command that breaks a loop rule. On a loop branch it also refuses a Write or Edit to the loop's own state files (a project's `status.json`, `status.md`, `approval.json` and `tests-lock.json`, a spec folder's `item.json` and `.run/run-log.jsonl`, the driver's `*.state.json` hash record, and a specs repo's `engineering-loop.md` and `.production-key`) and is silent on any other file. | `plugins/engineering-loop/hooks/claude-hooks.json`, `plugins/engineering-loop/scripts/loop_gate.py`, `tests/test_loop_gate.py` | Claude Code only. It matches only Bash, PowerShell, Write and Edit calls (`plugins/engineering-loop/hooks/claude-hooks.json`); MultiEdit, NotebookEdit and other tools are not in the matcher (an owner-only file), so they are not seen. It matches a protected name by case, with trailing dots and spaces dropped, and through a symbolic or an existing hard link, not through an 8.3 short name. The driver's hash record of `status.json` and `status.md` is the second layer that catches a write the gate did not see. For a Write or Edit it checks the file's path only and does not scan the file's content. It reads a command's text, so it is a guard against mistakes, not a boundary. Most rules apply on `loop/` branches and in dry runs. Some apply everywhere: it refuses `gh pr review --approve`, and in a production repo the loop knows it refuses a push to the default branch and some `gh` writes (`gate-layers.md`). | `"matcher": "Bash|PowerShell|Write|Edit"` |
| Fail closed | Where the loop judges commits (`loop/` branches, dry-run folders and commands the gate watches), a gate error refuses the command. Input the hook cannot read, a failure at the gate's first look and a timeout are refused everywhere. A missing Python refuses on a `loop/` branch. | `plugins/engineering-loop/hooks/claude-hooks.json`, `plugins/engineering-loop/scripts/loop_gate.py`, `tests/test_loop_gate.py` | Elsewhere, a gate process crash or an error while judging a command lets it through. | `The gate stopped with exit` |
| SemVer, with a version check | The plugin version is `MAJOR.MINOR.PATCH`. A change under the plugin must raise it, and CI runs the check. | `tools/build_packaging.py`, `tests/test_version_check.py`, `.github/workflows/ci.yml` | The check requires the number to rise. It does not judge whether the size of the bump fits the change. The version is below 1.0. | `def version_check` |
| Apache-2.0 | The repository and the plugin manifest name the licence. | `LICENSE`, `plugins/engineering-loop/.claude-plugin/plugin.json` | No test checks the licence field. | `Version 2.0, January 2004` |
| Tests first, locked by content hash | Tests are written and committed before the code. Each test file's sha256 goes in a lock, and the gate refuses a commit, pull request or merge where a locked file changed. | `plugins/engineering-loop/scripts/check_tests_locked.py`, `tests/test_check_tests_locked.py`, `tests/test_loop_gate.py` | A locked test can change if the lock records a reason and an approver, and that record is a claim of approval, not proof of one. Only on `loop/` branches. The gate and git hooks run on the machine of whoever runs the loop; nothing on GitHub checks the lock. | `tests-lock.json` |
| Fresh-checkout verification, bound to a commit | The verifier runs on a clean checkout of the exact commit. `verify.md` names the full commit, the spec hash and the tests-lock hash, and the gate refuses it once any of them changes. | `plugins/engineering-loop/scripts/verify_checkout.py`, `plugins/engineering-loop/scripts/verify_record.py`, `tests/test_verify_checkout.py`, `tests/test_verify_record.py` | The record is written and checked on the machine of whoever runs the loop. No check on GitHub reads it (a check was built and parked; see "What is enforced, and where" in `plugins/engineering-loop/README.md`). Nothing checks who wrote it. | `engineering-loop-verify-checkout` |
| Independent review agents | Spec critic, plan challenger, reviewer, security reviewer and verifier are separate agents started in their own sessions. Their agent files say they did not write or build what they check. For a full task a different agent writes the tests and the code. | `plugins/engineering-loop/skills/*/agents/*.md`, `plugins/engineering-loop/skills/build/SKILL.md` | This is an instruction to the orchestrator agent. No script checks what each agent was shown, and sub-agents share the session's credentials and file access. | `You have not seen how the code was written` |
| Least-privilege allow rules for unattended sessions | A project run starts each item session with a list of allowed tools and commands built from the skills' own calls, not a blanket allow. Many rules end in `*` (for example `git -C * add *`, and script rules with a trailing ` *`); the script path itself has no wildcard. In strict mode (`dontAsk`) only the listed tools and commands run. An `auto` mode is also offered (`permission_modes`); there a classifier decides, and commands outside the list can run. | `plugins/engineering-loop/scripts/headless.json`, `tests/test_headless_rules.py`, `tests/test_project_permissions.py` | Claude Code only. In auto mode the list is not a limit: one live headless session (recorded in the pull request that added the mode) ran `git -C ... diff --stat`, which strict mode denies, and the gate's refusals held in it. That proof was a single session. The tests check the rule list against what the skills run. They do not test how Claude Code enforces a rule. The basis text in `headless.json` records that whether a `--settings` allow rule is honoured under `-p dontAsk` "is shown only by a live session (unmeasured until the orchestrator reruns the proof)", and that auto mode was measured working headless on 2026-11-25 in one container. | `dontAsk` |
| Approval by content hash | A person approves a project folder. The approval records the sha256 of every reviewed file, and a changed file needs a new approval. | `plugins/engineering-loop/scripts/check_backlog.py`, `tests/test_check_backlog.py` | `approve` refuses in an agent's shell by reading environment markers. That is best-effort: it does not stop an agent that clears the markers. | `approval.json` |
| Only a person merges into the default branch | The gate refuses an agent's merge into the default branch and any agent approval of a pull request. Into a project's `project/` branch an item can auto-merge when `merge_policy.py` says auto; otherwise the run ends at an open, verified pull request. | `plugins/engineering-loop/scripts/loop_gate.py`, `plugins/engineering-loop/scripts/merge_policy.py`, `tests/test_merge_policy.py`, `tests/test_loop_gate_bypass.py` | The gate cannot see every way to build a command (`gate-layers.md`). The person merging is the control. The auto case needs the conditions in the plugin README, "Merge policy". | `no agent approves a pull request` |
| Python scripts use only the standard library | The check scripts, the build tool and the guardrails script import only standard-library modules and each other. | `plugins/engineering-loop/scripts/`, `tools/build_packaging.py`, `guardrails/setup_guardrails.py`, `plugins/engineering-loop/README.md` | No test enforces it. It was checked by reading every import at this commit. | `standard library only` |
| Measured numbers or "unmeasured" | The run summary reports tokens and cost only where the agent tool reported them, and otherwise says "unmeasured". | `plugins/engineering-loop/scripts/collect_run_summary.py`, `plugins/engineering-loop/skills/rules/run-log.md`, `tests/test_collect_run_summary.py` | The number is only as good as what the tool reports. | `unmeasured` |

### Design patterns, by their common names

| Pattern | Where it shows in the loop | Basis |
| --- | --- | --- |
| Policy enforcement point | The pre-tool hook asks the gate before a command runs. | `plugins/engineering-loop/hooks/claude-hooks.json` |
| Human in the loop | A person approves a project folder and merges into the default branch; an item merges into a project branch on its own only when `merge_policy.py` says auto. | `plugins/engineering-loop/scripts/check_backlog.py`, `plugins/engineering-loop/scripts/merge_policy.py` |
| Separation of duties (maker and checker) | The agent that writes code is not the one that reviews or verifies it. | `plugins/engineering-loop/skills/build/agents/reviewer-agent.md`, `plugins/engineering-loop/skills/verify/agents/verifier-agent.md` |
| Least privilege | In strict mode an unattended session may run only the listed tools and commands (some rules use `*`). In auto mode a classifier decides and other commands can run. | `plugins/engineering-loop/scripts/headless.json` |
| Fail closed | Where the loop judges commits, a gate that cannot judge a command refuses it. Elsewhere a gate process crash lets the command through. | `plugins/engineering-loop/hooks/claude-hooks.json` |
| Immutable approval by content hash | Locked tests and an approved project folder are held by sha256, and a change is refused or needs a new approval. | `plugins/engineering-loop/scripts/check_tests_locked.py`, `plugins/engineering-loop/scripts/check_backlog.py` |
| Defence in depth | Three layers: the hook, optional git hooks and the direct `check` calls. Each has a stated limit. | `plugins/engineering-loop/skills/rules/gate-layers.md` |

## Planned

Nothing below is built. A row marked "approved" has been approved and is waiting to be built; a row marked "proposed"
has not been approved and is no commitment. A project that does not use one of them would behave as it does today.

| Proposal | Standard and version | Status |
| --- | --- | --- |
| Guardrail packs embedded in the plugin (Chock policies, chosen per project; packs are data). The first packs cover secrets and agent config, dependencies, CI workflows, Java security and accessibility regressions | Chock policies | approved, not built |
| Findings lines in the Conventional Comments form; a CWE id on security findings where one applies. Built as part of the findings-severity change | Conventional Comments (no version published); CWE | approved, not built |
| Spec wording in EARS patterns, with MUST, SHOULD and MAY as BCP 14 defines them, and acceptance examples as Given, When, Then | EARS; BCP 14 (RFC 2119 with RFC 8174); Gherkin | approved, not built |
| `decisions.md` entries in the MADR sections | MADR 4.0.0 | approved, not built |
| Export of findings as SARIF, so code-scanning viewers can show them | SARIF 2.1.0 | proposed, not approved, not built |
| The verify record also written as an unsigned attestation naming the commit and the checks | in-toto Statement v1 | proposed, not approved, not built |
| Commits in Conventional Commits form; a changelog in Keep a Changelog form | Conventional Commits 1.0.0; Keep a Changelog 1.1.0 | proposed, not approved, not built |
| Check packs that cite their sources: security from OWASP ASVS and CWE, UI from WCAG, API from an OpenAPI description | OWASP ASVS 5.0.0; WCAG 2.2; OpenAPI 3.2.1 | proposed, not approved, not built |
| The design file's visual language in the design tokens format | Design Tokens Community Group format 2025.10 | proposed, not approved, not built |
| Test evidence read from JUnit XML where the test runner writes it | JUnit XML (no official specification) | proposed, not approved, not built |

## Deliberately not used

| Standard | Why not |
| --- | --- |
| ISO/IEC/IEEE 29148 | A paid document, and heavier than the loop's spec. EARS and BCP 14 give the useful part. |
| Full arc42 or C4 documents | Heavier than the loop's plan needs. |
| TAP | No consumer in the loop. JUnit XML would cover test evidence. |
| Sigstore gitsign (commit signing) | No consumer in the loop yet. Revisit if the verify record is signed. |
| CycloneDX and SPDX (SBOM formats) | No consumer in the loop yet. |
| OpenTelemetry GenAI conventions | All of them are at Development status. Attribute names may be borrowed when spend reporting is next changed. |
| SLSA levels | The loop borrows the idea of provenance bound to an exact source revision. It claims no SLSA level. |
