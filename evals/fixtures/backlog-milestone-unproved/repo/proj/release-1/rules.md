# Rules: notes
| ID | Rule | Enforced by | Rule test (path) | From item |
| --- | --- | --- | --- | --- |
| P1 | Every item keeps the unit tests green | gate | | |
| P2 | Search p95 stays under 300 ms | test | tests/test_speed.py | search |

## Quality targets
| Quality | Target (number, or "no target") | Rule |
| --- | --- | --- |
| search speed | p95 under 300 ms | P2 |

## Sensitive paths
none

## Paths the loop must not change
none
