import json


def load(path):
    """Return the settings of the file at path."""
    with open(path, encoding="utf-8") as handle:
        found = json.load(handle)
    for name in ("host", "port"):
        if name not in found:
            raise ValueError("bad settings")
    return found
