"""The one push to the default branch a person may allow at the permission prompt: a new project's bootstrap commits.

A new repository needs its CI workflow, test folders and one passing test on the default branch before the split is
approved (the intake drafts them). The gate refuses every push onto the default branch; this is the single exception,
and it is a person's step, not the agent's: the hook answers `ask`, naming the remote, the branch and the commits and
files pushed, and the person's Allow is the push. Deny and nothing is pushed.

It holds only when every one of these is true, and otherwise the push is refused as before:
- the command is exactly `git push [-u] origin <default branch>`: one simple command, no other refspec, no force, no -C,
  no variable, no second command (the prompt shows the command whole);
- the repo is one the loop knows, this is not an item session, and no split of its project has an approval.json or a
  status.json (the person's approval of a split ends the exception);
- origin exists, and the branch exists here with commits origin does not have (what the prompt lists);
- the permission mode assures a prompt (person_step.mode_refusal): in a headless run nobody can Allow it, and the
  push is refused with the default branch's own refusal.
The gate cannot tell who wrote the commits: the prompt lists them for the person to read. It guards a cooperating
agent only (SECURITY.md).
"""
import os
import re

import gate_unread
import loop_paths
import person_step
from gate_base import check_clock, git
from gate_gitrepo import default_names, known

# one line: spaces and tabs between the words, never a newline (the shell would run two commands)
PUSH = re.compile(
    r"[ \t]*git[ \t]+push(?:[ \t]+(?:-u|--set-upstream))?[ \t]+origin[ \t]+([A-Za-z0-9][A-Za-z0-9._-]*)[ \t]*\Z")
ACTIVE = {"facts": None}  # set by the hook for the one call it judges
SUBJECTS, FILES, WIDTH, DEPTH = 10, 30, 80, 3  # commits and files the prompt lists, their width, folder depth
STATE = ("approval.json", "status.json")


def plain(text):
    """Return text with every control character as an escape and cut to WIDTH: a commit's words are the author's."""
    text = "".join(char if char.isprintable() else "\\x%02x" % ord(char) for char in str(text))
    return text if len(text) <= WIDTH else text[:WIDTH - 3] + "..."


def approved(top):
    """Say whether a split of the repo's project has an approval or status file, or this cannot be told (then true)."""
    try:
        folder = loop_paths.locate(top, owners=False)["folder"]
        for root, dirs, files in os.walk(folder):
            check_clock()  # a very wide project is not walked past the hook's time: it then counts as approved
            dirs[:] = [name for name in dirs if not name.startswith(".")]
            if any(name in files for name in STATE):
                return True
            if os.path.relpath(root, folder).count(os.sep) >= DEPTH:
                dirs[:] = []
    except Exception:  # noqa: BLE001 - a project the gate cannot read is not one it lets a push through for
        return True
    return False


def lines(top, *args):
    """Return the non-empty output lines of a git command run in the repo, or [] when it fails."""
    return [line for line in (git(top, *args, check=False) or "").splitlines() if line.strip()]


def candidate(command, repo, mode):
    """Return the facts of the bootstrap push a command is (the repo's top, branch, address, base, commits, files and
    count), else None: the command is then judged as any push."""
    hit = PUSH.fullmatch(command) if person_step.mode_refusal(mode) is None else None
    top = loop_paths.production_root(repo) if hit else None
    if not hit or not top or gate_unread.item_session() or not known(top) or hit.group(1) not in default_names(top):
        return None
    branch = hit.group(1)
    head = (git(top, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}^{{commit}}", check=False) or "").strip()
    if not head or approved(top):
        return None
    base = (git(top, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{branch}^{{commit}}",
                check=False) or "").strip()
    span = f"{base}..{head}" if base else head
    address = (git(top, "remote", "get-url", "--push", "origin", check=False) or "").strip()
    count = (git(top, "rev-list", "--count", span, check=False) or "0").strip()
    if not address or not count.isdigit() or not int(count):
        return None
    return {"top": os.path.realpath(top), "branch": branch, "head": head, "base": base, "count": int(count),
            "address": address,
            "commits": lines(top, "log", f"-n{SUBJECTS}", "--format=%h %s", span),
            "files": list(dict.fromkeys(lines(top, "log", "--name-only", "--format=", span)))}


def allows(where, source, destination):
    """Say whether the judge may let this push through to the prompt: it is the call's bootstrap push, to the letter."""
    facts = ACTIVE["facts"]
    top = loop_paths.production_root(where) if facts else None
    return bool(facts and top and os.path.realpath(top) == facts["top"] and source == destination == facts["branch"])


def ask_reason(facts):
    """Return the text the person reads in the permission prompt for the bootstrap push."""
    shown = [plain(line) for line in facts["commits"]]
    more = facts["count"] - len(shown)
    files = [plain(name) for name in facts["files"][:FILES]]
    onto = f"on top of origin's {facts['base'][:12]}" if facts["base"] else "which origin does not have yet"
    return (f"Engineering loop: a person's step (git push origin {facts['branch']}). Allowing it is your decision as "
            f"the person: it will push {facts['count']} commit(s) of the default branch {facts['branch']} (now at "
            f"{facts['head'][:12]}, {onto}) to {plain(facts['address'])}, "
            f"the project's first push, before any split is approved. Commits: {'; '.join(shown)}"
            f"{f'; and {more} more' if more > 0 else ''}. Files: {', '.join(files)}"
            f"{', and more' if len(facts['files']) > FILES else ''}. Choose Allow only if you have read the commits "
            "and the files; the agent pushes nothing else to the default branch. Deny and nothing is pushed.")
