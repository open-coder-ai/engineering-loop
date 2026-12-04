"""Write plugins/engineering-loop/scripts/gate_project_options.json from git's `git <command> --help-all`, hidden
options too.

Run it in a git repo with the git the tables should follow (git 2.43 for the committed file):
python3 tools/gate_project_options.py > plugins/engineering-loop/scripts/gate_project_options.json
"""
import json
import re
import subprocess
import sys

COMMANDS = ("branch", "checkout", "switch", "push", "fetch", "pull", "merge", "rebase", "reset", "update-ref",
            "symbolic-ref", "cherry-pick", "revert", "am", "commit", "replace", "worktree add", "remote add",
            "remote update", "remote prune", "remote rename", "stash branch")
COMMENT = ("Generated from git {version} `git <command> --help-all` by tools/gate_project_options.py: the options "
           "of each git command that writes a ref.")
LINE = re.compile(r"^\s{2,}(?:-(?P<s>[\w#]),\s+)?(?:--(?P<neg>\[no-\])?(?P<l>[\w-]+))?"
                  r"(?P<v>\[=[^\]]*\]|=<[^>]*>| <[^>]*>|\[<[^>]*>\])?(?:\s|$)")
SHORT = re.compile(r"^\s{2,}-(?P<s>[\w#])(?P<v> <[^>]*>|\[<[^>]*>\])?(?:\s|$)")


def table(command):
    """Return {"short": {letter: [name, kind]}, "long": {name: kind}} of one command; kind "", "=" or "?"."""
    done = subprocess.run(["git", *command.split(), "--help-all"], capture_output=True, text=True, check=False)
    long, short = {}, {}
    for raw in (done.stdout + "\n" + done.stderr).splitlines():
        if not raw.startswith("    "):
            continue
        found = LINE.match(raw)
        if found and (found.group("l") or found.group("s")):
            value = found.group("v") or ""
            kind = "?" if value.startswith("[") else "=" if value else ""
            name = found.group("l")
            if name:
                long[name] = kind
                if found.group("neg"):
                    long["no-" + name] = ""
            if found.group("s"):
                short[found.group("s")] = [name or found.group("s"), kind]
            continue
        found = SHORT.match(raw)
        if found:
            value = found.group("v") or ""
            short[found.group("s")] = [found.group("s"), "=" if value.startswith(" ") else "?" if value else ""]
    return {"short": short, "long": long}


def main():
    """Print the tables as JSON."""
    version = subprocess.run(["git", "--version"], capture_output=True, text=True, check=True).stdout.split()[-1]
    data = {"comment": COMMENT.format(version=version), "git": version,
            "commands": {command: table(command) for command in COMMANDS}}
    sys.stdout.write(json.dumps(data, indent=1, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
