# Build step 6: the security review

Start `engineering-loop:security-reviewer-agent` at
the same time as the reviewer, in its own session, and start both in one message, before either returns, with only the base commit and that command, the path of spec.md (its requirements and constraints), the path of the file (`--out`) with the Code and Review sections
of the security pack and of the dependencies pack when a dependency changed (`python "[plugin scripts path]/select_checks.py" diff ...
--section Code --section Review --only security,dependencies`), and the path of `findings-format.md` →
`[spec-folder]/.run/handoff/T[nn]/findings-security.md`. Give
neither reviewer the other's findings. Its RUN-LOG line names its own findings file (`findings-security.md`).
The fix round starts only after both have returned and both replies are saved.
