# Rules: [project]
<!-- A rule holds in every item, from the first to the last. An ID is P and digits only.
     Every rule names at least one enforcement. The backlog challenger reads a rule with none as blocking.
     Enforced by takes one or more of: test, guardrail: [policy id], sensitive path, check pack: [name], gate.
     From item is the item that writes the rule test; it is required when Enforced by names test. -->
| ID | Rule | Enforced by | Rule test (path) | From item |
| --- | --- | --- | --- | --- |
| P1 | [what every item must honour] | test · sensitive path | [tests/invariants/test_x.py] | W001 |

## Quality targets
<!-- One row per quality the brief's goals care about (speed, size, accuracy, cost, availability...). Target is a
     number with its unit ("p95 under 300 ms") or the words "no target"; never a word like "fast". A number is
     held by a rule above (its ID in Rule). "no target" has Rule `none` and a decision in `decisions.md` that
     gives the reason. -->
| Quality | Target (number, or "no target") | Rule |
| --- | --- | --- |
| [quality] | [number and unit, or no target] | P1 |

## Sensitive paths
[globs, or none]   <!-- preflight copies these into the settings file -->

## Paths the loop must not change
[globs, or none]
