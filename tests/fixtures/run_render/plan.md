# Plan 001: Export

## Approach
### 2.1 Rows
Stream the rows.

#### 2.1.1 Header
Fixed.

### 3 Other
Unrelated.

## Requirement coverage
| ID | Where | Tests to write |
| --- | --- | --- |
| R1 | export.py | unit: normal |

## Tasks
### T01: export rows
- Requirements: R1 · Approach sections: none · After: none
- Do: export the report
- Sizing: files [2: src/export.py, tests/test_export.py] · module [src] → [small]

### T02: export header
- Requirements: R1, R2 · Approach sections: [2.1, 9.9] · After: T01 · Checks: none
- Do: add the header
- Sizing: files [1: src/export.py] · module [src] → [full]
