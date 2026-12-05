"""Report which running features change the same files, from their branch diffs alone: detected, never prevented."""
import argparse
import json
import os
import sys

import check_tests_locked
import loop_features
import loop_paths
from loop_md import console_replace

FETCH = "+refs/heads/loop/*:refs/remotes/origin/loop/*"
REMOTE = "refs/remotes/origin"
DEFAULTS = ("main", "master")
TIMEOUT = 300
SHOWN = 4
DONE = ("merged", "dropped", "shipped")


class Unreadable(Exception):
    """The branches or the default branch could not be read, so there is no report (never read as 'no overlap')."""


def git(repo, *args):
    """Return (exit code, stdout) of a git command on the work checkout, run the loop's way; 2 when git cannot run."""
    try:
        done = loop_paths.run_in(repo, args, capture_output=True, text=True, encoding="utf-8", errors="surrogateescape",
                                 check=False, timeout=TIMEOUT)
    except (OSError, ValueError, loop_paths.NotSet) as error:
        raise Unreadable(f"git could not run in {repo}: {error}") from error
    return done.returncode, done.stdout


def default_base(repo):
    """Return the remote-tracking ref of the default branch (origin/HEAD, else origin/main, else origin/master)."""
    code, out = git(repo, "symbolic-ref", "-q", f"{REMOTE}/HEAD")
    if code == 0 and out.strip().startswith(f"{REMOTE}/"):
        return out.strip()
    for name in DEFAULTS:
        if git(repo, "rev-parse", "--verify", "-q", f"{REMOTE}/{name}^{{commit}}")[0] == 0:
            return f"{REMOTE}/{name}"
    raise Unreadable(f"{repo} has no origin default branch (origin/HEAD, origin/main or origin/master) to compare with")


def fetch(repo):
    """Fetch every loop/* branch of origin into the work checkout's remote-tracking refs; a failure is Unreadable."""
    code, _ = git(repo, "fetch", "--quiet", "--no-tags", "origin", FETCH)
    if code != 0:
        raise Unreadable(f"git fetch origin 'refs/heads/loop/*' failed in {repo}; the overlap report needs the "
                         "branches")


def branch_files(repo, base, feature):
    """Return the set of paths the feature's branch changed since its merge-base with `base`; None with no branch.

    Branch contents only: --no-ext-diff and --no-textconv keep a diff driver, textconv or external diff in the repo's
    config or attributes from running a program, and --no-renames lists both ends of a move. The patch half of the diff
    makes those flags load-bearing (a name-only diff never starts the programs); its leading raw records name the files.
    """
    ref = f"{REMOTE}/loop/{feature}"
    if not loop_paths.FEATURE_NAME.match(feature) or git(repo, "rev-parse", "--verify", "-q", f"{ref}^{{commit}}")[0]:
        return None
    code, out = git(repo, "diff", "--patch-with-raw", "--no-ext-diff", "--no-textconv", "--no-renames", "-z",
                    f"{base}...{ref}", "--")
    if code != 0:
        raise Unreadable(f"git diff of {base} and {ref} failed in {repo}")
    found, at = set(), 0
    try:
        while out.startswith(":", at):
            meta_end = out.index("\0", at)
            path_end = out.index("\0", meta_end + 1)
            if len(out[at:meta_end].split()) != 5 or not out[meta_end + 1:path_end]:
                raise ValueError("a raw record is not metadata and one path")
            found.add(out[meta_end + 1:path_end])
            at = path_end + 1
        if out[at:] and not out[at:].startswith(("\0diff --git ", "diff --git ")):
            raise ValueError("the raw records are not followed by the patch")
    except ValueError as error:
        raise Unreadable(f"git diff of {base} and {ref} in {repo} did not print raw records") from error
    return found


def live_features(paths, only_split=None):
    """Return [(feature, split)] for each feature a split's status.json lists that is not merged, dropped or shipped."""
    found = []
    for split, folder in sorted(loop_paths.split_dirs(paths).items()):
        status = loop_features.status_of(folder)
        if only_split and split != only_split or status.get("shipped"):
            continue
        for name, item in sorted((status.get("items") or {}).items()):
            if isinstance(item, dict) and item.get("state") not in DONE and loop_paths.FEATURE_NAME.match(name):
                found.append((name, split))
    return found


def locked_by_split(paths):
    """Return ({split: set of files its tests-lock.json holds}, [problem lines]); an unreadable lock is a problem."""
    held, problems = {}, []
    for split, folder in sorted(loop_paths.split_dirs(paths).items()):
        lock, problem = check_tests_locked.project_lock(folder)
        if problem:
            problems.append(problem)
        held[split] = set(check_tests_locked.locked_files(lock)) if lock else set()
    return held, problems


def compare(files, splits, locks):
    """Return {feature: [overlap]} for features of {feature: set of paths} and {feature: split}.

    An overlap names the other feature, its split, whether it is the same split, the common files and, per file, the
    other splits whose tests lock holds it. Features with nothing in common are not in the result.
    """
    found = {}
    for one in sorted(files):
        for other in sorted(files):
            common = sorted(files[one] & files[other]) if one != other else []
            if common:
                locked = {name: sorted(split for split, held in locks.items() if name in held and split != splits[one])
                          for name in common}
                found.setdefault(one, []).append({
                    "feature": other, "split": splits[other], "same_split": splits[other] == splits[one],
                    "files": common, "locked": {name: where for name, where in locked.items() if where}})
    return found


def summary(overlap):
    """Return the one line status.json and `list` show for an overlap."""
    files = overlap["files"]
    text = f"{overlap['feature']} [{overlap['split']}]: {', '.join(files[:SHOWN])}"
    text += f" (+{len(files) - SHOWN} more)" if len(files) > SHOWN else ""
    if overlap["same_split"]:
        text += "; same split: the catch-up session resolves it"
    locked = overlap["locked"]
    return text + "".join(f"; {name} locked in {', '.join(where)}" for name, where in sorted(locked.items()))


def compute(paths, repo, base=None, only_split=None, fetch_first=True):
    """Return {feature: [overlap]} for every live feature of every split (the report's scope is the whole project).

    The branch of a feature that has none yet is skipped. Raises Unreadable when the branches cannot be read.
    """
    if fetch_first:
        fetch(repo)
    base = base or default_base(repo)
    live = dict(live_features(paths))
    files = {}
    for name in live:
        read = branch_files(repo, base, name)
        if read is not None:
            files[name] = read
    locks, _ = locked_by_split(paths)
    found = compare(files, live, locks)
    return {name: found.get(name, []) for name in files if not only_split or live[name] == only_split}


def apply(status, found):
    """Set the `overlaps` field of every entry of this split's status.json that the report covers; return changed.

    Only entries of this status are touched: the driver of one split never writes another split's folder, so a
    feature of another split gets its own field when its own driver next runs the report.
    """
    changed = False
    for name, overlaps in found.items():
        entry = (status.get("items") or {}).get(name)
        if not isinstance(entry, dict):
            continue
        lines = [summary(one) for one in overlaps]
        if lines or "overlaps" in entry:
            changed = changed or entry.get("overlaps") != lines
            entry["overlaps"] = lines
    return changed


def update(ctx, status, base=None):
    """Run the report for the driver (tip, before each delivery, finish): fill `status`, return {feature: [overlap]}.

    The caller saves status.json. The report spans every split; only this split's entries are written.
    """
    found = compute(ctx, ctx["production"], base, only_split=ctx.get("split"))
    apply(status, found)
    return found


def report_lines(found, only=None):
    """Return the printed report: each feature with overlaps, each overlap with its files in full."""
    lines = []
    for name in sorted(found):
        if only and name != only:
            continue
        for one in found[name]:
            lines.append(f"{name} and {one['feature']} [{one['split']}] change the same files"
                         f"{' (same split)' if one['same_split'] else ' (different splits: a person orders the PRs)'}:")
            lines += [f"  {path}" + (f"  (locked in {', '.join(one['locked'][path])})" if path in one["locked"] else "")
                      for path in one["files"]]
    return lines or ["no two running features change the same files"]


def record_lines(status):
    """Return the optional '## Overlaps' section of the record for a status, or nothing when no entry has one."""
    rows = [(name, text) for name, item in sorted((status.get("items") or {}).items()) if isinstance(item, dict)
            for text in item.get("overlaps") or [] if isinstance(text, str)]
    if not rows:
        return []
    return ["", "## Overlaps", "", "Running features that changed the same files (detected from the branch diffs; a "
            "person decides the merge order across splits):", "",
            "| Feature | Overlap |", "| --- | --- |",
            *[f"| {name} | {text.replace('|', '/').replace(chr(10), ' ')} |" for name, text in rows]]


def main(argv=None):
    """Print the overlap report for the project (read only); exit 0 when read, 2 when it could not be."""
    console_replace()
    parser = argparse.ArgumentParser(description="Report running features that change the same files")
    parser.add_argument("--repo", default=".", help="the production repo (default: current directory)")
    parser.add_argument("--specs", help="use this specs repo for this call instead of the saved one")
    parser.add_argument("--feature", help="only this feature's overlaps")
    parser.add_argument("--base", help="the ref to compare with (default: origin's default branch)")
    parser.add_argument("--no-fetch", action="store_true", help="do not fetch the loop branches first")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    try:
        paths = loop_paths.locate(args.repo, args.specs)
        if paths["layout"] != 2:
            raise loop_paths.NotSet(f"{paths['folder']} is not a layout-2 project folder")
        found = compute(paths, os.path.abspath(args.repo), args.base, fetch_first=not args.no_fetch)
        if args.feature and args.feature not in found:
            raise Unreadable(f"{args.feature} is not a running feature with a pushed loop/{args.feature} branch")
    except (Unreadable, loop_paths.NotSet) as error:
        print(f"cannot report: {error}", file=sys.stderr)
        return 2
    only = {args.feature: found[args.feature]} if args.feature else found
    if args.json:
        print(json.dumps(only, indent=2, sort_keys=True))
    else:
        print("\n".join(report_lines(only)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
