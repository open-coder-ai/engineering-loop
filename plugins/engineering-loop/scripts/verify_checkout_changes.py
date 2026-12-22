"""What a test run changed in a verify checkout, and which of what it added is allowed."""
import os

import verify_checkout_compare
import verify_checkout_ignored
from loop_md import is_build_output
from verify_checkout_status import PYC, build_label, compiled_without_source


def porcelain_rows(checkout):
    """Return [(code, path)] git reports for the work tree, untracked and ignored files included."""
    import verify_checkout  # at the call: verify_checkout imports this module
    entries = verify_checkout.run_git(checkout, "status", "--porcelain", "-z", "--untracked-files=all",
                                      "--ignored").split("\0")
    position, rows = 0, []
    while position < len(entries) and entries[position]:
        rows.append((entries[position][:2], entries[position][3:]))
        position += 2 if "R" in entries[position][:2] or "C" in entries[position][:2] else 1
    return rows


def plumbing_rows(checkout, sha):
    """Return the same as porcelain_rows from commands that never look inside a submodule's folder.

    A file git only finds stat-changed is hashed and left out when its content and mode are the index's.
    """
    import verify_checkout  # at the call: verify_checkout imports this module
    staged = verify_checkout.run_git(checkout, "diff-index", "--cached", "--no-renames", "--name-only", "-z",
                     "--ignore-submodules=none", sha, "--").split("\0")
    rows = [("M ", path) for path in staged if path]
    changed = verify_checkout.run_git(checkout, "diff-files", "--no-renames", "--raw", "--no-abbrev", "-z",
                      "--ignore-submodules=all").split("\0")
    for head, path in zip(changed[0::2], changed[1::2]):
        old_mode, new_mode, old_sha, _, state = head.lstrip(":").split()
        if (state != "M" or old_mode != new_mode or old_mode == "120000"
                or verify_checkout.run_git(checkout, "hash-object", "--", path).strip() != old_sha):
            rows.append((" M", path))
    others = verify_checkout.run_git(checkout, "ls-files", "--others", "-z").split("\0")
    return rows + [("??", path) for path in others if path]


def changes(checkout, sha, submodules):
    """Return (what differs from the commit, what the run added that is allowed): build output, and files the
    commit's own .gitignore files cover, but for those that would change what the tests do."""
    import verify_checkout  # at the call: verify_checkout imports this module
    tracked = set(verify_checkout.run_git(checkout, "ls-files", "-z").split("\0"))
    found, built = [], set()
    if submodules:  # a gitlink in the index: ask the same without looking inside a submodule's folder
        rows = plumbing_rows(checkout, sha) + verify_checkout_compare.rows(checkout, submodules)
    else:
        rows = porcelain_rows(checkout)
    tracked |= set(submodules.get("files", {}))
    untracked = {path for code, path in rows if code in ("??", "!!")}
    ignores = {**verify_checkout_ignored.ignore_files(checkout, sha),
               **verify_checkout_compare.ignore_files(checkout, submodules)}
    ignored = verify_checkout_ignored.covered(ignores, untracked)
    names = verify_checkout_ignored.table()
    root = os.path.realpath(checkout)
    for code, path in rows:
        if code not in ("??", "!!"):
            found.append(f"changed tracked file: {path}")
            continue
        added = os.path.join(checkout, path)
        if (os.path.islink(added) and not verify_checkout.inside(os.path.realpath(added), root)
                and not verify_checkout_ignored.interpreter_link(checkout, path, names)):
            found.append(f"unexpected untracked file: {path} (a link that leaves the checkout)")
        elif is_build_output(path):
            if compiled_without_source(path, tracked, untracked, ignored):
                found.append(f"unexpected untracked file: {path} (not a .pyc beside its tracked .py in __pycache__)")
            else:
                built.add(build_label(path))
        elif path not in ignored:
            found.append(f"unexpected untracked file: {path}")
        elif verify_checkout_ignored.changes_the_tests(path, names):
            found.append(f"unexpected untracked file: {path} (ignored by git, but it changes what the tests do)")
        elif (path.endswith(PYC) and not verify_checkout_ignored.installed(path, names)
              and compiled_without_source(path, tracked, untracked, ignored)):
            found.append(f"unexpected untracked file: {path} (compiled code with no source in the checkout)")
        else:
            built.add(path.split("/")[0] + "/" if "/" in path else path)
    return found, sorted(built)
