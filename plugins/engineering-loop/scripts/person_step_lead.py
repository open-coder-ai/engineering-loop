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


def snapshot_args(words):
    """Return (root, store) as folder_backend's own parser reads a snapshot's words (led order), else None.

    The prompt names what the script will snapshot, so it reads the line the way the script does, abbreviations and
    all: one that the parser refuses names nothing.
    """
    import contextlib
    import io
    import folder_backend  # here, not at the top: only the snapshot prompt needs the parser
    words = list(words)
    state = [words.pop(-2), words.pop()] if len(words) > 2 and words[-2] == "--state" else (
        [words.pop()] if words and words[-1].startswith("--state=") else [])
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            args = folder_backend.parser().parse_args(state + words)
    except SystemExit:
        return None
    return args.root, args.state
