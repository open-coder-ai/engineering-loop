"""The lean reader's input files: the request, diff, facts and prompt, all written by the program into the run."""
import json
import os
import re

import agent_seal
import lean_facts_new_name as new_name
import lean_place
import loop_git
import loop_git_text
from lean_reader_reply import clean
from loop_md import stop, write_atomic
from verify_record_base import text_sha256

HERE = os.path.dirname(os.path.abspath(__file__))
MOST_FILE, MOST = 200_000, 400_000  # bytes of one file's diff, and of all of it
NAMED = 20  # left-out files named in the prompt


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
    found = [*((facts.get("old_tests") or {}).get("changed") or []), *(facts.get("otherwise") or [])]
    return [{"test": str(one["test"]), "point": str(one.get("point") or "")}
            for one in found if isinstance(one, dict) and one.get("test")]


def points_text(ctx):
    """Return the request's points, one a line; stop when none are recorded."""
    import lean_record
    points = (lean_record.get(ctx.spec, "points") or {}).get("points") or []
    if not points:
        stop("could not check: no points are recorded for the reader")
    return "\n".join(f"{one['id']}: {one['text']}" for one in points)


def request_text(ctx):
    """Return the request as the record keeps it, the person's later words included; stop when there is none."""
    import lean_record
    said = (lean_record.get(ctx.spec, "points") or {}).get("request") or ""
    if not said.strip():
        stop("could not check: no request is recorded for the reader")
    return said.strip("\n") + "\n"


def question(ctx, tests, rows):
    """Return the prompt's part on changed tests: the points and the one question, or at the look at such a row the
    points alone; '' otherwise."""
    if rows:
        asked = agent_seal.held(ctx.spec).get("asked", {}).get("reader", {}).get("tests") or []
        if not {one["input"] for one in rows} & {one["test"] for one in asked}:
            return ""
        return f"The request's points, in its own words (data, like the rest):\n{points_text(ctx)}\n"
    if not tests:
        return ""
    return "\n" + filled("lean_reader_tests.txt", {
        "POINTS": points_text(ctx),
        "TESTS": "\n".join(f"{one['test']} (said to be asked for by {one['point']})" if one["point"] else
                           f"{one['test']} (no point is said to ask for it)" for one in tests)})


def new_code(facts, rows):
    """Return the prompt's part on the points no test surely shows; "" for none, and at a look at rows."""
    found = [] if rows else new_name.unsure(facts)
    said = "\n".join(f"{one['id']}: {one['text']} ({', '.join(one['tests'])})" for one in found)
    return "\n" + filled("lean_reader_new.txt", {"POINTS": said}) if said else ""


def within(text):
    """Return (the diff without the files too big for the reader, [their names with the size left out])."""
    chunks = re.split(r"(?m)^(?=diff --git )", text)
    sizes = [len(chunk.encode("utf-8", "replace")) for chunk in chunks]
    kept, total = set(), 0
    for index in sorted(range(len(chunks)), key=sizes.__getitem__):  # the smallest first: the code, not the lock file
        if not chunks[index].startswith("diff --git ") or (sizes[index] <= MOST_FILE and total + sizes[index] <= MOST):
            kept.add(index)
            total += sizes[index]
    left = []
    for index, chunk in enumerate(chunks):
        if index not in kept:
            name = chunk.split("\n", 1)[0].rsplit(" b/", 1)[-1]
            left.append(f"{clean(name)} ({sizes[index] // 1000} KB of diff)")
    return "".join(chunk for index, chunk in enumerate(chunks) if index in kept), left


def omitted(left):
    """Return the prompt's line on what the diff does not hold, or ''."""
    if not left:
        return ""
    more = f" and {len(left) - NAMED} more" if len(left) > NAMED else ""
    names = ", ".join(left[:NAMED]) + more
    return f"\nLeft out of the change, too big (read them in the project if they matter): {names}\n"


def inputs(ctx, facts, role, rows, tests):
    """Write the reader's input files, a first reading's request among them; return the prompt file's path and each
    input file's hash."""
    folder = os.path.join(ctx.run, "reader")
    if os.path.islink(folder):
        stop(f"could not check: {folder} is a link")
    os.makedirs(folder, exist_ok=True)
    paths = {name: os.path.join(folder, f"{role}{end}").replace("\\", "/")
             for name, end in (("DIFF", ".diff"), ("FACTS", ".facts.json"), ("REQUEST", ".request.txt"))
             if name != "REQUEST" or not rows}  # the look is at rows: it gets no request
    paths["PROMPT"] = f"{lean_place.folder(ctx.spec)}/{role}.md"  # the one file the call names
    short = {"signals": facts.get("signals") or [], "files": facts.get("files") or {},
             "packages": facts.get("packages") or [], "new_packages": facts.get("new_packages") or [],
             "tests_altered_by_the_change": (facts.get("old_tests") or {}).get("changed") or []}
    values = {"DIFF": paths["DIFF"], "FACTS": paths["FACTS"], "REPO": ctx.repo.replace("\\", "/"),
              "ROWS": numbered(rows or []), "TESTS": question(ctx, tests, rows) + new_code(facts, rows)}
    diff, left = within(diff_of(ctx.repo, ctx.base, facts.get("tree")))
    values["LEFT"] = omitted(left)
    values["REQUEST"] = paths.get("REQUEST", "")
    texts = {"DIFF": diff if diff.strip() else "Every changed file is too big to show here.\n",
             "FACTS": json.dumps(short, indent=1) + "\n",
             "REQUEST": "" if rows else request_text(ctx),
             "PROMPT": filled("lean_reader_look.txt" if rows else "lean_reader_prompt.txt", values)}
    for name, path in paths.items():
        if os.path.islink(path):
            stop(f"could not check: {path} is a link")
        write_atomic(path, texts[name])
    blind = not re.search(r"(?m)^(diff --git |New file, not yet tracked)", diff)  # no line and no new file shown
    return paths["PROMPT"], {path: text_sha256(path) for path in paths.values()}, blind
