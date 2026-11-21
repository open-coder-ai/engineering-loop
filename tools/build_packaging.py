"""Generate each agent's manifest and agent copies from the Claude Code plugin, or check they are current."""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")
SOURCE = ".claude-plugin/plugin.json"
SOURCE_MARKETPLACE = ".claude-plugin/marketplace.json"
SHARED = ("name", "version", "description", "author", "repository", "license")
NOTE = "<!-- Generated from __SOURCE__ by tools/build_packaging.py. Edit that file, not this one. -->"


def read(path):
    """Return the text of a file."""
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def as_json(data):
    """Return data as the JSON text every manifest is written in."""
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def agent_copy(source, text, drop):
    """Return an agent file for another tool: the same text without the frontmatter keys that tool does not share."""
    start, frontmatter, body = text.split("---\n", 2)
    kept = [line for line in frontmatter.splitlines() if line.split(":", 1)[0] not in drop]
    return f"{start}---\n" + "\n".join(kept) + f"\n---\n{NOTE.replace('__SOURCE__', source)}\n{body}"


def expected():
    """Return {path relative to the repo: content} for every generated file."""
    source = json.loads(read(os.path.join(PLUGIN, SOURCE)))
    vendors = json.loads(read(os.path.join(ROOT, "tools", "vendors.json")))
    files = {}
    for vendor in vendors.values():
        manifest = {key: vendor["fields"][key] for key in vendor["fields"] if key == "$schema"}
        manifest.update({key: source[key] for key in SHARED})
        manifest.update({key: value for key, value in vendor["fields"].items() if key != "$schema"})
        if vendor.get("lists_agents"):
            manifest["agents"] = source["agents"]
        files[f"plugins/engineering-loop/{vendor['manifest']}"] = as_json(manifest)
        if "agent_copies" in vendor:
            for agent in source["agents"]:
                relative = agent[2:] if agent.startswith("./") else agent
                name = os.path.basename(relative)[: -len(".md")]
                copy = vendor["agent_copies"].replace("__NAME__", name)
                text = read(os.path.join(PLUGIN, relative))
                files[f"plugins/engineering-loop/{copy}"] = agent_copy(relative, text, vendor["drop_frontmatter"])
        if "marketplace" in vendor:
            index = json.loads(read(os.path.join(ROOT, SOURCE_MARKETPLACE)))
            files[vendor["marketplace"]] = as_json(
                {
                    "name": index["name"],
                    "owner": index["owner"],
                    "metadata": {"description": index["description"]},
                    "plugins": index["plugins"],
                }
            )
    return files


def stale(files):
    """Return generated agent copies on disk that no source agent produces any more."""
    found = []
    for folder in {os.path.dirname(path) for path in files if "/agents/" in path}:
        for name in sorted(os.listdir(os.path.join(ROOT, folder))) if os.path.isdir(os.path.join(ROOT, folder)) else []:
            if f"{folder}/{name}" not in files:
                found.append(f"{folder}/{name}")
    return found


def main(argv=None):
    """Write the generated files, or with --check exit 1 when any differs from what would be written."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="write nothing; exit 1 if a generated file is out of date")
    args = parser.parse_args(argv)
    files = expected()
    drift = [path for path, text in files.items() if not os.path.exists(os.path.join(ROOT, path))
             or read(os.path.join(ROOT, path)) != text]
    extra = stale(files)
    if args.check:
        for path in drift:
            print(f"out of date: {path}")
        for path in extra:
            print(f"no longer generated: {path}")
        if drift or extra:
            print("run: python tools/build_packaging.py")
            return 1
        print(f"packaging: ok ({len(files)} generated file(s) current)")
        return 0
    for path in drift:
        os.makedirs(os.path.dirname(os.path.join(ROOT, path)), exist_ok=True)
        with open(os.path.join(ROOT, path), "w", encoding="utf-8", newline="\n") as handle:
            handle.write(files[path])
    for path in extra:
        os.remove(os.path.join(ROOT, path))
    print(f"packaging: wrote {len(drift)}, removed {len(extra)}, {len(files) - len(drift)} already current")
    return 0


if __name__ == "__main__":
    sys.exit(main())
