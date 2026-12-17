"""`folder_backend.py snapshot` is a person's step: in an agent's shell it runs only on the app's permission prompt.

The person's step is the command line's snapshot: the Allow is the moment it is taken, and the head it prints (the
anchor a person keeps) appears in front of them. The loop's own snapshots (`check_tests_locked.py lock --folder` and the
driver's, through `do_snapshot`) are the loop's and take no grant, or runs would stop. In a person's own terminal the
command runs as it always has.
"""
import person_step
from check_backlog_scope import agent_signal


def check(argv, stop):
    """Raise `stop` with the refusal when an agent's shell runs `snapshot` with no grant from the permission prompt."""
    signal = agent_signal()
    words = person_step.lead_words("folder_backend.py", argv)
    why = person_step.use_grant("folder_backend.py", words) if signal else None
    if why:
        raise stop(person_step.refusal("snapshot", signal, why))
