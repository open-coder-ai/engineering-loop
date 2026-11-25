"""Generate each agent's manifest from the Claude Code plugin, check they are current, or build a folder to install."""
import argparse
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")
SOURCE = ".claude-plugin/plugin.json"
SOURCE_MARKETPLACE = ".claude-plugin/marketplace.json"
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
    result = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, check=False)
    return result.stdout if result.returncode == 0 else None


def version_check(root, base):
    """Return (status, message): fail when the plugin changed against base but its version did not."""
    if git(root, "rev-parse", "--verify", "--quiet", base + "^{commit}") is None:
        return "skip", f"version check skipped: no base ref {base} here (shallow clone?)"
    point = git(root, "merge-base", base, "HEAD")
    if point is None:
        return "skip", f"version check skipped: no common ancestor with {base} here (shallow clone?)"
    point = point.strip()
    changed = (git(root, "diff", "--name-only", point, "--", "plugins/engineering-loop") or "").split()
    old = git(root, "show", f"{point}:plugins/engineering-loop/{SOURCE}")
    now = read(os.path.join(root, "plugins", "engineering-loop", SOURCE))
    if not changed or old is None or json.loads(old)["version"] != json.loads(now)["version"]:
        return "ok", "version check ok"
    return "fail", (f"{changed[0]} changed against {base} ({len(changed)} file(s) under plugins/engineering-loop) "
                    f"but the version did not: bump \"version\" in plugins/engineering-loop/{SOURCE}, "
                    "then run: python tools/build_packaging.py")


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
            shutil.rmtree(target)
        shutil.copytree(os.path.join(PLUGIN, folder), target, ignore=shutil.ignore_patterns("__pycache__"))
    if vendor["manifest"]:
        with open(os.path.join(out, vendor["manifest"]), "w", encoding="utf-8", newline="\n") as handle:
            handle.write(as_json({key: source[key] for key in vendor["manifest_keys"]}))
    print(f"packaging: built {name} plugin {source['name']} {source['version']} in {out}")
    return 0


def main(argv=None):
    """Write the generated files, or with --check exit 1 when any differs from what would be written."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="write nothing; exit 1 if a generated file is out of date")
    parser.add_argument("--build", metavar="AGENT",
                        help="build the plugin as a folder for this agent (antigravity, goose)")
    parser.add_argument("--out", metavar="FOLDER",
                        help="with --build: the folder to build into, outside this repo's plugin")
    parser.add_argument("--base", default="origin/main",
                        help="with --check: the ref the plugin version is compared against")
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
        status, message = version_check(ROOT, args.base)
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
