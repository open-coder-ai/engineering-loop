"""Refuse a commit, pull request or merge on a loop/ branch of a production repo that breaks one of the loop's rules."""
import argparse
import json
import os
import re
import subprocess
import sys

import loop_paths
from loop_md import normalise, requirement_rows, section, table_rows

BRANCH = re.compile(r"^loop/(\d+)-")
TESTS_COMMIT = re.compile(r"^\[\d+\] T\d+ tests:")
LOOP_FILE = re.compile(r"^(\.engineering-loop\.md$|specs/\d+-[^/]+/(spec\.md|plan\.md|verify\.md|run-summary\.md|\.run/))")
GIT_DIR = re.compile(r"""\bgit\s+-C\s+("[^"]+"|'[^']+'|\S+)""")
EVENTS = (
    ("merge", re.compile(r"\bgh\b[^|;&]*\bpr\s+merge\b")),
    ("pr", re.compile(r"\bgh\b[^|;&]*\bpr\s+create\b")),
    ("commit", re.compile(r"\bgit\b[^|;&]*\bcommit\b")),
)


class CannotCheck(Exception):
    """The gate could not read what it needs, so it has no verdict."""


def git(repo, *args, check=True):
    """Return a git command's output, or None when it fails and check is off."""
    result = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=False)
    if result.returncode != 0:
        if check:
            raise CannotCheck(f"git {' '.join(args)}: {result.stderr.strip()}")
        return None
    return result.stdout


def names(output):
    """Return the paths in NUL-separated git output."""
    return [name for name in (output or "").split("\0") if name]


def loop_branch(repo):
    """Return the spec number when the repo is on a loop/[nnn]-[slug] branch, else None."""
    branch = git(repo, "symbolic-ref", "--quiet", "--short", "HEAD", check=False)
    found = BRANCH.match((branch or "").strip())
    return found.group(1) if found else None


def specs_paths(repo):
    """Return where this production repo's specs live, or stop the check when nobody has said."""
    try:
        return loop_paths.resolve(repo)
    except loop_paths.NotSet as error:
        raise CannotCheck(str(error)) from error


def read(path):
    """Return a file's text, or None when it is absent."""
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return None


def base_commit(repo, paths):
    """Return the commit where the branch left the default branch."""
    candidates = []
    found = re.search(r"Default branch:\s*\[?([\w./-]+)", read(paths["settings"]) or "")
    if found:
        candidates += [f"origin/{found.group(1)}", found.group(1)]
    remote_head = git(repo, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD", check=False)
    if remote_head:
        candidates.append(remote_head.strip())
    for ref in [*candidates, "origin/main", "main", "origin/master", "master"]:
        base = git(repo, "merge-base", "HEAD", ref, check=False)
        if base:
            return base.strip()
    raise CannotCheck(f"cannot find the default branch to compare with (set 'Default branch' in {paths['settings']})")


def tests_locks(repo, base):
    """Return {file: the last '[nnn] T[nn] tests:' commit on the branch that changed it}."""
    locks = {}
    log = git(repo, "log", "--reverse", "--format=%H%x09%s", f"{base}..HEAD")
    for line in log.splitlines():
        commit, _, subject = line.partition("\t")
        if TESTS_COMMIT.match(subject):
            changed = git(repo, "diff-tree", "--no-commit-id", "--name-only", "--no-renames", "-r", "-z", commit)
            locks.update({name: commit for name in names(changed)})
    return locks


def rule_tests_locked(repo, base, against_head):
    """Tests are locked once committed: a file from a tests commit must still match that commit."""
    findings = []
    for name, commit in sorted(tests_locks(repo, base).items()):
        revisions = [commit, "HEAD"] if against_head else [commit]
        if names(git(repo, "diff", "--name-only", "--no-renames", "-z", *revisions, "--", name)):
            findings.append(
                f"tests locked: {name} differs from the tests commit {commit[:7]} that locked it. "
                "Restore it; a test changes only in a new '[nnn] T[nn] tests: ...' commit."
            )
    return findings


def rule_no_loop_files(changed):
    """Loop files never enter the production repo: specs, plans, settings and working files live in the specs repo."""
    found = sorted(name for name in changed if LOOP_FILE.match(name))
    if found:
        return [
            f"loop files: {', '.join(found)} must not be in the production repo. "
            "Move them to the specs repo (loop_paths.py show prints where)."
        ]
    return []


def rule_spec_first(folder, number, changed):
    """No code without a spec: the production repo changes only when spec.md and plan.md exist in the specs repo."""
    if not changed:
        return []
    missing = [name for name in ("spec.md", "plan.md") if folder is None or read(os.path.join(folder, name)) is None]
    if missing:
        where = folder or f"a {number}-[slug] folder in the specs repo"
        return [f"spec first: the production repo changed but {where} has no {' or '.join(missing)}. Write it first."]
    return []


def rule_verified(folder, changed):
    """Verified before merge: verify.md covers every requirement and no row is a fail."""
    if not changed:
        return []
    verify = read(os.path.join(folder, "verify.md")) if folder else None
    spec = read(os.path.join(folder, "spec.md")) if folder else None
    if verify is None or spec is None:
        return [f"verified: {folder or 'the spec folder'} has no verify.md. Run the verify stage first."]
    rows = [cells for cells in table_rows(section(verify, "Every requirement")) if re.match(r"^R\d+$", cells[0])]
    results = {cells[0]: normalise(cells[5]).lower() if len(cells) > 5 else "" for cells in rows}
    findings = [
        f"verified: {req_id} is '{result}' in verify.md. Fix it in the build stage and verify again."
        for req_id, result in results.items()
        if result.startswith("fail")
    ]
    findings += [
        f"verified: {req_id} has no row in verify.md."
        for req_id, _ in requirement_rows(spec, "Requirements")
        if req_id not in results
    ]
    return findings


def rule_specs_recorded(paths, folder):
    """The record is complete before merge: working files removed and the spec folder committed in the specs repo."""
    if folder is None:
        return []
    findings = []
    if os.path.exists(os.path.join(folder, ".run")):
        findings.append(f"working files: {os.path.join(folder, '.run')} is still there. Remove it and commit the specs repo.")
    pending = git(paths["specs"], "status", "--porcelain", "--", folder, check=False)
    if pending:
        findings.append(f"specs repo: {folder} has changes that are not committed. Commit them in the specs repo.")
    return findings


def check(repo, event, command="", tests_commit=False):
    """Return the findings for an event on this repo; none when it is not on a loop branch."""
    number = loop_branch(repo)
    if number is None:
        return []
    paths = specs_paths(repo)
    folder = loop_paths.spec_dir(paths, number)
    base = base_commit(repo, paths)
    if event == "commit":
        pending = names(git(repo, "diff", "--name-only", "--no-renames", "-z", "HEAD"))
        pending += names(git(repo, "ls-files", "--others", "--exclude-standard", "-z"))
        findings = rule_no_loop_files(pending) + rule_spec_first(folder, number, pending)
        if not (tests_commit or re.search(r"\[\d+\] T\d+ tests:", command)):
            findings += rule_tests_locked(repo, base, against_head=False)
        return findings
    changed = names(git(repo, "diff", "--name-only", "--no-renames", "-z", base, "HEAD"))
    findings = rule_tests_locked(repo, base, against_head=True)
    findings += rule_no_loop_files(changed)
    findings += rule_spec_first(folder, number, changed)
    if event == "merge":
        findings += rule_verified(folder, changed) + rule_specs_recorded(paths, folder)
    return findings


def deny(reason):
    """Print the refusal in the form Claude Code and Copilot read from a pre-tool hook."""
    decision = {"permissionDecision": "deny", "permissionDecisionReason": reason}
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", **decision}, **decision}))


def hook():
    """Judge the shell command in a pre-tool hook event read from stdin; say nothing unless it is refused."""
    try:
        payload = json.load(sys.stdin)
        command = payload["tool_input"]["command"]
        repo = payload.get("cwd") or "."
    except (ValueError, KeyError, TypeError):
        return 0
    event = next((name for name, pattern in EVENTS if pattern.search(command)), None)
    if event is None:
        return 0
    elsewhere = GIT_DIR.search(command)
    if elsewhere:
        repo = os.path.join(repo, elsewhere.group(1).strip("\"'"))
    try:
        findings = check(repo, event, command)
    except CannotCheck as error:
        findings = [f"the gate could not check this {event}: {error}"]
    if findings:
        deny("Engineering loop: refused.\n" + "\n".join(f"- {finding}" for finding in findings))
    return 0


def main(argv=None):
    """Run as a hook, or check one event; exit 0 when allowed, 1 when refused, 2 when it could not check."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    commands.add_parser("hook", help="read a pre-tool hook event from stdin and refuse a command that breaks a rule")
    chk = commands.add_parser("check", help="check the repo before a commit, a pull request or a merge")
    chk.add_argument("event", choices=("commit", "pr", "merge"))
    chk.add_argument("--repo", default=".", help="the repository (default: current directory)")
    chk.add_argument("--tests", action="store_true",
                     help="with commit: this is a '[nnn] T[nn] tests: ...' commit, which may change a locked test")
    args = parser.parse_args(argv)
    if args.mode == "hook":
        return hook()
    try:
        findings = check(args.repo, args.event, tests_commit=args.tests)
    except CannotCheck as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    if findings:
        print(f"loop rules: REFUSED before {args.event}")
        for finding in findings:
            print(f"- {finding}")
        return 1
    print(f"loop rules: ok before {args.event}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
