"""Where save-findings and save-evidence read a reply from: a file in the run folder (--file) or stdin."""
import os

from loop_md import MAX_BYTES, shown, stdin_text


def inside_run_folder(spec_dir, path):
    """Return True when the real path of `path` is in `[spec_dir]/.run`."""
    root = os.path.normcase(os.path.realpath(os.path.join(spec_dir, ".run")))
    real = os.path.normcase(os.path.realpath(path))
    return real != root and os.path.commonpath([root, real]) == root


def reply_text(command, args):
    """Return (text, None) for the reply, or (None, refusal) when --file cannot be used.

    Without --file the reply is stdin, as before. With it the text is the file's bytes decoded exactly as stdin is
    (UTF-8, a BOM dropped, a bad byte made U+FFFD), so both inputs give the same result. The file must be a regular
    file in the spec folder's `.run` folder: the agent writes it there with its file-writing tool, then names it.
    """
    path = args.source
    if path is None:
        return stdin_text(), None
    refused = f"{command}: REFUSED, nothing written; --file {shown(path)}"
    if not os.path.exists(path):
        return None, f"{refused} does not exist; write the text there first, then run the command again"
    if not os.path.isfile(path):
        return None, f"{refused} is not a regular file"
    if not inside_run_folder(args.spec_dir, path):
        return None, f"{refused} is not inside {shown(os.path.join(args.spec_dir, '.run'))}; write it there"
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_BYTES + 1)
    except OSError as error:
        return None, f"{refused} cannot be read: {error.strerror}"
    if len(raw) > MAX_BYTES:
        return None, f"{refused} is over {MAX_BYTES} bytes"
    return raw.decode("utf-8-sig", errors="replace"), None
