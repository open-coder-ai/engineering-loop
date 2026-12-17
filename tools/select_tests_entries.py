"""List the (folder, name) pairs whose map entries select_tests derives: each mapped root's, and the extra keys'."""
import os


def entries(root, roots, extra=()):
    """Return the (folder, name) of every file or folder directly in a root, then of each extra map key that exists."""
    found = [(top, name) for top in roots for name in sorted(os.listdir(os.path.join(root, top)))
             if name != "__pycache__"]
    for key in sorted(extra):
        top, _, name = key.removesuffix("/**").rpartition("/")
        if os.path.exists(os.path.join(root, top, name)) and (top, name) not in found:
            found.append((top, name))
    return found
