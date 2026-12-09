"""Pick the check packs for a task from what its plan says it touches, and from what its diff really touches."""
import argparse
import io
import json
import os
import re
import select
import stat
import subprocess
import sys
import tempfile
import threading
import time

import check_dependencies
import check_sizing
import loop_folder
import loop_md
import loop_paths
from check_sizing import changed_files, parse_block, sizing_line, task_id
from loop_md import console_replace, stop

HERE = os.path.dirname(os.path.abspath(__file__))
AREAS_FILE = os.path.join(HERE, "check_areas.json")
PACKS = os.path.normpath(os.path.join(HERE, "..", "skills", "rules", "checks"))
OWN_SESSION = ("security", "dependencies")
SENSITIVE = re.compile(r"^\s*-\s*Sensitive paths:\s*(.*)$", re.MULTILINE)
SENSITIVE_AREA = "security"
HEADER = re.compile(r"^<!--\s*area:\s*(\{.*\})\s*-->$")
SIZING_FLAGS = ("public_interface", "data_or_migration", "config_or_ci")
ASSUMED = ("data", "security", "ai")
SECTIONS = ("Plan", "Tests", "Code", "Review", "Verify")
MAX_BYTES = 2 * 1024 * 1024
READ_SECONDS = 5
MAX_FINDINGS_SHOWN = 50


class NotRead(Exception):
    """A file that is a link, not a regular file or unreadable; the text says why."""


ROOTS = []


def inside(path, roots):
    """Say whether a resolved path lies in or under one of the folders."""
    return any(os.path.commonpath([path, root]) == root for root in roots)


def read_stream(descriptor):
    """Return up to 2 MB + 1 byte from a non-blocking descriptor; raise NotRead when no data comes within 5 s."""
    chunks, total, deadline = [], 0, time.monotonic() + READ_SECONDS
    while total <= MAX_BYTES:
        try:
            chunk = os.read(descriptor, min(1 << 20, MAX_BYTES + 1 - total))
        except BlockingIOError:
            wait = deadline - time.monotonic()
            if wait <= 0:
                raise NotRead(f"no data within {READ_SECONDS} s") from None
            select.select([descriptor], [], [], wait)
            continue
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
    return b"".join(chunks)


def read_capped(path, anywhere=False):
    """Return (bytes, beyond_cap) for a regular file, reading at most 2 MB; raise NotRead when it is not one.

    A symbolic link is followed only when its resolved target lies under the link's own folder or a registered root,
    and the target is then opened with the same checks; the descriptor, not the path, says whether it is regular.
    Only the last name is refused as a link by the open itself, and nothing re-checks containment after the open.

    A file the user named on the command line (`anywhere`) is opened as given, through any link: a folder is
    refused, and any other kind (a pipe from process substitution, /dev/stdin, /dev/null) is read through a
    non-blocking loop of at most 2 MB + 1 byte and 5 s. A pipe with no writer reads empty; one whose writer
    sends nothing gives NotRead after 5 s.
    """
    if os.path.islink(path) and not anywhere:
        target = os.path.realpath(path)
        roots = [os.path.realpath(os.path.dirname(os.path.abspath(path))), *ROOTS]
        if not inside(target, roots):
            raise NotRead("a symbolic link to a file outside the checkout")
        path = target
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    flags |= 0 if anywhere else getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as error:
        raise NotRead(error.strerror or "cannot be opened") from error
    try:
        mode = os.fstat(descriptor).st_mode
        if stat.S_ISDIR(mode) or not (anywhere or stat.S_ISREG(mode)):
            raise NotRead("a folder" if stat.S_ISDIR(mode) else "not a regular file")
        if stat.S_ISREG(mode) or not hasattr(select, "poll"):
            with os.fdopen(descriptor, "rb", closefd=False) as handle:
                data = handle.read(MAX_BYTES + 1)
        else:
            data = read_stream(descriptor)
    except OSError as error:
        raise NotRead(error.strerror or "cannot be read") from error
    finally:
        os.close(descriptor)
    return data[:MAX_BYTES], len(data) > MAX_BYTES


def read_text(path, explicit=False):
    """Return a file's text; stop (cannot check) naming it when it is not a regular file, or over 2 MB, or not UTF-8.

    A file the user named on the command line (`explicit`) may be a link to a regular file anywhere.

    CRLF and CR read as LF, as a text-mode open does.
    """
    try:
        data, beyond = read_capped(path, explicit)
    except NotRead as error:
        stop(f"cannot check {path}: {error}")
    if beyond:
        stop(f"cannot check {path}: it is over {MAX_BYTES // 1024 // 1024} MB")
    return decode(path, data).replace("\r\n", "\n").replace("\r", "\n")


def decode(path, data):
    """Return bytes as UTF-8 text, stopping with the file's name when they are not."""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as error:
        stop(f"cannot read {path}: {error.reason}")


def load_areas(path, packs=None):
    """Return the areas file, plus the project's own check packs when a folder of them is given."""
    try:
        areas = json.loads(read_text(path, explicit=True))
    except ValueError as error:
        stop(f"{path} is not valid JSON: {error}")
    return {**areas, **load_packs(packs, areas)} if packs else areas


def pack_header(path):
    """Return the area entry in a pack's first line, `<!-- area: {...} -->`; stop with a line naming a bad pack."""
    first = (read_text(path).lstrip("\ufeff").splitlines() or [""])[0]
    found = HEADER.match(first.strip())
    if not found:
        stop(f"check pack {path}: the first line must be `<!-- area: {{\"paths\": [...], \"signals\": [...]}} -->`")
    try:
        entry = json.loads(found.group(1))
    except ValueError as error:
        stop(f"check pack {path}: the header is not valid JSON: {error}")
    if not isinstance(entry, dict) or set(entry) - {"paths", "signals", "sizing"}:
        stop(f"check pack {path}: the header holds only paths, signals and sizing")
    for key in ("paths", "signals"):
        value = entry.get(key, [])
        if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
            stop(f"check pack {path}: {key} must be a list of non-empty strings")
    if not entry.get("paths") and not entry.get("signals"):
        stop(f"check pack {path}: the header names no path and no signal, so it could never be selected")
    for signal in entry.get("signals", []):
        try:
            re.compile(signal)
        except re.error as error:
            stop(f"check pack {path}: the signal {signal!r} is not a regular expression: {error}")
    if "sizing" in entry and entry["sizing"] not in SIZING_FLAGS:
        stop(f"check pack {path}: sizing must be one of {', '.join(sorted(SIZING_FLAGS))}")
    return {"sizing": entry.get("sizing"), "paths": entry.get("paths", []), "signals": entry.get("signals", [])}


def load_packs(folder, built_in):
    """Return {name: area entry} for every pack in the project's checks folder; a built-in's name is refused.

    A symbolic link is no pack; a name that differs from a built-in's only in letter case is that built-in's.
    """
    found, taken = {}, {name.lower() for name in built_in}
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        if not name.endswith(".md") or os.path.islink(path) or not os.path.isfile(path):
            continue
        if name[:-3].lower() in taken:
            stop(f"check pack {path}: {name[:-3]} is a built-in area; name the pack differently")
        found[name[:-3]] = {**pack_header(path), "pack": path}
    return found


def matches(path, patterns):
    """Say whether a path matches an area or sensitive pattern, case folded: a renamed folder keeps its area."""
    return check_sizing.matches(path.casefold(), [pattern.casefold() for pattern in patterns])


def split_checks(paths, split, feature):
    """Return one split's check packs folder (the named split's, the feature's, or the only one); refuse a guess."""
    splits = loop_paths.split_dirs(paths)
    if feature:
        try:
            found = loop_paths.feature_dir(paths, feature)
        except loop_paths.NotSet as error:
            stop(str(error))
        if found is None:
            stop(f"there is no feature {feature} in {paths['folder']}")
        if split and split != os.path.basename(os.path.dirname(found)):
            stop(f"the feature {feature} is in split {os.path.basename(os.path.dirname(found))}, not {split}")
        split = os.path.basename(os.path.dirname(found))
    if split:
        if split not in splits:
            stop(f"there is no split {split} in {paths['folder']}")
        folder = os.path.join(splits[split], "checks")
        return folder if os.path.isdir(folder) else None
    holding = [name for name, folder in splits.items() if os.path.isdir(os.path.join(folder, "checks"))]
    if len(holding) > 1:
        stop(f"splits {', '.join(holding)} each hold check packs; name one with --split or --feature")
    return os.path.join(splits[holding[0]], "checks") if holding else None


def project_checks(repo, given, split=None, feature=None):
    """Return the folder of the project's check packs: the one given, else the project folder's, None when none."""
    if given:
        if not os.path.isdir(given):
            stop(f"{given} is not a folder")
        return given
    try:
        paths = loop_paths.resolve(repo)
        if paths.get("layout") == 2:
            return split_checks(paths, split, feature)
        folder = os.path.join(paths["folder"], "project", "checks")
    except loop_paths.NotSet:
        return None
    return folder if os.path.isdir(folder) else None


def areas_of_files(areas, files):
    """Return {area: the first file that selects it} for a list of paths."""
    found = {}
    for name, area in areas.items():
        hit = next((path for path in files if matches(path, area["paths"])), None)
        if hit:
            found[name] = hit
    return found


def sensitive_paths(repo, settings):
    """Return the owner's sensitive path patterns from the settings file; none when there is no file or no line."""
    named = settings is not None
    if settings is None:
        try:
            settings = loop_paths.resolve(repo)["settings"]
        except loop_paths.NotSet:
            return []
    if not os.path.exists(settings):
        return []
    found = SENSITIVE.search(read_text(settings, explicit=named))
    if not found:
        return []
    value = re.sub(r"<!--.*?-->", "", found.group(1)).strip().strip("[]")
    patterns = [item.strip(" `") for item in value.split(",")]
    return [item for item in patterns if item and item.lower() != "none"]


def mark_sensitive(found, files, sensitive):
    """Select the security area, with its reason, when a file is one the owner listed as sensitive."""
    hit = next((path for path in files if matches(path, sensitive)), None)
    if hit:
        found[SENSITIVE_AREA] = f"sensitive path (settings file): {hit}"


def declared_checks(plan_text, task):
    """Return the area names on the task's `Checks:` line, lower-cased; none for `none` or a placeholder."""
    inside, names = False, []
    for line in plan_text.splitlines():
        if re.match(r"^ {0,3}#{1,3}(?:[ \t]|$)", line):
            inside = task_id(line) == task.upper()
        elif inside and (found := re.search(r"Checks:[ \t]*([^·\n]*)", line)):
            names += [item.strip(" `[]").lower() for item in found.group(1).split("<!--")[0].split(",")]
    return [name for name in names if name and name != "none" and not name.startswith("areas")]


def areas_of_plan(areas, plan_text, task, sensitive=()):
    """Return {area: why} for a task, from its sizing block's flags, the files it declares and its `Checks:` line."""
    block = parse_block(sizing_line(plan_text, task))
    found = {name: f"declared file {path}" for name, path in areas_of_files(areas, block["files"]).items()}
    for name, area in areas.items():
        if area.get("sizing") and block[area["sizing"]]:
            found.setdefault(name, f"sizing block says {area['sizing'].replace('_', ' ')}: yes")
    mark_sensitive(found, block["files"], sensitive)
    for name in declared_checks(plan_text, task):
        if name in areas:
            found.setdefault(name, "declared in Checks:")
    return found


ESCAPES = {"a": 7, "b": 8, "f": 12, "n": 10, "r": 13, "t": 9, "v": 11, '"': 34, "\\": 92}


def unquote(text):
    """Return a path git quoted in C style ("a/tab\\there", "\\303\\251"): escapes and octal bytes resolved."""
    body, data, index = text[1:-1] if text.endswith('"') and len(text) > 1 else text[1:], bytearray(), 0
    while index < len(body):
        if body[index] != "\\" or index + 1 >= len(body):
            data += body[index].encode("utf-8", "surrogateescape")
            index += 1
            continue
        octal = re.match(r"[0-7]{1,3}", body[index + 1:])
        if octal:
            data.append(int(octal.group(), 8) & 255)
            index += 1 + len(octal.group())
        else:
            data += bytes([ESCAPES[body[index + 1]]]) if body[index + 1] in ESCAPES else body[index + 1].encode()
            index += 2
    return data.decode("utf-8", "replace")


def header_path(text, prefix):
    """Return the path a --- or +++ header names without its a/ or b/ prefix; None for /dev/null or another name."""
    name = unquote(text) if text.startswith('"') else text.rstrip("\t")
    return name[len(prefix):] if name.startswith(prefix) else None


MAX_DIFF_BYTES = 32 * 1024 * 1024
DIFF_SECONDS = 60


def bounded_git(argv, env=None):
    """Return (stdout as text, why it is cut or None): up to 32 MiB within 60 s; stop only when git itself fails.

    `argv` and `env` are what loop_paths.harden gave the caller (diff_text). The caller makes git treat a file over 4 MB
    as binary, so one huge file is never diffed in memory. At the cap or the deadline the read stops, git is killed and
    the text ends at its last whole line.
    """
    late = threading.Event()
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=errors, env=env)

        def expire():
            late.set()
            process.kill()

        timer = threading.Timer(DIFF_SECONDS, expire)
        timer.start()
        try:
            data = process.stdout.read(MAX_DIFF_BYTES + 1)
            if len(data) > MAX_DIFF_BYTES:
                process.kill()
        finally:
            timer.cancel()
            process.stdout.close()
            process.wait()
        errors.seek(0)
        message = errors.read().decode("utf-8", errors="replace").strip()
    cut = None
    if len(data) > MAX_DIFF_BYTES:
        cut, data = f"beyond {MAX_DIFF_BYTES // 1024 // 1024} MB", data[:MAX_DIFF_BYTES]
    elif late.is_set():
        cut = f"over {DIFF_SECONDS} s"
    if cut:
        data = data[:data.rfind(b"\n") + 1]
    elif process.returncode != 0:
        stop(f"git diff: {message}")
    return data.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n"), cut


def unseen_lines(repo, name, unread):
    """Return the added lines of a file the diff has no text for; one it cannot read is noted, not an error.

    A text file cut at the cap adds its name to `unread`: what it holds is unknown.
    """
    full = os.path.join(repo, name)
    if not os.path.lexists(full):
        return []
    try:
        data, beyond = read_capped(full)
    except NotRead as error:
        print(f"not read: {name}: {error}", file=sys.stderr)
        return []
    if beyond and b"\0" in data:
        print(f"not read: {name}: binary, beyond 2 MB", file=sys.stderr)
        return []
    if beyond:
        reason = f"{name}: beyond 2 MB"
        print(f"not read: {reason}; content signals assumed", file=sys.stderr)
        unread.append((name, reason))
    text = data.decode("utf-8", errors="replace")
    return [(name, "adds", row.rstrip("\n")) for row in io.StringIO(text, newline=None)]


def diff_text(repo, base, head, unread):
    """Return git's -U0 diff as text, cut at 32 MiB or 60 s; a cut adds a reason to `unread` and prints one note."""
    if loop_folder.mode(repo):
        return loop_folder.diff_text(repo, base, head, unread)
    revisions = [base, head] if head else [base]
    try:
        made = set(loop_paths.SNAPSHOTS)
        args = loop_md.no_programs(["diff", "--no-ext-diff", "--no-textconv", "--src-prefix=a/", "--dst-prefix=b/",
                                    "-U0", "--no-renames", "--end-of-options", *revisions])
        argv, env = loop_paths.harden(
            [*loop_md.READ, "-c", "core.quotepath=off", "-c", "core.bigFileThreshold=4m", "-C", repo, *args],
            None, loop_md.read_env(repo), snapshot=True, programs=(repo, args))
        end = loop_paths.ender(made)
        try:
            output, cut = bounded_git(argv, env)
        except BaseException:
            end(False)
            raise
        end(True)
    except loop_paths.NotSet as error:
        stop(str(error))
    if cut:
        reason = f"git diff: {cut}"
        print(f"not read: {reason}; content signals assumed", file=sys.stderr)
        unread.append((None, reason))
    return output


def changed_lines(output, repo, files, unread):
    """Yield (path, 'adds' or 'removes', line) for every line the diff changes, then the work-tree lines of a file
    it shows no text for (an untracked file, or a binary one)."""
    old, new, seen, header = None, None, set(), False
    for line in io.StringIO(output, newline="\n"):
        line = line.removesuffix("\n").removesuffix("\r")
        if line.startswith("diff --git "):
            old, new, header = None, None, True
        elif header and line.startswith("--- "):
            old = header_path(line[4:], "a/")
        elif header and line.startswith("+++ "):
            new = header_path(line[4:], "b/")
            seen.update(path for path in (old, new) if path)
        elif header and line.startswith("@@"):
            header = False
        elif not header and line.startswith("+") and new:
            yield new, "adds", line[1:]
        elif not header and line.startswith("-") and old:
            yield old, "removes", line[1:]
    for name in files:
        if name not in seen:
            yield from unseen_lines(repo, name, unread)


def areas_of_diff(areas, repo, base, head, sensitive=()):
    """Return {area: why} for the real diff: changed paths, signals in lines it adds or removes, sensitive paths.

    Lines are scanned as they stream, never held. Where content was left unread (a text file beyond 2 MB, a cut git
    diff) its signals are unknown, so the data, security and ai areas are selected as if they had matched.
    """
    files = changed_files(repo, base, head)
    found = {name: f"changed file {path}" for name, path in areas_of_files(areas, files).items()}
    docs = areas.get("docs", {}).get("paths", [])
    unread = []
    output = diff_text(repo, base, head, unread)
    assume = bool(unread)
    patterns = {name: re.compile("|".join(area["signals"]), re.IGNORECASE) for name, area in areas.items()
                if name not in found and area["signals"] and not (assume and name in ASSUMED)}
    for path, kind, text in changed_lines(output, repo, files, unread):
        if not patterns or matches(path, docs):
            continue
        for name in [name for name, pattern in patterns.items() if pattern.search(text)]:
            found[name] = f"{path} {kind}: {text.strip()[:80]}"
            del patterns[name]
    unknown = next((why for path, why in unread if path is None or not matches(path, docs)), None)
    for name, area in areas.items():
        if unknown and name in ASSUMED and name not in found and area["signals"]:
            found[name] = f"{unknown}: not read, so its content signals are assumed"
    mark_sensitive(found, files, sensitive)
    return found


def pack_section(path, name):
    """Return the text under a pack's `## name` heading, or None when the pack has no such section."""
    parts = re.split(r"^## (.+?)\s*$", read_text(path), flags=re.MULTILINE)
    for heading, body in zip(parts[1::2], parts[2::2]):
        if heading == name:
            return body.strip("\n")
    return None


def print_section(name, path, section):
    """Print one pack's section under a line naming the pack, its path and the section."""
    body = pack_section(path, section)
    print(f"{name} pack, {section} section ({path}):")
    print(body if body is not None else f"(this pack has no {section} section: read the file)")


def report(title, found, areas, sections=None, only=None):
    """Print the areas, why each was picked, the pack files for the agents, and whether a security review runs.

    With `sections`, each pack's text of those sections follows its path, for the agent that applies it; `only`
    limits that text to the named areas (the security reviewer agent reads two packs, not all the task's).
    """
    print(f"{title}: {', '.join(sorted(found)) or 'none'}")
    for name in sorted(found):
        print(f"- {name}: {found[name]}")
        path = areas.get(name, {}).get("pack") or os.path.join(PACKS, name + ".md")
        print(f"  pack: {path}")
        if sections and (not only or name in only):
            for section in sections:
                print_section(name, path, section)
    own = sorted(set(found) & set(OWN_SESSION))
    print(f"security reviewer agent: {'yes (' + ', '.join(own) + ')' if own else 'no'}")


def plan(args):
    """Print the areas each task (or one task) declares."""
    packs = project_checks(args.repo, args.project_checks, args.split, args.feature)
    areas, text = load_areas(args.areas, packs), read_text(args.plan, explicit=True)
    only(args, areas)
    sensitive = sensitive_paths(args.repo, args.settings)
    tasks = [args.task] if args.task else list(dict.fromkeys(filter(None, map(task_id, text.splitlines()))))
    if not tasks:
        stop("plan.md has no tasks (### T01: ...)")
    for task in tasks:
        report(f"checks {task} (plan)", areas_of_plan(areas, text, task, sensitive), areas, args.section,
               only(args, areas))
    return 0


def only(args, areas):
    """Return the set of areas named by --only, or None for every selected area; stop on a misuse."""
    if not args.only:
        return None
    if not args.section:
        stop("--only limits what --section prints: give --section too")
    names = {name.strip() for name in args.only.split(",") if name.strip()}
    unknown = sorted(names - set(areas))
    if unknown:
        stop(f"--only names no known area: {', '.join(unknown)} (areas: {', '.join(sorted(areas))})")
    return names


def packs(args):
    """Print one section of every pack: the planner agent's hand-over, all areas, nothing else."""
    areas = load_areas(args.areas, project_checks(args.repo, args.project_checks, args.split, args.feature))
    for name in sorted(areas):
        print_section(name, areas[name].get("pack") or os.path.join(PACKS, name + ".md"), args.section)
    return 0


def diff(args):
    """Print the areas the real diff touches; exit 1 when it touches one the task's plan did not declare."""
    areas = load_areas(args.areas, project_checks(args.repo, args.project_checks, args.split, args.feature))
    sensitive = sensitive_paths(args.repo, args.settings)
    chosen = only(args, areas)
    found = areas_of_diff(areas, args.repo, args.base, args.head, sensitive)
    report("checks (diff)", found, areas, args.section, chosen)
    if not (args.plan and args.task):
        return 0
    plan_text = read_text(args.plan, explicit=True)
    declared = areas_of_plan(areas, plan_text, args.task, sensitive)
    undeclared = sorted(set(found) - set(declared))
    files = changed_files(args.repo, args.base, args.head)
    if loop_folder.mode(args.repo):
        packages, checked, notes = [], [], []
        why = ("compared with git only; this folder is in folder mode, so no added package was checked against "
               "the plan")
        cannot = [("(dependency manifests)", why)]
    else:
        packages, cannot, checked, notes = check_dependencies.check_manifests(
            args.repo, args.base, args.head, files, plan_text, args.task)
    for note in notes[:MAX_FINDINGS_SHOWN]:
        print(f"not checked: {note}")
    if len(notes) > MAX_FINDINGS_SHOWN:
        print(f"not checked: {len(notes) - MAX_FINDINGS_SHOWN} more notes not shown")
    if checked and not packages and not cannot:
        print(f"checked: {', '.join(checked)}: every added package is named in {args.task}")
    for path, name in packages[:MAX_FINDINGS_SHOWN]:
        print(f"UNDECLARED dependency in {path}: {name[:200]} is not named in the plan for {args.task}; "
              f"write `{name[:200]}` exactly in the task line or its approach")
    if len(packages) > MAX_FINDINGS_SHOWN:
        print(f"UNDECLARED dependency: {len(packages) - MAX_FINDINGS_SHOWN} more packages not shown "
              f"(first {MAX_FINDINGS_SHOWN} listed, {len(packages)} in all)")
    for path, reason in cannot:
        print(f"dependency check CANNOT CHECK {path}: {reason}")
    if undeclared:
        print(f"UNDECLARED by the plan for {args.task}: {', '.join(undeclared)}")
    if cannot:
        return 2
    return 1 if undeclared or packages else 0


def main(argv=None):
    """Run plan or diff; exit 0 when done, 1 when the diff touches an undeclared area, 2 when it could not check."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    pln = commands.add_parser("plan", help="the areas a plan's tasks declare")
    pln.add_argument("plan", help="path to plan.md")
    pln.add_argument("--task", help="one task ID, for example T01 (default: every task)")
    pln.set_defaults(run=plan)
    dif = commands.add_parser("diff", help="the areas a task's real diff touches")
    dif.add_argument("--base", required=True, help="the commit the task started from")
    dif.add_argument("--head", help="the task's last commit; omit to compare the working tree")
    dif.add_argument("--plan", help="with --task: also compare with what the plan declared")
    dif.add_argument("--task", help="task ID, for example T01")
    dif.set_defaults(run=diff)
    pks = commands.add_parser("packs", help="one section of every pack, for the planner agent")
    pks.add_argument("--section", required=True, choices=SECTIONS, help="the section to print")
    pks.set_defaults(run=packs)
    for sub in (pln, dif):
        sub.add_argument("--section", choices=SECTIONS, action="append",
                         help="also print this section of each pack, for the agent that applies it (Plan, Tests, "
                              "Code, Review or Verify); give it twice for two sections")
        sub.add_argument("--only", help="with --section: only for these areas, for example security,dependencies")
    for sub in (pln, dif, pks):
        sub.add_argument("--repo", default=".", help="the production repo (default: current directory)")
        sub.add_argument("--settings", help="the project's settings file (default: found through loop_paths.py)")
        sub.add_argument("--areas", default=AREAS_FILE, help="JSON file of path patterns and signals per area")
        sub.add_argument("--project-checks", help="the project's check packs (default: project/checks/ in the project "
                                                  "folder, when there is one)")
        sub.add_argument("--split", help="layout 2: the split whose checks/ holds the packs (default: the only one)")
        sub.add_argument("--feature", help="layout 2: the feature whose split's checks/ holds the packs")
    args = parser.parse_args(argv)
    ROOTS.append(os.path.realpath(args.repo))
    try:
        return args.run(args)
    except Exception as error:  # noqa: BLE001 - exit 1 is UNDECLARED, so a checker bug must exit 2
        print(f"CANNOT CHECK: unexpected {type(error).__name__}: {error}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
