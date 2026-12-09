# Rules: [project]
<!-- A rule holds in every item, from the first to the last. An ID is P and digits only.
     Every rule names at least one enforcement. The backlog challenger reads a rule with none as blocking.
     Enforced by takes one or more of: test, guardrail: [policy id], sensitive path, check pack: [name], gate.
     From item is the item that writes the rule test; it is required when Enforced by names test. -->
| ID | Rule | Enforced by | Rule test (path) | From item |
| --- | --- | --- | --- | --- |
| P1 | [what every item must honour] | test · sensitive path | [tests/invariants/test_x.py] | W001 |

## Sensitive paths
[globs, or none]   <!-- preflight copies these into the settings file -->

## Paths the loop must not change
[globs, or none]
