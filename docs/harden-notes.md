# Harden: notes for the next change

Not for release as it is. A test that shows a protection is missing counts as "gets in", also where nobody promised
that protection. Next time the attacker gets only stated promises (`suspects --promised`, which is there already).

Two faults of the program, not yet repaired:

- **The check for hollow tests removes too little.** It takes away only source files with a listed framework's suffix
  (`.py`, `.js`, `.mjs`, `.cjs`, `.ts`, `.go`). A Python test about code in another language keeps that code, so its
  honest case still passes and the test is always refused.
- **A language without a runner is named too late.** `start` should say so; today it shows only after the reader's
  work, when the attacker's test is refused.
