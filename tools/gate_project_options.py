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
            "remote update", "remote prune", "remote rename", "stash branch", "init")
COMMENT = ("Generated from git {version} `git <command> --help-all` by tools/gate_project_options.py: the options "
           "of each git command that writes a ref.")
# An option line: four spaces, then -x, --[no-]name, -x alone or --[no-]name alone; what follows the name says
# whether it takes a value: [ an optional one (attached), = or a space and <, (, [( or ... a required one (git
# writes ... for an option that names no value, as am --resolvemsg), else none.
OPTION = re.compile(r"^ {4}(?:-(?P<s>[\w#])(?:, (?=--)|(?!\S)))?(?:--(?P<neg>\[no-\])?(?P<l>[\w-]+))?")
REQUIRED = re.compile(r"^(?:=| [<(]| \[\(| \.\.\.(?: |$))")


def kind_of(rest):
    """Return "" (no value), "=" (a value, attached or the next word) or "?" (a value only attached), from the text
    that follows an option's name in a help line."""
    if rest.startswith("["):
        return "?"
    return "=" if REQUIRED.match(rest) else ""


def options(text):
    """Yield (short letter or None, long name or None, negatable, kind) for each option line of a help text."""
    for raw in text.splitlines():
        found = OPTION.match(raw)
        if found and (found.group("s") or found.group("l")):
            yield found.group("s"), found.group("l"), bool(found.group("neg")), kind_of(raw[found.end():])


def help_text(command):
    """Return git's --help-all text of a command (git prints it on stdout or stderr)."""
    done = subprocess.run(["git", *command.split(), "--help-all"], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", check=False)
    return done.stdout + "\n" + done.stderr


def table(command):
    """Return {"short": {letter: [name, kind]}, "long": {name: kind}} of one command; kind "", "=" or "?"."""
    long, short = {}, {}
    for letter, name, negatable, kind in options(help_text(command)):
        if name:
            long[name] = kind
            if negatable:
                long["no-" + name] = ""
        if letter:
            short[letter] = [name or letter, kind]
    return {"short": short, "long": long}


def main():
    """Print the tables as JSON."""
    version = subprocess.run(["git", "--version"], capture_output=True, text=True, encoding="utf-8",
                             errors="replace", check=True).stdout.split()[-1]
    data = {"comment": COMMENT.format(version=version), "git": version,
            "commands": {command: table(command) for command in COMMANDS}}
    sys.stdout.write(json.dumps(data, indent=1, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()

# measurement only: a one-line change to a mapped file (CI2 draft tier timing)
