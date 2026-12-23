# Intake step 8: preflight

8. **Preflight.** The rest of `preflight.md`: guardrails, key names, agent tool, commands allowed, budget, phases,
   and the `End-to-end tests:` line (the command each milestone's last feature runs; `none` only when nothing runs).
   Write `Outside programs:` as the preflight reads it: each program as its name, then its minimum version when it
   has one, entries separated by semicolons (`python 3.11; node 20`, or `none`); `check` refuses an entry that does not start with a program's name.
   Guardrail packs: read `${CLAUDE_SKILL_DIR}/../../guardrails/packs.json` and propose each pack whose
   `propose_when` words fit the brief, saying its `title` and `purpose`; read `guardrails/prevent.json` and tell the person
   what the hook always refuses, so they know what is covered without a choice. The person confirms or changes the list.
   Write the confirmed ids as the `· Packs:` segment of the `Guardrails:` line (`Packs: none` when they choose none;
   leave the segment out for every pack). Never put a pack in `Policies:`, which is Chock's. Name no pack from memory.
   The driver delivers each feature to the project branch by fast-forward; there is no merge setting to choose.
