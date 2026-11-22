"""Read verify.md by one schema and one policy: is it well formed, is it about the current candidate, may it merge."""
import argparse
import hashlib
import os
import re
import subprocess
import sys

from loop_md import requirement_rows, section, table_rows

RESULTS = ("pass", "fail", "cannot tell")
PASSED = re.compile(r"^yes\b|\bpass(ed|es|ing)?\b|\bok\b|\bsuccess(ful|fully)?\b")
NONE_PASSED = re.compile(r"\b0\s+(tests?\s+)?pass(ed|ing)?\b|\bpass(ed|ing)?\s*[:=]\s*0\b|^no\b|\bnot (ok|run)\b|\bdid not\b")
BAD = r"(?:fail(?:ed|ures?|ing|s)?|errors?|errored)"
COUNT_BEFORE = re.compile(rf"\b(\d+|no)\s+(?:tests?\s+)?{BAD}\b")
COUNT_AFTER = re.compile(rf"\b{BAD}\s*[:=]\s*(\d+)\b")
WRONG = re.compile(rf"\b{BAD}\b")
TESTS_RUN = re.compile(r"\btests? run\s*[:=]\s*(\d+)")
NAME = re.compile(r"[\w./\\-]*\w")
FILE = re.compile(r"[\w./-]*\w\.\w+")
COMMAND = re.compile(r"^`?command:\s*\S")
COMMIT = re.compile(r"Commit verified:\s*\[?([^\s·\]]+)")
SPEC = re.compile(r"Spec:\s*sha256\s*\[?([^\s·\]]+)")
LOCK = re.compile(r"Tests lock:\s*sha256\s*\[?([^\s·\]]+)")
TAIL = "Verified by a fresh agent that took no part in the build"


class CannotCheck(Exception):
    """The record could not be compared with the repository, so there is no verdict."""


def read(path):
    """Return a file's text, or None when it is absent."""
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return None


def sha256(path):
    """Return the sha256 of a file's bytes, or None when it is absent."""
    try:
        with open(path, "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()
    except OSError:
        return None


def head(repo):
    """Return the production repo's current commit."""
    result = subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"], capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise CannotCheck(f"git rev-parse HEAD in {repo}: {result.stderr.strip()}")
    return result.stdout.strip()


def in_repo(repo):
    """Say whether the folder is inside a git repository that has a commit."""
    return subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"], capture_output=True, check=False).returncode == 0


def lock_hash(spec_dir):
    """Return the sha256 of the spec folder's tests-lock.json, or 'none' when it has none."""
    return sha256(os.path.join(spec_dir, "tests-lock.json")) or "none"


def header(text):
    """Return the commit, spec hash and tests-lock hash the record names; None for a field it lacks."""
    return tuple(found.group(1).lower() if found else None for found in (p.search(text) for p in (COMMIT, SPEC, LOCK)))


def rows(text):
    """Return every body row of the 'Every requirement' table, padded to its seven columns."""
    return [cells + [""] * (7 - len(cells)) for cells in table_rows(section(text, "Every requirement")) if cells[0]]


def tracked(repo):
    """Return the paths the production repo has at HEAD."""
    result = subprocess.run(["git", "-C", repo, "ls-tree", "-r", "--name-only", "-z", "HEAD"], capture_output=True,
                            text=True, check=False)
    return [name for name in result.stdout.split("\0") if name] if result.returncode == 0 else []


def names_evidence(cell, repo):
    """Say whether a 'Tests that prove it' cell names a file the production repo has, or the command that was run."""
    if COMMAND.search(cell.strip()):
        return True
    named = [name.lstrip("./") for name in FILE.findall(cell)]
    if repo is None:
        return bool(named)
    paths = tracked(repo)
    stems = {os.path.splitext(os.path.basename(path))[0] for path in paths}
    bases = {os.path.basename(path) for path in paths}
    for name in named:
        if name in paths or ("/" not in name and name in bases):
            return True
        if "/" not in name and name.rsplit(".", 1)[-1] in stems:
            return True
    return False


def problems(spec_dir, repo=None):
    """Return what is wrong with the form of verify.md against spec.md; nothing when it is well formed."""
    spec, verify = read(os.path.join(spec_dir, "spec.md")), read(os.path.join(spec_dir, "verify.md"))
    if spec is None:
        return [f"{spec_dir} has no spec.md."]
    ids = [req_id for req_id, _ in requirement_rows(spec, "Requirements")]
    if not ids:
        return ["spec.md has no requirement rows (R1, R2, ...) under '## Requirements', so nothing can be verified."]
    found = [f"spec.md lists {req_id} more than once." for req_id in sorted({i for i in ids if ids.count(i) > 1})]
    if verify is None:
        return [*found, f"{spec_dir} has no verify.md. Run the verify stage first."]
    commit, spec_hash, lock = header(verify)
    if commit is None or not re.fullmatch(r"[0-9a-f]{40}", commit):
        found.append("verify.md: 'Commit verified:' must be followed by the full 40-character commit hash.")
    if spec_hash is None or not re.fullmatch(r"[0-9a-f]{64}", spec_hash):
        found.append("verify.md: 'Spec: sha256' must be followed by the 64-character hash of spec.md.")
    if lock is None or not (lock == "none" or re.fullmatch(r"[0-9a-f]{64}", lock)):
        found.append("verify.md: 'Tests lock: sha256' must be followed by the hash of tests-lock.json, or none.")
    table = rows(verify)
    seen = [cells[0] for cells in table]
    found += [f"verify.md: {req_id} has no row." for req_id in ids if req_id not in seen]
    found += [f"verify.md: {req_id} has more than one row." for req_id in sorted({i for i in seen if seen.count(i) > 1})]
    found += [f"verify.md: {req_id} is not a requirement in the spec." for req_id in sorted(set(seen) - set(ids))]
    for cells in table:
        req_id, tests, ran, result, reason = cells[0], cells[2], cells[3].lower(), cells[5].lower(), cells[6]
        if result not in RESULTS:
            found.append(f"verify.md: {req_id} result is '{cells[5]}'; it must be exactly pass, fail or cannot tell.")
        elif result == "pass" and not names_evidence(tests, repo):
            found.append(
                f"verify.md: {req_id} is a pass but 'Tests that prove it' names no file"
                f"{' the production repo has at this commit' if repo else ''}; name the test file, or start the "
                "cell with 'command:' when the requirement was proven by running the program."
            )
        elif result == "pass" and not ran_and_passed(ran):
            found.append(
                f"verify.md: {req_id} is a pass but 'Ran and passed' says '{cells[3]}'; it must say the tests "
                "passed (yes, passed, OK, or the runner's own line) and report no failure or error."
            )
        elif result != "pass" and not reason:
            found.append(f"verify.md: {req_id} is '{result}' with no reason.")
    return found


def ran_and_passed(cell):
    """Say whether a 'Ran and passed' cell says the tests passed: by counts and status words, never by a path's text."""
    text = " ".join(word for word in cell.strip().lower().split() if not re.search(r"[/\\]|\w\.\w|::", word))
    counts = [found.group(1) for found in COUNT_BEFORE.finditer(text)] + COUNT_AFTER.findall(text)
    if any(count not in ("0", "no") for count in counts):
        return False
    text = COUNT_AFTER.sub(" ", COUNT_BEFORE.sub(" ", text)).strip()
    if NONE_PASSED.search(text) or WRONG.search(text):
        return False
    ran = TESTS_RUN.search(text)
    return bool(PASSED.search(text)) or bool(ran and int(ran.group(1)) > 0)


def stale(spec_dir, repo):
    """Return why the record is not about the current candidate; nothing when it is. Needs a well-formed header."""
    commit, spec_hash, lock = header(read(os.path.join(spec_dir, "verify.md")) or "")
    found, now = [], head(repo)
    if commit != now:
        found.append(
            f"verify.md verified commit {str(commit)[:12]}, but the branch is now at {now[:12]}. "
            "Verify again with a fresh verifier agent; evidence does not carry over to a later commit."
        )
    if spec_hash != sha256(os.path.join(spec_dir, "spec.md")):
        found.append("spec.md has changed since it was verified. Verify again against the spec as it is now.")
    if lock != lock_hash(spec_dir):
        found.append("tests-lock.json is not the one that was verified. Verify again against the tests as they are now.")
    return found


def not_all_pass(spec_dir, cannot_tell=False):
    """Return why the record may not go on: a fail never may, and to merge every requirement must be a pass."""
    found = []
    for cells in rows(read(os.path.join(spec_dir, "verify.md")) or ""):
        result = cells[5].lower()
        if result == "fail":
            found.append(f"{cells[0]} is 'fail' in verify.md. Fix it in the build stage and verify again.")
        elif result == "cannot tell" and not cannot_tell:
            found.append(
                f"{cells[0]} is 'cannot tell' in verify.md. The loop may not merge this itself: "
                "leave the pull request open for a person."
            )
    return found


def findings(spec_dir, repo, merge=False, pull_request=False):
    """Return every reason the record does not stand: form, staleness, then the pull request or merge policy."""
    head(repo)
    found = problems(spec_dir, repo)
    if found:
        return found
    found = stale(spec_dir, repo)
    if merge or pull_request:
        found += not_all_pass(spec_dir, cannot_tell=not merge)
    return found


def stamp_line(spec_dir, repo):
    """Return the header line a record for the current candidate must carry."""
    spec_hash = sha256(os.path.join(spec_dir, "spec.md"))
    if spec_hash is None:
        raise CannotCheck(f"{spec_dir} has no spec.md")
    return f"- Commit verified: {head(repo)} · Spec: sha256 {spec_hash} · Tests lock: sha256 {lock_hash(spec_dir)} · {TAIL}"


def main(argv=None):
    """Run check or stamp; exit 0 when the record stands, 1 when it does not, 2 when it could not be checked."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    chk = commands.add_parser("check", help="is verify.md well formed and about the current commit, spec and tests")
    chk.add_argument("--merge", action="store_true", help="also require every requirement to be a pass")
    chk.add_argument("--pr", action="store_true", help="also refuse a fail; cannot tell may open a pull request")
    stp = commands.add_parser("stamp", help="print the header line verify.md must carry for the current candidate")
    for sub in (chk, stp):
        sub.add_argument("spec_dir", help="the spec folder in the specs repo")
        sub.add_argument("--repo", default=".", help="the production repo (default: current directory)")
    args = parser.parse_args(argv)
    try:
        if args.command == "stamp":
            print(stamp_line(args.spec_dir, args.repo))
            return 0
        found = findings(args.spec_dir, args.repo, args.merge, args.pr)
    except CannotCheck as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    if found:
        print(f"verify record: REFUSED ({len(found)} finding(s))")
        for finding in found:
            print(f"- {finding}")
        return 1
    print("verify record: ok" + (" to merge" if args.merge else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
