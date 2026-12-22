"""Whether verify.md is about the current candidate, may merge, and carries the k runs of the new tests."""
import collections
import os

from verify_record_base import header, quoted, read, refuse_unsafe, same_text, text_form
from verify_record_git import head
from verify_record_table import results_findings, rows


def stale(spec_dir, repo, rev="HEAD"):
    """Return why the record is not about the current candidate; nothing when it is. Needs a well-formed header."""
    verify = read(os.path.join(spec_dir, "verify.md")) or ""
    commit, spec_hash, lock = header(verify)
    hashed_text = text_form(verify)
    found, now = [], head(repo, rev)
    if commit != now:
        found.append(
            f"verify.md verified commit {str(commit)[:12]}, but the branch is now at {now[:12]}. "
            "Verify again with a fresh verifier agent; evidence does not carry over to a later commit."
        )
    if not same_text(spec_hash, os.path.join(spec_dir, "spec.md"), hashed_text):
        found.append("spec.md has changed since it was verified. Verify again against the spec as it is now.")
    path = os.path.join(spec_dir, "tests-lock.json")
    if not (lock == "none" and not os.path.exists(path) or lock != "none" and same_text(lock, path, hashed_text)):
        found.append(
            "tests-lock.json is not the one that was verified. Verify again against the tests as they are now."
        )
    return found + results_findings(verify)


def not_all_pass(spec_dir, cannot_tell=False):
    """Return why the record may not go on: a fail never may, and to merge every requirement must be a pass."""
    found = []
    for cells in rows(read(os.path.join(spec_dir, "verify.md")) or ""):
        result = cells[5].lower()
        if result == "fail":
            found.append(f"{quoted(cells[0])} is 'fail' in verify.md. Fix it through the plan stage and verify again.")
        elif result == "cannot tell" and not cannot_tell:
            found.append(
                f"{quoted(cells[0])} is 'cannot tell' in verify.md. The loop may not merge this itself: "
                "leave the pull request open for a person."
            )
    return found


def repeat_setting(spec_dir):
    """Return (k, finding) from a 'Repeat new tests:' line in the spec folder's or its project's preflight.md."""
    import check_backlog
    for folder in (spec_dir, os.path.dirname(os.path.abspath(spec_dir))):
        path = os.path.join(folder, "preflight.md")
        refuse_unsafe(path)
        text = read(path)
        if text is not None and check_backlog.preflight_value(text, "Repeat new tests") is not None:
            return check_backlog.repeat_count(text)
    return None, None


def repeat_state(spec_dir, repo, rev="HEAD"):
    """Return ([why the runs may not stamp], True when k is set and no run names a test).

    Each .run/repeat-N.txt starts with 'commit [sha]' (the commit verified) and holds 'pass|fail|skip [test id]' lines;
    blank lines are ignored; a file of only the commit line means the task added no test (an empty file is
    refused). Only a test that both passed and failed
    is flaky; one skipped in some runs and passing in others is not.
    """
    k, problem = repeat_setting(spec_dir)
    if problem or k is None:
        return ([problem] if problem else []), False
    now, seen, runs = head(repo, rev), collections.defaultdict(set), []
    for number in range(1, k + 1):
        name = f"repeat-{number}.txt"
        path = os.path.join(spec_dir, ".run", name)
        refuse_unsafe(path)
        text = read(path)
        if text is None:
            return [f"Repeat new tests is {k}: .run/{name} is missing; run the tests the task added {k} times"], False
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        runs.append(set())
        if not lines or lines[0] != f"commit {now}":  # an empty file names no commit, so it proves none
            return [f".run/{name} is not about commit {now[:12]}: its first line must be 'commit [sha]'; "
                    "run the tests again and rewrite every repeat file"], False
        for line in lines[1:]:
            result, _, test = line.partition(" ")
            if result not in ("pass", "fail", "skip") or not test.strip():
                return [f".run/{name}: '{quoted(line)}' is not 'pass|fail|skip [test id]'"], False
            seen[test.strip()].add(result)
            runs[-1].add(test.strip())
    if not seen:
        return [], True
    for number, run in enumerate(runs, 1):
        if run != set(seen):
            return [f".run/repeat-{number}.txt does not name the same tests as the other runs"], False
    flaky = sorted(test for test, results in seen.items() if {"pass", "fail"} <= results)
    return ([f"flaky: {', '.join(flaky)}; not stamped"] if flaky else []), False


def repeat_findings(spec_dir, repo, rev="HEAD"):
    """Return why the k runs of the new tests may not stamp; see repeat_state."""
    return repeat_state(spec_dir, repo, rev)[0]
