"""Say whether a GitHub login has write access to a repository (exit 0), asking GitHub's REST API; else exit 1."""
import argparse
import re
import subprocess
import sys

import interpreter
from loop_md import console_replace

LOGIN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
REPO = re.compile(r"^([A-Za-z0-9_.-]{1,100})/([A-Za-z0-9_.-]{1,100})$")
TRUSTED = ("admin", "write")
TIMEOUT = 30


def refuse(why):
    """Print why the author is not trusted and return exit status 1."""
    print(f"not trusted: {why}", file=sys.stderr)
    return 1


def main(argv=None):
    """Return 0 only when `gh api` reports the permission admin or write for the login; 1 for anything else.

    The API's legacy permission field maps the maintain role to write and the triage role to read (GitHub REST docs,
    "Get repository permissions for a user"), so a maintainer passes and a triager does not. A [bot] login does not
    match the login pattern and is refused.
    """
    parser = argparse.ArgumentParser(description="Exit 0 only if the login has admin or write permission on the repo.")
    parser.add_argument("repo", help="owner/repo")
    parser.add_argument("login", help="the issue author's GitHub login")
    console_replace()
    args = parser.parse_args(argv)
    found = REPO.match(args.repo)
    if not found or found.group(1) in (".", "..") or found.group(2) in (".", ".."):
        return refuse(f"{args.repo!r} is not an owner/repo name")
    if not LOGIN.match(args.login):
        return refuse(f"{args.login!r} is not a valid user login (bots are refused)")
    gh = interpreter.present("gh")
    if gh is None:
        return refuse(f"could not run gh: it is not on PATH, so the permission of {args.login} on {args.repo} was not "
                      "checked, and an author nobody checked is not trusted (no gh: install the GitHub CLI, or have "
                      "a person read the request)")
    command = [gh, "api", f"repos/{args.repo}/collaborators/{args.login}/permission", "--jq", ".permission"]
    try:
        done = subprocess.run(command, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", check=False, timeout=TIMEOUT, shell=False)
    except (OSError, subprocess.SubprocessError) as error:
        return refuse(f"could not run gh: {type(error).__name__}")
    answer = done.stdout.strip()
    if done.returncode != 0:
        return refuse(f"gh api failed (exit {done.returncode}): {done.stderr.strip()[:200] or 'no message'}")
    if answer not in TRUSTED:
        return refuse(f"{args.login} has permission {answer[:20]!r} on {args.repo}, not admin or write")
    print(f"trusted: {args.login} has {answer} permission on {args.repo}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
