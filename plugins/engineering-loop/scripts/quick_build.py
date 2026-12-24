"""The quick path's build checks that scripts can make: a red run before code, only the plan's files, no secret.

`check SPEC --repo R --base B [--head H]` judges the diff base..head, or, with no head, base to the working tree, and
exits 1 on a finding. The gate (gate_rules_quick) runs the same checks at a commit, push or pull request of a run on
the quick path only; the full path is not judged by them. A test that proves nothing is not judged here: no script
reads what a test means, so it stays with the reviewer agent.
"""
import argparse
import os
import re
import sys

import loop_paths
from check_coverage import task_entry
from check_sizing import DOCUMENT, changed_files, is_test, parse_block, sizing_line, task_id
from check_tests_locked_red import red_tests
from guard_checks.base import ChangedFile, data
from guard_checks.gitchange import stripped
from loop_md import clean_text, console_replace, is_build_output, read_text, section, tracked_at
from red_record_reach import needs_red

LEAK_PACK = {"checks": ["secrets/credential-pattern", "secrets/secret-file-name"], "mode": "enforce",
           "unscanned": "fail"}
ADDING = set()  # the untracked files a git add in the command being judged stages (gate_gitrepo_paths.sweep)


def blob(repo, spec):
    """Return the bytes of a `rev:path` (or `:path`, the index) blob, or None when there is none."""
    from guard_checks.gitchange import run_git

    done = run_git(repo, "cat-file", "blob", spec, check=False)
    return done.stdout if done.returncode == 0 else None


def on_disk(repo, name):
    """Return the bytes of a work-tree file (a link: the text it holds), or None when it is not there."""
    path = os.path.join(repo, name)
    try:
        if os.path.islink(path):
            return os.readlink(path).encode("utf-8", "surrogateescape")
        with open(path, "rb") as handle:
            return handle.read(data("limits.json")["max_bytes"] + 1)
    except (FileNotFoundError, NotADirectoryError, IsADirectoryError):
        return None


def changed_row(name, old, new):
    """Return one pending file as the secret checks read it."""
    kind = "added" if old is None else "deleted" if new is None else "modified"
    if new is not None and len(new) > data("limits.json")["max_bytes"]:
        return ChangedFile(name, None, None, kind, skipped="too-large")
    text = [None if raw is None else raw.decode("utf-8", errors="replace") for raw in (old, new)]
    wide = any(raw is not None and b"\0" in raw for raw in (old, new))
    extra = ((stripped(old), stripped(new)),) if wide else ()
    return ChangedFile(name, text[0], text[1], kind, extra=extra)


def pending_change(repo, files, staged, old):
    """Return the pending files as change rows: their text at old, and in the index (staged) or the work tree."""
    return [changed_row(name, blob(repo, f"{old}:{name}"), blob(repo, f":{name}") if staged else on_disk(repo, name))
            for name in files]


def git_sha(repo, ref):
    """Return the full commit id a ref names."""
    from gate_base import git

    return git(repo, "rev-parse", "--verify", ref + "^{commit}").strip()


def default_ref(repo):
    """Return origin's default branch as this clone tracks it (the settings' Default branch, else origin's HEAD, else
    main), or None. Never a local branch."""
    from gate_base import git

    try:
        path = loop_paths.locate(repo)["settings"]
        settings = read_text(path) if os.path.isfile(path) else ""
    except loop_paths.NotSet:
        settings = ""
    found = re.search(r"Default branch:\s*\[?([\w./-]+)", settings)
    head = git(repo, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD", check=False) or ""
    for ref in [f"refs/remotes/origin/{found.group(1)}" if found else "", head.strip(), "refs/remotes/origin/main"]:
        if ref and git(repo, "rev-parse", "--verify", "--quiet", ref, check=False):
            return ref
    return None


def present_base(repo, recorded, head="HEAD"):
    """Return the run's base now: the merge base of head and origin's default branch when the recorded base is its
    ancestor, else the recorded base. Only commits already on origin's default branch ever leave the run's diff."""
    from gate_base import git

    ref = default_ref(repo)
    merged = (git(repo, "merge-base", head, ref, check=False) or "").strip() if ref else ""
    if merged and git(repo, "merge-base", recorded, merged, check=False).strip() == recorded:
        return merged
    return recorded


def plan_tasks(plan_text):
    """Return the task IDs of the plan, in order."""
    return list(dict.fromkeys(task for task in map(task_id, section(plan_text, "Tasks")) if task))


def listed(plan_text, task):
    """Return the files the plan declares for a task: its Sizing list and its `Test files:` line."""
    names = list(parse_block(sizing_line(plan_text, task))["files"])
    for line in task_entry(plan_text, task):
        if line.lstrip().startswith("- Test files:"):
            names += line.split(":", 1)[1].split("·")[0].split(",")
    cleaned = (name.strip(" `[]").replace("\\", "/") for name in names)
    return {name[2:] if name.startswith("./") else name for name in cleaned} - {"", "none"}


def all_pins(plan_text):
    """Say whether every coverage row of the plan is a pin (unchanged behaviour), so no test can run red."""
    cells = [line.strip().strip("|").split("|") for line in section(plan_text, "Requirement coverage")]
    rows = [row for row in cells if len(row) >= 3 and row[0].strip().startswith("R") and row[0].strip()[1:].isdigit()]
    return bool(rows) and all(row[-1].strip().lower().startswith("pin:") for row in rows)


def declared_files(plan_text):
    """Return the files the plan declares, over all its tasks."""
    return set().union(*(listed(plan_text, task) for task in plan_tasks(plan_text)))


def run_spec(repo):
    """Return the spec folder of the quick run on the repository's branch, by the record made at its start; None for
    any other run. Read from facts only: nothing a command line or the environment says is taken."""
    import quick_record  # here, not at the top: its imports lead back to this module
    from gate_base import git

    on = loop_paths.FEATURE_BRANCH.match((git(repo, "rev-parse", "--abbrev-ref", "HEAD", check=False) or "").strip())
    if not on:
        return None
    try:
        spec = loop_paths.feature_dir(loop_paths.locate(repo), on.group(1))
    except loop_paths.NotSet:
        return None
    return spec if spec and quick_record.entry(spec, quick_record.STARTED) else None


def own_files(repo, base, files, spec_dir):
    """Return the run's files among these: staged, changed and tracked, or declared by the plan. A person's untracked
    file is none of them, so it is neither judged, read nor named."""
    from gate_base import git, names

    path = os.path.join(spec_dir, "plan.md")
    try:
        held = declared_files(read_text(path)) if os.path.isfile(path) else set()
    except SystemExit:
        return files  # an unreadable sizing block: judge everything
    held |= ADDING
    for cached in ((), ("--cached",)):
        held.update(names(git(repo, "diff", *cached, "--name-only", "--no-renames",
                              "--ignore-submodules=dirty", "-z", base)))
    return [name for name in files if name in held]


def red_findings(spec_dir, plan_text, files):
    """Return why code may not be committed yet: no red test run is recorded for the task."""
    code = [name for name in files if not is_test(name) and needs_red(name, DOCUMENT)]
    if not code or all_pins(plan_text) or any(red_tests(spec_dir, task) for task in plan_tasks(plan_text)):
        return []
    return [f"quick path: {clean_text(code[0])} is changed and no red test run is recorded: run the new test on the "
            "code before the change and record it (collect_run_summary.py record [spec-folder] red) before the first "
            "code commit"]


def scope_findings(plan_text, files):
    """Return the changed files the plan does not declare."""
    declared = declared_files(plan_text)
    return [f"quick path: {clean_text(name)} is changed but the plan does not declare it (Sizing files or Test "
            "files): take it out, or stop and ask the person (a changed plan.md is sealed and approved again)"
            for name in files if name not in declared]


def leak_places(change):
    """Return where the change adds a secret-shaped value or a secret-named file (the secret checks, enforced).

    A line names the file, the line number and a fixed message, never the value.
    """
    import guard_scan  # here, not at the top: guard_scan's checks import the gate, which imports this module

    found = guard_scan.scan(change, LEAK_PACK)
    return [f"quick path: {clean_text(item.file)}:{item.line}: {item.message}" for item in found]


def plan_findings(spec_dir, files):
    """Return the red-run and scope findings; a brief that cannot be compared with is refused, not passed."""
    path = os.path.join(spec_dir, "plan.md")
    if not os.path.isfile(path):
        return [f"quick path: {clean_text(files[0])} is changed and there is no plan.md: nothing is built before the "
                "brief"]
    plan_text = read_text(path)
    if not plan_tasks(plan_text):
        return ["quick path: plan.md has no task, so the changed files cannot be compared with the brief"]
    try:
        return red_findings(spec_dir, plan_text, files) + scope_findings(plan_text, files)
    except SystemExit:
        return ["quick path: plan.md's sizing block cannot be read, so the changed files cannot be compared with it"]


def findings(spec_dir, repo, files, base="HEAD", head=None, staged=False):
    """Return every finding for the changed files: of base..head, or of base to the work tree (staged: the index)."""
    held = tracked_at(repo)
    files = sorted(name for name in files if not is_build_output(name, tracked=held))
    if files and not head:
        files = own_files(repo, base, files, spec_dir)
    if not files:
        return []
    if head:
        from guard_checks.gitchange import changed_files as between

        change = between(repo, base, head)[0]
    else:
        change = pending_change(repo, files, staged, base)
    return plan_findings(spec_dir, files) + leak_places(change)


def main(argv=None):
    """Run the checks; exit 0 when they hold, 1 when one refuses, 2 when a file cannot be read."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("check",))
    parser.add_argument("spec_dir", help="the spec folder in the specs repo")
    parser.add_argument("--repo", default=".")
    parser.add_argument("--base", required=True, help="the commit the run left the default branch at")
    parser.add_argument("--head", help="judge base..head; omit to judge base to the working tree")
    args = parser.parse_args(argv)
    base = git_sha(args.repo, args.base)
    base = present_base(args.repo, base, args.head or "HEAD")
    files = changed_files(args.repo, base, args.head)
    found = findings(args.spec_dir, args.repo, files, base, args.head)
    for finding in found:
        print(f"REFUSED: {finding}")
    print("quick_build check: " + ("refused" if found else "pass"))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
