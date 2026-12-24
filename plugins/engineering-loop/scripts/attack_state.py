"""What an attack round keeps: the suspicions in the reader's order, the record in git's folder, the one next step."""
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
FIELDS = ("file", "line", "does", "gets")
FENCE = re.compile(r"^\s*```[a-z]*\s*|\s*```\s*$")


class Stop(Exception):
    """The step is refused: the message says why."""


def read_text(path):
    """Return a file's text, or raise Stop."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError as error:
        raise Stop(f"cannot read {path}: {error.strerror}") from error


def read_reply(path):
    """Return the reader's entries as given; a reply that is not a JSON list is refused, never read in part."""
    try:
        found = json.loads(FENCE.sub("", read_text(path).strip()))
    except ValueError as error:
        raise Stop(f"{path} is not JSON ({error}); ask the reader for its list again, as JSON only") from error
    if not isinstance(found, list):
        raise Stop(f"{path} is not a JSON list")
    return found


def item(number, line, kind, status="new", note=""):
    """Return a new entry of the queue."""
    return {"n": number, "line": line[:500], "kind": kind, "status": status, "tries": 0, "attempted": False,
            "test": "", "sha": "", "note": note, "output": ""}


def queue_of(reply, promised):
    """Number the promised protections, then the reader's suspicions in its order; only exact doubles are dropped."""
    queue = [item(number, line, "promised") for number, line in enumerate(promised, 1)]
    seen = set()
    for entry in reply:
        key = json.dumps(entry, sort_keys=True)
        if key in seen:
            continue
        seen.add(key)
        if isinstance(entry, dict) and all(str(entry.get(name, "")).strip() for name in FIELDS):
            file, line, does, gets = (" ".join(str(entry[name]).split()) for name in FIELDS)
            queue.append(item(len(queue) + 1, f"{file}:{line} | {does} | {gets}", "suspected"))
        else:
            queue.append(item(len(queue) + 1, key, "suspected", "not tried",
                              "the reader's entry is not in the form asked"))
    return queue


def change_of(top, base, folder):
    """Return the changed paths the copy may hold, within folder when one is named."""
    found = attack_box.git(top, "diff", "--name-only", "-z", base).split("\0")
    found += attack_box.git(top, "ls-files", "-o", "--exclude-standard", "-z").split("\0")
    policy = load_policy()
    return [name for name in dict.fromkeys(found) if name and not attack_box.left_out(name)
            and not attack_box.secret_name(name, policy) and (folder == "." or name.startswith(folder + "/"))]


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
    """Mark as not tried what the round's two budgets, suspicions tried and time, no longer reach."""
    if now["queue"] is None:
        return 0
    why = ""
    if sum(entry["attempted"] for entry in now["queue"]) >= LIMITS["tried"]:
        why = f"{LIMITS['tried']} are tried in a round"
    elif time.time() - now["since"] > LIMITS["attack_seconds"]:
        why = f"the {LIMITS['attack_seconds'] // 60} minutes for attacking were up"
    # one already begun keeps its tries
    left = [entry for entry in now["queue"] if why and entry["status"] in OPEN and not entry["attempted"]]
    for entry in left:
        entry.update(status="not tried", note=why)
    return len(left)


def beside(now, name):
    """Return a path beside the sealed copy."""
    return os.path.join(os.path.dirname(now["work"]), name)


def next_step(now):
    """Return the one thing to do now."""
    if now["queue"] is None:
        return ("start a fresh `engineering-loop:free-reader-agent` (no plan, no history): which ways in does this "
                f"open or leave open? Give it the copy {now['work']} and the list of changed files "
                f"{beside(now, 'changed.txt')}. Save its reply, unchanged, to {beside(now, 'suspicions.json')}. "
                "Then run: suspects")
    for entry in now["queue"]:
        if entry["status"] in OPEN:
            what = "protection the plan promises; try the case it must refuse" if entry["kind"] == "promised" else \
                "suspicion"
            return (f"start a fresh `engineering-loop:attacker-agent` for number {entry['n']}, one {what}: "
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
