"""A step whose command word comes after one global option: `folder_backend.py --state STORE snapshot ROOT`."""

LEADING = {"folder_backend.py": "--state"}  # script -> the one option that comes before its command word


def lead_words(script, words):
    """Return a step's words with the command word first: a leading `--state STORE` (or `--state=STORE`) moves behind
    the rest, so the hook and the script read one line. Any other word first is left as it is (and is no step)."""
    flag = LEADING.get(script)
    if flag and len(words) > 2 and words[0] == flag:
        return list(words[2:]) + list(words[:2])
    if flag and words and words[0].startswith(flag + "="):
        return list(words[1:]) + list(words[:1])
    return list(words)
