"""Gate differential harness fixture: a known production repo like the gate tests build, clean or dirty."""
import json
import os
import subprocess
import sys

SPEC = """# Spec 001: Export

## Requirements
| ID | Requirement | How it is tested |
|---|---|---|
| R1 | Export works | tests/test_export.py |
"""
FAKE_GH = """#!{python}
import sys
sys.exit(1)
"""
GIT = "git"
ID = ["-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false"]


def git(repo, *args):
    """Run the real git (outside the harness namespace only) and return its output."""
    return subprocess.run([GIT, "-C", repo, *ID, *args], check=True, capture_output=True, text=True).stdout.strip()


def write(root, name, text):
    """Write a file under root."""
    path = os.path.join(root, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def build(root, dirty):
    """Build prod (on loop/001-export, a project branch, main as default, origin o/<name>) and its specs repo."""
    root = os.path.realpath(root)
    prod, specs, home, tools = (os.path.join(root, name) for name in ("prod", "specs", "home", "tools"))
    for folder in (prod, specs, home, tools):
        os.makedirs(folder)
    git(prod, "init", "-q", "-b", "main")
    write(prod, "README.md", "start\n")
    git(prod, "add", "-A")
    git(prod, "commit", "-q", "-m", "start")
    git(prod, "branch", "project/demo")
    git(prod, "checkout", "-q", "-b", "loop/001-export")
    git(specs, "init", "-q", "-b", "main")
    write(specs, "README.md", "specs\n")
    spec = os.path.join(specs, "prod", "001-export")
    write(spec, "spec.md", SPEC)
    write(spec, "plan.md", "# Plan 001: Export\n")
    git(specs, "add", "-A")
    git(specs, "commit", "-q", "-m", "001 spec and plan")
    write(prod, "tests/test_export.py", "assert export() == 1\n")
    git(prod, "add", "-A")
    git(prod, "commit", "-q", "-m", "[001] T01 tests: export")
    write(prod, "src/export.py", "def export(): return 1\n")
    git(prod, "add", "-A")
    git(prod, "commit", "-q", "-m", "[001] T01: export")
    git(prod, "remote", "add", "origin", "https://github.com/o/prod.git")
    if dirty:
        write(prod, "src/export.py", "def export(): return 2\n")
        git(prod, "add", "src/export.py")
        os.remove(os.path.join(spec, "spec.md"))
    gh = os.path.join(tools, "gh")
    with open(gh, "w", encoding="utf-8") as handle:
        handle.write(FAKE_GH.replace("{python}", sys.executable))
    os.chmod(gh, 0o755)
    env = {"ENGINEERING_LOOP_SPECS": specs, "ENGINEERING_LOOP_HOME": home, "CLAUDE_PROJECT_DIR": prod,
           "PATH": tools + os.pathsep + os.environ["PATH"]}
    info = {"root": root, "prod": prod, "specs": specs, "env": env, "dirty": dirty,
            "remotes": git(prod, "remote").split(), "branch": "loop/001-export", "default": "main"}
    with open(os.path.join(root, "fixture.json"), "w", encoding="utf-8") as handle:
        json.dump(info, handle, indent=1)
    return info



def build_layout2(root, dirty, work=False):
    """Build the same repo as build() with its specs repo in layout 2 (a project split holding the feature 001-export),
    and with work, the session's own checkout of it under the loop home's work folder, as the driver makes one: a
    clone with the same origin address, on the feature's branch, as the project dir the session is judged by."""
    info = build(root, False)
    prod, specs = info["prod"], info["specs"]
    project = os.path.join(specs, "prod")
    git(specs, "rm", "-rq", "prod/001-export")
    for name, text in ((".layout", "specs-layout: 2\n"), (".production-key", "github.com/o/prod\n"),
                       ("release-1/split.md", "kind: project\n"), ("release-1/status.json", "{}\n"),
                       ("release-1/001-export/feature.md", "# Feature\n"), ("release-1/001-export/spec.md", SPEC),
                       ("release-1/001-export/plan.md", "# Plan 001: Export\n")):
        write(project, name, text)
    git(specs, "add", "-A")
    git(specs, "commit", "-q", "-m", "layout 2")
    if work:
        folder = os.path.join(info["root"], "home", "work", "prod", "001-export")
        os.makedirs(os.path.dirname(folder))
        git(prod, "clone", "-q", "--no-hardlinks", prod, folder)
        git(folder, "remote", "set-url", "origin", "https://github.com/o/prod.git")
        git(folder, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")  # the origin's default
        git(folder, "checkout", "-q", "loop/001-export")
        place = os.path.realpath(folder)
        info = {**info, "prod": place, "env": {**info["env"], "CLAUDE_PROJECT_DIR": place},
                "remotes": git(folder, "remote").split()}
    if dirty:
        where = info["prod"]
        write(where, "src/export.py", "def export(): return 2\n")
        git(where, "add", "src/export.py")
        os.remove(os.path.join(project, "release-1", "001-export", "spec.md"))
    return info
