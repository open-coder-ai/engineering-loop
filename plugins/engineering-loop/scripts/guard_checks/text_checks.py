"""Checks on text: invisible or bidi-control characters, and an unconditional test skip."""
import os
import re

from guard_checks.base import compiled, data, finding, lines_of


def invisible_char(change):
    """Report an invisible or bidirectional-control character on an added line."""
    pattern, found = compiled("invisible_chars.json"), []
    for file in change:
        for number, line in lines_of(file.new) if file.new is not None else []:
            if pattern.search(line):
                found.append(finding("text/invisible-character", file, number,
                                     "an invisible or bidi-control character is added", line))
    return found


def enclosed(lines, index, words):
    """Say whether a Python line sits inside a block opened by one of words, before its function or class begins."""
    cursor = len(lines[index]) - len(lines[index].lstrip())
    for before in range(index - 1, -1, -1):
        text = lines[before]
        stripped = text.lstrip()
        indent = len(text) - len(stripped)
        if not stripped or stripped.startswith("#") or indent >= cursor:
            continue
        first = re.match(r"(?:async\s+)?(\w+)", stripped)
        word = first.group(1) if first else ""
        if word in ("def", "class", "lambda"):
            return False
        if word in words:
            return True
        cursor = indent
    return False


def unconditional_test_skip(change):
    """Report a skip no condition guards (a decorator, it.skip, xit, a bare skipTest); skipIf and the like pass."""
    rules, found = data("test_skips.json"), []
    tests = [re.compile(item) for item in rules["test_paths"]]
    blocks = {"if", "elif", "else", "try", "except", "finally", "for", "while", "match", "case"}
    for file in change:
        if file.new is None or not any(item.search(file.path) for item in tests):
            continue
        extension = os.path.splitext(file.path)[1]
        numbered = lines_of(file.new)
        plain = [line for _, line in numbered]
        for rule in rules["rules"]:
            if extension not in rule["ext"]:
                continue
            pattern = re.compile(rule["regex"])
            for index, (number, line) in enumerate(numbered):
                if not pattern.search(line):
                    continue
                if rule["scope"] == "statement" and enclosed(plain, index, blocks):
                    continue
                found.append(finding("tests/unconditional-skip", file, number, f"{rule['what']} is added", line))
    return found
