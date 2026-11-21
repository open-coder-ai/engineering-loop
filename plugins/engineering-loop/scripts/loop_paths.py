"""Say where a production repo's specs live: the specs repo the person pointed the loop at, outside the production repo."""
import argparse
import json
import os
import re
import subprocess
import sys

ENV_HOME = "ENGINEERING_LOOP_HOME"
ENV_SPECS = "ENGINEERING_LOOP_SPECS"
SETTINGS = "engineering-loop.md"
SPEC_FOLDER = re.compile(r"^(\d+)-")


class NotSet(Exception):
    """No specs repo has been named for this production repo."""


def home():
    """Return the folder that holds the person's own loop settings, outside every repo."""
    return os.environ.get(ENV_HOME) or os.path.join(os.path.expanduser("~"), ".engineering-loop")


def git(repo, *args):
    """Return a git command's output stripped, or None when it fails."""
    result = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=False)
    return result.stdout.strip() if result.returncode == 0 else None


def production_root(repo):
    """Return the top folder of the production repo, or None outside a repository."""
    root = git(repo, "rev-parse", "--show-toplevel")
    return os.path.realpath(root) if root else None


def project_key(root):
    """Return what identifies the production repo: its origin as host/owner/name, or its path when it has none."""
    url = git(root, "remote", "get-url", "origin")
    if not url:
        return root
    url = re.sub(r"^[a-z+]+://([^@/]+@)?", "", url.strip())
    url = re.sub(r"^[^@/]+@", "", url).replace(":", "/", 1) if "://" not in url and "@" in url else url
    return re.sub(r"\.git$", "", url.strip("/")).lower()


def load():
    """Return the person's saved links from production repos to specs repos."""
    path = os.path.join(home(), "repos.json")
    if not os.path.exists(path):
        return {"projects": {}}
    with open(path, encoding="utf-8") as handle:
        saved = json.load(handle)
    saved.setdefault("projects", {})
    return saved


def resolve(repo, specs=None):
    """Return the paths for the production repo: its project name, specs repo, project folder and settings file."""
    root = production_root(repo)
    if root is None:
        raise NotSet(f"{os.path.abspath(repo)} is not inside a git repository")
    key, saved = project_key(root), load()
    entry = saved["projects"].get(key, {})
    choices = (
        (specs, "--specs"),
        (os.environ.get(ENV_SPECS), ENV_SPECS),
        (entry.get("specs"), "saved for this repo"),
        (saved.get("default"), "saved default"),
    )
    path, source = next(((value, where) for value, where in choices if value), (None, None))
    if path is None:
        raise NotSet(f"no specs repo is set for {key}; run: loop_paths.py set --specs <folder of the specs repo>")
    path = os.path.realpath(os.path.expanduser(path))
    if path == root or path.startswith(root + os.sep):
        raise NotSet(f"the specs repo {path} is inside the production repo {root}; specs live outside it")
    name = entry.get("name") or os.path.basename(key)
    folder = os.path.join(path, name)
    return {
        "production": root, "key": key, "project": name, "specs": path, "folder": folder,
        "settings": os.path.join(folder, SETTINGS), "source": source,
    }


def spec_folders(folder):
    """Return {spec number: folder name} for the specs already in the project folder."""
    if not os.path.isdir(folder):
        return {}
    found = {}
    for name in sorted(os.listdir(folder)):
        number = SPEC_FOLDER.match(name)
        if number and os.path.isdir(os.path.join(folder, name)):
            found[number.group(1)] = name
    return found


def spec_dir(paths, number):
    """Return the folder of the spec with this number, or None when there is none."""
    name = spec_folders(paths["folder"]).get(number)
    return os.path.join(paths["folder"], name) if name else None


def show(args):
    """Print where this production repo's specs live."""
    try:
        paths = resolve(args.repo, args.specs)
    except NotSet as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    numbers = [int(number) for number in spec_folders(paths["folder"])]
    for label, value in (
        ("production repo", paths["production"]),
        ("project", paths["project"]),
        ("specs repo", f"{paths['specs']} ({paths['source']})"),
        ("project folder", paths["folder"]),
        ("settings file", paths["settings"]),
        ("specs so far", str(len(numbers))),
        ("next spec number", f"{max(numbers, default=0) + 1:03d}"),
    ):
        print(f"{label}: {value}")
    return 0


def save(args):
    """Save the specs repo for this production repo in the person's own settings."""
    root = production_root(args.repo)
    if root is None:
        print(f"error: {os.path.abspath(args.repo)} is not inside a git repository", file=sys.stderr)
        return 2
    path = os.path.realpath(os.path.expanduser(args.specs))
    if args.init and not os.path.isdir(os.path.join(path, ".git")):
        os.makedirs(path, exist_ok=True)
        subprocess.run(["git", "-C", path, "init", "-q"], check=True)
    if production_root(path) is None:
        print(f"error: {path} is not a git repository (clone it first, or pass --init for a local one)", file=sys.stderr)
        return 2
    if path == root or path.startswith(root + os.sep):
        print("error: the specs repo must be outside the production repo", file=sys.stderr)
        return 2
    saved, key = load(), project_key(root)
    entry = {"specs": path}
    if args.name:
        entry["name"] = args.name
    saved["projects"][key] = entry
    if args.default:
        saved["default"] = path
    os.makedirs(home(), exist_ok=True)
    with open(os.path.join(home(), "repos.json"), "w", encoding="utf-8") as handle:
        json.dump(saved, handle, indent=2, sort_keys=True)
        handle.write("\n")
    print(f"saved: specs for {key} go to {os.path.join(path, args.name or os.path.basename(key))}")
    return 0


def main(argv=None):
    """Run show or set; exit 0 when done, 2 when no specs repo is set or the input is wrong."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    shw = commands.add_parser("show", help="print the specs repo, project folder, settings file and next spec number")
    shw.add_argument("--specs", help="use this specs repo for this call instead of the saved one")
    shw.set_defaults(run=show)
    sav = commands.add_parser("set", help="save which specs repo this production repo uses")
    sav.add_argument("--specs", required=True, help="folder of the specs repo: a clone, outside the production repo")
    sav.add_argument("--name", help="folder name for this project in the specs repo (default: the repo's name)")
    sav.add_argument("--default", action="store_true", help="also use this specs repo for repos with none saved")
    sav.add_argument("--init", action="store_true", help="create the folder as a new local git repository if needed")
    sav.set_defaults(run=save)
    for sub in (shw, sav):
        sub.add_argument("--repo", default=".", help="the production repo (default: current directory)")
    args = parser.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
