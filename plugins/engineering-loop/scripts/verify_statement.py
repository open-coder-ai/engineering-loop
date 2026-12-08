"""Write verify.md as an unsigned in-toto Statement beside it; it decides nothing, verify.md stays the record."""
import argparse
import hashlib
import json
import os
import stat
import sys

import verify_record
from loop_md import MAX_BYTES, console_replace, read_bounded, write_atomic

STATEMENT_TYPE = "https://in-toto.io/Statement/v1"
PREDICATE_TYPE = "https://github.com/open-coder-ai/engineering-loop/blob/main/predicates/verify-record/v0.1.md"
NOTICE = ("Unsigned in-toto Statement, derived from verify.md by verify_statement.py. Nothing authenticates it: "
          "anyone who can write to the specs repo can edit it. It is not a signed attestation and is not evidence on "
          "its own; re-derive it from verify.md and compare.")
TARGET = "verify.statement.json"
INPUTS = ("spec.md", "verify.md", "tests-lock.json")
BYTES_FORM = "bytes"  # a record stamped before the text mark: its hashes name the files' bytes
PLUGIN_JSON = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".claude-plugin",
                           "plugin.json")
RESULT_KEYS = {"pass": "pass", "fail": "fail", "cannot tell": "cannotTell"}


class CannotWrite(Exception):
    """An input could not be read or the target is unsafe, so no Statement is written; exit 2."""


def read_needed(path):
    """Return a needed file's bytes: a regular file, no link, at most 2 MB, read non-blocking; else CannotWrite."""
    name = os.path.basename(path)
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as error:
        raise CannotWrite(f"cannot read {name}: {error.strerror}") from error
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise CannotWrite(f"cannot check {name}: it is not a regular file")
        data = read_bounded(descriptor)
    except OSError as error:
        raise CannotWrite(f"cannot read {name}: {error.strerror}") from error
    finally:
        os.close(descriptor)
    if data is None or len(data) > MAX_BYTES:
        raise CannotWrite(f"cannot check {name}: it is over {MAX_BYTES // 1024 // 1024} MB or gave no data in time")
    return data


def plugin_version():
    """Return the version plugin.json names; CannotWrite when it cannot be read."""
    try:
        version = json.loads(read_needed(PLUGIN_JSON).decode("utf-8"))["version"]
    except (ValueError, KeyError, TypeError) as error:
        raise CannotWrite("cannot read the plugin version from plugin.json") from error
    if not isinstance(version, str):
        raise CannotWrite("cannot read the plugin version from plugin.json")
    return version


def check_inputs(spec_dir):
    """Refuse (CannotWrite) a link, a non-regular file or a file over 2 MB among the inputs; an absent one passes."""
    for name in INPUTS:
        try:
            verify_record.refuse_unsafe(os.path.join(spec_dir, name))
        except verify_record.CannotJudge as error:
            raise CannotWrite(f"cannot check: {error}") from error


def check_target(spec_dir):
    """Refuse (CannotWrite) a symbolic link or anything but a regular file where the Statement is written."""
    path = os.path.join(spec_dir, TARGET)
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return path
    except OSError as error:
        raise CannotWrite(f"cannot write {TARGET}: {error.strerror}") from error
    if stat.S_ISLNK(info.st_mode):
        raise CannotWrite(f"cannot write {TARGET}: it is a symbolic link")
    if not stat.S_ISREG(info.st_mode):
        raise CannotWrite(f"cannot write {TARGET}: it is not a regular file")
    return path


def findings(spec_dir, repo):
    """Return why no Statement may be written: the record's form, then its staleness; nothing when it stands."""
    verify_record.head(repo)
    return verify_record.problems(spec_dir, repo) or verify_record.stale(spec_dir, repo)


def statement(spec_dir):
    """Return the Statement for a record that stands, as a dict; a pure function of the files and the version."""
    raw = read_needed(os.path.join(spec_dir, "verify.md"))
    text = raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")  # read as verify_record reads it
    commit, spec_hash, lock = verify_record.header(text)
    counts = {"requirements": 0, "pass": 0, "fail": 0, "cannotTell": 0}
    requirements = []
    for cells in verify_record.rows(text):
        result = " ".join(cells[5].split()).lower()
        counts["requirements"] += 1
        counts[RESULT_KEYS[result]] += 1
        requirements.append({"id": cells[0], "result": result, "tests": " ".join(cells[2].split())})
    hashed = verify_record.TEXT_FORM.split(":", 1)[1].strip() if verify_record.text_form(text) else BYTES_FORM
    return {
        "_type": STATEMENT_TYPE,
        "subject": [{"name": "_", "digest": {"gitCommit": commit}}],
        "predicateType": PREDICATE_TYPE,
        "predicate": {
            "unsigned": True,
            "notice": NOTICE,
            "record": {"file": "verify.md", "sha256": hashlib.sha256(raw).hexdigest()},
            "stamp": {"specText": spec_hash, "testsLockText": lock, "hashed": hashed},
            "recordCheck": "ok",
            "counts": counts,
            "requirements": requirements,
            "producer": {"script": os.path.basename(__file__), "pluginVersion": plugin_version()},
        },
    }


def render(document):
    """Return the Statement as its file text: keys sorted, two-space indent, ASCII, LF, one trailing newline."""
    return json.dumps(document, sort_keys=True, indent=2, ensure_ascii=True) + "\n"


def main(argv=None):
    """Run write or show; exit 0 when the Statement was made, 1 when the record does not stand, 2 when not checkable."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    wrt = commands.add_parser("write", help=f"write [spec-folder]/{TARGET} when verify.md stands")
    shw = commands.add_parser("show", help="print the Statement without writing it")
    for sub in (wrt, shw):
        sub.add_argument("spec_dir", help="the spec folder in the specs repo")
        sub.add_argument("--repo", default=".", help="the production repo (default: current directory)")
    args = parser.parse_args(argv)
    try:
        if args.command == "write":
            check_target(args.spec_dir)
        check_inputs(args.spec_dir)
        found = findings(args.spec_dir, args.repo)
        if not found:
            text = render(statement(args.spec_dir))
    except (CannotWrite, verify_record.CannotCheck, UnicodeDecodeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    if found:
        print(f"verify statement: NOT WRITTEN ({len(found)} finding(s) in the record)")
        for finding in found:
            print(f"- {finding}")
        return 1
    if args.command == "show":
        sys.stdout.write(text)
        return 0
    try:
        write_atomic(check_target(args.spec_dir), text)
    except (CannotWrite, OSError) as error:
        print(f"error: cannot write {TARGET}: {error}", file=sys.stderr)
        return 2
    print(f"verify statement: wrote {TARGET} (unsigned; verify.md stays the record)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
