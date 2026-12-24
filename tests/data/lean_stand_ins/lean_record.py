"""Stand-in for the run's record: one JSON file a spec folder, in the loop's home."""
import hashlib
import json
import os


def _path(spec_dir):
    name = hashlib.sha256(os.path.realpath(spec_dir).encode("utf-8")).hexdigest()
    return os.path.join(os.environ["ENGINEERING_LOOP_HOME"], "stand-in", name + ".json")


def _held(spec_dir):
    if not os.path.exists(_path(spec_dir)):
        return {}
    with open(_path(spec_dir), encoding="utf-8") as handle:
        return json.load(handle)


def start(spec_dir, repo, base):
    """Record the run; a second start keeps the first base."""
    if "base" not in _held(spec_dir):
        put(spec_dir, "base", base)
    return _held(spec_dir)["base"]


def is_lean(spec_dir):
    """Say whether the folder holds a lean run."""
    return "base" in _held(spec_dir)


def get(spec_dir, name, default=None):
    """Return one value."""
    return _held(spec_dir).get(name, default)


def put(spec_dir, name, value):
    """Keep one value."""
    held = {**_held(spec_dir), name: value}
    os.makedirs(os.path.dirname(_path(spec_dir)), exist_ok=True)
    with open(_path(spec_dir), "w", encoding="utf-8") as handle:
        json.dump(held, handle)
