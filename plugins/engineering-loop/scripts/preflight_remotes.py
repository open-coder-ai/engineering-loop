"""One line that says a project run needs a remote on the specs repo and on the production repo, with the fix."""
import loop_paths
from onboard_remote import is_path
from preflight_repo import add_hint

NEEDS = "preflight: needs: a project run needs a specs repo and a production repo each with a remote (https or ssh): "


def missing(repo, specs_top):
    """Return the one line naming what lacks a usable remote (with the fix), or None when both have one."""
    found = []
    origin = loop_paths.git(repo, "remote", "get-url", "origin")
    if origin is None:
        found.append("the production repo has no origin: git remote add origin <address of its GitHub repository>")
    elif is_path(origin):
        found.append(f"the production repo's origin {origin} is a local path, which the loop's own git cannot read: "
                     "point origin at its https or ssh address")
    remotes = (loop_paths.git(specs_top, "remote") or "").split() if specs_top else []
    if not specs_top:
        found.append("no specs repo is set: run the setup skill")
    elif not remotes:
        found.append("the specs repo has no remote (a person's step, at the app's permission prompt): "
                     + add_hint(specs_top))
    elif is_path(loop_paths.git(specs_top, "remote", "get-url", remotes[0]) or ""):
        found.append("the specs repo's remote is a local path, which the loop's own git cannot read: "
                     "a person points it at an https or ssh address")
    return NEEDS + "; ".join(found) if found else None


def for_context(ctx):
    """Return the line for a preflight context (its production repo and split folder), or None when it has none."""
    if "root" not in ctx or "folder" not in ctx:
        return None
    return missing(ctx["root"], loop_paths.git(ctx["folder"], "rev-parse", "--show-toplevel"))


def specs_of(repo, specs=None):
    """Return the specs repo's top folder as the loop resolves it, or None when none is set."""
    try:
        return loop_paths.resolve(repo, specs)["specs"]
    except loop_paths.NotSet:
        return None


def remotes_mode(repo, specs=None):
    """The `remotes` mode: print the one line and return the exit code (0 when both repos have a remote)."""
    line = missing(repo, specs_of(repo, specs))
    print(line or "preflight: remotes: pass (the specs repo and the production repo each have a remote)")
    return 1 if line else 0
