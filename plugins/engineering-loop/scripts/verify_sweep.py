"""Remove the verify checkouts of a run that its record does not cite as evidence, and name any that stay."""
import contextlib
import glob
import io
import os
import re

import loop_paths
import verify_checkout

EVIDENCE = [os.path.join(*parts) for parts in (("*", "verify.md"), ("*", ".run", "progress.md"))]


def cited(folder):
    """Return (the text of every verify.md and progress.md under a project folder, the ones that could not be read).

    The text is lower case with no space or hyphen, so a name matched against it survives upper case, soft line wraps
    and either path separator.
    """
    text, unread = [], []
    for pattern in EVIDENCE:
        for path in sorted(glob.glob(os.path.join(folder, pattern))):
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
    those files cannot be read, what it cites is unknown, so every checkout of this repo is kept and returned.
    """
    parent = os.path.join(specs, loop_paths.WORKING.rstrip("/"), "verify")
    try:
        names = sorted(os.listdir(parent))
    except OSError:
        return []
    (kept, unread), left, recorded = cited(folder), [], verify_checkout.read_record()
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
