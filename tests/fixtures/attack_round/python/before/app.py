"""Small note store."""

import os


def list_notes(root):
    """Return the note file names in root, sorted."""
    return sorted(n for n in os.listdir(root) if n.endswith(".txt"))
