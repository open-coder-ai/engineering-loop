"""EXPERIMENTAL: import a Spec Kit, OpenSpec or BMAD spec as a draft project folder for a person to review."""
import argparse
import contextlib
import os
import sys
import tempfile

import check_backlog
import loop_paths
from import_spec_bmad import import_bmad
from import_spec_common import slug  # noqa: F401  (the project branch name; the tests read it here)
from import_spec_openspec import import_openspec
from import_spec_speckit import import_speckit
from import_spec_write import closing_questions, render, trace
from loop_md import console_replace, stop

FORMATS = ("speckit", "openspec", "bmad")
EXPERIMENTAL = ("import_spec is EXPERIMENTAL: its output is a draft a person must review and approve, and its parsers "
                "follow each tool's documented layout as read on 2026-11-26 and may lag those tools.")


def detect(source):
    """Return the format a source looks like: a Spec Kit folder, an OpenSpec change folder, else BMAD."""
    if os.path.isdir(source):
        if os.path.isfile(os.path.join(source, "spec.md")):
            return "speckit"
        if os.path.isfile(os.path.join(source, "proposal.md")):
            return "openspec"
    return "bmad"


def refuse_unsafe(out):
    """Stop when the folder already holds an approval or one of the six files: an approved folder is never rewritten."""
    for where in (out, os.path.join(out, "project")):
        if os.path.exists(os.path.join(where, check_backlog.APPROVAL)):
            stop(f"{out} already holds {check_backlog.APPROVAL}: an approved project folder is never written over")
    held = [name for name in check_backlog.FILES if os.path.exists(os.path.join(out, name))]
    if held:
        stop(f"{out} already holds {', '.join(held)}: import into an empty folder, or review and merge by hand")


def write_whole(out, files):
    """Write the six files into a staging folder beside out, then move them in: all of them or none."""
    parent = os.path.dirname(os.path.abspath(out))
    os.makedirs(parent, exist_ok=True)
    stage, moved = tempfile.mkdtemp(dir=parent, prefix=".import-spec-"), []
    try:
        for name in check_backlog.FILES:
            with open(os.path.join(stage, name), "w", encoding="utf-8", newline="\n") as handle:
                handle.write(files[name])
        if not os.path.exists(out):
            os.chmod(stage, 0o755)
            os.replace(stage, out)
            return
        for name in check_backlog.FILES:
            os.replace(os.path.join(stage, name), os.path.join(out, name))
            moved.append(name)
    except BaseException:
        for name in moved:  # refuse_unsafe saw none of the six in out, so taking them back restores it
            with contextlib.suppress(OSError):
                os.remove(os.path.join(out, name))
        raise
    finally:
        loop_paths.rmtree(stage, ignore_errors=True)


def run(source, out, kind, architecture):
    """Import the source into the folder; return the exit code."""
    if not os.path.exists(source):
        stop(f"{source} does not exist")
    kind = kind or detect(source)
    needed = {"speckit": "spec.md", "openspec": "proposal.md"}.get(kind)
    if needed and not os.path.isfile(os.path.join(source, needed)):
        stop(f"{source} is not a {kind} folder: {needed} is missing")
    refuse_unsafe(out)
    draft = {"speckit": lambda: import_speckit(source), "openspec": lambda: import_openspec(source),
             "bmad": lambda: import_bmad(source, architecture)}[kind]()
    trace(draft)
    closing_questions(draft)
    files = render(draft)
    write_whole(out, files)
    print(f"import_spec: ok ({kind}: {len(draft.items)} item(s), {len(draft.goals)} goal(s), "
          f"{len(draft.questions)} open question(s)) written to {out}")
    print("Nothing is approved: read the folder, answer the open questions at the end of brief.md, fill in "
          "preflight.md, then run check_backlog.py check and approve it yourself.")
    return 0


def main():
    """Parse the command line and run the import."""
    console_replace()
    parser = argparse.ArgumentParser(description=EXPERIMENTAL)
    parser.add_argument("source", help="a Spec Kit feature folder, an OpenSpec change folder, or a BMAD PRD")
    parser.add_argument("--out", required=True, help="the empty folder to write the six project files into")
    parser.add_argument("--format", choices=FORMATS, help="the source's tool, when it cannot be told from the files")
    parser.add_argument("--architecture", help="a BMAD architecture file, when it is not beside the PRD")
    args = parser.parse_args()
    print(EXPERIMENTAL)
    return run(args.source, args.out, args.format, args.architecture)


if __name__ == "__main__":
    sys.exit(main())
