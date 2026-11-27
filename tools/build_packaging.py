"""Generate each agent's manifest from the Claude Code plugin, check they are current, or build a folder to install."""
import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")
SOURCE = ".claude-plugin/plugin.json"
SOURCE_MARKETPLACE = ".claude-plugin/marketplace.json"
GUARDRAILS = os.path.join(PLUGIN, "guardrails")
GUARDRAILS_SOURCE = os.path.join(ROOT, "tools", "guardrails.json")
SOURCE_ENV = "CHOCK_CLAUDE_PLUGINS_DIR"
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


def pack_index(definition):
    """Return the packs.json content: each pack's fields, as tools/guardrails.json states them."""
    seen = set()
    packs = []
    for pack in definition["packs"]:
        missing = [field for field in PACK_FIELDS if not pack.get(field)]
        if missing or pack["id"] in seen:
            raise ValueError(f"pack {pack.get('id')!r}: missing {missing} or a repeated id")
        seen.add(pack["id"])
        packs.append({field: pack[field] for field in PACK_FIELDS})
    catalog = definition["catalog"]
    return {"schema": 1, "catalog": {"release": catalog["release"], "ref": catalog["ref"]}, "packs": packs}


def pack_ids(definition):
    """Return the policy ids the packs name, in first-use order and without repeats."""
    return list(dict.fromkeys(item for pack in definition["packs"] for item in pack["policies"]))


def source_git(source, *args):
    """Return git's stdout (bytes) in the source checkout, or raise ValueError with git's message."""
    result = subprocess.run(["git", "-C", source, *args], capture_output=True, check=False)
    if result.returncode != 0:
        reason = result.stderr.decode(errors="replace").strip()
        raise ValueError(f"git {args[0]} failed in the source checkout: {reason}")
    return result.stdout


def build_lock(definition, source):
    """Return the lock for the pinned commit, hashed from `git archive` of a local checkout of the generated repo."""
    pin = definition["source"]
    commit = pin["commit"]
    source_git(source, "cat-file", "-e", commit + "^{commit}")
    generated = source_git(source, "show", f"{commit}:generated_from.yaml").decode("utf-8")
    ref = re.search(r"^catalog:.*?^\s+ref:\s*\"?([0-9a-f]{40})", generated, re.MULTILINE | re.DOTALL)
    if not ref or ref.group(1) != definition["catalog"]["ref"]:
        found = ref and ref.group(1)
        raise ValueError(f"{commit} is generated from catalog {found}, not {definition['catalog']['ref']}")
    market = json.loads(source_git(source, "show", f"{commit}:.claude-plugin/marketplace.json"))["name"]
    wanted = pack_ids(definition)
    files = {item: {} for item in wanted}
    archive = source_git(source, "archive", "--format=tar", commit, "claude")
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        for member in tar:
            if member.issym() or member.islnk():
                raise ValueError(f"{member.name} is a link; the lock lists regular files only")
            parts = member.name.split("/")
            if member.isreg() and len(parts) > 2 and parts[1] in files:
                files[parts[1]]["/".join(parts[2:])] = hashlib.sha256(tar.extractfile(member).read()).hexdigest()
    policies = {}
    for item in wanted:
        if not files[item]:
            raise ValueError(f"policy {item} has no folder claude/{item} at {commit}")
        manifest = json.loads(source_git(source, "show", f"{commit}:claude/{item}/.claude-plugin/plugin.json"))
        policies[item] = {"folder": f"claude/{item}", "version": manifest["version"],
                          "files": dict(sorted(files[item].items()))}
    return {"schema": 1, "source": {"repository": pin["repository"], "commit": commit, "marketplace": market},
            "catalog": {"ref": ref.group(1), "release": definition["catalog"]["release"]}, "policies": policies}


def guardrails_problems(definition=None, folder=None):
    """Return what is wrong with lock.json and packs.json against tools/guardrails.json, reading only local files."""
    definition = definition or json.loads(read(GUARDRAILS_SOURCE))
    folder = folder or GUARDRAILS
    lock_path = os.path.join(folder, "lock.json")
    if not os.path.exists(lock_path):
        return [f"{os.path.relpath(lock_path, ROOT)} is missing"]
    lock = json.loads(read(lock_path))
    problems = []
    pin = definition["source"]
    if lock.get("source", {}).get("repository") != pin["repository"] or lock["source"].get("commit") != pin["commit"]:
        problems.append("the lock's source differs from tools/guardrails.json")
    if not re.fullmatch(r"[0-9a-f]{40}", str(lock.get("source", {}).get("commit", ""))):
        problems.append("the lock's source commit is not a full 40-character sha")
    if lock.get("catalog", {}).get("ref") != definition["catalog"]["ref"]:
        problems.append("the lock's catalog ref differs from tools/guardrails.json")
    for item in pack_ids(definition):
        if item not in lock.get("policies", {}):
            problems.append(f"the lock does not cover the policy {item}")
    for item, entry in lock.get("policies", {}).items():
        if item not in pack_ids(definition):
            problems.append(f"the lock holds {item}, which no pack names")
        if entry.get("folder") != f"claude/{item}":
            problems.append(f"{item}: folder is not claude/{item}")
        names = entry.get("files", {})
        if not names or ".claude-plugin/plugin.json" not in names or "hooks/hooks.json" not in names:
            problems.append(f"{item}: the lock lacks its manifest or hooks file")
        for rel, digest in names.items():
            unsafe = rel.startswith("/") or ".." in rel.split("/") or "\\" in rel
            if unsafe or not re.fullmatch(r"[0-9a-f]{64}", digest):
                problems.append(f"{item}: unsafe path or bad hash for {rel}")
    try:
        index = as_json(pack_index(definition))
    except ValueError as error:
        return problems + [str(error)]
    index_path = os.path.join(folder, "packs.json")
    if not os.path.exists(index_path) or read(index_path) != index:
        problems.append("packs.json is not what tools/guardrails.json generates")
    return problems


def write_guardrails(definition, source, folder=GUARDRAILS):
    """Write lock.json from a local checkout of the generated repo and packs.json from the definition."""
    os.makedirs(folder, exist_ok=True)
    for name, data in (("lock.json", build_lock(definition, source)), ("packs.json", pack_index(definition))):
        with open(os.path.join(folder, name), "w", encoding="utf-8", newline="\n") as handle:
            handle.write(as_json(data))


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
    parser.add_argument("--guardrails-source", metavar="FOLDER", default=os.environ.get(SOURCE_ENV),
                        help=f"a local checkout of the generated Chock plugins repo, to write lock.json from "
                             f"(default: ${SOURCE_ENV})")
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
            print("run, with a checkout of the generated repo: "
                  "python tools/build_packaging.py --guardrails-source <folder>")
            return 1
        print("guardrails: lock covers every pack policy and packs.json is current")
        status, message = version_check(ROOT, args.base or "origin/main", bool(args.base))
        print(f"packaging: {message}")
        if status == "fail":
            return 1
        print(f"packaging: ok ({len(files)} generated file(s) current)")
        return 0
    if args.guardrails_source:
        try:
            write_guardrails(json.loads(read(GUARDRAILS_SOURCE)), args.guardrails_source)
        except (ValueError, OSError, KeyError) as error:
            print(f"error: cannot write the guardrails lock: {error}", file=sys.stderr)
            return 2
        print("packaging: wrote guardrails/lock.json and packs.json")
    elif guardrails_problems():
        print(f"error: the guardrails lock is out of date; pass --guardrails-source <folder> or set {SOURCE_ENV}",
              file=sys.stderr)
        return 2
    for path in drift:
        os.makedirs(os.path.dirname(os.path.join(ROOT, path)), exist_ok=True)
        with open(os.path.join(ROOT, path), "w", encoding="utf-8", newline="\n") as handle:
            handle.write(files[path])
    print(f"packaging: wrote {len(drift)}, {len(files) - len(drift)} already current")
    return 0


if __name__ == "__main__":
    sys.exit(main())
