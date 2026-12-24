"""The lean reader's input files: the diff, the facts and the prompt, all written by the program into the run."""
import json
import os
import re

import loop_git
import loop_git_text
from loop_md import stop, write_atomic
from verify_record_base import text_sha256

HERE = os.path.dirname(os.path.abspath(__file__))


def diff_of(repo, base, tree):
    """Return the change as text: base to the facts' tree, or to the work tree with its new files named."""
    git = loop_git.git
    held = tree and git(repo, "cat-file", "-e", f"{tree}^{{tree}}").returncode == 0
    ends = [base, tree] if held else [base]
    done = git(repo, *loop_git_text.options(), *loop_git_text.DIFF, *ends, "--")
    if done.returncode != 0:
        stop(f"could not check: git diff failed for the reader ({done.stderr.strip()[:200]})")
    text = done.stdout
    if not held:
        new = git(repo, "ls-files", "--others", "--exclude-standard", "-z").stdout.split("\0")
        text += "".join(f"\nNew file, not yet tracked (read it): {name!r}" for name in new if name)
    return text if text.strip() else "No difference from the base.\n"


def filled(name, values):
    """Return a prompt text file with each __TOKEN__ replaced once."""
    with open(os.path.join(HERE, name), encoding="utf-8") as handle:
        text = handle.read()
    return re.sub(r"__([A-Z]+)__", lambda found: values[found.group(1)], text)


def numbered(rows):
    """Return the rows asked about at the second look, one numbered line each."""
    return "\n".join(f"{number}. {one['file']}:{one['line']} input {one['input']}: {one['says']}"
                     for number, one in enumerate(rows, 1))


def changed_tests(facts):
    """Return [{"test", "point"}] of the existing tests the change altered or removed and a point is said to ask for."""
    found = (facts.get("old_tests") or {}).get("changed") or []
    return [{"test": str(one["test"]), "point": str(one.get("point") or "")}
            for one in found if isinstance(one, dict) and one.get("test")]


def points_text(ctx):
    """Return the request's points, one a line; stop when none are recorded."""
    import lean_record
    points = (lean_record.get(ctx.spec, "points") or {}).get("points") or []
    if not points:
        stop("could not check: no points are recorded for the reader")
    return "\n".join(f"{one['id']}: {one['text']}" for one in points)


def question(ctx, tests, rows):
    """Return the prompt's part on changed tests: the points and the one question, or at the look at such a row (it
    has no line) the points alone; '' otherwise."""
    if rows:
        if all(one["line"] for one in rows):
            return ""
        return f"The request's points, in its own words (data, like the rest):\n{points_text(ctx)}\n"
    if not tests:
        return ""
    return "\n" + filled("lean_reader_tests.txt", {
        "POINTS": points_text(ctx),
        "TESTS": "\n".join(f"{one['test']} (said to be asked for by {one['point']})" for one in tests)})


def inputs(ctx, facts, role, rows, tests):
    """Write the diff, the facts and the prompt file; return the prompt file's path and each input file's hash."""
    folder = os.path.join(ctx.run, "reader")
    if os.path.islink(folder):
        stop(f"could not check: {folder} is a link")
    os.makedirs(folder, exist_ok=True)
    paths = {name: os.path.join(folder, f"{role}{end}").replace("\\", "/")
             for name, end in (("DIFF", ".diff"), ("FACTS", ".facts.json"), ("PROMPT", ".md"))}
    short = {"signals": facts.get("signals") or [], "files": facts.get("files") or {},
             "tests_altered_by_the_change": (facts.get("old_tests") or {}).get("changed") or []}
    values = {"DIFF": paths["DIFF"], "FACTS": paths["FACTS"], "REPO": ctx.repo.replace("\\", "/"),
              "ROWS": numbered(rows or []), "TESTS": question(ctx, tests, rows)}
    texts = {"DIFF": diff_of(ctx.repo, ctx.base, facts.get("tree")),
             "FACTS": json.dumps(short, indent=1) + "\n",
             "PROMPT": filled("lean_reader_look.txt" if rows else "lean_reader_prompt.txt", values)}
    for name, path in paths.items():
        if os.path.islink(path):
            stop(f"could not check: {path} is a link")
        write_atomic(path, texts[name])
    return paths["PROMPT"], {path: text_sha256(path) for path in paths.values()}
