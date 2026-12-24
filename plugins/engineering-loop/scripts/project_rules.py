"""Find the rules a repository writes down that a program can check: project_rules.py show --repo DIR [--json]."""
import argparse
import json
import re
import sys

import project_rules_git
import project_rules_match
import project_rules_md

MAX_RULES = 100
MAX_PATHS = 200
MANIFESTS = ("package.json", "pyproject.toml", "Cargo.toml", "go.mod")
REQUIREMENTS = re.compile(r"requirements[\w.-]*\.txt")


def find(repo):
    """Return the rules as dicts (kind, file, line, sentence, names); none when the repository cannot be read.

    The sentence is rebuilt from what was understood: no word of the file is handed on.
    """
    patterns = project_rules_match.Patterns()
    try:
        commit = project_rules_git.Commit(repo)
        files, root, _ = project_rules_git.rule_files(commit, patterns.files)
        read = [(name, one) for name, text in files for one in project_rules_md.sentences(text)]
        return rules(patterns, commit, root, read)
    except project_rules_git.Unreadable:
        return []


def rules(patterns, commit, root, read):
    """Return the rules of the sentences read, less those a file contradicts or whose path the commit lacks."""
    matched = [(name, one, project_rules_match.match(patterns, one, commit.branch)) for name, one in read]
    notes = [(name, one, project_rules_match.note(patterns, one)) for name, one, hit in matched if hit is None]
    asked = {path for _, _, hit in matched if hit and hit[0] == "path" for path in hit[1]}
    asked |= {path for _, _, paths in notes for path in paths}
    held = commit.existing(sorted(asked)[:MAX_PATHS])
    wanted = {hit[0] for _, _, hit in matched if hit}
    against = project_rules_match.opposites(patterns, [one for _, one in read], wanted)
    found = []
    for name, one, hit in matched:
        if not hit:
            continue
        kind, names = hit
        if kind == "path":
            allowed = {path for other, paths in against if other == "path" for path in paths}
            names = [path for path in names if path in held and path != commit.branch and path not in allowed]
            if not names:
                continue
        elif any(other == kind for other, _ in against):
            continue
        if kind == "deps":
            names = sorted(entry for entry in root if entry in MANIFESTS or REQUIREMENTS.fullmatch(entry))
        found.append(rule(patterns, kind, name, one, names))
    for name, one, paths in notes:
        paths = [path for path in paths if path in held and path != commit.branch]
        if paths:
            found.append(rule(patterns, "note", name, one, paths))
    return sorted(found, key=lambda item: (item["file"], item["line"]))[:MAX_RULES]


def rule(patterns, kind, name, sentence, names):
    """Return one rule; a note is shown and never enforced."""
    says = kind
    if kind == "force" and names:
        says = "force_to"
    elif kind == "deps" and "python" in sentence.text.lower():
        says = "deps_python"
    words = patterns.says[says].replace("__NAMES__", ", ".join(names))
    return {"kind": kind, "file": name, "line": sentence.line, "sentence": words, "names": list(names),
            "note_only": kind == "note"}


def main(argv=None):
    """Print the rules of a repository."""
    from loop_md import console_replace  # only the command line prints

    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    show = commands.add_parser("show", help="list the rules found in the committed rule files")
    show.add_argument("--repo", default=".", help="the repository to read")
    show.add_argument("--json", action="store_true", help="print the rules as JSON")
    args = parser.parse_args(argv)
    found = find(args.repo)
    if args.json:
        print(json.dumps(found, indent=1))
        return 0
    for item in found:
        names = f" [{', '.join(item['names'])}]" if item["names"] else ""
        only = " (note only)" if item["note_only"] else f": {item['sentence']}"
        print(f"{item['file']}:{item['line']} {item['kind']}{names}{only}")
    if not found:
        print("no rule found")
    return 0


if __name__ == "__main__":
    sys.exit(main())
