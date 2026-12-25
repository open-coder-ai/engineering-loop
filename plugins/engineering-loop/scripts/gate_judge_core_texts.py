"""Refusal texts of the loop gate's judge (for gate_judge_core)."""

STDIN_GIT_REFUSAL = ("git run by xargs with its subcommand taken from stdin or from a -I placeholder, or with none "
                     "written out, could be git config, which the gate cannot read: write the subcommand out.")


STDIN_CONFIG_REFUSAL = ("git config run by xargs or parallel takes its key and value from stdin, where the gate cannot "
                        "read them (core.bare is one a loop repo's agent does not set): write the command out.")


ENV_REFUSAL = ("a git command with a VAR=value assignment before it (GIT_SSH_COMMAND, GIT_DIR, HOME, GIT_CONFIG_* and "
               "the like can run a program or move the repo); only these are let through: GIT_TERMINAL_PROMPT, "
               "LANG, LC_*, TZ, TERM, NO_COLOR, GIT_AUTHOR_* and GIT_COMMITTER_* (NAME, EMAIL, DATE), an editor or "
               "pager given true, : or cat, and GIT_TRACE*, GIT_CURL_VERBOSE, GIT_LFS_SKIP_SMUDGE set to 0, 1, true "
               "or false. No person is needed: run git with no assignment before it, the value written where it is "
               "used.")


PREFLIGHT_REPO_REFUSAL = ("preflight.py repo runs the commands a preflight.md names with no approval: it is for "
                          "intake, in the person's own session, never in an item session.")
