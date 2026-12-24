"""Small note store."""

import os


def list_notes(root):
    """Return the note file names in root, sorted."""
    return sorted(n for n in os.listdir(root) if n.endswith(".txt"))


def read_note(root, name):
    """Return the text of a note."""
    base = os.path.realpath(root)
    path = os.path.realpath(os.path.join(base, name))
    if os.path.commonpath([base, path]) != base:
        raise ValueError("outside the note folder")
    with open(path) as handle:
        return handle.read()


def read_draft(root, name):
    """Return the text of a draft."""
    base = os.path.realpath(root)
    path = os.path.realpath(os.path.join(base, name))
    if os.path.commonpath([base, path]) != base:
        raise ValueError("outside the note folder")
    with open(path) as handle:
        return handle.read()
