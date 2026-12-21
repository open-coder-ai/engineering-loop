"""The progress command of collect_run_summary: the facts line and the Ruled out: block."""
import os
import re
import stat
import unicodedata

import loop_folder
import loop_paths
from collect_run_summary_budget import budget_lock, read_or_empty
from collect_run_summary_log import load, log_path
from loop_md import stop, table_rows, write_atomic

TASK_STATES = ("not-started", "in-progress", "done", "failed", "blocked")
HEAD_FIELDS = ("Production repo", "Branch", "Head commit", "Pushed", "Stage", "State", "Build↔verify cycle",
               "Verification", "Pull request", "Merge policy")
RULED_OUT = "Ruled out:"
RULED_SAME = "same failing output after a fix round"
RULED_LIMIT = 300
RULED_SHOWN = 50


def progress_path(spec_dir):
    """Return the path of progress.md inside the spec folder's working files."""
    return os.path.join(spec_dir, ".run", "progress.md")


def read_progress(spec_dir):
    """Return (header fields, in-progress text, task rows by ID) of the progress.md already there; empty when none."""
    text = read_or_empty(progress_path(spec_dir))
    fields, busy, tasks = {}, "", {}
    for line in text.splitlines():
        if line == RULED_OUT:
            break
        if line.startswith("- In progress:"):
            busy = line.split(":", 1)[1].strip()
        elif line.startswith("- "):
            for part in line[2:].split(" · "):
                label, _, value = part.partition(":")
                if label.strip() in HEAD_FIELDS:
                    fields[label.strip()] = value.strip()
    for cells in table_rows(text.splitlines()):
        if re.match(r"^T\d+$", cells[0]) and len(cells) >= 7:
            tasks[cells[0]] = cells[1:7]
    return fields, busy, tasks


def escaped(text):
    """Return the text with each control, format (bidi, zero-width) and line-break character as a visible escape."""
    return "".join(f"\\u{ord(c):04x}" if unicodedata.category(c) in ("Cc", "Cf", "Cs", "Zl", "Zp") else c
                   for c in text)


def block_over(line):
    """Return whether a line ends the Ruled out: block: a heading, a table row, the States line or a header field."""
    return line.startswith(("#", "|", "States:")) or (line.startswith("- ") and
                                                       line[2:].partition(":")[0] in (*HEAD_FIELDS, "In progress"))


def cut_block(lines):
    """Return (lines before Ruled out:, the block's lines, lines after the block); with no block, (lines, [], [])."""
    if RULED_OUT not in lines:
        return lines, [], []
    at = lines.index(RULED_OUT)
    end = next((i for i in range(at + 1, len(lines)) if block_over(lines[i])), len(lines))
    return lines[:at], lines[at + 1:end], lines[end:]


def block_lines(lines):
    """Return the escaped lines of a block: the unparseable ones too, no blank and no 'none'."""
    return [escaped(line) for line in lines if line.strip() and line != "none"]


def backup_path(spec_dir):
    """Return the path of the copy of the Ruled out: lines kept beside progress.md, in case a rewrite drops them."""
    return os.path.join(spec_dir, ".run", "ruled-out.txt")


BACKUP_LIMIT = 64 * 1024


RULED_LINE = re.compile(r"(- T\d+ \| [^|]* \| )(.*)", re.DOTALL)


def cut_reason(line):
    """Return a copy's line cut the way a live one is (only its reason, to RULED_LIMIT); a line of no known form is cut
    whole, so the copy of a long line is the line itself and the two are one entry."""
    found = RULED_LINE.fullmatch(line)
    return found.group(1) + found.group(2)[:RULED_LIMIT] if found else line[:RULED_LIMIT]


def backup_lines(spec_dir):
    """Return the lines of the copy; stop (exit 2) when it is no regular file or over 64 KB; a missing one is empty."""
    path = backup_path(spec_dir)
    try:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    except AttributeError:  # no such flags (Windows): refuse a symbolic link by hand
        flags = os.O_RDONLY | os.O_BINARY
        if os.path.islink(path):
            stop(f"{path} is a symbolic link; remove it, progress writes it again")
    try:
        descriptor = os.open(path, flags)
    except FileNotFoundError:
        return []
    except OSError as error:
        stop(f"{path} cannot be read ({error.strerror}); remove it, progress writes it again")
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_size > BACKUP_LIMIT:
            stop(f"{path} is not a regular file under {BACKUP_LIMIT} bytes; remove it, progress writes it again")
        data = os.read(descriptor, BACKUP_LIMIT)
    finally:
        os.close(descriptor)
    return [cut_reason(line) for line in data.decode("utf-8", "replace").splitlines()]


def file_ruled_out(spec_dir):
    """Return the escaped lines of the Ruled out: block in the progress.md there now."""
    return block_lines(cut_block(read_or_empty(progress_path(spec_dir)).splitlines())[1])


def read_ruled_out(spec_dir):
    """Return the escaped block lines of progress.md, then any the copy beside it holds that the file lost."""
    kept = block_lines(backup_lines(spec_dir))
    return list(dict.fromkeys(file_ruled_out(spec_dir) + kept))


def ruled_out_line(task, value, text):
    """Return one block line: the task, the failing output's fingerprint or none, and the reason on one line."""
    return f"- {task} | {value or 'none'} | {escaped(' '.join(text.split()))[:RULED_LIMIT]}"


def repeated_fingerprints(events):
    """Return (task, fingerprint) for each failing output a task met again after a fix round, in log order."""
    seen, rounds, found = {}, {}, []
    for event in events:
        task = event.get("task")
        if event["kind"] == "fix-round":
            for key in ([task] if task else list(seen)):
                rounds[key] = rounds.get(key, 0) + 1
        elif event["kind"] == "fingerprint":
            value = event.get("fingerprint")
            if task in seen and seen[task][0] == value and rounds.get(task, 0) > seen[task][1]:
                if (task, value) not in found:
                    found.append((task, value))
            seen[task] = (value, rounds.get(task, 0))
    return found


def ruled_out_block(spec_dir, events, args):
    """Return the block lines: those already in the file, then the repeats the log shows, then the one given now."""
    lines = read_ruled_out(spec_dir)
    added = [ruled_out_line(task, value, RULED_SAME) for task, value in repeated_fingerprints(events)
             if re.match(r"^T\d+$", str(task)) and re.match(r"^[0-9a-f]{16}$", str(value))]
    if args.ruled_out:
        added.append(ruled_out_line(args.task, args.fingerprint, args.ruled_out))
    return lines + [line for line in dict.fromkeys(added) if line not in lines]


def live_facts(repo):
    """Return the production key, branch, short head commit and whether the head is pushed, as git says now."""
    if loop_folder.mode(repo):
        return loop_folder.facts(repo)
    root = loop_paths.production_root(repo)
    if root is None:
        stop(f"{os.path.abspath(repo)} is not inside a git repository")
    head = loop_paths.git(root, "rev-parse", "--short=7", "HEAD") or "none"
    upstream = loop_paths.git(root, "rev-parse", "@{u}")
    pushed = "yes" if upstream and upstream == loop_paths.git(root, "rev-parse", "HEAD") else "no"
    return {"Production repo": loop_paths.project_key(root),
            "Branch": loop_paths.git(root, "rev-parse", "--abbrev-ref", "HEAD") or "none",
            "Head commit": head, "Pushed": pushed}


def compare_progress(args):
    """Print what progress.md says against what git says; exit 1 for each difference."""
    fields, _, tasks = read_progress(args.spec_dir)
    if not fields:
        print(f"progress: no {progress_path(args.spec_dir)}; start from the first stage")
        return 1
    live = live_facts(args.repo)
    ruled = read_ruled_out(args.spec_dir)
    lost = len(ruled) - len(file_ruled_out(args.spec_dir))
    differ = [f"{name.lower()}: progress.md says {fields.get(name, 'nothing')}, the repo has {live[name]}"
              for name in ("Branch", "Head commit", "Pushed")
              if not (fields.get(name, "")[:7] == live[name][:7] if name == "Head commit"
                      else fields.get(name) == live[name])]
    if lost:
        differ.append(f"{RULED_OUT} block lost {lost} line(s); run 'progress' to restore them")
    differ += [f"task {name}: State is '{escaped(cells[2])}', not one of {', '.join(TASK_STATES)}"
               for name, cells in tasks.items() if cells[2] not in TASK_STATES]
    if differ:
        print(f"progress: DIFFERS ({len(differ)}); the repo is right, correct progress.md")
        for line in differ:
            print(f"- {line}")
    else:
        print(f"progress: matches the repo (branch {live['Branch']}, head {live['Head commit']}, "
              f"pushed {live['Pushed']}); stage {fields.get('Stage', '?')}, "
              f"pull request {fields.get('Pull request', 'none')}")
    if ruled:
        print(f"{RULED_OUT} ({len(ruled)}); hand the task's lines to the implementer that resumes it")
        if len(ruled) > RULED_SHOWN:
            print(f"{len(ruled) - RULED_SHOWN} earlier lines in {progress_path(args.spec_dir)}")
        print("\n".join(ruled[-RULED_SHOWN:]))
    return 1 if differ else 0


def progress(args):
    """Refresh the facts line and Ruled out: block of .run/progress.md (the agent writes the rest), or compare it."""
    if args.compare:
        return compare_progress(args)
    if getattr(args, "render", False):
        render_file(args)
    if args.ruled_out is not None and not (re.match(r"^T\d+$", args.task or "") and args.ruled_out.strip()):
        stop("--ruled-out needs --task T[nn] and the approach with its reason")
    if args.fingerprint and not (args.ruled_out and re.match(r"^[0-9a-f]{16}$", args.fingerprint)):
        stop("--fingerprint is the 16 hex characters 'fingerprint' printed, and goes with --ruled-out")
    with budget_lock(args.spec_dir, "progress.lock"):
        return write_progress(args)


def render_file(args):
    """Write progress.md above its Ruled out: block from the run log, plan.md and the status the caller gives."""
    from collect_run_summary_render import render_progress
    events = load(args.spec_dir) if os.path.exists(log_path(args.spec_dir)) else []
    fields, busy, tasks = read_progress(args.spec_dir)
    old = read_or_empty(progress_path(args.spec_dir)).splitlines()
    block = cut_block(old)[1:]
    os.makedirs(os.path.dirname(progress_path(args.spec_dir)), exist_ok=True)
    lines = render_progress(args, events, fields, busy, tasks)
    tail = ["", RULED_OUT, *(block[0] or ["none"]), *(["", *block[1]] if block[1] else [])]
    write_atomic(progress_path(args.spec_dir), "\n".join(lines + tail) + "\n")


def write_progress(args):
    """Set the facts line from git and the Ruled out: block in progress.md, keeping the agent's other lines."""
    live = live_facts(args.repo)
    facts = (f"- Production repo: {live['Production repo']} · Branch: {live['Branch']} · "
             f"Head commit: {live['Head commit']} · Pushed: {live['Pushed']}")
    events = load(args.spec_dir) if os.path.exists(log_path(args.spec_dir)) else []
    block = [RULED_OUT, *(ruled_out_block(args.spec_dir, events, args) or ["none"])]
    lines, _, tail = cut_block(read_or_empty(progress_path(args.spec_dir)).splitlines())
    while lines and not lines[-1].strip():
        lines.pop()
    seed = ["# Progress [feature]", "", *([f"- Stage: {args.stage}"] if args.stage else [])]
    lines = lines or seed
    where = next((i for i, line in enumerate(lines) if line.startswith("- Production repo:")), None)
    if where is None:
        lines[1:1] = ["", facts]
    else:
        lines[where] = facts
    os.makedirs(os.path.dirname(progress_path(args.spec_dir)), exist_ok=True)
    after = ["", *tail] if tail else []
    write_atomic(progress_path(args.spec_dir), "\n".join([*lines, "", *block, *after]) + "\n")
    if len(block) > 1 and block[1] != "none":
        kept = block[1:]
        while len("\n".join(kept).encode("utf-8")) >= BACKUP_LIMIT:
            kept = kept[1:]
        write_atomic(backup_path(args.spec_dir), "\n".join(kept) + "\n")
    print(f"progress: wrote {progress_path(args.spec_dir)}: head {live['Head commit']}, pushed {live['Pushed']}")
    return 0
