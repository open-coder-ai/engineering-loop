"""Generate each agent's manifest from the Claude Code plugin, check they are current, or build a folder to install."""
import argparse
import json
import os
import re
import shutil
import stat
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")
SOURCE = ".claude-plugin/plugin.json"
SOURCE_MARKETPLACE = ".claude-plugin/marketplace.json"
PHASE_FILE = "tools/release_phase.json"
SHARED = ("name", "version", "description", "author", "repository", "license")


def read(path):
    """Return the text of a file."""
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def as_json(data):
    """Return data as the JSON text every manifest is written in."""
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def expected():
    """Return {path relative to the repo: content} for every generated file."""
    source = json.loads(read(os.path.join(PLUGIN, SOURCE)))
    vendors = json.loads(read(os.path.join(ROOT, "tools", "vendors.json")))
    files = {}
    headless = {name: vendor["headless"] for name, vendor in vendors.items() if "headless" in vendor}
    if headless:
        files["plugins/engineering-loop/scripts/headless.json"] = as_json(headless)
    for vendor in vendors.values():
        if vendor.get("build_only") or "manifest" not in vendor:
            continue
        manifest = {key: source[key] for key in vendor.get("keys", SHARED)}
        manifest.update(vendor["fields"])
        if vendor.get("lists_agents"):
            manifest["agents"] = source["agents"]
        files[f"plugins/engineering-loop/{vendor['manifest']}"] = as_json(manifest)
        if "marketplace" in vendor:
            index = json.loads(read(os.path.join(ROOT, SOURCE_MARKETPLACE)))
            if vendor.get("marketplace_style") == "claude":
                files[vendor["marketplace"]] = as_json(index)
                continue
            files[vendor["marketplace"]] = as_json(
                {
                    "name": index["name"],
                    "owner": index["owner"],
                    "metadata": {"description": index["description"]},
                    "plugins": index["plugins"],
                }
            )
    return files


def git(root, *args):
    """Return git's stdout in root, or None when the command fails."""
    try:
        result = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, encoding="utf-8",
                                errors="replace", check=False)
    except OSError:
        return None
    return result.stdout if result.returncode == 0 else None


def numbers(version):
    """Return a version's dotted numbers as a tuple that compares."""
    return tuple(int(part) for part in re.findall(r"\d+", version))


def parse_phase(text):
    """Return (release_phase, frozen_version) from phase file text, or raise ValueError saying what is wrong."""
    try:
        data = json.loads(text)
    except ValueError:
        raise ValueError("is empty or not valid JSON") from None
    if not isinstance(data, dict):
        raise ValueError("is not a JSON object")
    for key in ("release_phase", "frozen_version"):
        if not isinstance(data.get(key), str) or not data[key]:
            raise ValueError(f'has no "{key}" string')
    return data["release_phase"], data["frozen_version"]


def phase(root):
    """Return (release_phase, frozen_version) read from the phase file; ValueError names the file."""
    try:
        return parse_phase(read(os.path.join(root, PHASE_FILE)))
    except OSError:
        raise ValueError(f"{PHASE_FILE} is missing or unreadable") from None
    except ValueError as error:
        raise ValueError(f"{PHASE_FILE} {error}") from None


def merge_base(root, base):
    """Return the merge-base commit of base and HEAD, or None when base or git is not there."""
    if git(root, "rev-parse", "--verify", "--quiet", base + "^{commit}") is None:
        return None
    point = git(root, "merge-base", base, "HEAD")
    return point.strip() if point else None


def version_check(root, base, explicit=False):
    """Return (status, message): frozen phase pins the version; open phase fails when it did not increase."""
    missing = "fail" if explicit else "skip"
    verb = "failed" if explicit else "skipped"
    found = json.loads(read(os.path.join(root, "plugins", "engineering-loop", SOURCE)))["version"]
    try:
        release_phase, frozen = phase(root)
    except ValueError as error:
        return "fail", str(error)
    point = merge_base(root, base)
    if release_phase == "frozen":
        if found != frozen:
            return "fail", (f"the version is frozen at {frozen} until release preparation, found {found}; set "
                            f"\"version\" in plugins/engineering-loop/{SOURCE} back to {frozen}, or to unfreeze set "
                            f"\"release_phase\" to \"open\" in {PHASE_FILE}, then run: python tools/build_packaging.py")
        if point is None:
            if explicit:
                return "fail", f"version check failed: no base ref {base} or no git here (shallow clone?)"
            return "ok", f"version check ok (frozen at {frozen})"
        try:
            was_phase, was = parse_phase(git(root, "show", f"{point}:{PHASE_FILE}") or "")
        except ValueError:
            was_phase, was = None, None
        if was_phase == "frozen" and was != frozen:
            return "fail", (f"{PHASE_FILE} freezes the version at {frozen} but {base} freezes it at {was}; a frozen "
                            f"version changes only by opening the phase and raising the version")
        return "ok", f"version check ok (frozen at {frozen})"
    if release_phase != "open":
        return "fail", f"{PHASE_FILE}: release_phase must be \"frozen\" or \"open\", found {release_phase!r}"
    if point is None:
        return missing, f"version check {verb}: no base ref {base} or no git here (shallow clone?)"
    changed = (git(root, "diff", "--name-only", point, "--", "plugins/engineering-loop") or "").split()
    old = git(root, "show", f"{point}:plugins/engineering-loop/{SOURCE}")
    if not changed or old is None:
        return "ok", "version check ok"
    current = json.loads(old)["version"]
    if numbers(found) > numbers(current):
        return "ok", "version check ok"
    return "fail", (f"{changed[0]} changed against {base} ({len(changed)} file(s) under plugins/engineering-loop) "
                    f"but the version did not increase: {base} has {current}, found {found}; bump \"version\" in "
                    f"plugins/engineering-loop/{SOURCE}, then run: python tools/build_packaging.py")


def remove_tree(path, _tried=None):
    """Remove a folder tree, opening up read-only files and folders (Windows refuses otherwise); each folder once."""
    tried = set() if _tried is None else _tried

    def retry(function, failed, error):
        """Give the owner access to the failed path and its folder, never through a symlink, and remove it again."""
        if not os.path.lexists(failed):
            return
        for one in (os.path.dirname(failed), failed):
            mode = os.lstat(one).st_mode
            if not stat.S_ISLNK(mode):
                os.chmod(one, mode | (stat.S_IRWXU if stat.S_ISDIR(mode) else stat.S_IRUSR | stat.S_IWUSR))
        if not os.path.isdir(failed) or os.path.islink(failed):
            return function(failed)  # a file: the call that failed takes the path alone
        if failed in tried:
            raise error[1] if isinstance(error, tuple) else error
        tried.add(failed)
        return remove_tree(failed, tried)

    shutil.rmtree(path, **{"onexc" if sys.version_info >= (3, 12) else "onerror": retry})


def build(name, out):
    """Build the plugin as a folder for a tool that installs from a local folder and reads only its own manifest."""
    vendors = json.loads(read(os.path.join(ROOT, "tools", "vendors.json")))
    vendor = vendors.get(name)
    if not vendor or not vendor.get("build_only"):
        names = ", ".join(sorted(key for key, value in vendors.items() if value.get("build_only")))
        print(f"error: {name} is not built into a folder; choose one of: {names}", file=sys.stderr)
        return 2
    out = os.path.abspath(out)
    source = json.loads(read(os.path.join(PLUGIN, SOURCE)))
    if os.path.isdir(out) and os.listdir(out):
        extra = set(os.listdir(out)) - set(vendor["copies"]) - {vendor["manifest"]}
        ours = not extra and os.path.exists(os.path.join(out, "skills", "run", "SKILL.md"))
        if not ours:
            print(f"error: {out} is not empty and is not an earlier build of this plugin", file=sys.stderr)
            return 2
    if out == PLUGIN or out.startswith(PLUGIN + os.sep) or PLUGIN.startswith(out + os.sep):
        print("error: build into a folder outside the plugin", file=sys.stderr)
        return 2
    os.makedirs(out, exist_ok=True)
    for folder in vendor["copies"]:
        target = os.path.join(out, folder)
        if os.path.isdir(target):
            remove_tree(target)
        shutil.copytree(os.path.join(PLUGIN, folder), target, ignore=shutil.ignore_patterns("__pycache__"))
    if vendor["manifest"]:
        with open(os.path.join(out, vendor["manifest"]), "w", encoding="utf-8", newline="\n") as handle:
            handle.write(as_json({key: source[key] for key in vendor["manifest_keys"]}))
    print(f"packaging: built {name} plugin {source['name']} {source['version']} in {out}")
    return 0


def main(argv=None):
    """Write the generated files, or with --check exit 1 when any differs from what would be written."""
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()  # argparse refuses both before anything is read or written
    mode.add_argument("--check", action="store_true", help="write nothing; exit 1 if a generated file is out of date")
    mode.add_argument("--build", metavar="AGENT",
                      help="build the plugin as a folder for this agent (antigravity, goose); not with --check")
    parser.add_argument("--out", metavar="FOLDER",
                        help="with --build: the folder to build into, outside this repo's plugin")
    parser.add_argument("--base", default=None,
                        help="with --check: the ref the version is compared against; must exist (default origin/main)")
    args = parser.parse_args(argv)
    if args.build:
        if not args.out:
            parser.error("--build needs --out FOLDER")
        return build(args.build, args.out)
    files = expected()
    drift = [path for path, text in files.items() if not os.path.exists(os.path.join(ROOT, path))
             or read(os.path.join(ROOT, path)) != text]
    if args.check:
        for path in drift:
            print(f"out of date: {path}")
        if drift:
            print("run: python tools/build_packaging.py")
            return 1
        status, message = version_check(ROOT, args.base or "origin/main", bool(args.base))
        print(f"packaging: {message}")
        if status == "fail":
            return 1
        print(f"packaging: ok ({len(files)} generated file(s) current)")
        return 0
    for path in drift:
        os.makedirs(os.path.dirname(os.path.join(ROOT, path)), exist_ok=True)
        with open(os.path.join(ROOT, path), "w", encoding="utf-8", newline="\n") as handle:
            handle.write(files[path])
    print(f"packaging: wrote {len(drift)}, {len(files) - len(drift)} already current")
    return 0


if __name__ == "__main__":
    sys.exit(main())
