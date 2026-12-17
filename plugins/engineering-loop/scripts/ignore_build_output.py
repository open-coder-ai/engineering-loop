"""Add the language's build-output lines to a repo's .gitignore when they are missing; never rewrite a line there."""
import argparse
import fnmatch
import json
import os
import re
import sys

from loop_md import console_replace

TABLE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ignore_build_output.json")
SKIP = {"node_modules", "__pycache__"}
DEPTH = 2  # folders below the repo root that are looked through for a language's marker files


def load_table():
    """Return {language: {"markers": [...], "patterns": [...]}} from the data file."""
    with open(TABLE, encoding="utf-8") as handle:
        return json.load(handle)["languages"]


def detect(repo, table):
    """Return the languages whose marker files are in the repo, to DEPTH folders down, hidden folders skipped."""
    found = []
    names = []
    for folder, dirs, files in os.walk(repo):
        dirs[:] = sorted(name for name in dirs if not name.startswith(".") and name not in SKIP)
        if os.path.relpath(folder, repo).count(os.sep) >= DEPTH:
            dirs[:] = []
        names.extend(files)
    for language, entry in table.items():
        if any(fnmatch.fnmatchcase(name, marker) for name in names for marker in entry["markers"]):
            found.append(language)
    return found


def same_line(line):
    """Return a .gitignore line as the entry it names, so `**/x`, `x` and `x/` count as one; `/x` is the root's only."""
    return re.sub(r"^(?:\*\*/)+", "", line.strip()).rstrip("/")


def missing(text, patterns):
    """Return the patterns no line of the .gitignore text already names, in order."""
    held = {same_line(line) for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")}
    return [pattern for pattern in patterns if same_line(pattern) not in held]


def add(repo, languages, table):
    """Append the missing patterns of the languages to repo/.gitignore; return the lines added."""
    path = os.path.join(repo, ".gitignore")
    try:
        with open(path, "rb") as handle:
            raw = handle.read()
    except FileNotFoundError:
        raw = b""
    patterns = [pattern for language in languages for pattern in table[language]["patterns"]]
    wanted = missing(raw.decode("utf-8", "replace"), dict.fromkeys(patterns))
    if not wanted:
        return []
    eol = b"\r\n" if b"\r\n" in raw else b"\n"
    lead = b"" if not raw or raw.endswith(b"\n") else eol
    with open(path, "ab") as handle:  # appended to: the lines already there are never rewritten
        handle.write(lead + b"".join(line.encode("utf-8") + eol for line in wanted))
    return wanted


def main(argv=None):
    """Run the command; print what was added or "nothing to add"; return 0."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".", help="the production repo's folder")
    parser.add_argument("--language", action="append", default=[], help="a language as the data file names it")
    args = parser.parse_args(argv)
    table = load_table()
    unknown = [name for name in args.language if name not in table]
    if unknown:
        print(f"unknown language: {', '.join(unknown)} (known: {', '.join(sorted(table))})", file=sys.stderr)
        return 2
    added = add(args.repo, args.language or detect(args.repo, table), table)
    print("added to .gitignore: " + ", ".join(added) if added else "nothing to add")
    return 0


if __name__ == "__main__":
    sys.exit(main())
