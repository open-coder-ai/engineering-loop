"""Gate: the files a program's own text writes, which the gate's other rules do not read out of it."""
import re

from gate_programtext import AWK_STRING, awk_sends, kind, program_text
from gate_shell_split import split_heredocs

# programs whose text or typed commands write files that the gate's other rules do not read out of them
EDITORS = frozenset({"ed", "red", "ex", "vi", "vim", "nvim", "gvim", "view", "vimdiff"})
PHP = frozenset({"php"})


def named_words(words, source):
    """Return an awk command's words without a program that the line single-quotes and that holds a $: there the $ is
    awk's own, so it is no path the shell builds, which would be judged from the folder in front of it. What such a
    program writes is judged by write_targets."""
    text = program_text("awk", words)
    return [word for word in words if not (word in text and "$" in word and f"'{word}'" in source)]


def write_targets(program, words, source, handed=()):
    """Return the words that may name a file a program's text writes: for an awk that sends output or runs a command,
    the words in its strings and the values handed to it; for php, the words of its arguments; for an editor, the
    words of the commands it is given, on the line, before a pipe or in a heredoc. Only a word that reads as a path."""
    if kind(program) == "awk":
        texts = [literal for word in words if awk_sends(word) for literal in AWK_STRING.findall(word)]
        texts += list(handed)
    elif program in PHP:
        texts = list(words)
    elif program in EDITORS:
        texts = list(words) + [part for part in re.split(r"&&|\|\||;|\n", source)
                               if re.search(rf"(?:^|[|\s/]){re.escape(program)}(?:\s|$)", part)]
        texts += split_heredocs(source)[1]
    else:
        return []
    parts = (part for text in texts for part in re.split(r"""[\s'"(){},;|&<>=]+|\\n""", text))
    return list(dict.fromkeys(part for part in parts if part.strip("/.~") and not re.search(r"[*?\[$`]", part)
                              and ("/" in part or part.startswith("~") or part.endswith((".json", ".lock")))))
