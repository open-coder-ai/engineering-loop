"""Generate each agent's manifest from the Claude Code plugin, check they are current, or build a folder to install."""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")
SOURCE = ".claude-plugin/plugin.json"
SOURCE_MARKETPLACE = ".claude-plugin/marketplace.json"
GUARDRAILS = os.path.join(PLUGIN, "guardrails")
GUARDRAILS_SOURCE = os.path.join(ROOT, "tools", "guardrails.json")
BUNDLE_FOLDER = "bundle"
PACK_FIELDS = ("id", "title", "purpose", "propose_when", "policies")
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
        result = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, check=False)
    except OSError:
        return None
    return result.stdout if result.returncode == 0 else None


def numbers(version):
    """Return a version's dotted numbers as a tuple that compares."""
    return tuple(int(part) for part in re.findall(r"\d+", version))


def version_check(root, base, explicit=False):
    """Return (status, message): fail when the plugin changed against base but its version did not increase."""
    missing = "fail" if explicit else "skip"
    verb = "failed" if explicit else "skipped"
    point = None
    if git(root, "rev-parse", "--verify", "--quiet", base + "^{commit}") is not None:
        point = git(root, "merge-base", base, "HEAD")
    if point is None:
        return missing, f"version check {verb}: no base ref {base} or no git here (shallow clone?)"
    point = point.strip()
    changed = (git(root, "diff", "--name-only", point, "--", "plugins/engineering-loop") or "").split()
    old = git(root, "show", f"{point}:plugins/engineering-loop/{SOURCE}")
    found = json.loads(read(os.path.join(root, "plugins", "engineering-loop", SOURCE)))["version"]
    if not changed or old is None:
        return "ok", "version check ok"
    current = json.loads(old)["version"]
    if numbers(found) > numbers(current):
        return "ok", "version check ok"
    return "fail", (f"{changed[0]} changed against {base} ({len(changed)} file(s) under plugins/engineering-loop) "
                    f"but the version did not increase: {base} has {current}, found {found}; bump \"version\" in "
                    f"plugins/engineering-loop/{SOURCE}, then run: python tools/build_packaging.py")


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


def sha256_of(path):
    """Return the sha256 hex digest of a file's bytes."""
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def tree_hashes(folder):
    """Return {posix path relative to folder: sha256} for every file under it."""
    found = {}
    for here, _, names in os.walk(folder):
        for name in names:
            path = os.path.join(here, name)
            found[os.path.relpath(path, folder).replace(os.sep, "/")] = sha256_of(path)
    return dict(sorted(found.items()))


def pack_ids(definition):
    """Return the policy ids the packs name, in first-use order and without repeats."""
    return list(dict.fromkeys(item for pack in definition["packs"] for item in pack["policies"]))


def pack_index(definition, bundled):
    """Return the packs.json content: each pack's fields, with the policy ids that are in the bundle."""
    seen = set()
    packs = []
    for pack in definition["packs"]:
        missing = [field for field in PACK_FIELDS if not pack.get(field)]
        if missing or pack["id"] in seen:
            raise ValueError(f"pack {pack.get('id')!r}: missing {missing} or a repeated id")
        seen.add(pack["id"])
        packs.append({field: ([i for i in pack[field] if i in bundled] if field == "policies" else pack[field])
                      for field in PACK_FIELDS})
    catalog = definition["catalog"]
    return {"schema": 1, "catalog": {"release": catalog["release"], "ref": catalog["ref"]}, "packs": packs}


def guardrails_problems(definition=None, folder=None):
    """Return what is wrong with the vendored bundle against its record, reading only local files."""
    definition = definition or json.loads(read(GUARDRAILS_SOURCE))
    folder = folder or GUARDRAILS
    lock_path = os.path.join(folder, "guardrails.lock.json")
    if not os.path.exists(lock_path):
        return [f"{os.path.relpath(lock_path, ROOT)} is missing"]
    lock = json.loads(read(lock_path))
    problems = []
    if lock["catalog"] != definition["catalog"] or lock["engine"] != definition["engine"]:
        problems.append("the recorded catalog or engine differs from tools/guardrails.json")
    have = tree_hashes(os.path.join(folder, BUNDLE_FOLDER))
    for name in sorted(set(have) | set(lock["files"])):
        if name not in have:
            problems.append(f"bundle file missing: {name}")
        elif name not in lock["files"]:
            problems.append(f"bundle file not recorded: {name}")
        elif have[name] != lock["files"][name]:
            problems.append(f"bundle file changed: {name}")
    wanted = [item for item in pack_ids(definition) if item in lock["policies"]]
    if sorted(wanted) != sorted(lock["policies"]):
        problems.append("the bundled policies are not the policies the packs name")
    try:
        index = as_json(pack_index(definition, lock["policies"]))
    except ValueError as error:
        return problems + [str(error)]
    index_path = os.path.join(folder, "packs.json")
    if not os.path.exists(index_path) or read(index_path) != index:
        problems.append("packs.json is not what tools/guardrails.json generates")
    return problems


def chock_error(reason):
    """Return the message for a regeneration that cannot run without the chock CLI."""
    return (f"cannot rebuild the guardrails bundle: {reason}. Install the pinned engine into a throwaway venv "
            "(pip install git+https://github.com/open-coder-ai/chock@v<engine in tools/guardrails.json>) and run this "
            "script with that venv's python.")


def build_bundle(definition, folder):
    """Build the bundle with `chock install --selection` and vendor it under folder; return an error text or None."""
    try:
        from importlib import metadata
        import yaml
        from chock.scaffold.add import verified_pack
        from chock.scaffold.pin import fetch_catalog
        from pathlib import Path
    except ImportError as error:
        return chock_error(f"chock is not importable ({error})")
    if metadata.version("chock") != definition["engine"]:
        return chock_error(f"chock {metadata.version('chock')} is installed, {definition['engine']} is pinned")
    catalog = definition["catalog"]
    with tempfile.TemporaryDirectory(prefix="guardrails-") as work:
        root, _ = fetch_catalog(catalog["source"], catalog["ref"], Path(work) / "catalog")
        registry = {str(e["id"]): e for e in yaml.safe_load(read(os.path.join(root, "registry.yaml")))["policies"]}
        picked, left_out = [], []
        for item in pack_ids(definition):
            if item not in registry:
                left_out.append(item)
                continue
            digest = verified_pack(Path(root), item, None)[2]
            picked.append({"from": "catalog", "id": item, "version": str(registry[item]["version"]), "sha256": digest})
        chosen = {"schema": 2, "client": "claude-code", "bundle": definition["bundle"], "catalog": catalog,
                  "policies": picked}
        selection = os.path.join(work, "selection.json")
        with open(selection, "w", encoding="utf-8") as handle:
            handle.write(as_json(chosen))
        dest = os.path.join(work, "dest")
        result = subprocess.run([sys.executable, "-m", "chock", "install", "--selection", selection,
                                 "--client", "claude-code", "--dest", dest], capture_output=True, text=True,
                                check=False)
        if result.returncode != 0:
            return f"chock install failed: {result.stderr.strip()[-400:]}"
        built = os.path.join(dest, "claude", definition["bundle"]["name"])
        target = os.path.join(folder, BUNDLE_FOLDER)
        if os.path.isdir(target):
            shutil.rmtree(target)
        os.makedirs(folder, exist_ok=True)
        shutil.copytree(built, target)
    lock = {"catalog": catalog, "engine": definition["engine"], "policies": {item["id"]: {
        "version": item["version"], "sha256": item["sha256"]} for item in picked}, "left_out": left_out,
        "files": tree_hashes(target)}
    with open(os.path.join(folder, "guardrails.lock.json"), "w", encoding="utf-8", newline="\n") as handle:
        handle.write(as_json(lock))
    with open(os.path.join(folder, "packs.json"), "w", encoding="utf-8", newline="\n") as handle:
        handle.write(as_json(pack_index(definition, [item["id"] for item in picked])))
    for item in left_out:
        print(f"packaging: policy {item} is not in the catalog at {catalog['release']}; left out")
    return None


def main(argv=None):
    """Write the generated files, or with --check exit 1 when any differs from what would be written."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="write nothing; exit 1 if a generated file is out of date")
    parser.add_argument("--build", metavar="AGENT",
                        help="build the plugin as a folder for this agent (antigravity, goose)")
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
        problems = guardrails_problems()
        for problem in problems:
            print(f"guardrails: {problem}")
        if problems:
            print("run, with the pinned chock installed: python tools/build_packaging.py")
            return 1
        print("guardrails: bundle matches its recorded pin and hashes")
        status, message = version_check(ROOT, args.base or "origin/main", bool(args.base))
        print(f"packaging: {message}")
        if status == "fail":
            return 1
        print(f"packaging: ok ({len(files)} generated file(s) current)")
        return 0
    if guardrails_problems():
        failure = build_bundle(json.loads(read(GUARDRAILS_SOURCE)), GUARDRAILS)
        if failure:
            print(f"error: {failure}", file=sys.stderr)
            return 2
        print("packaging: rebuilt the guardrails bundle")
    for path in drift:
        os.makedirs(os.path.dirname(os.path.join(ROOT, path)), exist_ok=True)
        with open(os.path.join(ROOT, path), "w", encoding="utf-8", newline="\n") as handle:
            handle.write(files[path])
    print(f"packaging: wrote {len(drift)}, {len(files) - len(drift)} already current")
    return 0


if __name__ == "__main__":
    sys.exit(main())
