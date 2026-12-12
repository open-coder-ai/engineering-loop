# Plan feature: CSV delimiter
<!-- template: rollback-line -->

## How it works today
`src/export.py` holds `export_rows(rows, delimiter=",")`; `tests/test_export.py` tests the comma case.

## Approach
1. Join the cells with the delimiter the caller gives.
2. Any single character is accepted as the delimiter; no list is kept.

## Decisions
| # | Decision | Options rejected | Why | Confidence | Architectural impact |
| --- | --- | --- | --- | --- | --- |
| D1 | Keep the parameter on the existing function | a new function | smallest change | high | no |

## Requirement coverage
| ID | Requirement (exact wording from the spec) | Where (files / modules) | Tests to write (kind: case) |
| --- | --- | --- | --- |
| R1 | When `export_rows` is called with `delimiter=";"`, every cell is joined by `;` | src/export.py | unit: semicolon case |
| R2 | Unchanged: with no delimiter given, rows are joined by `,` as today | src/export.py | pin: comma case, passing before any change |

## Risks and failure cases
- A cell holding the delimiter is not quoted; the spec leaves that out.
- Reading note, quoted from the import-spec skill; it is not an open question here:

> Questions: each [NEEDS CLARIFICATION: x] in spec.md or plan.md, as spec.md: x or plan.md: x.

| Example input line | What import-spec does |
| --- | --- |
| FR-003: sign in by [NEEDS CLARIFICATION: method not stated] | asks the question, once |

## Tasks
### T01: Accept the delimiter
- Requirements: R1, R2 · Approach sections: [1] · After: none
- Do: join the cells of each row with `delimiter`.
- Reuse: grep for "join" in `src/` found only this function.
- Smallest: the parameter already exists; only a test for it is missing.
- Done when: `python3 -m unittest discover -s tests` passes.
- Test files: tests/test_export.py · Interfaces: none
- Sizing: files [2: src/export.py, tests/test_export.py] · module [export] · public interface [no] · data or migration [no] · config or CI [no] → small
- Risk: normal · Checks: none
- Type: feat
