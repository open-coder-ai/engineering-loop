"""Report which running features change the same files, from their branch diffs alone: detected, never prevented."""
import argparse
import json
import os
import sys
import tempfile
import unicodedata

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
MAX_FILES = 20000
MAX_BYTES = 8 * 1024 * 1024
PARTIAL_KEY = "_partial"
LOCKS_KEY = "_lock_problems"
CUT_OFF = "cut off: the overlap check is partial; earlier overlaps kept"


class Unreadable(Exception):
    """The branches or the default branch could not be read, so there is no report (never read as 'no overlap')."""


class BranchRead(set):
    """A branch's file set, with the cut-off message when reading it was partial."""

    def __init__(self, files=(), partial=None):
        """Store the files and the optional partialness message."""
        super().__init__(files)
        self.partial = partial


def git(repo, *args, stdout=None):
    """Return (exit code, stdout) of a hardened git command on the work checkout; 2 when git cannot run."""
    options = {"check": False, "timeout": TIMEOUT}
    if stdout is None:
        options.update({"capture_output": True, "text": True, "encoding": "utf-8", "errors": "surrogateescape"})
    else:
        options["stdout"] = stdout
    hooks = tempfile.mkdtemp(prefix="feature-overlap-hooks-")
    flags = ["-c", "core.fsmonitor=", "-c", f"core.hooksPath={hooks}",
             "-c", "credential.helper=", "-c", "core.askPass=", "-c", "remote.origin.uploadpack=",
             "-c", "remote.origin.receivepack=", "-c", "core.sshCommand=", "-c", "core.pager=",
             "-c", "fetch.recurseSubmodules=false", "-c", "submodule.recurse=false",
             "-c", "protocol.ext.allow=never"]
    extra = {"GIT_ASKPASS": "true", "GIT_TERMINAL_PROMPT": "0"}
    try:
        done = loop_paths.run_in(repo, args, flags=flags, env=loop_paths.specs_env(), extra=extra, **options)
    except (OSError, ValueError, loop_paths.NotSet) as error:
        raise Unreadable(f"git could not run in {repo}: {error}") from error
    except Exception as error:
        if type(error).__name__ != "TimeoutExpired":
            raise
        raise Unreadable(f"git unreadable in {repo}: timed out") from error
    finally:
        loop_paths.rmtree(hooks, ignore_errors=True)
    return done.returncode, (done.stdout if stdout is None else "")


def verify_ref(repo, ref, label):
    """Return ref as a commit, refusing option-shaped input and resolving it with end-of-options."""
    if ref.startswith("-"):
        raise Unreadable(f"{label} starts with '-', so it is not a ref")
    code, out = git(repo, "rev-parse", "--verify", "-q", "--end-of-options", f"{ref}^{{commit}}")
    if code != 0 or not out.strip():
        raise Unreadable(f"{label} is not a readable commit in {repo}: {ref}")
    return out.strip()


def default_base(repo):
    """Return the remote-tracking ref of the default branch (origin/HEAD, else origin/main, else origin/master)."""
    code, out = git(repo, "symbolic-ref", "-q", f"{REMOTE}/HEAD")
    if code == 0 and out.strip().startswith(f"{REMOTE}/"):
        return out.strip()
    for name in DEFAULTS:
        if git(repo, "rev-parse", "--verify", "-q", "--end-of-options", f"{REMOTE}/{name}^{{commit}}")[0] == 0:
            return f"{REMOTE}/{name}"
    raise Unreadable(f"{repo} has no origin default branch (origin/HEAD, origin/main or origin/master) to compare with")


def origin_url(repo):
    """Return origin's URL read as data; fetch uses the URL, never the remote name its config can redefine."""
    code, out = git(repo, "config", "--get", "remote.origin.url")
    if code != 0 or not out.strip():
        raise Unreadable(f"{repo} has no readable remote.origin.url")
    url = out.strip()
    if url.startswith("-"):
        shown = clean_text(url)
        if len(shown) > 200:
            shown = shown[:197] + "..."
        raise Unreadable(f"remote.origin.url {shown!r} starts with '-', so it is not a URL to fetch")
    return url


def fetch(repo):
    """Fetch every loop/* branch of origin into the work checkout's remote-tracking refs; a failure is Unreadable."""
    code, _ = git(repo, "fetch", "--quiet", "--no-tags", "--no-recurse-submodules", "--", origin_url(repo), FETCH)
    if code != 0:
        raise Unreadable(f"git fetch origin 'refs/heads/loop/*' failed in {repo}; the overlap report needs the "
                         "branches")


def branch_files(repo, base, feature):
    """Return the capped set of paths the feature branch changed since its merge-base; None with no branch."""
    if not loop_paths.FEATURE_NAME.match(feature) or feature.startswith("-"):
        return None
    ref = f"{REMOTE}/loop/{feature}"
    if git(repo, "rev-parse", "--verify", "-q", "--end-of-options", f"{ref}^{{commit}}")[0]:
        return None
    commit = verify_ref(repo, base, "base")
    with tempfile.TemporaryFile(prefix="feature-overlap-diff-") as output:
        code, _ = git(repo, "diff", "--name-only", "--no-ext-diff", "--no-textconv", "--no-renames", "-z",
                      f"{commit}...{ref}", "--", stdout=output)
        if code != 0:
            raise Unreadable(f"git diff of {base} and {ref} failed in {repo}")
        output.flush()
        output.seek(0, os.SEEK_END)
        size = output.tell()
        output.seek(0)
        data = output.read(MAX_BYTES + 1)
    cut = []
    if size > MAX_BYTES:
        cut.append(f"{MAX_BYTES} bytes")
    parts = data.split(b"\0")
    if parts and parts[-1] == b"":
        parts.pop()
    elif size > MAX_BYTES and parts:
        parts.pop()  # a byte-cut final name is incomplete
    if len(parts) > MAX_FILES:
        parts = parts[:MAX_FILES]
        cut.append(f"{MAX_FILES} files")
    files = [part.decode("utf-8", "surrogateescape") for part in parts if part]
    message = None
    if cut:
        message = f"overlap check cut off at {' and '.join(cut)}; the result is partial"
    return BranchRead(files, message)


def live_features(paths, only_split=None):
    """Return [(feature, split)] for each feature a split's status.json lists that is not merged, dropped or shipped."""
    found = []
    for split, folder in sorted(loop_paths.split_dirs(paths).items()):
        status = loop_features.status_of(folder)
        if only_split and split != only_split or status.get("shipped"):
            continue
        items = status.get("items") or {}
        if not isinstance(items, dict):
            raise Unreadable(f"status items of {split} are unreadable: items is not an object")
        for name, item in sorted(items.items()):
            if isinstance(item, dict) and item.get("state") not in DONE and loop_paths.FEATURE_NAME.match(name):
                found.append((name, split))
    return found


def locked_by_split(paths):
    """Return ({split: set of files its tests-lock.json holds}, [problem lines]); an unreadable lock is a problem."""
    held, problems = {}, []
    for split, folder in sorted(loop_paths.split_dirs(paths).items()):
        try:
            lock, problem = check_tests_locked.project_lock(folder)
        except SystemExit as error:
            raise Unreadable(f"cannot read lock file of {split}: status {error.code}") from error
        if problem:
            problems.append(f"lock file unreadable: {split}")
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


def inline_code(text):
    """Return text as inline code, with a backtick fence longer than any run inside it."""
    longest = 0
    at = 0
    while at < len(text):
        if text[at] == "`":
            end = at
            while end < len(text) and text[end] == "`":
                end += 1
            longest = max(longest, end - at)
            at = end
        else:
            at += 1
    ticks = "`" * max(longest + 1, 1)
    pad = " " if text.startswith(("`", " ")) or text.endswith(("`", " ")) else ""
    return f"{ticks}{pad}{text}{pad}{ticks}"


def clean_text(text):
    """Return text with control and format characters escaped as ?."""
    return "".join("?" if unicodedata.category(char) in ("Cc", "Cf", "Zl", "Zp") else char for char in str(text))


def safe_name(path):
    """Return a file name safe to print or write: control/format characters escaped, capped, inline code."""
    clean = clean_text(path)
    if len(clean) > 200:
        clean = clean[:197] + "..."
    return inline_code(clean)


def summary(overlap):
    """Return the one line status.json and `list` show for an overlap."""
    files = overlap["files"]
    shown = [safe_name(name) for name in files[:SHOWN]]
    text = f"{overlap['feature']} [{overlap['split']}]: {', '.join(shown)}"
    text += f" (+{len(files) - SHOWN} more)" if len(files) > SHOWN else ""
    if overlap["same_split"]:
        text += "; same split: the catch-up session resolves it"
    locked = overlap["locked"]
    return text + "".join(f"; {safe_name(name)} locked in {', '.join(where)}" for name, where in sorted(locked.items()))


def compute(paths, repo, base=None, only_split=None, fetch_first=True):
    """Return {feature: [overlap]} for every live feature of every split (the report's scope is the whole project).

    The branch of a feature that has none yet is skipped. Raises Unreadable when the branches cannot be read.
    """
    if fetch_first:
        fetch(repo)
    base = verify_ref(repo, base, "base") if base else default_base(repo)
    live = dict(live_features(paths))
    files, partial = {}, []
    for name in live:
        read = branch_files(repo, base, name)
        if read is not None:
            files[name] = read
            if read.partial:
                partial.append(f"{name}: {read.partial}")
    locks, lock_problems = locked_by_split(paths)
    found = compare(files, live, locks)
    result = {name: found.get(name, []) for name in files if not only_split or live[name] == only_split}
    if partial:
        result[PARTIAL_KEY] = partial
    if lock_problems:
        result[LOCKS_KEY] = lock_problems
    return result


def apply(status, found):
    """Set the `overlaps` field of every entry of this split's status.json that the report covers; return changed.

    Only entries of this status are touched: the driver of one split never writes another split's folder, so a
    feature of another split gets its own field when its own driver next runs the report.
    """
    changed = False
    for name, overlaps in found.items():
        if name in (PARTIAL_KEY, LOCKS_KEY):
            continue
        entry = (status.get("items") or {}).get(name)
        if not isinstance(entry, dict):
            continue
        lines = [summary(one) for one in overlaps]
        if found.get(PARTIAL_KEY):
            before = entry.get("overlaps") if isinstance(entry.get("overlaps"), list) else []
            lines = before + [line for line in lines if line not in before]
            if CUT_OFF not in lines:
                lines.append(CUT_OFF)
            changed = changed or entry.get("overlaps") != lines
            entry["overlaps"] = lines
        elif lines or "overlaps" in entry:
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
    lines = list(found.get(LOCKS_KEY, [])) + list(found.get(PARTIAL_KEY, []))
    for name in sorted(found):
        if name in (PARTIAL_KEY, LOCKS_KEY) or (only and name != only):
            continue
        for one in found[name]:
            lines.append(f"{name} and {one['feature']} [{one['split']}] change the same files"
                         f"{' (same split)' if one['same_split'] else ' (different splits: a person orders the PRs)'}:")
            lines += [f"  {safe_name(path)}"
                      + (f"  (locked in {', '.join(one['locked'][path])})" if path in one["locked"] else "")
                      for path in one["files"]]
    return lines or ["no two running features change the same files"]


def display_found(found):
    """Return the report shape with file names rendered safe in every overlap, for JSON output."""
    shown = {}
    for name, value in found.items():
        if name in (PARTIAL_KEY, LOCKS_KEY):
            shown[name] = value
            continue
        rows = []
        for one in value:
            rows.append({**one, "files": [safe_name(path) for path in one["files"]],
                         "locked": {safe_name(path): where for path, where in one["locked"].items()}})
        shown[name] = rows
    return shown


def record_lines(status):
    """Return the optional '## Overlaps' section of the record for a status, or nothing when no entry has one."""
    rows = [(name, text) for name, item in sorted((status.get("items") or {}).items()) if isinstance(item, dict)
            for text in item.get("overlaps") or [] if isinstance(text, str)]
    if not rows:
        return []
    return ["", "## Overlaps", "", "Running features that changed the same files (detected from the branch diffs; a "
            "person decides the merge order across splits):", "",
            "| Feature | Overlap |", "| --- | --- |",
            *[f"| {name} | {clean_text(text).replace('|', '/')} |" for name, text in rows]]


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
    only = found
    if args.feature:
        only = {key: found[key] for key in (PARTIAL_KEY, LOCKS_KEY) if key in found}
        only[args.feature] = found[args.feature]
    if args.json:
        print(json.dumps(display_found(only), indent=2, sort_keys=True))
    else:
        print("\n".join(report_lines(only)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
