---
name: harden
description: Attack your own code in a sealed copy, then fix.
argument-hint: "[folder | base commit]"
disable-model-invocation: true
---

# Harden: suspect, prove by attacking a sealed copy, close, keep the test

Input: $ARGUMENTS

`R` is `[python] "${CLAUDE_SKILL_DIR}/../../scripts/attack_round.py"`, run from the person's project; `[python]`
is `python3`, else `python` or `py -3`.

1. A folder of this project: `R start --folder [folder]`. A commit or a pull request of this project: check out its
   branch, then `R start --base [the commit it starts from]`. Anything else (an address, a server, another
   repository, an account): refuse.
2. Do the one thing each `Next:` line says, then run `R` as it says. `R next` prints it again. Each agent it names
   (`engineering-loop:free-reader-agent`, `engineering-loop:attacker-agent`, `engineering-loop:implementer-agent`)
   is a new one, given only what the line names: no plan, history or notes from whoever wrote the code.
   - If the task has a plan that promises protections (who may do what, what is refused), add them to `suspects`
     with `--promised [a file, one a line]`.
   - The attacker returns `NO TEST:`: run `R record [number] --no-test "[its reason]"`.
3. Never edit the record, a test the round added, or the sealed copy yourself. Never run an attack test outside
   `R`. `stopped:` is final: say it to the person; do not work around it.
4. A fix that removes or loosens a security check: show it to the person and wait for their yes.
5. After `finish`: commit the tests and fixes on a new branch and open one pull request holding the printed report,
   unchanged, and leave it to the person.

Without a test that got in, nothing is called a fault; without one that held, nothing is called tried.
