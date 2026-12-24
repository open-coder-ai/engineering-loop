---
name: harden
description: Attack your own code in a sealed copy, then fix.
argument-hint: "[folder | base commit]"
disable-model-invocation: true
---

# Harden

Input: $ARGUMENTS

`R` is `[python] "${CLAUDE_SKILL_DIR}/../../scripts/attack_round.py"`, run from the person's project; `[python]`
is `python3`, else `python` or `py -3`.

1. This project's folder: `R start --folder [folder]`. A commit or pull request of it: check out its branch,
   `R start --base [the commit it starts from]`. Anything else (an address, a server, another repository, an
   account): refuse.
2. Do what each `Next:` line says, then run `R` as it says. Every agent it names
   (`engineering-loop:free-reader-agent`, `engineering-loop:attacker-agent`, `engineering-loop:implementer-agent`)
   is new and gets only what the line names.
   - A plan that promises protections (who may do what, what is refused): `suspects --promised [file, one a line]`.
   - The attacker returns `NO TEST:`: `R record [number] --no-test "[its reason]"`.
3. Never edit the record, a kept test or the sealed copy. Never run an attack test outside `R`. `stopped:` is
   final: tell the person.
4. A fix that removes or loosens a security check: show it to the person and wait for their yes.
5. After `finish`: commit tests and fixes on a new branch, open one pull request holding the report, unchanged,
   and leave it to the person.
