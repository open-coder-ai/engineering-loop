"""Gate: the text a gh pr create or edit publishes holds no link to an agent session and no line crediting a model."""
import os

from gate_shell_words import drive_path
from loop_md import MAX_BYTES

TEXT = {"--title": "title", "-t": "title", "--body": "text", "-b": "text"}
FILE = ("--body-file", "-F")
REFUSAL = ("pull request {where} line {line}: {rule}: a link to an agent session, or a co-author trailer naming a "
           "model, is not published in a pull request; remove that line and run the command again.")


def given(args):
    """Yield (flag, value) for each title, body and body-file option of the arguments, joined or separate."""
    for index, token in enumerate(args):
        flag, joined, value = token.partition("=")
        if flag in TEXT or flag in FILE:
            if joined:
                yield flag, value
            elif index + 1 < len(args):
                yield flag, args[index + 1]
        elif token[:2] in ("-t", "-b", "-F") and len(token) > 2:
            yield token[:2], token[2:]


def read(path):
    """Return the text of a body file, or None when it cannot be read now."""
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_BYTES + 1)
    except OSError:
        return None
    return raw.decode("utf-8-sig", errors="replace") if len(raw) <= MAX_BYTES else None


def texts(args, folder, source):
    """Yield (name, text) for what the command publishes: its title, its body and its body file. A file the same
    command writes, or standard input, is not there to read yet: the command's own text stands in for it."""
    for flag, value in given(args):
        if flag not in FILE:
            yield TEXT[flag], value
            continue
        held = None if value == "-" else read(os.path.join(folder, drive_path(os.path.expanduser(value))))
        if held is not None:
            yield "text", held
        if held is None or "<<" in source:
            yield "command", source


def findings(args, folder, source):
    """Return the refusal for the first line that may not be published, or []: it names the line, never its words."""
    import pr_text_check  # here: its secret scanner imports the gate, which imports this module
    for where, text in texts(args, folder, source):
        lines = text.split("\n")
        for index in range(len(lines)):
            if pr_text_check.attribution_hit(pr_text_check.folded(lines, index)):
                return [REFUSAL.format(where=where, line=index + 1, rule=pr_text_check.ATTRIBUTION_RULE)]
    return []
