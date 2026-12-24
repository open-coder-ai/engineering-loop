---
name: harden
description: Attack your own code in a sealed copy, then fix.
argument-hint: "[folder | base commit]"
disable-model-invocation: true
---

# Harden: simulate an attack as a test, close the hole, keep the test

Input: $ARGUMENTS

`R` is `[python] "${CLAUDE_SKILL_DIR}/../../scripts/attack_round.py"`, run from the person's project; `[python]`
is `python3`, else `python` or `py -3`.

1. A folder of this project: `R pick --folder [folder]`. A commit or a pull request of this project: check out its
   branch, then `R pick --base [the commit it starts from]`. Anything else (an address, a server, another
   repository, an account): refuse.
2. Do the one thing each `Next:` line says, then run `R` as it says. `R next` prints it again.
   - `attacker-agent`: a new `engineering-loop:attacker-agent` each time, given only what the line names. No plan,
     diff, history or notes from whoever wrote the code.
   - coder: a new `engineering-loop:implementer-agent`, given only what the line names.
3. Never edit the record, a test the round added, or the sealed copy yourself. Never run an attack test outside
   `R`. `stopped:` is final: say it to the person; do not work around it.
4. After `finish`: commit the tests and fixes on a new branch and open one pull request holding the printed lines, and
   leave it to the person. An open or `not run` line stays in the pull request, in those words.

A card with no proof is never called a vulnerability.
