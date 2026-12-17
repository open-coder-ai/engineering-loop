"""Names, patterns and refusal texts the loop gate shares."""
import os
import re

import gate_folders

LOOP_FILE = gate_folders.LOOP_FILE


UNREAD_REF = re.compile(r"[*?\[]|\{[^}]*(?:,|\.\.)[^}]*\}")  # a glob or a brace list bash expands in a ref word


BUILT = "<built-script>"


ENV_SET = "<git-env>"


COMMAND_ENV = "<command-env>"  # a variable that names a command git or a program runs (gate_commands)


UNPARSED = "<unparsed>"


STDIN_PUSH = "<stdin-push>"


STDIN_CONFIG = "<stdin-config>"


STDIN_GIT = "<stdin-git>"


POSITIONAL = "<positional>"


CARRIED = "<carried>"  # a program xargs or parallel runs on words from its input


XARGS_SHELL = "<xargs-shell>"  # xargs runs a shell or eval on words from its input, which the gate does not read


STEP_ENV = "<step-env>"  # a step script run with another loop home or specs repo than the session's (gate_step_env)


SCRIPT = "<script>"  # the text a shell -c or an eval runs, read again for what the gate does not read



EXPANSION = re.compile(r"\$|`")


GITWORD = re.compile(r"(?<![\w-])(?:git|gh)(?![\w-])", re.IGNORECASE)


WRAPPED = "<wrapper>"


BRACES = re.compile(r"\{[^{}\s]*(?:,|\.\.)[^{}\s]*\}")


CURRENT = r"git (?:branch --show-current|rev-parse --abbrev-ref HEAD|symbolic-ref --short HEAD)"


PUSH_LIKE = ("push", "send-pack", "http-push")


PR_LINK = re.compile(r"^https?://([^/?#\s]+)/([^/?#\s]+)/([^/?#\s]+)/pull/([0-9]+)/?$")


HOOKS_REFUSAL = "the loop's git hooks may only be changed by a person (core.hooksPath or a file in the hooks folder)"


ZEROS = re.compile(r"^0+$")


COMMIT_VALUES = "mFcCt"


SCRIPT_DEPTH = 3


ALIAS_DEPTH = 5


# 4: a missing gate script refuses on loop/* and project/* too; 3: project/* refused with no python too;
# 2: any name under loop/ is a loop branch; 1 (no line) knew loop/NNN-* only
HOOK_VERSION = 5


UNREADABLE = "the gate cannot read this command; write git and gh out in full"
WRITE_OUT = (" Instead: run the inner command first, as its own call, and write what it printed into this one "
             "(a commit message goes in a file: git commit -F <file>).")


SHELLS = ("bash", "sh", "zsh", "dash", "ksh")


GIT_VALUE_FLAGS = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env",
                   "--attr-source")


WINDOWS = os.name == "nt"


REDIRECTED = "<redirect>"


BARE_REFUSAL = ("setting core.bare makes git judge a loop repo's folder as a bare repo, which the gate then treats as "
                "no repo of the loop: only a person sets it.")


UNREAD_WORD = re.compile(r"[$`{*?\[\\]")  # a run-time part or a glob in an option or a key


EVAL_WORD = re.compile(r"(?<![A-Za-z0-9_])eval(?![A-Za-z0-9_])")


NETWORK_WORDS = ("fetch", "pull", "push", "ls-remote")


UNREADABLE_INPUT = ("Engineering loop: refused.\n- the gate could not read the hook input, "
                    "so it cannot check this command.")


WRITE_VALUES = {"cp": ("tS", ("--target-directory", "--suffix")), "ln": ("tS", ("--target-directory", "--suffix")),
                "install": ("tSmog", ("--target-directory", "--suffix", "--mode", "--owner", "--group")),
                "truncate": ("sr", ("--size", "--reference")), "tee": ("", ())}


COMMIT_LONG_VALUES = ("--message", "--file", "--author", "--date", "--template", "--reuse-message", "--reedit-message",
                      "--fixup", "--squash", "--cleanup", "--trailer")


SPECS_FILES = ("engineering-loop.md", ".production-key")


STATE_FILES = ("status.json", "status.md", "approval.json", "tests-lock.json")


SPEC_STATE_FILES = ("item.json", "tests-lock.json")  # a spec folder's own state: reserve and the lock script write it


STATE_REFUSAL = ("specs repo: {name} is the loop's own state: the driver and the loop's scripts write it, an agent "
                 "never does ({how}).")


HOOK_SECONDS = 60


GH_VALUE_FLAGS = ("-R", "--repo")


EDIT_VALUE_FLAGS = ("-B", "--base", "-b", "--body", "-F", "--body-file", "-t", "--title", "-a", "--add-assignee",
                    "--remove-assignee", "-l", "--add-label", "--remove-label", "-m", "--milestone", "-p",
                    "--add-project", "--remove-project", "-r", "--add-reviewer", "--remove-reviewer", *GH_VALUE_FLAGS)


MERGE_VALUE_FLAGS = ("-b", "--body", "-F", "--body-file", "-t", "--subject", "-A", "--author-email",
                     "--match-head-commit", *GH_VALUE_FLAGS)
