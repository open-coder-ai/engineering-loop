"""Check a project folder (brief, rules, decisions, backlog), approve it with file hashes, verify the approval."""
import argparse
import errno
import hashlib
import json
import os
import posixpath
import re
import stat
import sys

import approval_chain
import loop_paths
import person_step
from loop_md import MAX_BYTES, console_replace, read_text, stop, write_atomic
from check_backlog_text import (
    EMPTY, FIELDS, HIDDEN, ID_FORMS, after_of, budget_bad, budget_minus, folder_of, goals_of, is_empty, item_hours,
    link_findings, parse_feature, parse_items, preflight_field, preflight_value, read_features,
    repeat_count, shown, words,
)
from check_backlog_command import (
    BARE, COMMAND_FORMAT, COMMAND_PREFIX, INTERPRETER, LAUNCHER, OTHER_INTERPRETERS, SHELLS, TOOL_NAMES, WRAPPERS,
    command_findings, prefix_problem,
)
from check_backlog_mock import (
    DESIGN_DIR, MOCK_ADDRESS, MOCK_BARRED, MOCK_COMMENT, MOCK_IMAGE_ATTRS, MOCK_IMAGE_TAGS, MockScan, css_problems,
    mock_problems, screen_sections, through_link,
)
import check_backlog_links as links
from check_backlog_amend import (
    AMENDMENTS, AMEND_BLOCK, AMEND_FIELDS, AMEND_PLACEHOLDERS, AMEND_RULE, amendment_findings, block_findings,
)
from check_backlog_scope import (
    Entry, GUARD_EXACT, GUARD_LABEL, LEGACY, NOT_AN_AGENT, SPLIT_FILES, agent_signal, check_feature,
    guard_scan_findings, legacy_refusal, open_amendment, refused_approval, report, report_layout2, scope_of,
    settings_text, spec_findings, split_documents, split_refusal, stamp, write_record,
)
from check_backlog_budget import (
    UNSAFE, budget_count, budget_findings, budget_named, budget_note, budget_problems, budget_runs, budget_tokens,
    settings_lines,
)
from check_backlog_consistency import consistency_findings

FILES = ("brief.md", "rules.md", "decisions.md", "backlog.md", "preflight.md", "human-checks.md")
RUN_FILES = ("approval.json", "status.json", "status.md", "tests-lock.json")
APPROVAL = "approval.json"
SETTINGS = "engineering-loop.md"
SPLIT_RUN_FILES = RUN_FILES + ("project-verify.md", SETTINGS)  # a split's own run files, never hashed
FEATURE_FILES = ("feature.md", "spec.md")  # a feature's approved files, besides everything under ref/
REF = "ref"

PACK_CAP = 800  # the largest real pack folder (skills/rules/checks, 8 entries) times 100
WALK_CAP = 10_000  # entries in one walk, run files not counted; 2,000 seen in review, and the record stays readable
HASH_CAP = 2 ** 30  # bytes hashed in one walk: 1 GiB, read in pieces (a 20 MB video seen in review)
MOCK_CAP = 8 * 2 ** 20  # a mock is parsed whole: 8 MB of tags parse in about 3 s (a 3 MB mock seen in review)
TOKENS = "design.tokens.json"  # optional, beside design.md: a DTCG file the loop checks for shape only
TOKEN_CAP = 2 * 2 ** 20  # a token file is parsed whole: the largest real design systems are a few hundred KB
MOVE_OUT = "the project folder holds plan text, so move large or generated files (images, videos, exports) out of it"
FD_WALK = all(hasattr(os, name) for name in ("O_DIRECTORY", "O_NOFOLLOW")) and os.scandir in os.supports_fd \
    and os.open in os.supports_dir_fd  # folders can be opened and listed by descriptor (not on Windows)
DESIGN = "design.md"
MOCK_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\.html")


def opened(path, entry=None, dir_fd=None, root=None):
    """Return (descriptor, fstat) of a regular file, opened without following a link or blocking; else stop.

    dir_fd, the walk's open folder, makes the open relative to it, so no folder above the file can be swapped.
    entry, the listing's DirEntry, must name the file that was opened: its lstat is taken just before the open, and a
    file swapped for another file in between is refused (st_dev and st_ino both compared).
    """
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0) | links.NOFOLLOW
    links.under(path, root, dir_fd)
    try:
        descriptor = os.open(path, flags) if dir_fd is None else os.open(entry.name, flags, dir_fd=dir_fd)
        info = os.fstat(descriptor)
    except OSError as error:
        stop(links.open_refusal(path, error, shown))
    if not stat.S_ISREG(info.st_mode):
        os.close(descriptor)
        stop(f"cannot check {shown(path)}: not a regular file")
    try:
        listed = entry.stat(follow_symlinks=False) if entry is not None else None
        listed_inode = (listed.st_ino or entry.inode()) if listed is not None else 0
    except OSError:
        os.close(descriptor)
        stop(f"cannot check {shown(path)}: it changed while it was read")
    different_device = listed is not None and listed.st_dev and info.st_dev and listed.st_dev != info.st_dev
    if different_device or (listed_inode and info.st_ino and listed_inode != info.st_ino):  # lstat's, as fstat's
        os.close(descriptor)
        stop(f"cannot check {shown(path)}: it changed while it was read")
    return descriptor, info


def over_hash_cap(budget, path):
    """Stop (cannot check) naming the folder, the cap, the file the walk was at and what to move out."""
    stop(f"cannot check {shown(budget['root'])}: its files pass {HASH_CAP // 2 ** 30} GiB (the walk was at "
         f"{shown(path)}); {MOVE_OUT}")


def sha256(path, entry=None, budget=None, dir_fd=None):
    """Return the sha256 of a regular file, with line endings read as LF so a checkout on Windows hashes the same.

    Read in 1 MB pieces. budget, {"left": bytes, "root": folder}, holds the bytes one walk may still hash; past it the
    walk stops (cannot check), before the file is opened when its listed size passes it (a terabyte file is never read).
    """
    links.listed_size(entry, budget, over_hash_cap, path)
    descriptor, info = opened(path, entry, dir_fd, budget and budget["root"])
    digest, carry = hashlib.sha256(), b""
    try:
        if budget is not None and info.st_size > budget["left"]:
            over_hash_cap(budget, path)
        while chunk := os.read(descriptor, 1 << 20):
            if budget is not None:
                budget["left"] -= len(chunk)
                if budget["left"] < 0:
                    over_hash_cap(budget, path)
            chunk = carry + chunk
            carry = b"\r" if chunk.endswith(b"\r") else b""
            digest.update(chunk[:len(chunk) - len(carry)].replace(b"\r\n", b"\n"))
    except OSError as error:
        stop(f"cannot read {shown(path)}: {error.strerror}")
    finally:
        os.close(descriptor)
    digest.update(carry)
    return digest.hexdigest()


def read_bytes(path, cap=None, what="a mock"):
    """Return a mock's (or, with its cap, a token file's) bytes; stop (cannot check) past the cap, as it is parsed."""
    cap = MOCK_CAP if cap is None else cap
    descriptor, _ = opened(path)
    chunks, size = [], 0
    try:
        while size <= cap and (chunk := os.read(descriptor, min(1 << 20, cap + 1 - size))):
            chunks.append(chunk)
            size += len(chunk)
    except OSError as error:
        stop(f"cannot read {shown(path)}: {error.strerror}")
    finally:
        os.close(descriptor)
    if size > cap:
        stop(f"cannot check {shown(path)}: {what} is parsed whole, and this one is over "
             f"{cap // 2 ** 20} MB; cut it down or split it")
    return b"".join(chunks)


def tracked_files(folder):
    """Return ({relative path: sha256} of every regular file but the run's own, the symbolic links found).

    A link is listed, never followed or read (a 'not read:' line); a pipe, socket or device stops (cannot check). A
    split omits its features (they are approved one by one, by feature_files) and hashes its own files only.
    """
    split = os.path.isfile(os.path.join(folder, loop_paths.SPLIT_FILE))
    skip = SPLIT_RUN_FILES if split else RUN_FILES
    features = set(loop_paths.child_dirs(folder, loop_paths.FEATURE_FILE)) if split else set()
    found, links, budget = {}, [], {"left": HASH_CAP, "root": folder}
    for root, pinned, dirs, names in walk_pinned(folder, skip=skip, leave=features):
        for entry, other in [(entry, False) for entry in dirs] + [(entry, True) for entry in names]:
            rel = os.path.relpath(entry.path, folder).replace(os.sep, "/")
            if entry.is_symlink():
                print(f"not read: {shown(rel)}: a symbolic link", file=sys.stderr)
                links.append(rel)
            elif other and not entry.is_file(follow_symlinks=False):
                stop(f"cannot check {shown(entry.path)}: not a regular file (a pipe, a socket or a device)")
            elif other and rel not in skip:
                found[rel] = sha256(entry.path, entry, budget, pinned)
    return dict(sorted(found.items())), sorted(links)


def feature_files(folder):
    """Return ({path: sha256} of feature.md, spec.md and ref/, the links found); run outputs are not approved.

    A link is listed, never followed or read (a 'not read:' line); a pipe, socket or device under ref/ stops (cannot
    check), as in tracked_files.
    """
    found, links, budget = {}, [], {"left": HASH_CAP, "root": folder}
    for name in FEATURE_FILES:
        full = os.path.join(folder, name)
        if os.path.islink(full):
            print(f"not read: {shown(name)}: a symbolic link", file=sys.stderr)
            links.append(name)
        elif os.path.isfile(full):
            found[name] = sha256(full, None, budget)
    inner = os.path.join(folder, REF)
    if os.path.islink(inner):
        print(f"not read: {REF}: a symbolic link", file=sys.stderr)
        links.append(REF)
    for root, pinned, dirs, names in [] if os.path.islink(inner) or not os.path.isdir(inner) else walk_pinned(inner):
        for entry, other in [(entry, False) for entry in dirs] + [(entry, True) for entry in names]:
            rel = os.path.relpath(entry.path, folder).replace(os.sep, "/")
            if entry.is_symlink():
                print(f"not read: {shown(rel)}: a symbolic link", file=sys.stderr)
                links.append(rel)
            elif other and not entry.is_file(follow_symlinks=False):
                stop(f"cannot check {shown(entry.path)}: not a regular file (a pipe, a socket or a device)")
            elif other:
                found[rel] = sha256(entry.path, entry, budget, pinned)
    return dict(sorted(found.items())), sorted(links)


def pack_entries(pack_dir):
    """Return the .md entries of the packs folder; stop (cannot check) past PACK_CAP entries or for a link out."""
    if os.path.islink(pack_dir):
        project = os.path.dirname(pack_dir)
        target, root = os.path.realpath(pack_dir), os.path.realpath(project)
        if target != root and not target.startswith(root + os.sep):
            stop(f"cannot check {shown(pack_dir)}: it is a link out of {shown(project)}")
    return sorted((entry for entry in listed(pack_dir) if entry.name.endswith(".md")), key=lambda entry: entry.name)


def listed(directory, count=None, root=None, skip=(), label=None):
    """Return a folder's entries in listing order; stop (cannot check) past the cap or when it cannot be read.

    Alone it lists one folder against PACK_CAP. In a walk, count (a one-item list) carries the entries seen under root
    against WALK_CAP; the names in skip (the run's own files) are not counted, so the run never pushes an approved
    folder over the cap. directory may be an open folder's descriptor; label then names it in messages.
    """
    count, cap = ([0], PACK_CAP) if count is None else (count, WALK_CAP)
    kept = []
    try:
        with os.scandir(directory) as entries:
            for entry in entries:
                count[0] += entry.name not in skip
                if count[0] > cap:
                    where = f"{shown(root)}: more than {cap} entries in it and its folders; {MOVE_OUT}" if root else \
                        f"{shown(directory)}: more than {cap} entries; a pack folder holds one .md file per pack"
                    stop(f"cannot check {where}")
                kept.append(entry)
    except OSError as error:
        stop(f"cannot check {shown(label or directory)}: {error.strerror}")
    return kept


def walk_pinned(top, skip=(), leave=()):
    """Yield (folder, descriptor or None, folder entries, other entries) top-down, never into a link, capped by listed.

    Where folders can be opened (FD_WALK) each folder is opened inside its parent's descriptor without following a
    link, and listed through that descriptor, so a folder swapped for a link after its parent was listed is refused
    and a file opened with dir_fd cannot come from outside the folder. Elsewhere the walk is by path and the
    descriptor is None. skip names entries of top that are not counted against the cap; leave names folders of top that
    are listed but not entered.
    """
    count, frames = [0], []  # a frame is [folder, descriptor, iterator over its folders still to enter]
    try:
        try:
            frames.append([top, os.open(top, os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_CLOEXEC", 0))
                           if FD_WALK else None, None])
        except OSError as error:
            stop(f"cannot check {shown(top)}: {error.strerror}")
        while frames:
            frame = frames[-1]
            if frame[2] is None:
                folder, descriptor = frame[0], frame[1]
                dirs, names = [], []
                for found in listed(folder if descriptor is None else descriptor, count, top,
                                    skip if len(frames) == 1 else (), label=folder):
                    found = found if descriptor is None else Entry(found, os.path.join(folder, found.name))
                    try:
                        is_dir = found.is_dir()
                    except OSError:
                        is_dir = False
                    (dirs if is_dir else names).append(found)
                held = leave if len(frames) == 1 else ()
                frame[2] = iter([entry for entry in dirs if not entry.is_symlink() and entry.name not in held])
                yield folder, descriptor, dirs, names
            entry = next(frame[2], None)
            if entry is None:
                frames.pop()
                if frame[1] is not None:
                    os.close(frame[1])
                continue
            below = links.descended(frame[1], entry) if FD_WALK else links.real_folder(entry)
            frames.append([entry.path, below, None])
    finally:
        for frame in frames:
            if frame[1] is not None:
                os.close(frame[1])


def walked(top, skip=()):
    """Yield (folder, folder entries, other entries) top-down as os.walk does, never into a link, capped by listed."""
    for folder, _, dirs, names in walk_pinned(top, skip):
        yield folder, dirs, names


def pack_findings(folder):
    """Return the findings for each project check pack under checks/ and the set of pack names."""
    findings, names = [], set()
    pack_dir = os.path.join(folder, "checks")
    for entry in pack_entries(pack_dir) if os.path.isdir(pack_dir) else []:
        name = entry.name
        if not entry.is_file(follow_symlinks=False):
            print(f"not read: checks/{shown(name)}: not a regular file", file=sys.stderr)
            what = ("symbolic links are not allowed in the project folder" if entry.is_symlink() else
                    "is a directory, not a pack file" if entry.is_dir(follow_symlinks=False) else
                    "is not a regular file (a pipe or a device), so it was not read")
            findings.append(f"checks/{shown(name)}: {what}")
            continue
        names.add(name[: -len(".md")])
    return findings, names


def mock_findings(folder, screen, mock):
    """Return the findings for one screen's Mock path: it is an .html file under design/ with nothing refused."""
    path = posixpath.normpath(mock.replace("\\", "/"))
    full = os.path.join(folder, *path.split("/"))
    parts = path.split("/")
    if not path.startswith(DESIGN_DIR + "/") or ".." in parts or not MOCK_NAME.fullmatch(parts[-1]):
        return [f"{DESIGN}: {screen} Mock '{shown(mock)}' is not an .html file under {DESIGN_DIR}/"]
    if through_link(folder, path) or not os.path.isfile(full):
        return [f"{DESIGN}: {screen} Mock '{shown(mock)}' is not a file ({DESIGN_DIR}/ holds no such regular file)"]
    inner = os.path.join(folder, DESIGN_DIR)
    siblings = {entry.name for entry in listed(inner, [0], inner)
                if MOCK_NAME.fullmatch(entry.name) and os.path.isfile(entry.path)}
    text = read_bytes(full).decode("utf-8", errors="replace")
    return [f"{shown(path)}: the mock of {screen} {why}" for why in mock_problems(text, siblings)]


def token_findings(folder):
    """Return the findings for design.tokens.json beside design.md: a link, a device or a file over the cap."""
    path = os.path.join(folder, TOKENS)
    try:
        kind = os.lstat(path).st_mode
    except OSError as error:
        if error.errno in (errno.ENOENT, errno.ENOTDIR):
            return []
        stop(f"cannot check {shown(path)}: {error.strerror}")
    if stat.S_ISLNK(kind):
        print(f"not read: {TOKENS}: a symbolic link", file=sys.stderr)
        return [f"{TOKENS}: symbolic links are not allowed in the project folder"]
    read_bytes(path, TOKEN_CAP, "a token file")  # refuses a file over the cap or one that is not regular
    return []


def design_findings(folder):
    """Return the findings for the mocks and files in design/ and design.tokens.json, or for them with no design.md."""
    path = os.path.join(folder, DESIGN)
    if not os.path.isfile(path):
        found = [f"{DESIGN_DIR}/ is there but {DESIGN} is not: write {DESIGN} or remove the folder"] \
            if os.path.lexists(os.path.join(folder, DESIGN_DIR)) else []
        return found + ([f"{TOKENS} is there but {DESIGN} is not: write {DESIGN} or remove the file"]
                        if os.path.lexists(os.path.join(folder, TOKENS)) else [])
    text = re.sub(r"<!--.*?-->", "", read_text(path), flags=re.DOTALL)
    found, named = [], set()
    for token, parts in screen_sections(text.splitlines()):
        mock = next((line.strip().lstrip("-* ").strip("` ") for line in parts.get("mock", []) if line.strip()), "")
        if mock and mock.lower() != "none":
            found += mock_findings(folder, token, mock)
            named.add(posixpath.normpath(mock.replace("\\", "/")))
    inner = os.path.join(folder, DESIGN_DIR)
    if os.path.islink(inner):
        found.append(f"{DESIGN_DIR}: symbolic links are not allowed in the project folder")
    for root, dirs, names in [] if os.path.islink(inner) or not os.path.isdir(inner) else walked(inner):
        for entry, other in [(entry, False) for entry in dirs] + [(entry, True) for entry in names]:
            rel = os.path.relpath(entry.path, folder).replace(os.sep, "/")
            if entry.is_symlink():
                print(f"not read: {shown(rel)}: a symbolic link", file=sys.stderr)
                found.append(f"{shown(rel)}: symbolic links are not allowed in the project folder")
            elif other and not entry.is_file(follow_symlinks=False):
                print(f"not read: {shown(rel)}: not a regular file", file=sys.stderr)
                found.append(f"{shown(rel)}: is not a regular file (a pipe, a socket or a device), so it was not read")
            elif other and rel not in named:
                found.append(f"{shown(rel)}: named by the Mock of no screen")
    return found + token_findings(folder)


def document_findings(folder, text):
    """Return the findings both layouts share: a Guard scan near-miss line, a link or a device in checks/."""
    return guard_scan_findings(text["preflight.md"]) + pack_findings(folder)[0]


def check_folder(folder, settings):
    """Return (item count, findings) for a project folder; `settings` is kept for the dry run's call."""
    missing = [name for name in FILES if not os.path.isfile(os.path.join(folder, name))]
    if missing:
        return 0, [f"{name}: the file is missing" for name in missing]
    text = {name: read_text(os.path.join(folder, name)) for name in FILES}
    return len(parse_items(text["backlog.md"])), document_findings(folder, text) + design_findings(folder)


def check_split(folder):
    """Return (feature count, findings) for a split: what the gate and the person's browser rest on."""
    why = split_refusal(folder)
    if why:
        return 0, [why]
    text, missing = split_documents(folder)
    if missing:
        return 0, [f"{name}: the file is missing" for name in missing]
    features = loop_paths.child_dirs(folder, loop_paths.FEATURE_FILE)
    return len(features), document_findings(folder, text) + design_findings(folder) + amendment_findings(
        folder, features) + consistency_findings(folder)


def run_check(path):
    """Check the folder (a split, a feature, or a layout-1 project folder) and return (exit code, folder)."""
    scope, folder = scope_of(path)
    if scope != "legacy":
        count, findings = check_split(folder) if scope == "split" else (0, check_feature(folder))
        return report_layout2(count, findings, path, scope), folder
    if not os.path.isdir(folder):
        stop(f"{path} is not a folder")
    count, findings = check_folder(folder, os.path.join(os.path.dirname(os.path.abspath(folder)), SETTINGS))
    return report(count, findings, path), folder


def approve_split(path, who, names):
    """Approve a split's documents and the features named: nothing is written unless every one of them passes."""
    folder = scope_of(path)[1]
    features = loop_paths.child_dirs(folder, loop_paths.FEATURE_FILE)
    unknown = [name for name in names if name not in features]
    if unknown:
        print(f"REFUSED: --features names {', '.join(unknown)}, which is not a feature of {os.path.basename(folder)}; "
              "nothing was approved")
        return 1
    code, _ = run_check(path)
    if code or refused_approval(approve_refusals("split", folder, set(names))):
        return code or 1
    if not who.strip():
        print("REFUSED: --by needs the name of the person approving")
        return 1
    files, links = tracked_files(folder)
    seen = {name: feature_files(features[name]) for name in names}
    links += [f"{name}/{link}" for name in names for link in seen[name][1]]
    if links:
        print("REFUSED: " + "; ".join(link_findings(links)))
        return 1
    lines, problems = settings_lines(read_text(os.path.join(folder, "preflight.md")))
    if problems:
        print("REFUSED: " + "; ".join(problems))
        return 1
    settings = os.path.join(folder, SETTINGS)
    text = settings_text(settings, lines)
    brief = read_text(os.path.join(folder, "brief.md"))
    phase = re.search(r"^-\s.*?\bPhase:\s*(.+?)\s*$", brief, re.MULTILINE)
    staged = os.path.join(folder, ".approval.json.new")
    try:  # the features first and the split last: a failure leaves no split approval covering unwritten features
        record = {"approved_by": who.strip(), "approved_at": stamp(),
                  "phase": phase.group(1).strip().strip('"') if phase else "single", "files": files}
        write_record(staged, record)
        shown_hash = approval_chain.content_of(json.dumps(record, indent=2) + "\n")[:12]  # the text just written
        content = loop_paths.approved_content(staged)
        for name in names:
            write_record(os.path.join(features[name], APPROVAL), {
                "feature": name, "files": seen[name][0], "split_content": content, "by": who.strip(), "at": stamp()})
            print(f"approved: feature {name}: {APPROVAL} written ({len(seen[name][0])} file(s) hashed)")
        os.replace(staged, os.path.join(folder, APPROVAL))
    except BaseException:
        if os.path.exists(staged):
            os.remove(staged)
        raise
    print(f"approved: {APPROVAL} written in {folder} ({len(files)} file(s) hashed)")
    print(f"approved content: {shown_hash}")
    if open_amendment(folder):
        print(f"next: project_run.py resume --approval {shown_hash} --split {os.path.basename(folder)} "
              "--repo <production repo>")
    if not names:
        print("features approved: none (approve each with: check_backlog.py approve <split>/<feature> --by <name>)")
    write_atomic(settings, text)
    print(f"settings: {len(lines)} line(s) written in {settings}, nothing committed")
    for label, value in lines:
        print(f"- {label}: {value}")
    return 0


def approve_feature(path, who):
    """Approve one feature of a split whose documents are approved and unchanged since."""
    code, folder = run_check(path)
    split, name = os.path.dirname(folder), os.path.basename(folder)
    if code or refused_approval(approve_refusals("split", split)):
        return code or 1
    try:
        found = approval_findings(split)
    except ValueError as error:
        found = [str(error)]
    if found:
        print(f"REFUSED: the split {os.path.basename(split)} is not approved as it stands ({'; '.join(found)}); "
              "approve the split first")
        return 1
    if not who.strip():
        print("REFUSED: --by needs the name of the person approving")
        return 1
    files, links = feature_files(folder)
    if links:
        print("REFUSED: " + "; ".join(link_findings(links)))
        return 1
    write_record(os.path.join(folder, APPROVAL), {
        "feature": name, "files": files, "split_content": loop_paths.approved_content(os.path.join(split, APPROVAL)),
        "by": who.strip(), "at": stamp()})
    print(f"approved: feature {name}: {APPROVAL} written in {folder} ({len(files)} file(s) hashed)")
    return 0


def approve(path, who, words=None, names=None):
    """Run the check, then write approval.json with the hash of each file; return the exit code.

    In an agent's shell it runs only on the grant the person gave at the app's permission prompt for this command
    line (words, as typed after the script; person_step).
    """
    refused = legacy_refusal(*scope_of(path))
    if refused:
        print(f"REFUSED: {refused}")
        return 1
    signal = agent_signal()
    if signal:
        line = ["approve", path, "--by", who] + (["--features", ",".join(names)] if names else [])
        why = person_step.use_grant("check_backlog.py", words or line)
        if why:
            print(f"REFUSED: {person_step.refusal('approve', signal, why)}. The folder is yours to approve.")
            return 1
    scope = scope_of(path)[0]
    if scope == "split":
        return approve_split(path, who, list(dict.fromkeys(names or [])))
    if names is not None:
        print("REFUSED: --features goes with a split: it names the features approved in the same step")
        return 1
    if scope == "feature":
        return approve_feature(path, who)
    code, folder = run_check(path)
    if code or refused_approval(approve_refusals("project", folder)):
        return code or 1
    if not who.strip():
        print("REFUSED: --by needs the name of the person approving")
        return 1
    files, links = tracked_files(folder)
    if links:
        print("REFUSED: " + "; ".join(link_findings(links)))
        return 1
    lines, problems = settings_lines(read_text(os.path.join(folder, "preflight.md")))
    if problems:
        print("REFUSED: " + "; ".join(problems))
        return 1
    settings = os.path.join(os.path.dirname(os.path.abspath(folder)), SETTINGS)
    text = settings_text(settings, lines)
    brief = read_text(os.path.join(folder, "brief.md"))
    phase = re.search(r"^-\s.*?\bPhase:\s*(.+?)\s*$", brief, re.MULTILINE)
    record = {"approved_by": who.strip(), "approved_at": stamp(),
              "phase": phase.group(1).strip().strip('"') if phase else "single", "files": files}
    target, content = os.path.join(folder, APPROVAL), json.dumps(record, indent=2) + "\n"
    if len(content.encode("utf-8")) > MAX_BYTES:  # verify-approval reads the record whole: never write one it refuses
        stop(f"cannot approve {shown(folder)}: the approval record would be over {MAX_BYTES // 2 ** 20} MB "
             f"({len(files)} files), more than verify-approval reads; {MOVE_OUT}")
    if not os.path.exists(target):
        open(target, "a", encoding="utf-8").close()
    write_atomic(target, content)
    print(f"approved: {APPROVAL} written in {folder} ({len(record['files'])} file(s) hashed)")
    write_atomic(settings, text)
    print(f"settings: {len(lines)} line(s) written in {settings}, nothing committed")
    for label, value in lines:
        print(f"- {label}: {value}")
    return 0


def coverage_findings(folder, approving=None):
    """Return a finding for each goal no feature of the split names: among all, and among those being approved.

    `approving` is empty or None for the first set only; else the names of the features approved in this step,
    counted with the ones already approved, so a goal covered only by a draft cannot be approved around.
    """
    goals = goals_of(read_text(os.path.join(folder, "brief.md")))
    features = {name: parse_feature(name, body)[2] for name, _, body in read_features(folder)}
    if not features:
        return []
    def named(names):
        """Return the goals the features of these names list."""
        return {ref for name in names for ref in re.findall(r"G\d+", features[name].get("Goals", ""))}

    found = [f"brief.md: goal {goal} is named by no feature" for goal in goals if goal not in named(features)]
    if approving:
        folders = loop_paths.child_dirs(folder, loop_paths.FEATURE_FILE)
        counted = [name for name in features if name in approving or approved_feature(folders[name])]
        if counted:
            found += [f"brief.md: goal {goal} is named by no feature"
                      for goal in goals if goal not in named(counted) and goal in named(features)]
    return found


def approved_feature(folder):
    """Say whether a feature folder holds an approval that matches it and its split's approved documents.

    A feature merged under an earlier approval of an amended run is judged against the approval chain.
    """
    allowed = approval_chain.allowed_for(folder)
    try:
        found = feature_approval_findings(folder, allowed)
        return not [one for one in found if not (allowed is not None and approval_chain.own_spec(folder)
                                                 and one == "spec.md was added after approval")]
    except (ValueError, OSError):
        return False


def approve_refusals(scope, folder, approving=None):
    """Return what approve refuses on top of `check`: the limits, the commands, the names and the coverage.

    A person's approval rests on these (money, time, what a session may run, which goals have a feature), so they
    stay code here though `check` leaves the format to the reviewers.
    """
    text = read_text(os.path.join(folder, "preflight.md"))
    found = [f"{name}: the file is empty: write it before it is approved" for name in (SPLIT_FILES if scope == "split"
             else FILES) if not read_text(os.path.join(folder, name)).strip()]
    found += [f"preflight.md: the line '{label}:' is missing" for label in ("Budget", "Time limit per item")
              if preflight_value(text, label) is None]
    found += budget_findings(text) + command_findings(text)
    if not goals_of(read_text(os.path.join(folder, "brief.md"))):
        found.append("brief.md: no goal rows (G1, G2, ...) under '## Goals'")
    if scope == "split":
        found += [f"feature {name}: the name is not one the layout accepts (3 to 48 lowercase letters, digits and "
                  "single hyphens, not reserved)" for name in loop_paths.child_dirs(folder, loop_paths.FEATURE_FILE)
                  if not loop_paths.FEATURE_NAME.match(name) or loop_paths.reserved_name(name)]
        found += coverage_findings(folder, approving)
        for name in sorted(approving or ()):
            found += check_feature(os.path.join(folder, name))
    else:
        goals = goals_of(read_text(os.path.join(folder, "brief.md")))
        named = {ref for _, _, fields, _ in parse_items(read_text(os.path.join(folder, "backlog.md")))
                 for ref in re.findall(r"G\d+", fields.get("Goals", ""))}
        found += [f"brief.md: goal {goal} is named by no item" for goal in goals if goal not in named]
    return found


def approval_findings(folder, files_read=None):
    """Return the findings from comparing a project folder with its approval.json; raise ValueError if unreadable.

    With `files_read` (a list), the number of files the one walk hashed is appended, so a caller need not walk again.
    """
    target = os.path.join(folder, APPROVAL)
    if not os.path.isfile(target):
        return [f"{APPROVAL} is missing: the folder has not been approved"]
    try:
        approved = json.loads(read_text(target))["files"]
        if not isinstance(approved, dict):
            raise TypeError
    except (ValueError, KeyError, TypeError):
        raise ValueError(f"{target} is not an approval record (no 'files' hashes)") from None
    now, links = tracked_files(folder)
    if files_read is not None:
        files_read.append(len(now))
    findings = link_findings(links)
    findings += [f"{shown(name)} was approved and is now missing" for name in approved if name not in now]
    findings += [f"{shown(name)} was changed after approval" for name in approved
                 if name in now and now[name] != approved[name]]
    findings += [f"{shown(name)} was added after approval" for name in now if name not in approved]
    return findings


def feature_approval_findings(folder, allowed=None, files_read=None):
    """Return the findings from comparing a feature with its approval.json; raise ValueError if it is unreadable.

    With `allowed` (a set of split contents: the approvals of a run that was amended), a feature approved with any of
    them stands, and one approved with another is not in the approval chain. None: the split as approved now.
    With `files_read` (a list), the number of files the one walk hashed is appended.
    """
    target = os.path.join(folder, APPROVAL)
    split = os.path.dirname(folder)
    if not os.path.isfile(target):
        return [f"{APPROVAL} is missing: the feature has not been approved"]
    try:
        record = json.loads(read_text(target))
        approved, content = record["files"], record["split_content"]
        if not isinstance(approved, dict) or not isinstance(content, str):
            raise TypeError
    except (ValueError, KeyError, TypeError):
        raise ValueError(f"{target} is not a feature approval record (no 'files' hashes and 'split_content')") from None
    now, links = feature_files(folder)
    if files_read is not None:
        files_read.append(len(now))
    findings = link_findings(links)
    if record.get("feature") != os.path.basename(folder):
        findings.append(f"the approval is of feature {record.get('feature')!r}, not {os.path.basename(folder)!r}: a "
                        "copied folder is not approved")
    findings += [f"{name} was approved and is now missing" for name in approved if name not in now]
    findings += [f"{name} was changed after approval" for name in approved
                 if name in now and now[name] != approved[name]]
    findings += [f"{name} was added after approval" for name in now if name not in approved]
    try:
        current = loop_paths.approved_content(os.path.join(split, APPROVAL))
    except loop_paths.NotSet as error:
        raise ValueError(str(error)) from None
    if current is None:
        findings.append(f"the split {os.path.basename(split)} has no approval.json: it is not approved")
    elif allowed is not None:
        if content not in allowed:
            findings.append(f"the split {os.path.basename(split)}'s approval chain does not hold the documents this "
                            "feature was approved with")
    elif current != content:
        findings.append(f"the split {os.path.basename(split)}'s documents are not the ones this feature was approved "
                        "with; check_backlog.py verify-approval on the split names what changed since its approval, "
                        "and the feature needs approval again")
    return findings


def verify(path):
    """Compare the folder with approval.json; return 0 when nothing changed, 1 when something did."""
    scope, folder = scope_of(path)
    refused = legacy_refusal(scope, folder)
    if refused:
        print(f"REFUSED: {refused}")
        return 1
    read = []  # the files the one walk hashed: a pass is counted from it, not from a second walk of the folder
    try:
        findings = (feature_approval_findings(folder, files_read=read) if scope == "feature"
                    else approval_findings(folder, read))
        count = read[0] if read and not findings else 0
    except (ValueError, OSError) as error:  # a file that cannot be read is "could not check" (2), not "changed" (1)
        stop(str(error))
    if findings:
        print(f"verify-approval: fail ({len(findings)} finding(s))")
        for finding in findings:
            print(f"- {finding}")
        return 1
    print(f"verify-approval: pass ({count} file(s) match {APPROVAL})")
    return 0


def main(argv=None):
    """Run a command; exit 0 when it passes, 1 when it fails or refuses, 2 when it cannot check."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check", help="refuse a project folder with any fault").add_argument(
        "project", help="the project folder in the specs repo (or its project/ folder)")
    approving = commands.add_parser("approve", allow_abbrev=False,
                                    help="check, then write approval.json (a person, in their own terminal)")
    approving.add_argument("project", help="the project folder in the specs repo (or its project/ folder)")
    approving.add_argument("--by", required=True, help="the name of the person approving")
    approving.add_argument("--features", help="with a split: the features approved in the same step, a,b,c (a feature "
                                              "not named is not approved)")
    commands.add_parser("verify-approval", help="refuse a folder edited after approval").add_argument(
        "project", help="the project folder in the specs repo (or its project/ folder)")
    args = parser.parse_args(argv)
    if args.command == "check":
        return run_check(args.project)[0]
    if args.command == "approve":
        names = None if args.features is None else [name.strip() for name in args.features.split(",")]
        if names is not None and not all(names):
            print("REFUSED: --features names a feature as a,b,c; an empty name is not one")
            return 1
        return approve(args.project, args.by, list(sys.argv[1:] if argv is None else argv), names)
    return verify(args.project)


if __name__ == "__main__":
    sys.exit(main())
