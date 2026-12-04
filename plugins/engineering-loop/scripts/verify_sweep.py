"""Remove the verify checkouts of a run that its record does not cite as evidence, and name any that stay."""
import contextlib
import io
import os
import re

import loop_paths
import verify_checkout

def evidence(folder):
    """Return (each verify.md and .run/progress.md path in a project's item folders, the folders that cannot be listed).

    A missing project folder holds no evidence; one that is there but cannot be listed may hold some.
    """
    paths, unread = [], []

    def names(where):
        """List a folder, noting it as unread when it is there but cannot be listed."""
        try:
            return sorted(os.listdir(where))
        except FileNotFoundError:
            return []
        except OSError:
            unread.append(where)
            return []

    for name in names(folder):
        item = os.path.join(folder, name)
        if name.startswith(".") or not os.path.isdir(item):
            continue
        inside = names(item)
        paths += [os.path.join(item, "verify.md")] if "verify.md" in inside else []
        if ".run" in inside and os.path.isdir(os.path.join(item, ".run")):
            paths += [os.path.join(item, ".run", "progress.md")] if "progress.md" in names(
                os.path.join(item, ".run")) else []
    return paths, unread


def cited(folder):
    """Return (the text of every verify.md and progress.md under a project folder, what could not be read).

    The text is lower case with no space or hyphen, so a name matched against it survives upper case, soft line wraps
    and either path separator. A file or folder that cannot be read is named in the second part.
    """
    paths, unread = evidence(folder)
    text = []
    for path in paths:
        try:
            with open(path, encoding="utf-8", errors="replace") as handle:
                text.append(handle.read())
        except OSError:
            unread.append(path)
    return re.sub(r"[\s\-\u00ad\u200b]+", "", "".join(text).lower()), unread


def is_cited(name, kept):
    """Say whether the checkout's name, or its unique id part alone, appears in the cited text: in doubt, keep."""
    return name[len(verify_checkout.PREFIX):].lower() in kept


def remove(path):
    """Clean one checkout through verify_checkout; return None when it is gone, else why it is not."""
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            verify_checkout.clean(path)
    except SystemExit:
        return err.getvalue().strip() or "it was left alone"
    except Exception as error:  # a checkout that cannot be judged or removed is reported, never a crash
        return getattr(error, "strerror", None) or f"{type(error).__name__}: {error}"
    return None


def sweep(specs, folder, repo):
    """Remove each checkout of this repo under the specs repo's .run/verify that no verify.md or progress.md cites.

    Return the (path, reason) of every one that could not be removed: never silently left, never a crash. When one of
    those files, or a folder that may hold one, cannot be read, what it cites is unknown, so every checkout of this
    repo is kept and returned. A missing .run/verify holds none; one that cannot be listed is returned as itself.
    """
    parent = os.path.join(specs, loop_paths.WORKING.rstrip("/"), "verify")
    try:
        names = sorted(os.listdir(parent))
    except FileNotFoundError:
        return []
    except OSError as error:
        return [(parent, f"the verify checkout folder could not be listed ({error.strerror or error}), so any "
                         "checkout in it is left and unknown")]
    (kept, unread), left = cited(folder), []
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            recorded = verify_checkout.read_record()
    except SystemExit:  # read_record ends with stop() when the record is unreadable: keep every checkout, say so
        return [(parent, "the checkout record is unreadable, so which checkouts are this repo's is unknown and "
                         "every one in it is left")]
    for name in names:
        path = os.path.join(parent, name)
        entry = recorded.get(os.path.realpath(path))
        if not verify_checkout.CHECKOUT_NAME.match(name) or not os.path.isdir(path):
            continue
        if isinstance(entry, dict) and entry.get("repo") not in (None, os.path.realpath(repo)):
            continue  # another project's checkout, which its own run reports
        if unread:
            left.append((path, f"kept: {', '.join(unread)} could not be read, so it may cite this checkout"))
            continue
        if is_cited(name, kept):
            continue
        why = remove(path)
        if why:
            left.append((path, why))
    return left


def run(ctx):
    """Sweep for the driver's context, print each checkout still left, and return them as status rows."""
    left = sweep(ctx["specs"], ctx["folder"], ctx["production"]) if ctx.get("specs") else []
    for path, why in left:
        print(f"finish: verify checkout NOT removed: {path} ({why})")
    return [{"path": path, "reason": why} for path, why in left]
