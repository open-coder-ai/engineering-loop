"""Say where a production repo's specs live: the specs repo the person pointed the loop at, outside the production repo."""
import argparse
import json
import os
import re
import subprocess
import sys
import time

ENV_HOME = "ENGINEERING_LOOP_HOME"
ENV_SPECS = "ENGINEERING_LOOP_SPECS"
SETTINGS = "engineering-loop.md"
SPEC_FOLDER = re.compile(r"^(\d+)-")
SLUG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
OWNER = re.compile(r"^\s*-\s*Production repo:\s*(.+?)\s*$", re.MULTILINE)
LOCK = ".reserve.lock"
ATTEMPTS = 5


class NotSet(Exception):
    """No specs repo has been named for this production repo."""


def home():
    """Return the folder that holds the person's own loop settings, outside every repo."""
    return os.environ.get(ENV_HOME) or os.path.join(os.path.expanduser("~"), ".engineering-loop")


def git(repo, *args):
    """Return a git command's output stripped, or None when it fails."""
    result = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=False)
    return result.stdout.strip() if result.returncode == 0 else None


def run_git(repo, *args):
    """Run a git command and return (exit code, output, error text), so a failure is never read as an empty answer."""
    result = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=False)
    return result.returncode, result.stdout.strip(), result.stderr.strip()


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


def folder_owner(settings):
    """Return the production key the folder's settings file names; None for no line, a placeholder or plain words."""
    try:
        with open(settings, encoding="utf-8") as handle:
            found = OWNER.search(handle.read())
    except FileNotFoundError:
        return None
    except OSError as error:
        raise NotSet(f"cannot read {settings}: {error.strerror}") from error
    value = found.group(1).split("·")[0].strip().strip("`").rstrip("/") if found else ""
    return value if "/" in value and not value.startswith("[") and " " not in value else None


def same_repo(owner, key):
    """Say whether a settings file's production repo is this one: the key itself, or its trailing owner/name."""
    owner, key = owner.lower(), key.lower()
    return owner == key or key.endswith("/" + owner)


def saved_by_folder(saved, root):
    """Return the entry saved for this folder under an earlier key (an origin remote added since), or nothing."""
    return next((entry for entry in saved["projects"].values() if entry.get("root") == root), {})


def resolve(repo, specs=None):
    """Return the paths for the production repo: its project name, specs repo, project folder and settings file."""
    paths = locate(repo, specs)
    spec_folders(paths["folder"])
    return paths


def locate(repo, specs=None):
    """Return the paths as resolve does, without checking the spec folders already in the project folder."""
    root = production_root(repo)
    if root is None:
        raise NotSet(f"{os.path.abspath(repo)} is not inside a git repository")
    key, saved = project_key(root), load()
    entry = saved["projects"].get(key) or saved_by_folder(saved, root)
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
    settings = os.path.join(folder, SETTINGS)
    owner = folder_owner(settings)
    if owner and not same_repo(owner, key) and owner != root.rstrip("/"):
        raise NotSet(
            f"{folder} belongs to the production repo {owner}, not {key}; choose another folder for this one: "
            f"loop_paths.py set --specs {path} --name <name>"
        )
    return {
        "production": root, "key": key, "project": name, "specs": path, "folder": folder,
        "settings": settings, "source": source,
    }


def numbered(folder):
    """Return (spec number, folder name) for every spec folder in the project folder, duplicates included."""
    if not os.path.isdir(folder):
        return []
    names = sorted(name for name in os.listdir(folder) if os.path.isdir(os.path.join(folder, name)))
    return [(int(SPEC_FOLDER.match(name).group(1)), name) for name in names if SPEC_FOLDER.match(name)]


def spec_folders(folder):
    """Return {spec number: folder name} for the specs in the project folder; two with one number is an error."""
    found = {}
    for number, name in numbered(folder):
        if number in found:
            raise NotSet(
                f"two spec folders in {folder} share the number {number:03d}: {found[number]} and {name}; "
                "give one of them another number"
            )
        found[number] = name
    return {SPEC_FOLDER.match(name).group(1): name for name in found.values()}


def spec_dir(paths, number):
    """Return the folder of the spec with this number, or None when there is none."""
    wanted = int(number)
    name = next((name for found, name in spec_folders(paths["folder"]).items() if int(found) == wanted), None)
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
        ("production key", paths["key"]),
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
        code, _, error = run_git(path, "init", "-q")
        if code != 0:
            print(f"error: git init in {path} failed: {error}", file=sys.stderr)
            return 2
    if production_root(path) is None:
        print(f"error: {path} is not a git repository (clone it first, or pass --init for a local one)", file=sys.stderr)
        return 2
    if path == root or path.startswith(root + os.sep):
        print("error: the specs repo must be outside the production repo", file=sys.stderr)
        return 2
    saved, key = load(), project_key(root)
    earlier = saved["projects"].get(key) or saved_by_folder(saved, root)
    name = args.name or earlier.get("name") or os.path.basename(key)
    saved["projects"] = {k: v for k, v in saved["projects"].items() if k == key or v.get("root") != root}
    saved["projects"][key] = {"specs": path, "name": name, "root": root}
    if args.default:
        saved["default"] = path
    os.makedirs(home(), exist_ok=True)
    with open(os.path.join(home(), "repos.json"), "w", encoding="utf-8") as handle:
        json.dump(saved, handle, indent=2, sort_keys=True)
        handle.write("\n")
    print(f"saved: specs for {key} go to {os.path.join(path, name)}")
    return 0


class Failed(Exception):
    """A reservation could not be completed; the message says what happened."""


def locked(folder):
    """Take the project folder's reservation lock, so two runs on one machine cannot pick the same number."""
    path = os.path.join(folder, LOCK)
    for _ in range(100):
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            return path
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(path) > 60:
                    os.remove(path)
            except OSError:
                pass
            time.sleep(0.05)
    raise Failed(f"another reservation holds {path}; remove it if no run is reserving a number")


def claim(paths, slug):
    """Create the next free spec folder with its progress file and return (number, folder name)."""
    os.makedirs(paths["folder"], exist_ok=True)
    lock = locked(paths["folder"])
    try:
        number = max((found for found, _ in numbered(paths["folder"])), default=0) + 1
        name = f"{number:03d}-{slug}"
        os.mkdir(os.path.join(paths["folder"], name))
    finally:
        os.remove(lock)
    write_progress(paths, name)
    return number, name


def write_progress(paths, name):
    """Write the one-line progress file that says whose reservation the spec folder is."""
    path = os.path.join(paths["folder"], name, ".run", "progress.md")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(f"Reserved: production repo {paths['key']}, branch loop/{name}\n")
    return path


def must(paths, what, *args):
    """Run a git command in the specs repo, or fail saying what was being done and what git answered."""
    code, _, error = run_git(paths["specs"], *args)
    if code != 0:
        hint = " (set user.name and user.email for the specs repo)" if "user." in error or "identity" in error else ""
        raise Failed(f"could not {what} in {paths['specs']}{hint}: {error}")


def commit(paths, name, message):
    """Commit the spec folder's progress file, and nothing else, in the specs repo."""
    path = os.path.join(paths["folder"], name, ".run", "progress.md")
    must(paths, "stage the reservation", "add", "--", path)
    must(paths, "commit the reservation", "commit", "-q", "-m", message, "--", path)


def renumber(paths, number, name, slug):
    """Move this run's folder to the next free number when a pull brought another folder with the same one."""
    if not any(found == number and other != name for found, other in numbered(paths["folder"])):
        return number, name
    taken = max(found for found, _ in numbered(paths["folder"])) + 1
    renamed = f"{taken:03d}-{slug}"
    old, new = os.path.join(paths["folder"], name), os.path.join(paths["folder"], renamed)
    must(paths, "move the reservation", "mv", old, new)
    write_progress(paths, renamed)
    must(paths, "stage the reservation", "add", "--", new)
    message = f"{paths['project']} {taken:03d}: reserved (was {number:03d}, taken on the remote)"
    must(paths, "commit the reservation", "commit", "-q", "-m", message, "--", old, new)
    return taken, renamed


def publish(paths, number, name, slug):
    """Push the reservation; when the remote moved, pull, renumber if the number was taken, and push again."""
    error = ""
    for _ in range(ATTEMPTS):
        code, _, error = run_git(paths["specs"], "push", "-q")
        if code == 0:
            return number, name
        must(paths, "pull the specs repo after a refused push", "pull", "-q", "--no-rebase", "--no-edit")
        number, name = renumber(paths, number, name, slug)
    raise Failed(f"the push of {name} was refused {ATTEMPTS} times; the reservation is committed locally only: {error}")


def reserve(args):
    """Reserve the next spec number for a run: create its folder, commit it and push it where there is a remote."""
    if not SLUG.match(args.slug):
        print("error: the slug takes lowercase letters, digits and hyphens, for example csv-export", file=sys.stderr)
        return 2
    try:
        paths = resolve(args.repo, args.specs)
        number, name = claim(paths, args.slug)
        if run_git(paths["specs"], "rev-parse", "--git-dir")[0] == 0:
            commit(paths, name, f"{paths['project']} {number:03d}: reserved")
            if run_git(paths["specs"], "rev-parse", "--abbrev-ref", "@{u}")[0] == 0:
                number, name = publish(paths, number, name, args.slug)
    except (NotSet, Failed) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(f"spec number: {number:03d}")
    print(f"spec folder: {os.path.join(paths['folder'], name)}")
    print(f"branch: loop/{name}")
    return 0


def main(argv=None):
    """Run show, set or reserve; exit 0 when done, 2 when no specs repo is set or it could not be done."""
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
    res = commands.add_parser("reserve", help="take the next spec number for a run: create, commit and push its folder")
    res.add_argument("--slug", required=True, help="short name of the work: lowercase letters, digits and hyphens")
    res.add_argument("--specs", help="use this specs repo for this call instead of the saved one")
    res.set_defaults(run=reserve)
    for sub in (shw, sav, res):
        sub.add_argument("--repo", default=".", help="the production repo (default: current directory)")
    args = parser.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
