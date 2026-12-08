"""Report which running features change the same files, from their branch diffs alone: detected, never prevented."""
import argparse
import contextlib
import json
import os
import signal
import sys
import tempfile
import time
import unicodedata

import check_tests_locked
import loop_features
import loop_paths
from loop_md import console_replace

FETCH = "+refs/heads/loop/*:refs/remotes/origin/loop/*"
FETCH_PROJECT = "+refs/heads/project/*:refs/remotes/origin/project/*"
REMOTE = "refs/remotes/origin"
DEFAULTS = ("main", "master")
TIMEOUT = 300
REPORT_SECONDS = 600
UNTIL = []  # monotonic times by which the report being made must be over (the whole report)
SHOWN = 4
DONE = ("merged", "dropped", "shipped")
MAX_FILES = 20000
MAX_BYTES = 8 * 1024 * 1024
PARTIAL_KEY = "_partial"
LOCKS_KEY = "_lock_problems"
UNREADABLE_KEY = "_unreadable"
SPECIAL_KEYS = (PARTIAL_KEY, LOCKS_KEY, UNREADABLE_KEY)
CUT_OFF = "cut off: the overlap check is partial; earlier overlaps kept"


class Unreadable(Exception):
    """The branches or the default branch could not be read, so there is no report (never read as 'no overlap')."""


class Expired(Unreadable):
    """The whole report ran out of time."""


class BranchRead(set):
    """A branch's file set, with the cut-off message when reading it was partial."""

    def __init__(self, files=(), partial=None):
        """Store the files and the optional partialness message."""
        super().__init__(files)
        self.partial = partial


def seconds_left():
    """Return the seconds a git call may take: its own limit, cut by what is left of the whole report's time."""
    if not UNTIL:
        return TIMEOUT
    left = UNTIL[-1] - time.monotonic()
    if left <= 0:
        raise Expired(f"the overlap report used its {REPORT_SECONDS} seconds")
    return min(TIMEOUT, left)


def git(repo, *args, stdout=None, network=False):
    """Return (exit code, stdout) of a hardened git command on the work checkout; Unreadable when git cannot run."""
    options = {"check": False, "timeout": seconds_left()}
    if stdout is None:
        options.update({"capture_output": True, "text": True, "encoding": "utf-8", "errors": "surrogateescape"})
    else:
        options["stdout"] = stdout
    flags = ["-c", "credential.helper=", "-c", "core.askPass=", "-c", "remote.origin.uploadpack=",
             "-c", "remote.origin.receivepack=", "-c", "core.pager=", "-c", "core.alternateRefsCommand=",
             "-c", "fetch.recurseSubmodules=false", "-c", "submodule.recurse=false",
             "-c", "protocol.ext.allow=never", *([] if network else ["-c", "core.sshCommand="])]
    extra = {"GIT_ASKPASS": "true", "GIT_TERMINAL_PROMPT": "0", "GIT_NO_LAZY_FETCH": "1"}
    if network:
        extra["GIT_SSH_COMMAND"] = "ssh -o BatchMode=yes"  # the person's own ssh config, never asking on a terminal
    made = set(loop_paths.SNAPSHOTS)
    try:
        argv, env = loop_paths.harden(["git", *flags, "-C", repo, *args], None, loop_paths.specs_env(), extra,
                                      snapshot="lenient")
        if not network:
            env["GIT_ALLOW_PROTOCOL"] = ""  # a call that reads refs and objects contacts no remote, a promisor included
        end = loop_paths.ender(made)
        try:
            done = loop_paths.RAW_RUN(argv, env=env, **options)
        except BaseException:
            end(False)
            raise
        end(True)
    except (OSError, ValueError, loop_paths.NotSet) as error:
        raise Unreadable(f"git could not run in {repo}: {error}") from error
    except Exception as error:
        if type(error).__name__ != "TimeoutExpired":
            raise
        raise Unreadable(f"git unreadable in {repo}: timed out") from error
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
    name = default_name(repo)
    if name is None:
        raise Unreadable(f"{repo} has no origin default branch (origin/HEAD, origin/main or origin/master) to "
                         "compare with")
    return f"{REMOTE}/{name}"


def fork_bases(repo, feature, split, default):
    """Return the refs a feature's own changes are measured against: the default and its split's project branch."""
    ref = f"{REMOTE}/loop/{feature}"
    found = [default]
    project = f"{REMOTE}/project/{split}"
    exists = git(repo, "rev-parse", "--verify", "-q", "--end-of-options", f"{project}^{{commit}}")[0] == 0
    if project != default and exists and git(repo, "merge-base", "--end-of-options", project, ref)[0] == 0:
        found.append(project)
    return found


def own_files(repo, bases, feature):
    """Return the files the feature changed against every base: what only one base lacks (a delivery) drops out."""
    reads = [branch_files(repo, base, feature) for base in bases]
    if reads[0] is None:
        return None
    partial = next((read.partial for read in reads if read.partial), None)
    return BranchRead(set.intersection(*[set(read) for read in reads]), partial)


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


def default_name(repo):
    """Return the name of origin's default branch as the checkout knows it, else None."""
    code, out = git(repo, "symbolic-ref", "-q", f"{REMOTE}/HEAD")
    if code == 0 and out.strip().startswith(f"{REMOTE}/"):
        return out.strip()[len(REMOTE) + 1:]
    for name in DEFAULTS:
        if git(repo, "rev-parse", "--verify", "-q", "--end-of-options", f"{REMOTE}/{name}^{{commit}}")[0] == 0:
            return name
    return None


def fetch(repo):
    """Fetch the loop/* and project/* branches and the default branch of origin; a failure is Unreadable."""
    url = origin_url(repo)
    name = default_name(repo)
    wanted = [FETCH, FETCH_PROJECT, *([f"+refs/heads/{name}:{REMOTE}/{name}"] if name else [])]
    code, _ = git(repo, "fetch", "--quiet", "--no-tags", "--no-recurse-submodules", "--", url, *wanted, network=True)
    if code != 0:
        raise Unreadable(f"git fetch origin 'refs/heads/loop/*' failed in {repo}; the overlap report needs the "
                         "branches")
    for usual in DEFAULTS if name is None else ():  # a checkout that never had the default branch: the usual names
        git(repo, "fetch", "--quiet", "--no-tags", "--no-recurse-submodules", "--", url,
            f"+refs/heads/{usual}:{REMOTE}/{usual}", network=True)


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
            if isinstance(item, dict) and item.get("state") not in DONE:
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


def compare(files, splits, locks, over=None):
    """Return {feature: [overlap]} from {feature: paths}, {feature: split}, {split: locked paths}; cut when over()."""
    owners = {}
    for name in sorted(files):
        for path in files[name]:
            owners.setdefault(path, []).append(name)
    groups = {}
    for path, names in owners.items():
        if len(names) > 1:
            groups.setdefault(tuple(names), []).append(path)
    shared = {path for paths in groups.values() for path in paths}
    held = {}
    for split in sorted(locks):
        for path in locks[split] & shared:
            held.setdefault(path, []).append(split)
    pairs, cut = {}, False
    for group, paths in groups.items():
        if over and over():
            cut = True
            break
        paths = sorted(paths)
        locked = {}
        for one in group:
            mine = splits[one]
            locked[mine] = {path: [at for at in held[path] if at != mine] for path in paths
                            if path in held and any(at != mine for at in held[path])}
        for one in group:
            for other in group:
                if one != other:
                    pairs.setdefault((one, other), []).append((paths, locked[splits[one]]))
    found = {}
    for (one, other), parts in sorted(pairs.items()):
        files_in = parts[0][0] if len(parts) == 1 else sorted(path for part in parts for path in part[0])
        locked = parts[0][1] if len(parts) == 1 else {name: where for part in parts for name, where in part[1].items()}
        found.setdefault(one, []).append({
            "feature": other, "split": splits[other], "same_split": splits[other] == splits[one],
            "files": files_in, "locked": locked})
    if cut:
        found[PARTIAL_KEY] = ["overlap check cut off: the report's time ran out while pairing; the result is partial"]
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
    """Return text with control, format, surrogate and private-use characters escaped as ?."""
    escaped = ("Cc", "Cf", "Cs", "Co", "Zl", "Zp")
    return "".join("?" if unicodedata.category(char) in escaped else char for char in str(text))


def shown(name):
    """Return a feature or split name as printable text: control characters escaped, long names cut."""
    text = clean_text(name)
    return text if len(text) <= 60 else text[:57] + "..."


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


def compute(paths, repo, base=None, only_split=None, fetch_first=True, seconds=None):
    """Return {feature: [overlap]} for every live feature of every split, within `seconds` for the whole report."""
    UNTIL.append(time.monotonic() + (REPORT_SECONDS if seconds is None else seconds))
    try:
        return report(paths, repo, base, only_split, fetch_first)
    finally:
        UNTIL.pop()


def report(paths, repo, base, only_split, fetch_first):
    """Read every live feature's branch against the branch it was cut from and compare them (see compute)."""
    if fetch_first:
        fetch(repo)
    explicit = base if base and verify_ref(repo, base, "base") else None
    default = explicit or default_base(repo)
    live = dict(live_features(paths))
    files, partial, unreadable = {}, [], {}
    for name, split in live.items():
        if not loop_paths.FEATURE_NAME.match(name):
            unreadable[name] = {"split": split, "reason": "the name is not a feature name, so its branch is not read"}
            continue
        try:
            if git(repo, "rev-parse", "--verify", "-q", "--end-of-options", f"{REMOTE}/loop/{name}^{{commit}}")[0]:
                unreadable[name] = {"split": split, "reason": f"no pushed branch loop/{name} on origin"}
                continue
            read = own_files(repo, [explicit] if explicit else fork_bases(repo, name, split, default), name)
        except Expired:
            partial.append(f"overlap check cut off at the {REPORT_SECONDS} second report time; the result is partial")
            break
        files[name] = read
        if read.partial:
            partial.append(f"{name}: {read.partial}")
    locks, lock_problems = locked_by_split(paths)
    found = compare(files, live, locks, over=lambda: time.monotonic() > UNTIL[-1])
    partial += found.pop(PARTIAL_KEY, [])
    result = {name: found.get(name, []) for name in files if not only_split or live[name] == only_split}
    if partial:
        result[PARTIAL_KEY] = partial
    if lock_problems:
        result[LOCKS_KEY] = lock_problems
    if unreadable:
        result[UNREADABLE_KEY] = unreadable
    return result


def apply(status, found):
    """Set the `overlaps` field of the entries of this split's status.json that the report covers; return changed."""
    changed = False
    for name, problem in found.get(UNREADABLE_KEY, {}).items():
        entry = (status.get("items") or {}).get(name)
        if isinstance(entry, dict):
            lines = [f"unreadable: {problem['reason']}"]
            changed = changed or entry.get("overlaps") != lines
            entry["overlaps"] = lines
    for name, overlaps in found.items():
        if name in SPECIAL_KEYS:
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
    """Run the report for the driver, fill this split's entries of `status` (the caller saves it), return the result."""
    found = compute(ctx, ctx["production"], base, only_split=ctx.get("split"))
    apply(status, found)
    return found


def report_lines(found, only=None):
    """Return the printed report: each feature with overlaps, each overlap with its files in full."""
    lines = list(found.get(LOCKS_KEY, [])) + list(found.get(PARTIAL_KEY, []))
    unreadable = found.get(UNREADABLE_KEY, {})
    lines += [f"{shown(name)} [{shown(problem['split'])}]: unreadable: {problem['reason']}"
              for name, problem in sorted(unreadable.items()) if not only or name == only]
    for name in sorted(found):
        if name in SPECIAL_KEYS or (only and name != only):
            continue
        for one in found[name]:
            lines.append(f"{shown(name)} and {shown(one['feature'])} [{shown(one['split'])}] change the same files"
                         f"{' (same split)' if one['same_split'] else ' (different splits: a person orders the PRs)'}:")
            lines += [f"  {safe_name(path)}"
                      + (f"  (locked in {', '.join(one['locked'][path])})" if path in one["locked"] else "")
                      for path in one["files"]]
    if lines and not any(" and " in line and "change the same files" in line for line in lines):
        lines.append("the pairing was cut, so other overlaps may exist" if found.get(PARTIAL_KEY)
                     else "no two readable running features change the same files")
    return lines or ["no two running features change the same files"]


def display_found(found):
    """Return the report shape with file names rendered safe in every overlap, for JSON output."""
    shown = {}
    for name, value in found.items():
        if name in SPECIAL_KEYS:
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
            *[f"| {shown(name)} | {clean_text(text).replace('|', '/')} |" for name, text in rows]]


@contextlib.contextmanager
def stop_on_signals():
    """Turn a termination or hangup signal into an exit, so the private git folders git runs on are removed."""
    kept = {}
    for name in ("SIGTERM", "SIGHUP"):
        number = getattr(signal, name, None)
        if number is not None:
            try:
                kept[number] = signal.signal(number, lambda got, _frame: sys.exit(128 + got))
            except ValueError:  # not the main thread: the process's own handlers stay
                pass
    try:
        yield
    finally:
        for number, handler in kept.items():
            signal.signal(number, handler)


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
    with stop_on_signals():
        return run(args)


def run(args):
    """Make and print the report for parsed arguments; return the exit code."""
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
        only = {key: found[key] for key in SPECIAL_KEYS if key in found}
        only[args.feature] = found[args.feature]
    if args.json:
        print(json.dumps(display_found(only), indent=2, sort_keys=True))
    else:
        print("\n".join(report_lines(only)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
