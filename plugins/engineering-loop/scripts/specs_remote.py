"""A person's step: give a specs repo its first remote, `origin`, at an address the person reads at the prompt.

`specs_remote.py add FOLDER URL` is a person's step (person_step.STEPS): in an agent's shell it runs only on the app's
permission prompt grant, and the prompt names the URL. The gate refuses `git remote add` in a specs repo whoever asks,
so this is the one way the loop gives one a remote. It adds `origin` to a repository that has no remote yet, at an
https or ssh address; it never changes or removes a remote that is there, and it never contacts the address.
"""
import argparse
import os
import re
import sys

import loop_md
import loop_paths
import person_step
from check_backlog_scope import agent_signal
from loop_md import console_replace

NAME = "origin"
SCP = re.compile(r"^[\w.-]+@[\w.-]+:[\w./~+-]+$")  # git@github.com:owner/name.git
URL = re.compile(r"^(?:https|ssh)://(?:[\w.-]+@)?[\w.-]+(?::\d+)?/[\w./~+-]+$")  # no password, no query, no fragment
LIMIT = 300


def url_problem(url):
    """Return why an address is not one this step adds, or None: https or ssh only, as one plain word, with no
    password, no path or file address and no helper (`ext::`), and no leading dash git would read as an option."""
    if not url or len(url) > LIMIT or url.startswith("-"):
        return "the address is empty, too long or starts with a dash"
    if not (URL.match(url) or SCP.match(url)) or "::" in url or url.lower().startswith("file:"):
        return f"{url!r} is not an https:// or ssh:// address, or an scp-style git@host:owner/name address"
    return None


def args_of(words):
    """Return (folder, url) as the prompt names them when the words are `add FOLDER URL` with a plain address, else
    None (the script refuses those words)."""
    if len(words) != 3 or words[0] != "add" or words[1].startswith("-") or url_problem(words[2]):
        return None
    return words[1], words[2]


def refusal(folder, url):
    """Return why the remote cannot be added, or None."""
    problem = url_problem(url)
    if problem:
        return problem
    if not os.path.isdir(folder):
        return f"{folder} is not a folder"
    top = loop_paths.git(folder, "rev-parse", "--show-toplevel")
    if top is None or os.path.realpath(top) != os.path.realpath(folder):
        return f"{folder} is not the top folder of a git repository (name the specs repo itself)"
    held = (loop_paths.git(folder, "remote") or "").split()
    if held:
        return (f"{folder} already has a remote ({', '.join(held)}); this step only adds the first one, and never "
                "changes or removes one")
    return None


def add(folder, url, argv):
    """A person's step: add origin to the specs repo; return the exit code."""
    signal = agent_signal()
    if signal:
        why = person_step.use_grant("specs_remote.py", argv)
        if why:
            print(person_step.refusal("add", signal, why))
            return 1
    try:
        problem = refusal(folder, url)
        if problem:
            print(f"add: REFUSED, no remote added: {problem}")
            return 2
        code, _, error = loop_paths.run_git(folder, "remote", "add", NAME, url)  # last: it changes the config
    except (loop_paths.NotSet, loop_md.GitMissing) as stop:
        print(f"add: REFUSED, no remote added: {stop}")
        return 2
    if code != 0:
        print(f"add: git refused: {error or 'no reason given'}")
        return 2
    print(f"add: {folder} now has the remote {NAME} at {url}")
    return 0


def main(argv=None):
    """Run add."""
    console_replace()
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("add")
    command.add_argument("folder", help="the specs repo's own top folder")
    command.add_argument("url", help="the https, ssh or git@host:owner/name address of its remote")
    args = parser.parse_args(argv)
    return add(args.folder, args.url, argv)


if __name__ == "__main__":
    sys.exit(main())
