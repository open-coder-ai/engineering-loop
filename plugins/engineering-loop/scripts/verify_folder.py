"""Folder mode's verify helpers: a copied checkout of one snapshot, and a verify record that says it was a local run.

Best-effort, as folder_backend.py is: the copy is compared with the snapshot's manifest when status or a run asks, not
at write time. The registry of copies is a file in the person's loop home; nothing is written into the copy itself.
"""
import argparse
import contextlib
import fnmatch
import io
import json
import os
import re
import secrets
import sys
import tempfile
import time
import unicodedata

import folder_backend
import gate_snapshot
import loop_paths
from loop_md import is_build_output

REGISTRY = "folder-checkouts.json"
MARKER = ".engineering-loop-verify-folder"  # in the copy: the token prepare recorded; status ignores it
PREFIX = "engineering-loop-verify-"
NAME = re.compile(r"^engineering-loop-verify-[a-z0-9_]{8}$")
SNAPSHOT_LINE = re.compile(r"Snapshot verified:\s*(\d+)\s*·\s*Manifest:\s*sha256\s*([0-9a-f]{64})")
TAIL = "Verified by a fresh agent that took no part in the build, in a local run in a copied checkout of the snapshot"


class Cannot(Exception):
    """Folder-mode verify could not check: one line, exit 2."""


def limits():
    """Return the scan limits folder_backend uses by default."""
    return {"file": folder_backend.MAX_FILE_BYTES, "entries": folder_backend.MAX_ENTRIES,
            "deadline": time.monotonic() + folder_backend.DEADLINE_SECONDS}


def registry_path():
    """Return the file that lists the folder checkouts, in the person's loop home."""
    return os.path.join(loop_paths.home(), REGISTRY)


def read_registry():
    """Return {real path: record}; {} only when the file is absent."""
    try:
        with open(registry_path(), encoding="utf-8") as handle:
            found = json.load(handle)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise Cannot(f"the folder checkout record {registry_path()} is unreadable: {error}") from error
    if not isinstance(found, dict):
        raise Cannot(f"the folder checkout record {registry_path()} is not a table of checkouts")
    return found


def registered(checkout):
    """Say whether a folder claims to be a folder-mode copy: it holds prepare's marker and no .git entry (prepare
    refuses a snapshot that holds one). A git checkout, even one that commits a file of the marker's name, is decided
    here without reading the folder-mode record, so a corrupt record cannot reach git mode."""
    marker = os.path.join(checkout, MARKER)
    return os.path.isfile(marker) and not os.path.islink(marker) and not os.path.lexists(os.path.join(checkout, ".git"))


def covered(state, anchor):
    """Return the log's entries and the number of the newest snapshot the kept anchor covers.

    Refuses (Cannot) with no anchor, a malformed one, an altered store, or a chain that does not reach it: a log with
    its newest entries dropped is then not taken for the whole log.
    """
    if not anchor:
        raise Cannot("no anchor given: pass --anchor <hash> from `folder_backend.py head`; without it a dropped newest "
                     "snapshot cannot be told from the real log")
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            folder_backend.do_verify(argparse.Namespace(state=state, anchor=anchor))
        entries = folder_backend.chain(state)
    except folder_backend.Stop as error:
        raise Cannot(str(error)) from error
    return entries, next(place for place, (name, _) in enumerate(entries, 1) if name == anchor)


def snapshot_of(state, ref, anchor):
    """Return (entry, manifest) for a snapshot the anchor covers (`latest` is the newest it covers); refuse an
    unreadable one."""
    entries, newest = covered(state, anchor)
    if ref.isdigit() and int(ref) > newest:
        raise Cannot(f"snapshot {ref} is newer than the anchor covers (snapshot {newest})")
    try:
        entry = folder_backend.pick(entries, str(newest) if ref == "latest" else ref)
        files = folder_backend.manifest_of(state, entry)
    except folder_backend.Stop as error:
        raise Cannot(str(error)) from error
    lost = folder_backend.unreadable_of(entry)
    if lost:
        raise Cannot(f"snapshot {entry['n']} has unreadable files and cannot be verified: {', '.join(lost[:10])}")
    return entry, files


def prepare(folder, ref, into, anchor=None):
    """Copy one snapshot of a folder-mode folder into a new folder outside it, and record the copy."""
    try:
        real, state = loop_paths.folder_state(folder)
    except loop_paths.CannotCheck as error:
        raise Cannot(f"cannot check: {error}") from error
    entry, files = snapshot_of(state, ref, anchor)
    if any(name == ".git" or name.startswith(".git/") for name in files):
        raise Cannot(f"snapshot {entry['n']} holds a .git folder: that is a git work tree, use git mode")
    parent = os.path.realpath(os.path.abspath(into)) if into else os.path.realpath(tempfile.gettempdir())
    if not os.path.isdir(parent):
        raise Cannot(f"{parent} is not an existing folder to create the checkout in")
    if loop_paths.inside(parent, real) or loop_paths.inside(parent, state):
        raise Cannot(f"{parent} is the project folder, the snapshot store, or inside one")
    try:
        target = os.path.realpath(tempfile.mkdtemp(prefix=PREFIX, dir=parent))
    except OSError as error:
        raise Cannot(f"a checkout cannot be created in {parent}: {error.strerror}") from error
    try:
        try:
            folder_backend.do_checkout(argparse.Namespace(state=state, snapshot=str(entry["n"]), dest=target))
        except folder_backend.Stop as error:
            raise Cannot(str(error)) from error
        copied = folder_backend.scan(target, state, limits())[0]
        if copied != files:
            raise Cannot("the copy does not match the snapshot it was made from")
        token = secrets.token_hex(16)
        with open(os.path.join(target, MARKER), "w", encoding="utf-8") as marker:
            marker.write(token + "\n")
        registry = read_registry()
        registry[target] = {"token": token, "folder": real, "state": state, "snapshot": entry["n"],
                            "manifest": entry["manifest"], "parent": parent}
        loop_paths.write_atomic(registry_path(), json.dumps(registry, indent=1, sort_keys=True))
    except BaseException:
        loop_paths.rmtree(target, ignore_errors=True)
        raise
    print(f"checkout: {target}")
    print(f"snapshot: {entry['n']}")
    print(f"manifest: {entry['manifest']}")
    return 0


def record_of(checkout):
    """Return the registry record of a folder, or refuse when prepare did not make it."""
    found = read_registry().get(os.path.realpath(checkout))
    if not isinstance(found, dict) or not isinstance(found.get("manifest"), str) or not isinstance(
            found.get("state"), str):
        raise Cannot(f"{checkout} is not a folder checkout verify_checkout.py prepare recorded: left alone")
    return found


def differences(checkout):
    """Return (what differs from the snapshot, build output names): modified and removed files, and added files that
    are not build output."""
    found = record_of(checkout)
    try:
        want = folder_backend.manifest_of(found["state"], {"n": found.get("snapshot"), "manifest": found["manifest"]})
        have = folder_backend.scan(os.path.realpath(checkout), found["state"], limits())[0]
    except folder_backend.Stop as error:
        raise Cannot(str(error)) from error
    have.pop(MARKER, None)
    added, removed, modified = folder_backend.compare(want, have)
    lines, built = [f"modified: {name}" for name in modified] + [f"removed: {name}" for name in removed], set()
    import verify_checkout
    output = {name for name in added if is_build_output(name)}
    for name in added:
        if name not in output:
            lines.append(f"added: {name}")
        elif verify_checkout.compiled_without_source(name, set(want), output):
            lines.append(f"added: {name} (not a .pyc beside its snapshot .py in __pycache__)")
        else:
            built.add(name.split("/")[0])
    lines += [f"added: {name} (a link or a special file: the snapshot holds none)"
              for name in linked(os.path.realpath(checkout))]
    return lines, sorted(built)


def linked(root):
    """Return the paths below root that are a link or neither a file nor a folder (a pipe, a socket, a device), sorted.

    A snapshot holds only plain files, so any such entry in the copy was added after prepare.
    """
    found, stack = [], [("", root)]
    while stack:
        rel, folder = stack.pop()
        try:
            entries = list(os.scandir(folder))
        except OSError as error:
            raise Cannot(f"cannot check: {folder} could not be listed: {error.strerror}") from error
        for entry in entries:
            if entry.is_symlink() or not (entry.is_dir(follow_symlinks=False) or entry.is_file(follow_symlinks=False)):
                found.append(f"{rel}{entry.name}")
            elif entry.is_dir(follow_symlinks=False):
                stack.append((f"{rel}{entry.name}/", entry.path))
    return sorted(found)


def status(checkout):
    """Exit 0 when the copy still holds the snapshot and only build output was added."""
    lines, built = differences(checkout)
    for line in lines + [f"build output: {name}" for name in built]:
        print(line)
    return 1 if lines else 0


def refuse_changed(checkout):
    """Stop (Cannot) when the copy is not the snapshot it was made from."""
    lines, _ = differences(checkout)
    if lines:
        raise Cannot(f"{checkout} is not the snapshot it was made from ({lines[0]}): it is not what was verified")


def clean(checkout):
    """Remove a copy only when prepare recorded it, it is named as prepare names it, and it is not a guarded folder."""
    real = os.path.realpath(checkout)
    if os.path.islink(checkout.rstrip(os.sep) or os.sep):
        raise Cannot(f"{checkout} is a symbolic link: left alone")
    registry = read_registry()
    found = registry.get(real)
    if not isinstance(found, dict) or not NAME.match(os.path.basename(real)):
        raise Cannot(f"{checkout} is not a folder checkout verify_checkout.py prepared: left alone")
    try:
        with open(os.path.join(real, MARKER), encoding="utf-8") as marker:
            token = marker.read().strip()
    except OSError:
        token = ""
    if not token or token != found.get("token"):
        raise Cannot(f"{checkout} does not hold the marker prepare wrote: left alone")
    if os.path.realpath(os.path.dirname(real)) != os.path.realpath(str(found.get("parent"))):
        raise Cannot(f"{checkout} is not in the folder prepare created it in: left alone")
    for place in (found.get("folder"), found.get("state")):
        if loop_paths.inside(real, str(place)) or loop_paths.inside(str(place), real):
            raise Cannot(f"{checkout} is, holds, or lies inside the project folder or the store: left alone")
    homes = [os.path.expanduser("~"), loop_paths.home(), os.getcwd(), os.sep, str(found.get("folder")),
             str(found.get("state"))]
    if any(loop_paths.inside(path, real) for path in homes):
        raise Cannot(f"{checkout} is, or holds, the project folder, the store, your home, the loop folder or the "
                     "current folder: left alone")
    loop_paths.rmtree(real)
    del registry[real]
    loop_paths.write_atomic(registry_path(), json.dumps(registry, indent=1, sort_keys=True))
    print(f"removed: {checkout}")
    return 0


def stamp_line(spec_dir, folder, anchor, ref="latest"):
    """Return the header line a folder-mode record for a snapshot must carry; it says local run, never CI."""
    import verify_record
    state = loop_paths.folder_state(folder)[1]
    entry = snapshot_of(state, ref, anchor)[0]
    spec_hash = verify_record.text_sha256(os.path.join(spec_dir, "spec.md"))
    if spec_hash is None:
        raise Cannot(f"{spec_dir} has no spec.md")
    return (f"- Snapshot verified: {entry['n']} · Manifest: sha256 {entry['manifest']} · Spec: sha256 {spec_hash} · "
            f"Tests lock: sha256 {verify_record.lock_hash(spec_dir)} · {verify_record.TEXT_FORM} · {TAIL}")


def uncovered(real, state, entry, record, skip=()):
    """Return one finding when the live folder is not the stamped snapshot; refuse (Cannot) when a file of either
    could not be read, since that is could-not-check and never clean. Links are skipped, as folder_backend does."""
    lost = folder_backend.unreadable_of(entry)
    try:
        files, _, unreadable = folder_backend.scan(real, state, limits())
        was = folder_backend.manifest_of(state, entry)
    except folder_backend.Stop as error:
        raise Cannot(str(error)) from error
    if lost or unreadable:
        raise Cannot("cannot check: unreadable files, so the live folder cannot be compared with the snapshot: "
                     + ", ".join((lost + unreadable)[:10]))
    for name in (record,):  # the record names its own snapshot, so it cannot be part of what it is compared with
        files.pop(name, None)
        was.pop(name, None)
    for side in (files, was):  # what ship writes after the snapshot: patterns, `*` also matching a /
        for name in [name for name in side if any(fnmatch.fnmatchcase(name, one) for one in skip)]:
            del side[name]
    added, removed, modified = folder_backend.compare(was, files)
    names = [f"{word} {name}" for word, group in (("modified", modified), ("added", added), ("removed", removed))
             for name in group]
    if not names:
        return []
    more = f" and {len(names) - 10} more" if len(names) > 10 else ""
    return [(f"the record does not cover the live folder, which differs from snapshot {entry['n']}: "
             f"{', '.join(names[:10])}{more}. Snapshot and verify again.")]


def findings(spec_dir, folder, merge, anchor=None, skip=()):
    """Return every reason a folder-mode record does not stand: form, staleness, then the merge policy."""
    import verify_record
    real, state = loop_paths.folder_state(folder)
    entries, newest = covered(state, anchor)
    lost = (gate_snapshot.unreadable_lines(entries[newest - 1][1])  # the stage-end check: never clean, per file
            + gate_snapshot.swapped_lines(real, state, entries, newest))
    if lost:
        raise Cannot("; ".join(lost[:10]))
    found = [item for item in verify_record.problems(spec_dir) if not item.startswith("verify.md: 'Commit verified:'")]
    text = verify_record.read(os.path.join(spec_dir, "verify.md"))
    if text is None:
        return found
    line = next((row for row in text.splitlines() if "Snapshot verified:" in row), "")
    stamped = SNAPSHOT_LINE.search(line)
    if stamped is None:
        found.append("verify.md: 'Snapshot verified:' must be followed by the snapshot number, "
                     "' · Manifest: sha256 ' and the 64-character manifest hash.")
        return found
    said = " ".join(unicodedata.normalize("NFKC", line).split())  # a best-effort block list, not an allow-list
    if re.search(r"\bCI\b", said) or re.search(r"continuous integration|github actions", said, re.IGNORECASE):
        found.append("verify.md calls a local run CI; in folder mode the run is local, say so.")
    number, manifest = int(stamped.group(1)), stamped.group(2)
    if not 1 <= number <= newest or entries[number - 1][1]["manifest"] != manifest:
        found.append(f"verify.md names snapshot {number} with a manifest the store does not hold.")
    elif number != newest:
        found.append(f"verify.md verified snapshot {number}, but the folder is now at snapshot {newest}. "
                     "Verify again with a fresh verifier agent; evidence does not carry over to a later snapshot.")
    else:
        record = os.path.relpath(os.path.join(os.path.realpath(spec_dir), "verify.md"), real).replace(os.sep, "/")
        found += uncovered(real, state, entries[number - 1][1], record, skip)
    hashed_text = verify_record.TEXT_MARK.search(line) is not None
    spec_hash, lock = (re.search(rf"{key}:\s*sha256\s*([0-9a-f]{{64}}|none)", line) for key in ("Spec", "Tests lock"))
    if not verify_record.same_text(spec_hash and spec_hash.group(1), os.path.join(spec_dir, "spec.md"), hashed_text):
        found.append("spec.md has changed since it was verified. Verify again against the spec as it is now.")
    lock_file = os.path.join(spec_dir, "tests-lock.json")
    wanted = lock.group(1) if lock else None
    if not (wanted == "none" and not os.path.exists(lock_file)
            or wanted not in (None, "none") and verify_record.same_text(wanted, lock_file, hashed_text)):
        found.append("tests-lock.json is not the one that was verified. "
                     "Verify again against the tests as they are now.")
    found += verify_record.results_findings(text)
    return found + verify_record.not_all_pass(spec_dir, cannot_tell=not merge)


def run_folder(action, *args):
    """Run a folder-mode checkout action; a refusal is one line on stderr, exit 2."""
    try:
        return action(*args)
    except (Cannot, loop_paths.CannotCheck) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


def run(args):
    """Run a parsed stamp or check; every refusal is one line on stderr, exit 2."""
    try:
        if args.command == "stamp-folder":
            print(stamp_line(args.spec_dir, args.folder, args.anchor))
            return 0
        found = findings(args.spec_dir, args.folder, args.merge, args.anchor)
    except (Cannot, loop_paths.CannotCheck) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    if found:
        print(f"verify record: REFUSED ({len(found)} finding(s))")
        for item in found:
            print(f"- {item}")
        return 1
    print("verify record: pass" + (" to merge" if args.merge else "") + " (a local run in a copied checkout; "
          "the verifier's table, read as written; this check runs no tests)")
    return 0
