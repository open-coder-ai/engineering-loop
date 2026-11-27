"""Checks on text: invisible or bidi-control characters, and an unconditional test skip."""
import os
import re

from guard_checks.base import compiled, data, finding, lines_of


def invisible_char(change):
    """Report an invisible or bidirectional-control character on an added line."""
    pattern, found = compiled("invisible_chars.json"), []
    for file in change:
        for number, line in lines_of(file.new) if file.new is not None and not file.binary else []:
            if not line.isascii() and pattern.search(line):
                found.append(finding("text/invisible-character", file, number,
                                     "an invisible or bidi-control character is added", line))
    return found


def conditional_lines(lines, words):
    """Return, per line, whether a block opened by one of words encloses it inside its function (one pass, a stack)."""
    stack, flags = [], []  # (indent, whether code under this line sits in a conditional block)
    for text in lines:
        stripped = text.lstrip()
        if not stripped or stripped.startswith("#"):
            flags.append(False)
            continue
        indent = len(text) - len(stripped)
        while stack and stack[-1][0] >= indent:
            stack.pop()
        inherited = stack[-1][1] if stack else False
        flags.append(inherited)
        first = re.match(r"(?:async\s+)?(\w+)", stripped)
        word = first.group(1) if first else ""
        stack.append((indent, False if word in ("def", "class", "lambda") else word in words or inherited))
    return flags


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
        inside = None
        for rule in rules["rules"]:
            if extension not in rule["ext"]:
                continue
            pattern = re.compile(rule["regex"])
            for index, (number, line) in enumerate(numbered):
                if not pattern.search(line):
                    continue
                if rule["scope"] == "statement":
                    inside = inside or conditional_lines([line for _, line in numbered], blocks)
                    if inside[index]:
                        continue
                found.append(finding("tests/unconditional-skip", file, number, f"{rule['what']} is added", line))
    return found
