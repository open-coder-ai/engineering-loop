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

