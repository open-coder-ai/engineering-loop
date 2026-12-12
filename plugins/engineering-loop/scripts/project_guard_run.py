"""Run the plugin's own guard scan over each commit of an item's range, and union what it finds."""
import hashlib
import json
import os
import subprocess
import sys
import time

import loop_git
import loop_paths
from guard_checks import report

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
SCAN = os.path.join(HERE, "guard_scan.py")
INDEX = os.path.join(PLUGIN, "guardrails", "packs.json")
MANIFEST = os.path.join(PLUGIN, ".claude-plugin", "plugin.json")
SCAN_SECONDS = 300  # the whole pass over an item: every commit and the range
MAX_COMMITS = 200  # an item with more commits is not scanned one by one: the result is "not run"
NET_ONLY = ("supply-chain/lockfile-without-manifest",)  # judged on the whole change: one commit alone may be half of it
MARKER_RULE = "secrets/fixture-marker-used"
SUBMODULE_RULE = "scan/submodule-not-scanned"  # content the scan did not read, like a file over the size cap
LIST_LIMIT = 50  # the rows of each list a summary shows; the record keeps every one
TEXT_LIMIT = 300
SALT_ENV = "GUARD_SCAN_FINGERPRINT_SALT"
NOWHERE = os.path.join(os.path.abspath(__file__), "no-bytecode")  # a folder under a file: it can never exist
PYTHON_FLAGS = ("-S", "-B", "-X", f"pycache_prefix={NOWHERE}", "-E", "-s")  # no site or cache; -E: no PYTHON*
RANK = {"skipped": 0, "pass": 1, "fail": 2, "error": 3}


def clean(text, limit=TEXT_LIMIT):
    """Return text with control characters escaped and its length cut, so a finding cannot reshape a record."""
    text = report.esc(text)
    return text if len(text) <= limit else text[:limit] + "..."


def environment():
    """Return the environment of the scan: the driver's own, without git variables that redirect it or Python's.

    Lazy fetch and transports are off (loop_git.stripped_env): no call here reaches a remote.
    """
    return loop_git.stripped_env((), {name: value for name, value in os.environ.items()
                                      if not name.startswith("PYTHON")})


def git_environment():
    """Return the environment of this file's own git: the scan's, with no lazy fetch and no transport (it never
    contacts a remote, so an object missing from a partial clone is not fetched, even by a git before 2.45 that
    ignores GIT_NO_LAZY_FETCH). The scan's git gets the same from loop_paths.harden."""
    return {**environment(), "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": "", "LC_ALL": "C", "LANGUAGE": "C"}


def not_run(why):
    """Return the record of a scan that did not run, with the reason."""
    return {"outcome": "not_run", "reason": why}


def data_digest():
    """Return one sha256 over packs.json and every file under guardrails/data, so a change during a run shows."""
    names = [INDEX] + sorted(os.path.join(root, name) for root, _, files in os.walk(os.path.dirname(INDEX) + "/data")
                             for name in files)
    parts = []
    for path in names:
        with open(path, "rb") as handle:
            parts.append(os.path.relpath(path, PLUGIN).replace(os.sep, "/") + "\0" + hashlib.sha256(
                handle.read()).hexdigest())
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


def commits_of(tree, base, head):
    """Return the commits of base..head, oldest first, each as (sha, its parents), or why they could not be listed."""
    try:
        done = subprocess.run(["git", "-C", tree, "rev-list", "--reverse", "--parents", f"{base}..{head}"],
                              capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=60, env=git_environment(),
                              check=False)
    except (OSError, subprocess.SubprocessError) as error:
        return f"the item's commits cannot be listed: {error}"
    if done.returncode != 0:
        return f"the item's commits cannot be listed: {clean(done.stderr.strip())}"
    return [(line.split()[0], line.split()[1:]) for line in done.stdout.splitlines() if line.strip()]


def auto_merge(tree, parents):
    """Return a commit holding git's own merge of two parents (conflicts as markers), or None when git cannot."""
    if len(parents) != 2:
        return None

    def git(*args):
        """Run git in the scan's checkout with a fixed identity and the scan's environment."""
        return subprocess.run(["git", "-c", "user.name=guard-scan", "-c", "user.email=guard-scan@invalid", "-C", tree,
                               *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=60, env=git_environment(), check=False)
    try:
        merged = git("merge-tree", "--write-tree", "--no-messages", *parents)
        if merged.returncode not in (0, 1) or not merged.stdout.split():
            return None
        made = git("commit-tree", "--no-gpg-sign", merged.stdout.split()[0], "-p", parents[0], "-m",
                   loop_paths.subject("guard_scan"))
    except (OSError, subprocess.SubprocessError):
        return None
    return (made.stdout.strip() or None) if made.returncode == 0 else None


def jobs_of(commits, base, head, merged=lambda parents: None):
    """Return the scans to run as (arguments, label): each commit, then the range as a whole.

    A merge commit is scanned against git's own merge of its parents (merged), so only what its resolution adds is
    its own, not what the other side brought in; when git cannot make that merge, against its first parent, labelled
    as possibly holding the other side. A root commit has no parent to diff from: it is scanned whole with --commit.
    """
    each = []
    for sha, parents in commits:
        if not parents:
            each.append((["--commit", sha], sha[:12]))
        elif len(parents) == 1:
            each.append((["--base", f"{sha}^", "--head", sha], sha[:12]))
        else:
            auto = merged(parents)
            each.append((["--base", auto or f"{sha}^", "--head", sha],
                         sha[:12] if auto else f"{sha[:12]} (a merge: may hold the other side's changes)"))
    return each + [(["--base", base, "--head", head], None)]


def call(prefix, tree, span, deadline, salt):
    """Run the scan on the span (--base and --head, or --commit); return (its JSON, None), or (None, why not)."""
    left = deadline - time.monotonic()
    late = f"the scan did not finish in {SCAN_SECONDS} seconds"
    if left <= 0:
        return None, late
    try:
        done = subprocess.run([*prefix, "--repo", tree, *span], cwd=HERE,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=left, env={**environment(), SALT_ENV: salt}, check=False)
    except subprocess.TimeoutExpired:
        return None, late
    except OSError as error:
        return None, f"the scan could not start: {error.strerror or error}"
    try:
        found = json.loads(done.stdout)
        if done.returncode in (0, 1) and found["guardrails"] == "ran":
            return found, None
        why = clean(found.get("error") or "")
    except (ValueError, KeyError, TypeError, AttributeError):
        why = ""
    return None, f"the scan exited {done.returncode}" + (f": {why}" if why else " with output the driver cannot read")


def union(calls):
    """Return one scan result from [(commit or None, JSON)]: results once each, the commit that first added them."""
    seen, results, unscanned, ran = set(), [], [], {}
    for commit, found in calls:
        for pack in found["packs"]:
            ran[pack["id"]] = max(ran.get(pack["id"], "skipped"), pack["outcome"], key=RANK.__getitem__)
        for item in found["results"]:
            spot = item["locations"][0]["physicalLocation"]
            key = (item["ruleId"], item["level"], spot["artifactLocation"]["uri"], spot["region"]["startLine"],
                   item["message"]["text"], item["partialFingerprints"]["primaryLocationLineHash"])
            if key not in seen and not (commit and item["ruleId"] in NET_ONLY):
                seen.add(key)
                results.append({**item, "commit": commit})
        unscanned += [str(name) for name in found["unscanned"] if str(name) not in unscanned]
        unscanned += [item["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] for item in found["results"]
                      if item["ruleId"] == SUBMODULE_RULE and item["locations"][0]["physicalLocation"][
                          "artifactLocation"]["uri"] not in unscanned]
    packs = [{"id": name, "outcome": "fail" if any(item["pack"] == name and item["level"] == "error"
                                                   for item in results) else "pass" if word != "skipped" else word}
             for name, word in ran.items()]
    return {"packs": packs, "results": results, "unscanned": unscanned}


def fields(found, index, digest, count, data, mode="report"):
    """Return the record fields from a union: packs, counts, and every error finding, marker and file not scanned.

    In enforce a file a pack must read and could not fails that pack, so the record says fail where the merge parks.
    """
    blocking = {pack["id"] for pack in index if pack.get("unscanned", "fail") == "fail"}
    if mode == "enforce" and found["unscanned"] and blocking:
        found = {**found, "packs": [{**pack, "outcome": "fail"} if pack["id"] in blocking and pack["outcome"] == "pass"
                                    else pack for pack in found["packs"]]}
    results, outcomes = found["results"], [pack["outcome"] for pack in found["packs"]]
    outcome = "fail" if "fail" in outcomes else "skipped" if all(word == "skipped" for word in outcomes) else "pass"
    where = [(item, item["locations"][0]["physicalLocation"]) for item in results]
    try:
        with open(MANIFEST, encoding="utf-8") as handle:
            version = json.load(handle)["version"]
    except (OSError, ValueError, KeyError):
        version = "unknown"
    place = [{"file": spot["artifactLocation"]["uri"], "line": spot["region"]["startLine"], "commit": item["commit"]}
            for item, spot in where]
    return {"outcome": outcome, "reason": None, "plugin_version": version, "index_sha256": digest, "data_sha256": data,
            "commits": count,
            "packs": found["packs"], "counts": {level: sum(item["level"] == level for item in results)
                                                for level in ("error", "warning", "note")},
            "findings": [{**at, "rule_id": item["ruleId"], "message": item["message"]["text"]}
                         for (item, _), at in zip(where, place) if item["level"] == "error"],
            "fixture_markers": [at for (item, _), at in zip(where, place)
                                if item["ruleId"] == MARKER_RULE],
            "not_scanned": list(found["unscanned"]),
            "unscanned_blocks": any(pack.get("unscanned", "fail") == "fail" for pack in index)}


def scan(tree, base, head, mode="report", packs=None):
    """Scan every commit of base..head, and the range as a whole, with the plugin's own scan and pack index.

    packs is None for every pack in the index, else the ids the preflight's `Packs:` segment chose.
    """
    try:
        with open(INDEX, "rb") as handle:
            raw = handle.read()
        index = json.loads(raw)["packs"]
        names = [pack["id"] for pack in index]
    except (OSError, ValueError, KeyError, TypeError) as error:
        return not_run(f"the plugin's pack index cannot be read: {error}")
    if packs is not None:
        unknown = [name for name in packs if name not in names]
        if unknown or not packs:
            return not_run(f"the chosen pack(s) {', '.join(unknown) or 'none'} are not in the pack index")
        index = [pack for pack in index if pack["id"] in packs]
        names = [pack["id"] for pack in index]
    if not os.path.isfile(SCAN):
        return not_run("guard_scan.py is missing from the plugin")
    commits = commits_of(tree, base, head)
    if isinstance(commits, str):
        return not_run(commits)
    if not commits:
        return {"outcome": "skipped", "reason": "no commits in range", "commits": 0}
    if len(commits) > MAX_COMMITS:
        return not_run(f"the item has {len(commits)} commits, more than the {MAX_COMMITS} the driver scans")
    digest = hashlib.sha256(raw).hexdigest()
    try:
        before = data_digest()
    except OSError as error:
        return not_run(f"the scan's data files cannot be read: {error}")
    prefix = [sys.executable, *PYTHON_FLAGS, SCAN, "scan", "--packs", ",".join(names), "--format", "json",
              "--no-header", "--expect-index-sha256", digest]
    salt = os.urandom(16).hex()  # in the scan's environment only, never on its command line
    deadline = time.monotonic() + SCAN_SECONDS
    calls = []
    for span, label in jobs_of(commits, base, head, lambda parents: auto_merge(tree, parents)):
        found, why = call(prefix, tree, span, deadline, salt)
        if why:
            return not_run(why if label is None or not why.startswith("the scan exited") else f"{label}: {why}")
        calls.append((label, found))
    try:
        if data_digest() != before:
            return not_run("the scan's data files changed during the run")
        return fields(union(calls), index, digest, len(commits), before, mode)
    except (KeyError, TypeError, IndexError, ValueError, OSError):
        return not_run("the scan printed results the driver cannot read")
