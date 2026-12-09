"""Check a plan against its spec: the reviewer agent's plan-review.json, the files the plan lists, the verify record."""
import argparse
import json
import os
import re
import sys

import loop_folder
import select_checks
import verify_record
from check_sizing import task_id
from loop_md import console_replace, fence_marker, malformed_ids, read_text, requirement_rows, section, stop

HOW_TODAY = "how it works today"
MAX_LISTED = 2000  # more distinct paths than this under HOW_TODAY cannot be checked here
ABSENT = frozenset({"no", "not", "missing", "absent", "deleted", "removed", "generated", "ignored"})
HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*)$")
GLOB = re.compile(r"[*?\[\]{}<>$|;&()=\\]")  # a pattern or a placeholder, not one file
CUT = re.compile("[:#@'\u2019\u2014\u2026(]")  # characters after which a path may end (see cut_at)
LINK = re.compile(r"\]\(<?([^()\s>]+)")


def heading_of(line):
    """Return (level, text without numbering, bold, trailing colon and hashes, lower case) for a heading, else None."""
    found = HEADING.match(line)
    if not found:
        return None
    text = found.group(2).strip().strip("*_ \t").rstrip("#").rstrip().rstrip(":").strip("*_ \t")
    return len(found.group(1)), text.lstrip("0123456789.) \t").lower()


def how_today_lines(plan_text):
    """Return [(line number, line)] under the 'How it works today' heading, at any level, fences skipped.

    The section runs to the next heading of the same or a higher level. Line numbers are carried, never searched for.
    An unclosed code fence is "cannot check": the rest of the plan would be hidden from this reader.
    """
    lines, level, fence = [], None, None
    for number, line in enumerate(plan_text.splitlines(), 1):
        marker = fence_marker(line, fence) if "`" in line or "~" in line else None
        if marker:
            fence = None if fence else marker
            continue
        if fence:
            continue
        head = heading_of(line) if "#" in line and not line.startswith(("\t", "    ")) else None
        if head:
            if level is not None and head[0] <= level:
                level = None
            if level is None and head[1].startswith(HOW_TODAY):
                level = head[0]
            continue
        if level is not None:
            lines.append((number, line))
    if fence:
        stop("plan.md has a code fence that is never closed, so the files it lists cannot be read")
    return lines


def cut_at(part):
    """Return part cut at the first CUT character after which a path cannot go on.

    Scanning left to right, cut where the text before the character already ends in an extension (a.py:12,
    a.md#/x) or no '/' follows it (a.py@v1, dir:12). Otherwise it is part of a folder name (tests/@x/gone.py).
    Limit: tests/fixtures:gone.py (an existing folder, a cut character, a missing file, no '/' after) is cut to the
    folder and passes; a file whose real name holds a cut character is checked on its prefix.
    """
    last, start, seen = part.rfind("/"), 0, 0
    for found in CUT.finditer(part):
        at = found.start()
        if last < at:
            return part[:at]
        slash = part.rfind("/", seen, at)  # each stretch of the token is searched once, so this is linear
        start, seen, back = (slash + 1 if slash >= 0 else start), at, at
        while back > start and part[back - 1].isascii() and part[back - 1].isalnum():
            back -= 1
        if back < at and back > start and part[back - 1] == ".":
            return part[:at]
    return part


def candidate(token, tops):
    """Return the paths a token names: a comma separates tokens; each is a path with a '/' and a top-level first folder.

    A URL or a brace pattern ({a,b}) is not split and names no path.
    """
    if "://" in token or "{" in token:
        return []
    paths = []
    for part in token.strip().split(","):
        part = cut_at(part.strip().rstrip(";:.)]>\"'*|"))
        part = part[2:] if part.startswith("./") else part
        if "/" in part and part.split("/", 1)[0] in tops and not GLOB.search(part) and "\0" not in part:
            paths.append(part)
    return paths


def line_paths(line, tops):
    """Return [(path, is a link target)] the line names: links, backticked single tokens, bare tokens with an extension.

    Link syntax inside a code span is not a link. Linear time.
    """
    if "/" not in line:
        return []
    spans = re.findall(r"`([^`\n]+)`", line)
    plain = re.sub(r"`[^`\n]*`", " ", line)
    found = [(path, True) for target in LINK.findall(plain) for path in candidate(target, tops)]
    bare = [word.lstrip("([<\"'*|").rstrip(",;:.)]>\"'*|") for word in plain.split()]
    found += [(path, False) for span in spans if len(span.split()) == 1 for path in candidate(span, tops)]
    found += [(path, False) for word in bare if "." in word.rsplit("/", 1)[-1].strip(".")
              for path in candidate(word, tops)]
    return found


def says_absent(line):
    """Say whether the line has a whole word that says something is absent (a known limit: any such word counts)."""
    words = (word.strip(",;:.()[]\"'").lower() for word in re.sub(r"`[^`\n]*`", " ", line).split())
    return any(word in ABSENT for word in words)


def problem(base, path):
    """Return None when path is a file or folder inside base, else 'link' (resolves outside) or 'missing'."""
    full = os.path.join(base, os.path.normpath(path))
    try:
        os.lstat(full)
        if os.path.commonpath([os.path.realpath(base), os.path.realpath(full)]) != os.path.realpath(base):
            return "link"
        os.stat(full)
    except (OSError, ValueError):
        return "missing"
    return None


def missing_files(plan_text, repo, plan_dir=None):
    """Return (findings, not-checked lines): each file '## How it works today' lists that is not in the checkout.

    Only lstat and stat are used, so a FIFO or a device is never opened. A link whose target is outside the checkout
    or cannot be resolved is a finding too. A line that says something is absent exempts the paths on it, printed.
    A markdown link target also passes when it exists beside the plan file (inside that folder).
    """
    if not os.path.isdir(repo):
        stop(f"--repo {repo} is not a folder, so the files the plan lists cannot be checked")
    tops = set(os.listdir(repo))
    listed, findings, skipped = {}, [], []
    for number, line in how_today_lines(plan_text):
        paths = line_paths(line, tops)
        if paths and says_absent(line):
            skipped += [f"not checked: {path} (the line says it is absent)" for path, _ in paths]
            continue
        for path, is_link in paths:
            listed.setdefault(path, (number, is_link))
        if len(listed) > MAX_LISTED:
            stop(f"plan.md lists more than {MAX_LISTED} distinct files under 'How it works today'; cannot check them")
    for path, (number, is_link) in listed.items():
        why = problem(repo, path)
        if why and is_link and plan_dir and problem(plan_dir, path) is None:
            why = None
        if why == "link":
            findings.append(f"plan.md line {number}: {path} is a link out of the checkout (not read)")
        elif why:
            findings.append(f"plan.md line {number}: {path} is listed as existing but is not in the checkout")
    return findings, list(dict.fromkeys(skipped))

def review_findings(spec_dir, spec_ids, plan_text, repo):
    """Return (findings, pack files) for .run/plan-review.json: its shape, against the spec's IDs and plan.md's tasks."""
    path = os.path.join(spec_dir, ".run", "plan-review.json")
    try:
        review = json.loads(read_text(path))
        tasks, verdict, said = review["tasks"], review["verdict"], review["findings"]
        rows = [(task["id"].upper(), task["requirements"], task["test_files"], task["checks"]) for task in tasks]
        said = [f"{item['where']}: {item['text']}" for item in said]
        if verdict not in ("ok", "gaps") or not all(isinstance(name, str) for _, r, f, c in rows for name in r + f + c):
            raise TypeError("verdict is ok or gaps; requirements, test_files and checks are lists of text")
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        stop(f"{path} is not a plan review ({type(error).__name__}: {error}); start the plan-reviewer agent again")
    for note in review.get("notes", []):
        print(f"note: {note}")
    headings = [task for task in map(task_id, section(plan_text, "Tasks")) if task]
    listed = [task for task, *_ in rows]
    areas = select_checks.load_areas(select_checks.AREAS_FILE, select_checks.project_checks(repo, None))
    findings = [f"{task}: more than one task is headed ### {task} (give each task its own ID)"
                for task in dict.fromkeys(headings) if headings.count(task) > 1]
    findings += [f"plan.md has task {task}, which the plan review does not list" for task in headings
                 if task not in listed] + [f"the plan review lists {task}, which plan.md has no heading for"
                                           for task in listed if task not in headings]
    owner, named = {}, set()
    for task, requirements, test_files, checks in rows:
        named.update(requirements)
        findings += [f"{task}: Requirements names {name}, which is not in spec.md" for name in requirements
                     if name not in spec_ids]
        findings += [f"{task}: test file {name} is also {owner[name]}'s (a shared file changes a hash)"
                     for name in test_files if owner.setdefault(name, task) != task]
        findings += [f"{task}: Checks names {name}, which is not a check pack (known: {', '.join(sorted(areas))})"
                     for name in checks if name not in areas]
    findings += [f"{name}: no task names it (add it to a task's Requirements:)" for name in spec_ids
                 if name not in named]
    if verdict == "ok" and said:
        findings.append("the plan review says ok but lists findings; the reviewer must say gaps")
    packs = sorted({areas[name].get("pack") or os.path.join(select_checks.PACKS, name + ".md")
                    for *_, checks in rows for name in checks if name in areas})
    return findings + said, packs


def check(spec_dir, stage, repo=None):
    """Return (requirement IDs in spec.md, findings) for the spec folder at the given stage."""
    spec_text = read_text(os.path.join(spec_dir, "spec.md"))
    spec_rows, bad = requirement_rows(spec_text, "Requirements"), malformed_ids(spec_text, "Requirements")
    if bad:
        return [req_id for req_id, _ in spec_rows], [
            f"spec.md: '{token}' is not a requirement ID; an ID is R and digits only (R1, R2, ...): renumber it"
            for token in bad
        ]
    if not spec_rows:
        stop("spec.md has no requirement rows (R1, R2, ...) under '## Requirements'")
    ids = [req_id for req_id, _ in spec_rows]
    findings = [f"spec.md: {req_id} appears more than once" for req_id in dict.fromkeys(ids) if ids.count(req_id) > 1]
    if stage == "verify":
        read_text(os.path.join(spec_dir, "verify.md"))
        findings += [finding for finding in verify_record.problems(spec_dir, repo) if not finding.startswith("spec.md")]
    return ids, findings


def main(argv=None):
    """Run the check; exit 0 when covered, 1 when not, 2 when the files cannot be read."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec_dir", help="the spec folder in the specs repo")
    parser.add_argument(
        "--stage",
        choices=("plan", "verify"),
        default="verify",
        help="plan: .run/plan-review.json against spec.md and plan.md; verify (default): verify.md",
    )
    parser.add_argument("--repo", default=".", help="the production repo (default: current directory)")
    parser.add_argument("--review", action="store_true", help="with --stage plan: check .run/plan-review.json too")
    args = parser.parse_args(argv)
    if args.stage == "verify" and loop_folder.mode(args.repo):
        stop(f"--repo {args.repo} is in folder mode: the verify record is not checked in folder mode yet, "
             "so the evidence was not checked; use --stage plan")
    if args.stage == "verify" and not verify_record.in_repo(args.repo):
        stop(f"--repo {args.repo} is not a git repository with a commit, so the evidence cannot be checked; "
             "name the production repo")
    try:
        ids, findings = check(args.spec_dir, args.stage, args.repo if args.stage == "verify" else None)
    except verify_record.TooManyRows as error:
        stop(f"REFUSED, {error}; nothing was checked")
    packs = []
    if args.stage == "plan" and not findings:
        plan_text = read_text(os.path.join(args.spec_dir, "plan.md"))
        more, packs = review_findings(args.spec_dir, ids, plan_text, args.repo) if args.review else ([], [])
        absent, not_checked = missing_files(plan_text, args.repo, args.spec_dir)
        findings += more + absent
        for line in not_checked:
            print(line)
    if findings:
        print(f"coverage: FAIL ({len(findings)} finding(s), {len(ids)} requirement(s) in spec.md)")
        for finding in findings:
            print(f"- {finding}")
        return 1
    where = ("each in a task of the plan review" if args.review else "run with --review to read the plan review") \
        if args.stage == "plan" else "all in verify.md"
    print(f"coverage: ok ({len(ids)} requirement(s) in spec.md, {where})")
    if args.stage == "plan" and args.review:
        print("check packs for the challenger: " + (", ".join(packs) or "none"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
