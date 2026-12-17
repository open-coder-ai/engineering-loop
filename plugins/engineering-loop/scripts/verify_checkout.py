"""Give the verifier a fresh checkout of exactly the stamped commit, and prove the run left its files alone."""
import argparse
import json
import os
import posixpath
import re
import secrets
import subprocess
import sys
import tempfile

import loop_paths
import suite_clone
from loop_md import console_replace, is_build_output, stop

MARKER = "engineering-loop-verify-checkout"
RECORD = loop_paths.CHECKOUT_RECORD
FULL_SHA = re.compile(r"^[0-9a-f]{40}$")
PYC = (".pyc", ".pyo")
PREFIX = "engineering-loop-verify-"
CHECKOUT_NAME = re.compile(r"^engineering-loop-verify-[a-z0-9_]{8}$")


def git(folder, *args):
    """Run git in a folder with no GIT_* variable (suite_clone.git_environment, as cut's own git calls) and return the
    finished process, or stop when git is missing."""
    try:  # loop_paths.run_in: in a specs repo no hook, no program, and the config is checked first
        return loop_paths.run_in(folder, args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                 check=False, timeout=600, env=suite_clone.git_environment(args))
    except loop_paths.NotSet as error:
        stop(str(error))
    except subprocess.TimeoutExpired:
        stop("git did not finish in 600 seconds (a pipe where git reads a file of the checkout?)")
    except OSError:
        stop("git is not available")


def run_git(folder, *args):
    """Run git as above and return its stdout, or stop with one line when it fails."""
    result = git(folder, *args)
    if result.returncode != 0:
        stop(f"git {' '.join(args)}: {result.stderr.strip() or result.stdout.strip()}")
    return result.stdout


def record_path():
    """Return the file that lists the checkouts prepare made, in the person's own loop folder."""
    return os.path.join(loop_paths.home(), RECORD)


def read_record():
    """Return {real path: {token, repo}} of the checkouts prepare made; {} only when the file is absent."""
    path = record_path()
    try:
        with open(path, encoding="utf-8") as handle:
            found = json.load(handle)["checkouts"]
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, KeyError, TypeError) as error:
        stop(f"the checkout record {path} is unreadable ({error.__class__.__name__}); refusing to replace it")
    if not isinstance(found, dict):
        stop(f"the checkout record {path} is not a table of checkouts; refusing to replace it")
    return found


def write_record(checkouts):
    """Save the record whole or not at all, or stop with one line when it cannot be written."""
    path = record_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        loop_paths.replace_record(path, json.dumps({"checkouts": checkouts}, indent=1))
    except OSError as error:
        stop(f"the checkout record {path} cannot be written: {error.strerror}")


def marker_path(checkout):
    """Return where a checkout records its commit and token: inside .git, never in the tree."""
    return os.path.join(checkout, ".git", MARKER)


def recorded_commit(checkout):
    """Return (commit, token) a checkout was prepared with, or stop when the folder is not one of ours."""
    try:
        with open(marker_path(checkout), encoding="utf-8") as handle:
            lines = handle.read().split()
    except OSError:
        lines = []
    if not lines:
        stop(f"{checkout} is not a verify checkout (no marker): left alone")
    return lines[0], lines[1] if len(lines) > 1 else ""


def trusted_commit(checkout):
    """Return (the commit prepare recorded, why the checkout's own marker cannot be believed or None).

    The commit is the one in the record in the loop's home, which an edit of the checkout cannot reach; the marker
    inside the checkout must say the same, or it was rewritten. A checkout prepared before the record kept the
    commit is read from its marker alone.
    """
    marker, token = recorded_commit(checkout)
    entry = read_record().get(os.path.realpath(checkout))
    kept = entry.get("commit") if isinstance(entry, dict) else None
    if not isinstance(kept, str):
        return marker, None
    if marker != kept or entry.get("token") != token:
        return kept, f"the checkout's marker names {marker}, but the record in the loop's home names {kept}"
    return kept, None


def hidden_from_status(checkout):
    """Return the tracked files git is told not to look at (skip-worktree: S, assume-unchanged: a lowercase tag), or
    marks any other way than the plain H of a file it checked out; whatever they hold."""
    entries = run_git(checkout, "ls-files", "-v", "-z").split("\0")
    return [entry[2:] for entry in entries if entry and entry[:1] != "H"]


def inside(folder, parent):
    """Say whether a folder is the parent or below it; folders on different drives never are."""
    folder, parent = os.path.realpath(folder), os.path.realpath(parent)
    if os.path.splitdrive(folder)[0].lower() != os.path.splitdrive(parent)[0].lower():
        return False
    try:
        return os.path.normcase(os.path.commonpath([folder, parent])) == os.path.normcase(parent)
    except ValueError:
        return False


def refuse_outside_the_commit(target, sha):
    """Stop when the commit has a submodule, or a symbolic link that leaves the checkout."""
    entries = run_git(target, "ls-tree", "-r", "-z", sha).split("\0")
    for entry in entries:
        mode, _, rest = entry.partition(" ")
        if mode == "160000":
            stop("submodules are not supported in a fresh checkout; cannot tell: " + rest.split("\t", 1)[-1])
    return [entry.split("\t", 1)[1] for entry in entries if entry.startswith("120000 ")]


def refuse_escaping_links(target, links):
    """Stop when a symbolic link in the checkout is absolute or resolves to somewhere outside it.

    A link git wrote as a plain file holding its target (core.symlinks false, as on Windows without the privilege)
    points nowhere, so it is skipped.
    """
    root = os.path.realpath(target)
    for path in links:
        link = os.path.join(target, path)
        if not os.path.islink(link):
            continue
        if os.path.isabs(os.readlink(link)):
            stop(f"{path} is an absolute symbolic link: its target is outside the checkout")
        real = os.path.realpath(link)
        if not inside(real, root):
            stop(f"{path} is a symbolic link that leaves the checkout")


def default_parent(repo):
    """Return the folder a checkout goes in by default: the specs repo's .run/verify, which a session may use."""
    try:
        specs = loop_paths.locate(repo)["specs"]
    except loop_paths.NotSet:
        return tempfile.gettempdir()
    parent = os.path.join(specs, loop_paths.WORKING.rstrip("/"), "verify")
    try:
        os.makedirs(parent, exist_ok=True)
    except OSError:
        return tempfile.gettempdir()
    if git(specs, "check-ignore", "-q", parent).returncode == 1:
        try:  # the real git folder, validated by loop_paths (git itself answers with its private copy)
            exclude = os.path.join(loop_paths.git_dirs(specs)[0], "info", "exclude")
            os.makedirs(os.path.dirname(exclude), exist_ok=True)
            with open(exclude, "a", encoding="utf-8") as handle:
                handle.write("\n" + loop_paths.WORKING + "\n")
        except (OSError, loop_paths.NotSet):
            return tempfile.gettempdir()
    return parent


def prepare(repo, commit, into):
    """Clone the repo without sharing files or index, check out the commit detached, and record it."""
    sha = run_git(repo, "rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}").strip()
    if not FULL_SHA.match(sha):
        stop(f"{commit} is not a commit")
    top = run_git(repo, "rev-parse", "--show-toplevel").strip()
    parent = os.path.abspath(into) if into else default_parent(repo)
    if not os.path.isdir(parent):
        stop(f"{parent} is not an existing folder to create the checkout in")
    if inside(parent, top):
        stop(f"{parent} is the repository's working tree or inside it")
    try:
        target = tempfile.mkdtemp(prefix=PREFIX, dir=parent)
    except OSError as error:
        stop(f"a checkout cannot be created in {parent}: {error.strerror}")
    token = secrets.token_hex(16)
    loop_paths.trust_checkout(target)  # made here, in a folder this process just created: its own repository
    loop_paths.trust_local(top)  # the driver's own repo: its local path is a remote this process chose
    try:
        run_git(os.getcwd(), "clone", "--quiet", "--no-local", "--no-checkout", top, target)
        if git(target, "cat-file", "-e", f"{sha}^{{commit}}").returncode != 0:
            run_git(target, "fetch", "--quiet", top, sha)
        links = refuse_outside_the_commit(target, sha)
        run_git(target, "checkout", "--quiet", "--detach", sha)
        refuse_escaping_links(target, links)
        try:
            suite_clone.cut(target)  # the tests run here too: no route back to the production clone or its remote
        except suite_clone.Failed as error:
            stop(str(error))
        with open(marker_path(target), "w", encoding="utf-8") as handle:
            handle.write(f"{sha}\n{token}\n")
    except BaseException:
        loop_paths.rmtree(target, ignore_errors=True)
        raise
    try:
        with loop_paths.exclusive(loop_paths.home(), "the checkout registry"):
            checkouts = read_record()
            checkouts[os.path.realpath(target)] = {"token": token, "repo": os.path.realpath(top), "commit": sha}
            write_record(checkouts)
    except BaseException:
        loop_paths.rmtree(target, ignore_errors=True)
        raise
    print(f"checkout: {target}")
    print(f"commit: {sha}")
    return 0


def build_label(path):
    """Return the shortest folder or file of a path that is build output, to name what setup produced."""
    parts = path.replace("\\", "/").split("/")
    for count in range(1, len(parts) + 1):
        name = "/".join(parts[:count])
        if is_build_output(name + "/_" if count < len(parts) else name):
            return name
    return path


def compiled_without_source(path, tracked, built=()):
    """Say whether an untracked path is a .pyc outside __pycache__, or one with no .py of its module beside it.

    The .py is a tracked file, or an untracked one in `built` (the untracked paths that are build output), as a
    verifier's scratch copy under build/scratch is.
    """
    parts = path.replace("\\", "/").split("/")
    if "__pycache__" not in parts and not path.endswith(PYC):
        return False
    if len(parts) < 2 or parts[-2] != "__pycache__" or not parts[-1].endswith(PYC):
        return True
    source = "/".join([*parts[:-2], parts[-1].split(".")[0] + ".py"])
    return source not in tracked and not (source in built and is_build_output(source))


def changes(checkout):
    """Return (what differs from the commit, build output allowed): tracked changes and files not build output."""
    entries = run_git(checkout, "status", "--porcelain", "-z", "--untracked-files=all", "--ignored").split("\0")
    tracked = set(run_git(checkout, "ls-files", "-z").split("\0"))
    found, built, position, rows = [], set(), 0, []
    while position < len(entries) and entries[position]:
        rows.append((entries[position][:2], entries[position][3:]))
        position += 2 if "R" in entries[position][:2] or "C" in entries[position][:2] else 1
    untracked = {path for code, path in rows if code in ("??", "!!")}
    for code, path in rows:
        if code not in ("??", "!!"):
            found.append(f"changed tracked file: {path}")
        elif not is_build_output(path):
            found.append(f"unexpected untracked file: {path}")
        elif compiled_without_source(path, tracked, untracked):
            found.append(f"unexpected untracked file: {path} (not a .pyc beside its tracked .py in __pycache__)")
        else:
            built.add(build_label(path))
    return found, sorted(built)


def status(checkout):
    """Exit 0 when the checkout still holds the recorded commit and nothing but build output was added."""
    recorded_commit(checkout)  # stops when the folder has no marker
    loop_paths.trust_checkout(checkout)  # it has prepare's marker: guarded as a checkout before any git
    recorded, why = trusted_commit(checkout)
    head = run_git(checkout, "rev-parse", "HEAD").strip()
    found = [f"HEAD moved: {head} is not {recorded}"] if head != recorded else []
    found += [f"checkout record rewritten: {why}"] if why else []
    more, built = changes(checkout)
    more += [f"tracked file hidden from git status: {name}" for name in hidden_from_status(checkout)]
    for line in found + more + [f"build output: {name}" for name in built]:
        print(line)
    return 1 if found + more else 0


def clean(checkout):
    """Remove a checkout only when prepare recorded it and its marker token matches; anything else exits 2."""
    if os.path.islink(checkout.rstrip(os.sep) or os.sep):
        stop(f"{checkout} is a symbolic link: left alone")
    real = os.path.realpath(checkout)
    with loop_paths.exclusive(loop_paths.home(), "the checkout registry"):
        return clean_recorded(checkout, real)


def clean_recorded(checkout, real):
    """Do clean's checks and removal with the record locked."""
    checkouts = read_record()
    entry = checkouts.get(real)
    if not isinstance(entry, dict) or not isinstance(entry.get("token"), str) or not isinstance(entry.get("repo"), str):
        stop(f"{checkout} is not a checkout this machine's verify_checkout.py prepared: left alone")
    if not CHECKOUT_NAME.match(os.path.basename(checkout.rstrip(os.sep))) or not CHECKOUT_NAME.match(
            os.path.basename(real)):
        stop(f"{checkout} is not named like a folder prepare creates: left alone")
    if recorded_commit(real)[1] != entry["token"]:
        stop(f"{checkout} does not carry the token prepare recorded: left alone")
    if inside(real, entry["repo"]) or inside(entry["repo"], real):
        stop(f"{checkout} is, holds or lies inside the repository it was cloned from: left alone")
    homes = [os.path.expanduser("~")] + [os.environ[name] for name in ("HOME", "USERPROFILE") if os.environ.get(name)]
    guarded = [os.sep, *homes, loop_paths.home(), os.getcwd()]
    if any(inside(path, real) for path in guarded):
        stop(f"{checkout} is, or holds, the root, your home, the loop folder or the current folder: left alone")
    try:
        loop_paths.rmtree(real)
    except OSError as error:
        stop(f"{checkout} could not be removed: {error.strerror}")
    del checkouts[real]
    write_record(checkouts)
    print(f"removed: {checkout}")
    return 0


def main(argv=None):
    """Run prepare, status or clean; exit 0 when done, 1 when the checkout changed, 2 when it could not run."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prep = commands.add_parser("prepare", help="create a fresh checkout of one commit in a new folder")
    prep.add_argument("--repo", default=".", help="the repository to take the commit from")
    prep.add_argument("--commit", default="HEAD", help="the commit to check out (default HEAD)")
    prep.add_argument("--into", help="an existing parent folder outside the repo "
                                     "(default: the specs repo's .run/verify, else the temp dir)")
    prep.add_argument("--folder", help="folder mode: copy a snapshot of this plain folder instead of a git commit")
    prep.add_argument("--anchor", help="with --folder: the head hash you kept (folder_backend.py head); required")
    prep.add_argument("--snapshot", default="latest", help="with --folder: the snapshot number (default latest)")
    stat = commands.add_parser("status", help="exit 1 when the checkout's candidate files changed since prepare")
    stat.add_argument("folder", help="the checkout printed by prepare")
    cln = commands.add_parser("clean", help="remove a checkout prepare made, and only that")
    cln.add_argument("folder", help="the checkout printed by prepare")
    args = parser.parse_args(argv)
    import verify_folder
    if args.command == "prepare" and args.folder:
        return verify_folder.run_folder(verify_folder.prepare, args.folder, args.snapshot, args.into,
                                        args.anchor)
    if args.command != "prepare" and verify_folder.registered(args.folder):
        return verify_folder.run_folder(getattr(verify_folder, args.command), args.folder)
    if args.command == "prepare":
        return prepare(args.repo, args.commit, args.into)
    return status(args.folder) if args.command == "status" else clean(args.folder)


if __name__ == "__main__":
    sys.exit(main())
