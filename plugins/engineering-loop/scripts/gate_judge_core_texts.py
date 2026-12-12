"""Refusal texts of the loop gate's judge (for gate_judge_core)."""

STDIN_GIT_REFUSAL = ("git run by xargs with its subcommand taken from stdin or from a -I placeholder, or with none "
                     "written out, could be git config, which the gate cannot read: write the subcommand out.")


STDIN_CONFIG_REFUSAL = ("git config run by xargs or parallel takes its key and value from stdin, where the gate cannot "
                        "read them (core.bare is one a loop repo's agent does not set): write the command out.")


ENV_REFUSAL = ("a git command with a VAR=value assignment before it (GIT_SSH_COMMAND, GIT_DIR, HOME, GIT_CONFIG_* and "
               "the like can run a program or move the repo); only GIT_TERMINAL_PROMPT is let through.")


PREFLIGHT_REPO_REFUSAL = ("preflight.py repo runs the commands a preflight.md names with no approval: it is for "
                          "intake, in the person's own session, never in an item session.")
