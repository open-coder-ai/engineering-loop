"""What an attack round keeps: the suspicions in their order, the record in git's folder, and the one next step."""
import json
import os
import re
import time

import attack_box
import attack_proof
from verify_box_scan import load_policy

LIMITS = attack_proof.LIMITS
RECORD = "engineering-loop-harden"
OPEN = ("new", "unclear")
MARKER = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
LOOKS_LIKE = re.compile(r"\||[\w./-]+\.\w+:\d+")


class Stop(Exception):
    """The step is refused: the message says why."""


def read_lines(path):
    """Return the reply's lines as (suspicions, lines not read), list markers off; "none" alone is neither."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            lines = [MARKER.sub("", line).strip() for line in handle]
    except OSError as error:
        raise Stop(f"cannot read {path}: {error.strerror}") from error
    lines = [line for line in lines if line and line.lower().rstrip(".") != "none" and not line.startswith("```")]
    taken = [line for line in lines if LOOKS_LIKE.search(line)]
    return taken, [line for line in lines if line not in taken]


def change_of(top, base, folder):
    """Return (changed paths, the diff of those the copy may hold), within folder when one is named."""
    found = attack_box.git(top, "diff", "--name-only", "-z", base).split("\0")
    found += attack_box.git(top, "ls-files", "-o", "--exclude-standard", "-z").split("\0")
    policy = load_policy()
    names = [name for name in dict.fromkeys(found) if name and not attack_box.left_out(name)
             and not attack_box.secret_name(name, policy) and (folder == "." or name.startswith(folder + "/"))]
    return names, attack_box.git(top, "--literal-pathspecs", "diff", base, "--", *names) if names else ""


def item(number, line, kind):
    """Return a new entry of the queue."""
    return {"n": number, "line": line[:500], "kind": kind, "status": "new", "tries": 0, "test": "", "sha": "",
            "note": "", "output": ""}


def record_folder(top):
    """Return the folder of this project's record, inside git's own folder."""
    found = attack_box.git(top, "rev-parse", "--git-common-dir").strip()
    return os.path.join(os.path.realpath(os.path.join(top, found)), RECORD)


def load(top):
    """Return the record: the keys of finished rounds and the round now open."""
    try:
        with open(os.path.join(record_folder(top), "record.json"), encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return {"done": [], "round": None}
    except ValueError as error:
        raise Stop("the record is not readable; a person decides what to do with it") from error


def save(top, record):
    """Write the record."""
    folder = record_folder(top)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "record.json"), "w", encoding="utf-8") as handle:
        json.dump(record, handle, indent=1)


def expire(now):
    """Mark what the time budget no longer reaches as not tried; return how many."""
    if now["queue"] is None or time.time() - now["since"] <= LIMITS["attack_seconds"]:
        return 0
    left = [entry for entry in now["queue"] if entry["status"] in OPEN]
    for entry in left:
        entry.update(status="not tried", note=f"the {LIMITS['attack_seconds'] // 60} minutes for attacking were up")
    return len(left)


def reply_file(now):
    """Return where the reader's reply is saved."""
    return os.path.join(os.path.dirname(now["work"]), "suspicions.txt")


def next_step(now):
    """Return the one thing to do now."""
    if now["queue"] is None:
        return (f"start a fresh `engineering-loop:free-reader-agent`: find security faults in this change. Give it "
                f"the change {os.path.join(os.path.dirname(now['work']), 'change.diff')} and the copy {now['work']} "
                f"(changed files: {', '.join(now['files'][:40]) or 'none'}). Save its reply, unchanged, to "
                f"{reply_file(now)}. Then run: suspects")
    for entry in now["queue"]:
        if entry["status"] in OPEN:
            what = "a protection the plan promises; try the case it must refuse" if entry["kind"] == "promised" else \
                "a suspicion"
            return (f"start a fresh `engineering-loop:attacker-agent` for number {entry['n']}, {what}: "
                    f"{entry['line']!r}. Give it the copy {now['work']}. Then run: record {entry['n']} "
                    "[the test file's path inside the copy]")
    broken = [entry for entry in now["queue"] if entry["status"] == "proven"]
    if broken and now["rounds"] < LIMITS["rounds"]:
        rows = "; ".join(f"number {entry['n']} {entry['line']!r}, test {entry['test']}" for entry in broken)
        return ("start a fresh `engineering-loop:implementer-agent`, give it only: close these holes: "
                f"{rows}. It changes product code, never a test. Then run: prove")
    return "run: finish"


def say(now, *lines):
    """Print what happened and the one next step."""
    for line in lines:
        print(line)
    print(f"Next: {next_step(now)}")
