# Plan [feature]: [title]
<!-- template: rollback-line -->
<!-- FORMAT, what the scripts check; this is the whole contract, so never read scripts/*.py to learn it:
     - Headings exactly: `## Requirement coverage`, `## Tasks`, one `### T` + digits + `: title` heading per task, each once.
     - Name a requirement by its ID (R1) in every table and line; never write the spec's wording (a copy is refused).
     - Coverage table: one row per spec ID, no other ID, columns ID | Where | Tests to write.
       A documentation or command-line requirement with no test says `none: [why]` there; verify then accepts a command.
     - Each task: `Requirements:` (R1, R2 or R1-R3, each in the table), `Test files:` (a file belongs to one task only),
       the Sizing line ending `→ [small]` or `→ [full]`, and `Risk:`/`Checks:`; each field once.
     - The number of tasks is the number in the spec's Size line (`check_coverage.py` refuses a mismatch). -->

## How it works today
[Short: the parts of the code this touches, with file paths. Each file listed here must exist, and the plan reviewer agent reports one that does not. A file the plan creates goes on a line that says "not yet".]

## Approach
[How it will be built. Sections numbered so tasks can point to them.]

## Decisions
| # | Decision | Options rejected | Why | Confidence | Architectural impact |
| --- | --- | --- | --- | --- | --- |
| D1 | | | | high / medium / low | no / yes: asked |

## Requirement coverage
| ID | Where (files / modules) | Tests to write (kind: case) |
| --- | --- | --- |
| R1 | | unit: normal case …; unit: at, just below and just above each limit …; unit: each input missing, empty, wrong type …; each applicable pack Tests case, with real values |
| R2 | | pin: for an `Unchanged:` requirement, written against the original code and passing before any change |

## Risks and failure cases
- [What could go wrong, and what the code does about it]

## Guardrail forecast
| Task | What it will meet (policy) | Cleared by | Asked at plan stage |
| --- | --- | --- | --- |
| T03 | new dependency `x` (verify-dependency-exists) | a person adds it to the allowlist | yes |

## Tasks
<!-- Documentation, README and changelog changes the work calls for are tasks here, so they are built and verified
     with the rest. Nothing is added to the production repo after verify. -->
### T01: [title]
- Requirements: R1, R2 · Approach sections: [2.1] · After: [none | T..]   <!-- every requirement in the coverage table is named by at least one task; tasks may share one -->
- Do: [what to build]
- Reuse: [the command run and what it found: a helper in the repo, the standard library or an installed dependency that covers it, or none found]
- Smallest: [one line: why nothing smaller works]
- Done when: [tests that must pass; command to run]
- Test files: [paths, each added to by this task only] · Interfaces: [names and signatures other tasks or callers use, or none]
- Sizing: files [n: list] · module [name] · public interface [yes/no] · data or migration [yes/no] · config or CI [yes/no] → [small | full]
- Risk: [normal | high] · Checks: [areas, or none]   <!-- areas: api, ui, data, security, infra, dependencies, docs, ai. A high-risk task is never small. -->
- Type: [feat | fix | build | chore | ci | docs | style | refactor | perf | test | revert]   <!-- the type of this task's commit subject, as the rules skill's "Commit subjects" says -->
- Rollback: [how it is undone, or none: why nothing needs undoing]   <!-- only on a task whose sizing says data or migration yes; leave the line out of any other task -->
