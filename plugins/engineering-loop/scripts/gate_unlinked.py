"""What the hook does where it cannot read a call as a person's shell command: a loop/ branch with no link record
for the repo, and the paths a PowerShell call names (the gate reads only POSIX shell, so these are judged unread)."""
import interpreter
import os
import re

from gate_base import WINDOWS, head_branch, loop_branch
from gate_gitrepo import nearest_folder, program_name, programs, watching


UNLINKED_REFUSAL = ("Engineering loop: refused. This repo is on {branch}, a branch only the loop makes, but the gate "
                    "has no link record for it (the loop home's repos.json is missing or the loop home is not the one "
                    "`loop_paths.py set` wrote, for example ENGINEERING_LOOP_HOME is unset here). Until it is linked "
                    "git and gh commands here are refused, because the gate cannot tell which rules apply. A person "
                    "runs `{step}` for this repo from the terminal the loop runs in, or sets "
                    "ENGINEERING_LOOP_HOME as that terminal has it.")


def on_loop_branch(repo):
    """Return the checked-out branch when it is under loop/ (a name only the loop makes), else ''. project/ is not
    included: an ordinary repo may have a branch of that name, and the loop's own project branches are known repos."""
    try:
        branch = head_branch(repo)
        return branch if loop_branch(repo) is not None else ""
    except Exception:  # noqa: BLE001 - no git or no repo here: the other checks answer, this one adds nothing
        return ""


def runs_git_or_gh(command, repo):
    """Say whether a shell command runs git or gh anywhere (wrappers followed); a command that cannot be split says
    yes, as everywhere the gate cannot read."""
    try:
        return any(program_name(words[0]) in ("git", "gh") for words, _, _ in programs(command, repo) if words)
    except Exception:  # noqa: BLE001 - what cannot be read counts as a git call here
        return True


def link_step():
    """Return the command a person runs to link this repo to its specs repo."""
    return interpreter.script_command(os.path.join(os.path.dirname(os.path.abspath(__file__)), "loop_paths.py"), "set")


def unlinked_refusal(command, repo):
    """Return the refusal for a git or gh command in a repo on a loop/ branch that the gate does not know
    (no link record), else ''. Other commands, and any branch the loop does not make, pass untouched."""
    branch = on_loop_branch(repo)
    return UNLINKED_REFUSAL.format(branch=branch, step=link_step()) if branch and runs_git_or_gh(command, repo) else ""


POWERSHELL_WORD = re.compile(r"""'([^']*)'|"([^"]*)"|([^\s;|&(){}'",]+)""")


def powershell_paths(command):
    """Return each word of a PowerShell call that can name a path (it holds a separator, a ~, a drive or is . or ..),
    a variable or an expression left out: a path built at run time is not read (best effort)."""
    found = []
    for quoted, double, bare in POWERSHELL_WORD.findall(command):
        word = quoted or double or bare
        word = word.split(":", 1)[1] if re.match(r"^-\w+:.", word) else word  # -Path:value
        if not word or word.startswith("-") or any(mark in word for mark in ("$", "`", "*", "?")):
            continue
        if re.search(r"[/\\~]", word) or re.match(r"^[A-Za-z]:", word) or word in (".", ".."):
            found += [word, word.replace("\\", "/")] if not WINDOWS else [word]
    return list(dict.fromkeys(found))


def powershell_names_known(command, repo):
    """Return the first word of a PowerShell call that names a folder the loop judges (a repo it knows, a dry run's
    sandbox, a folder-mode project), else ''. Words are read against the call's own folder."""
    for word in powershell_paths(command):
        try:
            folder = nearest_folder(repo, os.path.expanduser(word))
            if folder and watching(folder):
                return word
        except (OSError, ValueError):
            continue
    return ""
