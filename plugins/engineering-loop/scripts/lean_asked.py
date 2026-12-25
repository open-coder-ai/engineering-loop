"""What the person asked for: a test alone, a file by its name, and what became of a test that was red."""
import hashlib
import os
import re

import lean_facts_points as points
import lean_facts_red as red
import lean_kinds as kinds
import lean_show as show
from gate_base import git
from lean_end_facts import safe
from lean_end_title import DOCS
from lean_facts_collected import is_tests
from lean_facts_tree import is_side
from lean_points_text import request_part
from loop_md import clean_text, read_text

# the point's own verb has a test as its object: "add tests", "cover x with"; "add a test command" does not
ONLY_TEST = re.compile(
    r"(?i)^\W*(?:(?:please|also|now)[\s,]+)*(?:(?:add|write|create|include|give)\s+(?:(?:me|us)\s+)?"
    r"(?:(?:a|an|one|two|three|some|more|the|new|few|another|missing|unit|regression|integration|failing|\d+)\s+)*"
    r"(?:tests?|specs?|(?:test\s+)?coverage)\b(?![\s-]*(?:mode|flag|button|command|option|page|endpoint|runner|harness"
    rf"|suite|framework|helper|fixture|server|data)\b)|{kinds.TEST_VERB})")
AND_MORE = re.compile(
    r"(?i)(?:\b(?:and|then|also)|[;,])\s+(?:(?:then|also|please)\s+)*(?:fix|make|change|repair|implement|remove|delete"
    r"|rename|update|refactor|correct|add(?!\s+(?:a\s+|an\s+)?(?:\w+\s+)?(?:tests?|specs?)\b))\b")
ASSERTS = re.compile(r"(?i)\bassert|\bexpect\s*\(")
ANSWER = "it may have found a bug, or the test may be wrong"


def only_a_test(texts):
    """Say whether every point asks for a test and for nothing else."""
    return bool(texts) and all(ONLY_TEST.search(text) and not AND_MORE.search(text) for text in texts)


def request_words(run, text):
    """Return the person's own words: what stands under `Request:` in points.md, and an issue's request.md."""
    issue = os.path.join(run, "request.md")
    return request_part(text) + "\n" + (read_text(issue) if os.path.isfile(issue) else "")


def not_named(paths, words):
    """Return the files whose name the request's words do not hold either."""
    def held(path):
        base = re.escape(os.path.basename(path))
        return re.search(rf"(?<![\w./-])(?:{re.escape(path)}|{base})(?![\w-]|\.\w)", words)

    return [path for path in paths if not held(path)]


def readers(ctx, base):
    """Return two functions giving a file's text, in the working tree and at the base; "" when it has none."""
    def now(path):
        where = os.path.join(ctx.repo, path)
        return read_text(where) if os.path.isfile(where) else ""

    def was(path):
        return git(ctx.repo, "show", f"{base}:{path}", check=False) or ""

    return now, was


def source_changed(ctx, facts):
    """Return the changed files that are no test's and no document's."""
    now, was = readers(ctx, facts["base"])
    return [path for path in facts["files"]["changed"]
            if not DOCS.search(path) and not kinds.only_tests({path}, is_tests(facts), was, now)]


def body_of(read, name):
    """Return the text of one test named as file::name, or ""."""
    file, chain = points.parts(name)
    source = read(file) if chain else ""
    return (red.text_of(file, source, chain) or "") if source else ""


def mark(text):
    """Return the hash of a test's text."""
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def weigh(ctx, facts):
    """Add to the facts what hangs on the request: an asked-for test that is red is an answer, source changed though
    only a test was asked for, and tests that were red in this run and read otherwise now."""
    import lean_record
    brought = (facts.get("new_tests") or {}).get("red") or []
    named = [row for row in brought if "::" in row["test"]]  # a file that did not load ran no test: a fault
    only = only_a_test([point["text"] for point in facts.get("points") or []])
    facts["answers"] = named if only else []
    facts["source_anyway"] = source_changed(ctx, facts) if only else []
    read = readers(ctx, facts["base"])[0]
    seen, still = lean_record.get(ctx.spec, "seen_red") or {}, {row["test"] for row in brought}
    facts["rewritten"] = [name for name, was in seen.items() if name not in still and mark(body_of(read, name)) != was]
    for row in named:
        if text := body_of(read, row["test"]):
            seen.setdefault(row["test"], mark(text))
    lean_record.put(ctx.spec, "seen_red", seen)
    lean_record.put(ctx.spec, "facts", facts)


def question(ctx, facts, open_rows):
    """Record that the run waits for the person's word and return the step that names the tests it waits for."""
    import lean_record
    if not facts["answers"]:
        lines = [f"  - {row['how']}: {safe(row['test'])}" for row in facts["unasked"]]
        lines += [f"  - also open: {safe(row, 200)}" for row in open_rows if " nobody asked for that: " not in row]
        lean_record.put(ctx.spec, "step", "answer")
        return show.step("old-test-asked", show.again_line(ctx) + " --wish", tests="\n".join(lines))
    read = readers(ctx, facts["base"])[0]
    lines = []
    for row in facts["answers"]:
        lines.append(f"  - {safe(row['test'])}")
        asserts = [line.strip() for line in body_of(read, row["test"]).splitlines() if ASSERTS.search(line)]
        lines += [f"  - it expects: {safe(clean_text(line))}" for line in asserts[:2]]
        lines.append(f"  - what came: {safe(row['why'], 300)}")
    lines += [f"  - also open: {safe(row, 200)}" for row in open_rows]
    said = "on the code as it is"
    if facts["source_anyway"]:
        files = ", ".join(safe(path, 100) for path in facts["source_anyway"][:5])
        said = f"on the change, and source files were changed though only a test was asked for ({files})"
    lean_record.put(ctx.spec, "step", "answer")
    return show.step("red-asked", show.again_line(ctx) + " --wish", where=said, answer=ANSWER, tests="\n".join(lines))
