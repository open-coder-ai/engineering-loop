"""Names every project_run helper shares: the two stop errors, the time and file reads, the layout test."""
import hashlib
import os
import re

import loop_paths
import project_trust


FULL = re.compile(r"^[0-9a-f]{40}$")


class Refused(Exception):
    """The driver could not run or could not tell: exit 2."""


class Stopped(Exception):
    """A stop condition holds: exit 1, with what is needed."""

    def __init__(self, reason, needs, person=False, item=None):
        """Keep the reason and what is needed; `person` marks a stop only a person lifts (approval park, brake)."""
        super().__init__(reason)
        self.reason, self.needs, self.person, self.item = reason, needs, person, item


class NotNow(Refused):
    """A step the project is not ready for: refused, and the project is not marked stopped."""


class StateChanged(Stopped):
    """status.json, status.md or the project tests lock differs from what the driver last wrote."""


def now():
    """Return the time as RFC 3339 UTC, to the second."""
    return loop_paths.utc_now()


def read(path):
    """Return a file's text, or None when it cannot be read."""
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return None


def sha256(path):
    """Return the SHA-256 of a file, or None when it cannot be read."""
    try:
        with open(path, "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()
    except OSError:
        return None


def sha256_lf(path):
    """Return the SHA-256 of a file with CRLF line ends read as LF (a Windows editor's save), None when unreadable."""
    try:
        with open(path, "rb") as handle:
            return hashlib.sha256(handle.read().replace(b"\r\n", b"\n")).hexdigest()
    except OSError:
        return None


def layout2(ctx):
    """Say whether the context is of a layout-2 split."""
    return ctx.get("layout") == 2


def spec_dir(ctx, name):
    """Return the folder of an item's spec: a layout-1 spec folder of the project, a layout-2 feature of the split."""
    return os.path.join(ctx["project_dir"] if layout2(ctx) else ctx["folder"], name)


def check_folder(ctx):
    """Return the folder the approval check and the preflight read: the split (layout 2), else the project folder."""
    return ctx["project_dir"] if layout2(ctx) else ctx["folder"]


WHERE = "--repo PATH [--split SPLIT]"  # literal placeholders; the next-command sub-agent writes the real words


def item_prompt(status, item):
    """Return the fixed prompt an item's session is started with: a repair item's own, else the backlog item's."""
    repair = status.get("repair") or {}
    models = status.get("models")
    words = "".join(f" --model-{group} {models[group]}" for group in ("explore", "write", "review", "lead")
                    if group in models) if isinstance(models, dict) else ""  # the person's recorded choice
    if repair.get("item") == item:
        return repair["prompt"] + words
    if status.get("ended") is not None:  # layout 2: the feature is named, never numbered
        catch = " --catch-up" if (status["items"].get(item) or {}).get("catch_up") else ""
        return f"/engineering-loop:run --feature {item} --base {status['branch']} --no-questions{catch}{words}"
    return f"/engineering-loop:run --item {item} --base {status['branch']} --no-questions{words}"


def note_tip(status, tip):
    """Record a project branch range the driver did not deliver (the final record names it) and say so."""
    note = project_trust.note_outside(status, tip)
    if note:
        print(f"warning: {note}; the final record names the range until a person has read it")


def stop_entry(stop):
    """Return what status.json records for a stop: its reason, what is needed, and whether only a person lifts it."""
    entry = {"reason": stop.reason, "needs": stop.needs}
    if getattr(stop, "person", False):
        entry["person"] = True
        if getattr(stop, "item", None):
            entry["item"] = stop.item
    return entry
