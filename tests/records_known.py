"""A records folder inside a made-up project, known to a test's own loop home as setup makes it known."""
import json
import os

from helpers import write

FOLDER = ".engineering-loop"


def make(case):
    """Make the records repository inside case.repo; return (it, this project's folder in it)."""
    specs = os.path.join(case.repo, FOLDER)
    os.mkdir(specs)
    write(case.repo, ".git/info/exclude", f"/{FOLDER}/\n")
    case.git("init", "-q", "-b", "main", repo=specs)
    write(specs, "README.md", "specs\n")
    case.git("add", "-A", repo=specs)
    case.git("commit", "-q", "-m", "start", repo=specs)
    return specs, os.path.join(specs, os.path.basename(case.repo))


def known(home, repo, name):
    """Write the id in both places, as setup does."""
    ident = "0123456789abcdef" * 2
    write(repo, f"{FOLDER}/.git/engineering-loop-id", ident + "\n")
    found = os.stat(os.path.join(repo, FOLDER, ".git", "engineering-loop-id"))
    write(home, "repos.json", json.dumps({"projects": {repo: {
        "specs": os.path.join(repo, FOLDER), "name": name, "root": repo, "id": ident,
        "mark": [found.st_ino, found.st_mtime_ns]}}}))
