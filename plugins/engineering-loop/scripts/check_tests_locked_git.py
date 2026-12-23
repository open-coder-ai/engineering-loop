"""Git runner and file digests of check_tests_locked.py (H5 split, moved unchanged)."""
import hashlib
import re
import subprocess
import tempfile
import loop_paths
from check_tests_locked_files import HistoryUnreadable, raw_digest, regular_in_tree

GIT_TIMEOUT = 120
REGULAR_MODES = ("100644", "100755")


def git_run(repo, args, flags=(), **options):
    """Run git on a repo through the one hardened runner (loop_paths.run_in): in a specs repo no hook, no program and a
    cleaned environment. A specs repo whose config or hooks are refused is an unreadable one (HistoryUnreadable)."""
    options.setdefault("timeout", GIT_TIMEOUT)
    try:
        return loop_paths.run_in(repo, args, flags=flags, capture_output=True, check=False, **options)
    except loop_paths.NotSet as error:
        raise HistoryUnreadable(str(error)) from error


def stored_bytes(repo, names):
    """Return {name: the bytes git would store for it}, through git's clean filters and line-ending rules.

    Git writes the filtered blobs into a throwaway object folder, never the repository's own; {} when git cannot.
    """
    if not names or any("\n" in name or "\r" in name for name in names):
        return {}
    with tempfile.TemporaryDirectory() as objects:
        scratch = {"GIT_OBJECT_DIRECTORY": objects}
        try:
            hashed = git_run(repo, ["hash-object", "-w", "--stdin-paths"], extra=scratch,
                             input="\n".join(names).encode("utf-8", "surrogateescape") + b"\n")
            ids = hashed.stdout.decode().split()
            if hashed.returncode != 0 or len(ids) != len(names):
                return {}
            read = git_run(repo, ["cat-file", "--batch"], extra=scratch, input="\n".join(ids).encode() + b"\n")
        except (OSError, subprocess.TimeoutExpired, HistoryUnreadable):
            return {}
    if read.returncode != 0:
        return {}
    found, at = {}, 0
    for name in names:
        end = read.stdout.find(b"\n", at)
        fields = read.stdout[at:end].split()
        if end < 0 or len(fields) != 3 or fields[1] != b"blob":
            return {}
        size = int(fields[2])
        found[name] = read.stdout[end + 1:end + 1 + size]
        at = end + size + 2
    return found


def digests(repo, names, raw=False):
    """Return {name: sha256 of the bytes git would commit for it, or None when absent or not a regular file}.

    With raw (folder mode, no git) the hash is of the bytes on disk, and a regular file that cannot be read is None.
    """
    names = list(dict.fromkeys(names))
    found = {name: None for name in names}
    regular = [name for name in names if regular_in_tree(repo, name)]
    if raw:
        return {**found, **{name: raw_digest(repo, name) for name in regular}}
    stored = stored_bytes(repo, regular)
    for name in regular:
        found[name] = hashlib.sha256(stored[name]).hexdigest() if name in stored else raw_digest(repo, name)
    return found


def digest(repo, name):
    """Return the sha256 of a regular file as git would commit it, or None when absent or not a regular file."""
    return digests(repo, [name])[name]


AT_COMMIT = {}  # (repo, commit id, path) -> (mode, blob id): a commit id names one tree for good, so a read is kept
COMMIT_ID = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
KEPT_LIMIT = 4096


def mode_and_blob_at(repo, revision, name):
    """Return (git mode, blob id) of a path at a commit, or (None, None) when that commit does not have it.

    The answer for a full commit id is kept for the process (a read git made, never a failure), so the hook's several
    checks of one locked file at one commit start one git between them: a process start is what a Windows runner
    spends its seconds on."""
    key = (repo, revision, name)
    if key in AT_COMMIT:
        return AT_COMMIT[key]
    result = git_run(repo, ["ls-tree", "-z", "--end-of-options", revision, "--", name], flags=["--literal-pathspecs"])
    fields = result.stdout.split(b"\0")[0].partition(b"\t")[0].split()
    if result.returncode != 0 or len(fields) != 3:
        found = None, None
    else:
        found = fields[0].decode(), fields[2].decode()
    if result.returncode == 0 and COMMIT_ID.fullmatch(revision):
        if len(AT_COMMIT) >= KEPT_LIMIT:
            AT_COMMIT.clear()
        AT_COMMIT[key] = found
    return found


NAMES_CHARS = 8000  # the names one git call is given: Windows ends a command line at 32,767 characters


def chunks(names):
    """Yield the names in runs that fit on one command line."""
    run, used = [], 0
    for name in names:
        if run and used + len(name) > NAMES_CHARS:
            yield run
            run, used = [], 0
        run.append(name)
        used += len(name) + 3
    if run:
        yield run


def blob_digests(repo, blobs):
    """Return {blob id: sha256 of its bytes} read by one cat-file --batch; a blob it does not answer for is left out."""
    ids = list(dict.fromkeys(blobs))
    if not ids:
        return {}
    read = git_run(repo, ["cat-file", "--batch"], input="".join(f"{blob}\n" for blob in ids).encode())
    found, at = {}, 0
    for blob in ids if read.returncode == 0 else ():
        end = read.stdout.find(b"\n", at)
        fields = read.stdout[at:end].split()
        if end < 0 or len(fields) != 3 or fields[1] != b"blob":
            break
        size = int(fields[2])
        found[blob] = hashlib.sha256(read.stdout[end + 1:end + 1 + size]).hexdigest()
        at = end + size + 2
    return found


def listed(repo, args, names, fits):
    """Return {name: (mode, blob id)} of the names one listing command shows; `fits` reads an entry's fields.

    A name the listing does not show under that very spelling is left out: the caller asks for it alone."""
    found = {}
    for run in chunks(names):
        result = git_run(repo, [*args, "--", *run], flags=["--literal-pathspecs"])
        for entry in result.stdout.split(b"\0") if result.returncode == 0 else ():
            fields, _, path = entry.partition(b"\t")
            name, held = path.decode("utf-8", "surrogateescape"), fits(fields.split())
            if held and name in run:
                found[name] = held
    return found


def digests_at(repo, revision, names):
    """Return {name: digest_at(repo, revision, name)} with one ls-tree and one cat-file --batch for all of them."""
    held = listed(repo, ["ls-tree", "-z", "--end-of-options", revision], names,
                  lambda f: (f[0].decode(), f[2].decode()) if len(f) == 3 else None)
    read = blob_digests(repo, [blob for mode, blob in held.values() if mode in REGULAR_MODES])
    return {name: read[held[name][1]] if name in held and held[name][1] in read and held[name][0] in REGULAR_MODES
            else digest_at(repo, revision, name) for name in names}


def digests_staged(repo, names):
    """Return {name: digest_staged(repo, name)} with one ls-files and one cat-file --batch for all of them."""
    held = listed(repo, ["ls-files", "-s", "-z"], names,
                  lambda f: (f[0].decode(), f[1].decode()) if len(f) == 3 and f[2] == b"0" else None)
    read = blob_digests(repo, [blob for mode, blob in held.values() if mode in REGULAR_MODES])
    return {name: read[held[name][1]] if name in held and held[name][1] in read and held[name][0] in REGULAR_MODES
            else digest_staged(repo, name) for name in names}


def digest_staged(repo, name):
    """Return the sha256 of a regular file as the index holds it, or None when it has none there (a link is none)."""
    result = git_run(repo, ["ls-files", "-s", "-z", "--", name], flags=["--literal-pathspecs"])
    for entry in result.stdout.split(b"\0") if result.returncode == 0 else ():
        fields = entry.partition(b"\t")[0].split()
        if len(fields) == 3 and fields[2] == b"0" and fields[0].decode() in REGULAR_MODES:
            read = git_run(repo, ["cat-file", "blob", fields[1].decode()])
            return hashlib.sha256(read.stdout).hexdigest() if read.returncode == 0 else None
    return None


def digest_at(repo, revision, name):
    """Return the sha256 of a regular file as it is at a commit, or None when it has none there (a link is none)."""
    mode, blob = mode_and_blob_at(repo, revision, name)
    if mode not in REGULAR_MODES:
        return None
    result = git_run(repo, ["cat-file", "blob", blob])
    return hashlib.sha256(result.stdout).hexdigest() if result.returncode == 0 else None
