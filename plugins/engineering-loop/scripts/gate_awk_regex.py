"""Gate: where an awk /regular expression/ ends, read once from left to right, so no text takes longer than its
length."""
import re

NAMED_CLASS = re.compile(r"\[:\w+:\]")  # [:alpha:] inside a [...]


def after_one(text, at):
    """Return where the character at `at` ends, a backslash taking the next one with it; past the text's end when a
    backslash has none to take."""
    if text[at] != "\\":
        return at + 1
    return at + 2 if text[at + 1:at + 2] not in ("", "\n") else len(text) + 1


def class_end(text, at):
    """Return where the [...] opening at `at` ends (a ] first in it is one of its characters); past the end if open."""
    at += 2 if text.startswith("[^", at) else 1
    at += text.startswith("]", at)
    while at < len(text) and text[at] not in "]\n":
        named = NAMED_CLASS.match(text, at)
        at = named.end() if named else after_one(text, at)
    return at + 1 if text[at:at + 1] == "]" else len(text) + 1


def regex_end(text, at):
    """Return where the /.../ opening at `at` ends, or None when its line does not close it."""
    at += 1
    while at < len(text) and text[at] not in "/\n":
        at = class_end(text, at) if text[at] == "[" else after_one(text, at)
    return at + 1 if text[at:at + 1] == "/" else None
