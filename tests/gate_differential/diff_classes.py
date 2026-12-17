"""Gate differential harness: the gate's refusals that are by design, so a correct command refused with one is no bug.

Each is a documented "write it out literally" or "cannot read" refusal (gate-layers.md, SECURITY.md): the gate refuses
what it cannot read in a known repo rather than guess.
"""
BY_DESIGN = ("cannot read", "literally", "write the options out", "write git and gh out in full", "built at run time",
             "takes its words from stdin", "PowerShell", "--config-env takes its value", "with push in its value",
             "can make git run a command", "--git-dir, --work-tree or --namespace", "VAR=value assignment",
             "through a word the gate cannot read",
             "clears or changes the marker that tells a person's step")  # env -i, env -u CLAUDECODE: never agent work


def by_design(reason):
    """Say whether a refusal's reason is one of the by-design refusals."""
    return any(text in reason for text in BY_DESIGN)


# Refused on purpose though git runs elsewhere: a login shell (su -l, su -, su --login) starts in the user's home,
# chroot runs in its new root, and find -execdir or -okdir runs in each found file's folder. The gate cannot see
# that folder, and it could be the repo, so it reads the command as run here.
CONSERVATIVE = ("su -l ", "su - ", "su --login ", "chroot ")
ELSEWHERE = (" -execdir ", " -okdir ")


def conservative(command):
    """Say whether a command is one the gate refuses on purpose although git would run it outside the repo."""
    return command.startswith(CONSERVATIVE) or any(text in command for text in ELSEWHERE)
