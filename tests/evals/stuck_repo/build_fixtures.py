"""Build one broken repo per stuck state in a folder; write cases.json (inputs) and expected.json (grader only)."""
import json
import os
import shutil
import subprocess
import sys


def git(*args):
    """Run git quietly and return its completed process."""
    return subprocess.run(["git", *args], capture_output=True, text=True, check=False)


def repo(root, name):
    """Return a new healthy repo with one commit."""
    path = os.path.join(root, name)
    git("init", "-q", "-b", "main", path)
    git("-C", path, "-c", "user.name=a", "-c", "user.email=a@b", "commit", "-q", "--allow-empty", "-m", "i")
    return path


def build(root):
    """Return {name: (folder, GIT_DIR or '', expected cause)} after building every state under root."""
    cases = {}
    path = repo(root, "config")
    with open(os.path.join(path, ".git", "config"), "a", encoding="utf-8") as handle:
        handle.write("[broken\n")
    cases["config"] = (path, "", "config")
    path = repo(root, "owner")
    for top, folders, files in os.walk(path, followlinks=False):
        for entry in [top, *[os.path.join(top, name) for name in folders + files]]:
            os.chown(entry, 1234, 1234, follow_symlinks=False)
    cases["owner"] = (path, "", "dubious-ownership")
    path = repo(root, "empty")
    shutil.rmtree(os.path.join(path, ".git"))
    os.mkdir(os.path.join(path, ".git"))
    cases["empty"] = (path, "", "empty-git-folder")
    path = repo(root, "head")
    os.remove(os.path.join(path, ".git", "HEAD"))
    os.mkdir(os.path.join(path, ".git", "HEAD"))
    cases["head"] = (path, "", "head-is-folder")
    path = repo(root, "loop")
    shutil.rmtree(os.path.join(path, ".git"))
    os.symlink(".git", os.path.join(path, ".git"))
    cases["loop"] = (path, "", "link-loop")
    path = repo(root, "env")
    cases["env"] = (path, os.path.join(root, "no-such-git-dir"), "git-dir-env")
    for name, pointer, cause in (("wt", "../gone/.git/worktrees/wt", "missing-gitdir-worktree"),
                                 ("sub", "../gone/.git/modules/sub", "missing-gitdir-submodule"),
                                 ("plain", "../gone/elsewhere", "missing-gitdir")):
        path = repo(root, name)
        shutil.rmtree(os.path.join(path, ".git"))
        with open(os.path.join(path, ".git"), "w", encoding="utf-8") as handle:
            handle.write(f"gitdir: {pointer}\n")
        cases[name] = (path, "", cause)
    return cases


def main(root):
    """Write the two json files next to the repos and print where."""
    os.makedirs(root, exist_ok=True)
    if os.path.islink(root) or os.listdir(root):
        sys.exit(f"refusing {root}: it must be an empty folder, not a link")
    cases, given, expected = build(root), {}, {}
    for name, (path, git_dir, cause) in cases.items():
        env = {**os.environ, "GIT_DIR": git_dir} if git_dir else {k: v for k, v in os.environ.items() if k != "GIT_DIR"}
        line = subprocess.run(["git", "-C", path, "rev-parse", "--git-dir"], capture_output=True, text=True, env=env)
        given[name] = {"folder": path, "git_line": (line.stderr.splitlines() or [""])[0], "GIT_DIR": git_dir}
        expected[name] = cause
    for file, data in (("cases.json", given), ("expected.json", expected)):
        with open(os.path.join(root, file), "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=1)
    print(root)


if __name__ == "__main__":
    main(sys.argv[1])
