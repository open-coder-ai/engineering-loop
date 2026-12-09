"""List the files a fix round changed that no finding names and the task's plan entry does not declare."""
import argparse
import contextlib
import io
import os
import re
import sys

from check_dependencies import CannotCheck
from check_sizing import sizing_line, task_id
from check_tool_configs import changes, declared_matcher, pair_moves
from loop_md import console_replace, read_text, shown, stop

MAX_SHOWN = 20
ROW = re.compile(r"\s*(?:non-)?blocking:", re.IGNORECASE)
TOKEN = re.compile(r"[\w.@+~/\\-]+")
LINE_SUFFIX = re.compile(r"(?::\d+(?:[:-]\d+)*|#L\d+(?:-L?\d+)?)$")


def named_paths(text):
    """Return the path-like words of a text, without backticks, a leading ./, a :line or #Lnn, or end punctuation.

    A word written with a leading slash (an absolute path, a Windows one with its drive cut off) keeps that slash.
    """
    found = set()
    for token in TOKEN.findall(text):
        token = token.replace("\\", "/").rstrip(".,;:-")
        token = LINE_SUFFIX.sub("", token).rstrip(".,;:-")
        while token.startswith("./"):
            token = token[2:]
        if token.strip("/"):
            found.add(re.sub(r"/+", "/", token))
    return found


def suffixes(path):
    """Return a path and each trailing part of it that starts at a folder boundary: a/b/c.py, b/c.py, c.py."""
    parts = path.split("/")
    return ["/".join(parts[index:]) for index in range(len(parts))]


def index_words(words):
    """Return (relative words, trailing parts of absolute words) as two sets to look paths up in."""
    relative, absolute = set(), set()
    for word in words:
        if word.startswith("/"):
            absolute.update(suffixes(word.lstrip("/")))
        else:
            relative.add(word)
    return relative, absolute


def finding_rows(text):
    """Return the text of the finding rows (a line starting blocking: or non-blocking:) of a findings file."""
    return "\n".join(line for line in text.splitlines() if ROW.match(line))


def names(path, indexed):
    """Say whether a finding's word names the path.

    A relative word names it when it is the whole path or a trailing part of it from a folder boundary. An absolute
    word names it when it ends with the whole path, so /ci/repo/src/a.py names src/a.py and never other/a.py.
    """
    relative, absolute = indexed
    return path in absolute or any(part in relative for part in suffixes(path))


def unexplained(files, indexed, declares):
    """Return the diff entries (status, old path, new path) that no indexed finding word and no declared entry names."""
    found = []
    for status, old_path, new_path in files:
        paths = {old_path, new_path}
        if any(names(path, indexed) or declares(path) for path in paths):
            continue
        found.append((status, old_path, new_path))
    return found


def block_files(line):
    """Return the files a sizing line lists, read leniently: the path word and notes after a ';' are ignored.

    Real plans write `→ full (risk is high)` and `README.md; store.py unchanged`; neither says which file changed.
    """
    facts = re.sub(r"->", "→", line).partition("→")[0]
    for part in facts.replace("[", "").replace("]", "").split("·"):
        part = part.strip()
        if part.lower().startswith("files"):
            listed = re.sub(r"^\d+", "", part[5:].strip()).lstrip(": ")
            return [name.split(";")[0].strip(" `") for name in listed.split(",") if name.split(";")[0].strip(" `")]
    return []


def declared_files(plan_text, task):
    """Return the files every task's sizing block of the plan declares; the checked task must have a Sizing line."""
    found = block_files(sizing_line(plan_text, task))
    for line in plan_text.splitlines():
        other = task_id(line)
        if other and other != task.upper():
            try:
                with contextlib.redirect_stderr(io.StringIO()):
                    found += block_files(sizing_line(plan_text, other))
            except SystemExit:
                pass  # another task's unusable block declares nothing; check_sizing reports it for that task
    return found


def label(entry):
    """Return how a path is written in the line: a rename shows both paths, a delete says so."""
    status, old_path, new_path = entry
    if status == "R":
        return f"{new_path} (renamed from {old_path})"
    if status == "C":
        return f"{new_path} (copied from {old_path})"
    return f"{old_path} (deleted)" if status == "D" else new_path


def report(task, entries):
    """Return the one input line for the reviewer, or '' when every file is named or declared."""
    if not entries:
        return ""
    shown_paths = ", ".join(shown(label(entry)) for entry in entries[:MAX_SHOWN])
    more = f", and {len(entries) - MAX_SHOWN} more ({len(entries)} in all)" if len(entries) > MAX_SHOWN else ""
    return (f"fix round {task}: {len(entries)} changed file(s) that no finding names and the task does not declare "
            f"(file names, for you to judge; nothing is refused): {shown_paths}{more}")


def main(argv=None):
    """Print the line when a fix round changed an unexplained file, nothing otherwise; exit 0, or 2 when unreadable."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", help="path to plan.md")
    parser.add_argument("task", help="task ID, for example T01")
    parser.add_argument("--base", required=True, help="the commit before the fix round")
    parser.add_argument("--head", help="the fix round's last commit; omit to compare the working tree")
    parser.add_argument("--repo", default=".", help="the repository (default: current directory)")
    parser.add_argument("--findings", action="append", default=[], metavar="FILE",
                        help="a findings file the round answers; only its finding rows count (repeat for more)")
    parser.add_argument("--output", action="append", default=[], metavar="FILE",
                        help="the real output of a failed check or CI log the round answers; all of it counts")
    args = parser.parse_args(argv)
    if not args.findings and not args.output:
        stop("name what the round answers: --findings FILE or --output FILE")
    repo = os.path.abspath(args.repo)
    declared = declared_files(read_text(args.plan), args.task)
    words = set()
    for path in args.findings:
        words |= named_paths(finding_rows(read_text(path)))
    for path in args.output:
        words |= named_paths(read_text(path))
    try:
        files = changes(repo, args.base, args.head)
    except CannotCheck as error:
        stop(str(error))
    if not args.head:
        try:
            files = pair_moves(repo, args.base, files, lambda path: True)
        except CannotCheck:
            pass  # a move stays a delete and an added file: both are listed, which is the safe reading
    declares, _ = declared_matcher(declared, repo)
    line = report(args.task, unexplained(files, index_words(words), declares))
    if line:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
