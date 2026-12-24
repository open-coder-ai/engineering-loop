"""The file readers and writers of the loop gate."""
import json
import os
import tempfile
import time


def read(path):
    """Return a file's text, or None when it is absent or not UTF-8 text."""
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except (OSError, UnicodeDecodeError):
        return None


REPLACE_TRIES, REPLACE_WAIT = 100, 0.02  # about 2 seconds


def remove_waiting(path):
    """os.remove with replace_waiting's wait: a reader that has the file open refuses a delete on Windows too."""
    return replace_waiting(path, None)


def replace_waiting(source, target):
    """os.replace (os.remove of the source with no target), and on Windows wait out "access denied": a reader that has
    the file open at that moment (the baseline is read without a lock) makes the call fail until it closes it. Any
    other system, and a denial that lasts the whole wait, raise as the call does."""
    for attempt in range(REPLACE_TRIES):
        try:
            return os.remove(source) if target is None else os.replace(source, target)
        except PermissionError:
            if os.name != "nt" or attempt == REPLACE_TRIES - 1:
                raise
            time.sleep(REPLACE_WAIT)


def write_json_atomically(path, data):
    """Write a JSON file through a temporary file in its own folder and os.replace, so no reader sees half of it."""
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=folder, prefix=os.path.basename(path) + ".", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, indent=2, sort_keys=True)
            handle.write("\n")
        replace_waiting(temporary, path)
    except BaseException:
        try:
            os.remove(temporary)
        except OSError:
            pass
        raise
