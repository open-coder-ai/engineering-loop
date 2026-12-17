"""Links that git wrote as plain files (core.symlinks false, as on Windows without the privilege): where each leads."""
import re

MAX_HOPS = 40
MAX_TARGET = 4096


def absolute(text):
    """Say whether a target is absolute on any system: a leading slash or backslash, or a drive."""
    return text.startswith(("/", "\\")) or re.match(r"[A-Za-z]:", text) is not None


def target_text(path):
    """Return the target a link git wrote as a plain file holds, None when it cannot be read."""
    try:
        with open(path, "rb") as handle:
            return handle.read(MAX_TARGET + 1).decode("utf-8", "replace").strip()
    except OSError:
        return None


def leaves(link, targets):
    """Say whether the link (a path of the commit, `/` between names) would lead out of the checkout were it a link.

    `targets` is {path: target text} for every link of the commit that is a plain file here: a name on the way that is
    one of them is replaced by its target, as the system would, so `dot/..` leads out when dot is a link to `.`."""
    done, todo, hops = link.split("/")[:-1], targets[link].replace("\\", "/").split("/"), 0
    if len(targets[link]) > MAX_TARGET or absolute(targets[link]):
        return True
    while todo:
        name = todo.pop(0)
        if name in ("", "."):
            continue
        if name == "..":
            if not done:
                return True
            done.pop()
            continue
        done.append(name)
        here = "/".join(done)
        if here in targets and here != link:
            hops += 1
            text = targets[here].replace("\\", "/")
            if hops > MAX_HOPS or absolute(targets[here]):
                return True
            done.pop()
            todo = text.split("/") + todo
        elif here == link:
            return True  # a link that leads through itself
    return False
