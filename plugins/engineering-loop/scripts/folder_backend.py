"""Plain-folder backend: a content manifest, a snapshot store and a chained log; best-effort detection, no refusal.

Every command takes --state, the folder that holds the store (keep it outside the folder you snapshot; inside it, or
the folder itself, the store's own files are skipped). The store is `log.jsonl`, `manifests/`, `blobs/`.

snapshot ROOT   hash every regular file under ROOT (path, sha256, size, mode), copy each file the store lacks, append
                one log entry that carries the previous entry's hash. Symbolic links, pipes and devices are skipped
                and counted: a link is never followed, so nothing outside ROOT is read. A regular file that cannot
                be opened is not skipped quietly: it is named in the log entry and on stderr as unreadable, and
                `changed` and `diff` list it as "unreadable PATH" for the newer snapshot.
head            print the hash of the newest log entry. Keep it somewhere the writer of ROOT cannot write.
verify          check the chain, every manifest against its entry and every copy against its name. With --anchor H
                the chain must also contain an entry whose hash is H.
changed A [B]   added, removed and modified paths between snapshots A and B (B defaults to the latest). A rename is
                one removal and one addition.
diff A [B]      the same, with a unified diff for text and "binary changed: PATH" otherwise.
checkout S DIR  copy snapshot S into DIR, which must be absent or empty.
Snapshots are numbered from 1; `latest` names the newest.

What this does NOT promise: it refuses nothing at write time, and it sees a change only when a command runs. A change
made and put back between two snapshots is not seen. The store is files the writer of ROOT may be able to write too, so
`verify` without an anchor excludes only a partial rewrite; a dropped newest entry or a log rebuilt from scratch is
found only against an anchor the person kept. It takes no lock: two snapshots at once can break the chain, and
`verify` then says so. Empty folders are not recorded. Exit 2 with one line means it could not check or found a fault.
"""
import argparse
import difflib
import hashlib
import json
import os
import re
import stat
import sys
import time

from gate_base_files import replace_waiting
from loop_md import console_replace, shown

ZERO = "0" * 64
HEX = re.compile(r"^[0-9a-f]{64}$")
MAX_ENTRIES = 1_000_000
MAX_FILE_BYTES = 1 << 30
MAX_DIFF_BYTES = 1 << 20
DEADLINE_SECONDS = 600
CHUNK = 1 << 20
READ = os.O_RDONLY  # plus these where the platform has them
for _flag in ("O_NONBLOCK", "O_NOFOLLOW", "O_CLOEXEC"):
    READ |= vars(os).get(_flag, 0)


class Stop(Exception):
    """The input could not be trusted or read: one line, exit 2."""


class Unreadable(Exception):
    """A regular file could not be opened: it is reported, never left out without a word."""


def canonical(value):
    """Return the bytes a record is hashed and stored as."""
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")


def sha(data):
    """Return the sha256 hex digest of bytes."""
    return hashlib.sha256(data).hexdigest()


def write_whole(path, data):
    """Write a file by temporary name and rename, so a reader never sees half of it."""
    temp = f"{path}.{os.getpid()}.tmp"
    with open(temp, "wb") as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())
    replace_waiting(temp, path)


def open_regular(path):
    """Open a regular file without blocking and without following a link; return the descriptor, or None.

    None means the entry is not a regular file (or is gone). A regular file the process may not open raises Unreadable.
    """
    try:
        fd = os.open(path, READ)
    except FileNotFoundError:
        return None
    except OSError as error:
        if os.path.islink(path) or not os.path.isfile(path):
            return None
        raise Unreadable(error.strerror or str(error)) from error
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        return None
    return fd


def read_chunks(fd, rel, limits):
    """Yield the chunks of an open file under the byte cap and the deadline."""
    total = 0
    with os.fdopen(fd, "rb") as source:
        while True:
            if time.monotonic() > limits["deadline"]:
                raise Stop(f"cannot check: the {DEADLINE_SECONDS} s deadline passed before {rel} was read")
            chunk = source.read(CHUNK)
            if not chunk:
                return
            total += len(chunk)
            if total > limits["file"]:
                raise Stop(f"cannot check: {rel} is over {limits['file']} bytes")
            yield chunk


def hash_file(path, rel, limits, blobs=None):
    """Return (sha256, size, mode) of a regular file, or None if it is not one; copy it into blobs when it is new."""
    fd = open_regular(path)
    if fd is None:
        return None
    info = os.fstat(fd)
    digest, size = hashlib.sha256(), 0
    for chunk in read_chunks(fd, rel, limits):
        digest.update(chunk)
        size += len(chunk)
    name = digest.hexdigest()
    if blobs is not None and not os.path.exists(os.path.join(blobs, name)):
        fd = open_regular(path)
        if fd is None:
            raise Stop(f"cannot check: {rel} changed while it was read")
        digest, size = hashlib.sha256(), 0
        temp = os.path.join(blobs, f"{os.getpid()}.tmp")
        with open(temp, "wb") as out:
            for chunk in read_chunks(fd, rel, limits):
                digest.update(chunk)
                size += len(chunk)
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
        name = digest.hexdigest()
        replace_waiting(temp, os.path.join(blobs, name))
    return name, size, stat.S_IMODE(info.st_mode) & 0o777


def scan(root, state, limits, blobs=None):
    """Return ({path: {sha256, size, mode}}, skipped count, [unreadable paths]) under root; follow no link."""
    skip = os.path.realpath(state)
    own = skip == os.path.realpath(root)  # the state folder is the root itself: its store's own names are skipped
    files, skipped, seen, stack, unreadable = {}, 0, 0, [("", root)], []
    while stack:
        rel_dir, folder = stack.pop()
        try:
            entries = sorted(os.scandir(folder), key=lambda entry: entry.name)
        except OSError as error:
            raise Stop(f"cannot check: {folder} could not be listed: {error.strerror}") from error
        for entry in entries:
            if own and not rel_dir and entry.name in ("log.jsonl", "manifests", "blobs", "chain.lock"):
                continue
            seen += 1
            if seen > limits["entries"]:
                raise Stop(f"cannot check: more than {limits['entries']} entries under {root}")
            rel = f"{rel_dir}{entry.name}"
            if entry.is_symlink():
                skipped += 1
            elif entry.is_dir(follow_symlinks=False):
                if os.path.realpath(entry.path) != skip:
                    stack.append((f"{rel}/", entry.path))
            elif entry.is_file(follow_symlinks=False):
                try:
                    found = hash_file(entry.path, rel, limits, blobs)
                except Unreadable:
                    unreadable.append(rel)
                    continue
                if found is None:
                    skipped += 1
                else:
                    files[rel] = {"sha256": found[0], "size": found[1], "mode": found[2]}
            else:
                skipped += 1
    return files, skipped, unreadable


def read_text(path, what):
    """Return the bytes of a store file, or stop naming it."""
    try:
        with open(path, "rb") as source:
            return source.read()
    except OSError as error:
        raise Stop(f"{what} could not be read: {error.strerror or error}") from error


def chain(state):
    """Return the log's entries as (hash, entry) after checking numbering and links; stop at the first fault."""
    path = os.path.join(state, "log.jsonl")
    if not os.path.isfile(path):
        raise Stop(f"no snapshot log in {state}")
    data = read_text(path, "the log")
    pieces = data.split(b"\n")
    if pieces[-1] != b"":
        raise Stop("log ends in a partial entry")
    found, prev = [], ZERO
    for number, raw in enumerate(pieces[:-1], 1):
        try:
            entry = json.loads(raw)
            ok = (isinstance(entry, dict) and entry.get("n") == number and entry.get("prev") == prev
                  and isinstance(entry.get("manifest"), str) and HEX.match(entry["manifest"]))
        except ValueError:
            ok = False
        if not ok:
            raise Stop(f"log entry {number} is not the entry that follows entry {number - 1}: log was altered")
        prev = sha(raw)
        found.append((prev, entry))
    return found


def manifest_of(state, entry):
    """Return the manifest an entry names, after checking its bytes against the entry."""
    data = read_text(os.path.join(state, "manifests", f"{entry['manifest']}.json"), "a manifest")
    if sha(data) != entry["manifest"]:
        raise Stop(f"manifest of snapshot {entry['n']} does not match its log entry: store was altered")
    try:
        files = json.loads(data)
    except ValueError as error:
        raise Stop(f"manifest of snapshot {entry['n']} is not readable") from error
    if not isinstance(files, dict):
        raise Stop(f"manifest of snapshot {entry['n']} is not readable")
    return files


def blob_bytes(state, rel, info, snapshot):
    """Return the stored copy of one manifest file, after checking its bytes against its name."""
    name = info.get("sha256") if isinstance(info, dict) else None
    if not isinstance(name, str) or not HEX.match(name):
        raise Stop(f"snapshot {snapshot}: {rel} has no valid hash")
    data = read_text(os.path.join(state, "blobs", name), f"the stored copy of {rel}")
    if sha(data) != name:
        raise Stop(f"snapshot {snapshot}: stored copy of {rel} does not match its hash: store was altered")
    return data


def pick(entries, ref):
    """Return the entry for a snapshot number or `latest`."""
    if ref == "latest" and entries:
        return entries[-1][1]
    if ref.isdigit() and 1 <= int(ref) <= len(entries):
        return entries[int(ref) - 1][1]
    raise Stop(f"no snapshot {ref}: the log holds {len(entries)}")


def do_snapshot(args):
    """Add one snapshot of args.root."""
    if not os.path.isdir(args.root):
        raise Stop(f"{args.root} is not a folder")
    entries = chain(args.state) if os.path.exists(os.path.join(args.state, "log.jsonl")) else []
    limits = {"file": args.max_file_bytes, "entries": args.max_entries, "deadline": time.monotonic() + DEADLINE_SECONDS}
    blobs, manifests = os.path.join(args.state, "blobs"), os.path.join(args.state, "manifests")
    os.makedirs(blobs, exist_ok=True)
    os.makedirs(manifests, exist_ok=True)
    before = len(os.listdir(blobs))
    files, skipped, unreadable = scan(args.root, args.state, limits, blobs)
    data = canonical(files)
    write_whole(os.path.join(manifests, f"{sha(data)}.json"), data)
    entry = {"n": len(entries) + 1, "prev": entries[-1][0] if entries else ZERO, "manifest": sha(data),
             "files": len(files), "label": args.label or "", "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    if unreadable:
        entry["unreadable"] = unreadable
    line = canonical(entry) + b"\n"
    fd = os.open(os.path.join(args.state, "log.jsonl"), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    with os.fdopen(fd, "ab") as out:
        out.write(line)
        out.flush()
        os.fsync(out.fileno())
    print(f"snapshot {entry['n']}: {len(files)} files, {len(os.listdir(blobs)) - before} new copies, skipped {skipped} "
          f"links or special files, head {sha(line[:-1])}")
    if unreadable:
        print(f"unreadable: {len(unreadable)} files could not be opened and are NOT in this snapshot: "
              f"{', '.join(unreadable[:20])}{' ...' if len(unreadable) > 20 else ''}", file=sys.stderr)


def do_head(args):
    """Print the newest entry's hash."""
    entries = chain(args.state)
    if not entries:
        raise Stop("the log holds no snapshot")
    print(entries[-1][0])


def do_verify(args):
    """Check the chain, the manifests and the copies, and the anchor when given."""
    if args.anchor is not None and not HEX.match(args.anchor):
        raise Stop("an anchor is 64 lowercase hex digits, as `head` prints it")
    entries = chain(args.state)
    checked = set()
    for _, entry in entries:
        for rel, info in manifest_of(args.state, entry).items():
            name = info.get("sha256") if isinstance(info, dict) else None
            if name not in checked:
                blob_bytes(args.state, rel, info, entry["n"])
                checked.add(name)
    if args.anchor is None:
        print(f"pass: {len(entries)} snapshots, chain and copies intact; no anchor given, so a dropped newest entry or "
              "a rewritten log is not excluded")
        return
    for place, (name, _) in enumerate(entries, 1):
        if name == args.anchor:
            print(f"pass: {len(entries)} snapshots, chain and copies intact, anchor reached at snapshot {place}")
            return
    raise Stop("the chain does not reach the anchor: the log was shortened or rewritten")


def pair(args):
    """Return (state, A's files, B's files) for the two snapshots named."""
    entries = chain(args.state)
    first, second = pick(entries, args.a), pick(entries, args.b or "latest")
    return manifest_of(args.state, first), manifest_of(args.state, second), first["n"], second["n"], second


def compare(old, new):
    """Return (added, removed, modified) path lists; a mode change is a modification."""
    added = sorted(set(new) - set(old))
    removed = sorted(set(old) - set(new))
    modified = sorted(rel for rel in set(old) & set(new) if old[rel] != new[rel])
    return added, removed, modified


def unreadable_of(entry):
    """Return the paths a snapshot's log entry says could not be opened."""
    found = entry.get("unreadable", [])
    return [rel for rel in found if isinstance(rel, str)] if isinstance(found, list) else []


def do_changed(args):
    """Print what changed between two snapshots."""
    old, new, _, _, newer = pair(args)
    added, removed, modified = compare(old, new)
    for word, names in (("added", added), ("removed", removed), ("modified", modified)):
        for rel in names:
            print(shown(f"{word} {rel}"))
    for rel in unreadable_of(newer):
        print(shown(f"unreadable {rel}"))


def text_of(data):
    """Return the text of bytes that are text (no NUL, valid UTF-8), else None."""
    try:
        return None if b"\0" in data else data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def do_diff(args):
    """Print a unified diff for each changed text file."""
    old, new, one, two, newer = pair(args)
    added, removed, modified = compare(old, new)
    for rel in sorted(added + removed + modified):
        before, after = old.get(rel), new.get(rel)
        sizes = " -> ".join("none" if side is None else f"{side['size']} bytes" for side in (before, after))
        if before and after and before["sha256"] == after["sha256"]:
            print(shown(f"mode changed: {rel} {before['mode']:o} -> {after['mode']:o}"))
            continue
        if max((side["size"] for side in (before, after) if side), default=0) > MAX_DIFF_BYTES:
            print(shown(f"changed, too large to diff: {rel} ({sizes})"))
            continue
        texts = [b"" if side is None else blob_bytes(args.state, rel, side, number)
                 for side, number in ((before, one), (after, two))]
        left, right = text_of(texts[0]), text_of(texts[1])
        if left is None or right is None:
            print(shown(f"binary changed: {rel} ({sizes})"))
            continue
        sys.stdout.writelines(difflib.unified_diff(left.splitlines(True), right.splitlines(True),
                                                   shown(f"a/{rel}"), shown(f"b/{rel}")))
    for rel in unreadable_of(newer):
        print(shown(f"unreadable {rel}"))


def safe_parts(rel):
    """Return the path parts of a manifest path, or stop when it is absolute, climbs, or is empty."""
    parts = rel.split("/")
    bad = rel.startswith("/") or "\\" in rel or ":" in parts[0] or any(part in ("", ".", "..") for part in parts)
    if not rel or bad:
        raise Stop(f"snapshot holds an unsafe path: {rel!r}")
    return parts


def do_checkout(args):
    """Copy a snapshot into an absent or empty folder."""
    entries = chain(args.state)
    entry = pick(entries, args.snapshot)
    files = manifest_of(args.state, entry)
    parts = {rel: safe_parts(rel) for rel in files}
    dest = args.dest
    if os.path.islink(dest) or (os.path.exists(dest) and not os.path.isdir(dest)):
        raise Stop(f"{dest} is not a plain folder")
    if os.path.isdir(dest) and os.listdir(dest):
        raise Stop(f"{dest} is not empty; checkout copies into an empty folder only")
    for rel, info in files.items():
        name = info.get("sha256") if isinstance(info, dict) else None
        stored = isinstance(name, str) and HEX.match(name) and os.path.isfile(os.path.join(args.state, "blobs", name))
        if not stored:
            raise Stop(f"snapshot {entry['n']}: stored copy of {rel} is missing")
    os.makedirs(dest, exist_ok=True)
    for rel, info in sorted(files.items()):
        data = blob_bytes(args.state, rel, info, entry["n"])
        target = os.path.join(dest, *parts[rel])
        os.makedirs(os.path.dirname(target), exist_ok=True)
        mode = info.get("mode") if isinstance(info.get("mode"), int) else 0o644
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode & 0o777)
        with os.fdopen(fd, "wb") as out:
            out.write(data)
        os.chmod(target, mode & 0o777)
    print(f"checked out snapshot {entry['n']}: {len(files)} files into {dest}")


def parser():
    """Return the command-line parser."""
    top = argparse.ArgumentParser(description="Snapshot a plain folder and compare snapshots; best-effort, see the "
                                              "module text for what it does not promise.", allow_abbrev=False)
    top.add_argument("--state", required=True, help="the folder that holds the store")
    sub = top.add_subparsers(dest="command", required=True)
    one = sub.add_parser("snapshot", help="take a snapshot of a folder", allow_abbrev=False)
    one.add_argument("root")
    one.add_argument("--label", help="a note kept in the log entry")
    one.add_argument("--max-file-bytes", type=int, default=MAX_FILE_BYTES)
    one.add_argument("--max-entries", type=int, default=MAX_ENTRIES)
    sub.add_parser("head", help="print the newest entry's hash")
    two = sub.add_parser("verify", help="check the store")
    two.add_argument("--anchor", help="a head hash the person kept")
    for name in ("changed", "diff"):
        both = sub.add_parser(name, help=f"{name} between two snapshots")
        both.add_argument("a")
        both.add_argument("b", nargs="?")
    three = sub.add_parser("checkout", help="copy a snapshot into an empty folder")
    three.add_argument("snapshot")
    three.add_argument("dest")
    return top


COMMANDS = {"snapshot": do_snapshot, "head": do_head, "verify": do_verify, "changed": do_changed, "diff": do_diff,
            "checkout": do_checkout}


def main(argv=None):
    """Run one command; a fault is one line on stderr and exit 2."""
    console_replace()
    args = parser().parse_args(argv)
    try:
        if args.command == "snapshot":
            import folder_step  # here, not at the top: only `snapshot` is a person's step
            folder_step.check(sys.argv[1:] if argv is None else argv, Stop)
        COMMANDS[args.command](args)
    except Stop as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    except OSError as error:
        print(f"error: cannot check: {error.strerror or error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
