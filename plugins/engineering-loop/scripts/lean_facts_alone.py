"""The command that runs one named test alone, for runners read by their exit code, and the count their output gives."""
import json
import os
import re
import shlex
from typing import NamedTuple

import lean_facts_titles as titles

SPLITS = re.compile(r"&&|\|\||[;|]")
FOLDER = re.compile(r"^\s*cd\s+([\w./-]+)\s*&&")
SCRIPTS = ("npm", "yarn", "pnpm")
SCRIPT = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts")


def pattern(title):
    """Return a title as a regular expression that needs no escape in any shell: every other sign is any sign."""
    return "".join(sign if re.match(r"\w", sign) else "." * (2 if ord(sign) > 0xFFFF else 1) for sign in title)


def mocha(file, chain):
    """Return mocha's words for one title, alone or after its groups' titles."""
    said = " ".join([*chain[:-1], titles.last(file, chain)])
    return ["-g", f"(^| ){pattern(said)}$"] if file.endswith(SCRIPT) else []


def ruby(file, chain):
    """Return minitest's and test-unit's name option; a title in words stands in a method's name."""
    title = titles.last(file, chain)
    if not file.endswith(".rb"):
        return []
    return ["--name=" + (title if re.fullmatch(r"\w+", title) else f"/{pattern(title)}$/")]


def rake(file, chain):
    """Return what rake hands on to Ruby's runners."""
    named = ruby(file, chain)
    return [f"TEST={file}", f"TESTOPTS={named[0]}"] if named else []


def rails(file, chain):
    """Return the words for `rails test`: the file and the name."""
    named = ruby(file, chain)
    return [file, *named] if named else []


def rspec(file, chain):
    """Return rspec's words: the example's description."""
    return ["-fd", "-e", titles.last(file, chain)] if file.endswith(".rb") else []


def phpunit(file, chain):
    """Return phpunit's words: the method, with each of its rows of data."""
    title = titles.last(file, chain)
    return ["--filter", f"/::{title}( .*|#.*)?$/"] if file.endswith(".php") and title.isidentifier() else []


def maven(file, chain):
    """Return maven's words: the class and the method, and no error where a module has neither."""
    title = titles.last(file, chain)
    if not file.endswith((".java", ".kt")) or not title.isidentifier():
        return []
    return [f"-Dtest={os.path.basename(file).split('.')[0]}#{title}", "-DfailIfNoTests=false",
            "-Dsurefire.failIfNoSpecifiedTests=false"]


# the runner in the last part of a command, the words that name one test, and its count of the tests that ran
WAYS = ((r"(?:^|[\s/])(?:_|ts-)?mocha(?=\s|$)", mocha, r"(?m)^\s*(\d+) (?:passing|failing)\b"),
        (r"(?:^|[\s/])rails\s+test\b", rails, r"(?m)^(\d+) (?:runs|tests), \d+ assertions\b"),
        (r"(?:^|[\s/])rake(?=\s|$)", rake, r"(?m)^(\d+) (?:runs|tests), \d+ assertions\b"),
        (r"(?:^|[\s/])rspec(?=\s|$)", rspec, r"(?m)^(\d+) examples?, \d+ failures?\b"),
        (r"(?:^|[\s/])phpunit(?=\s|$)", phpunit, r"(?m)^(?:OK \((\d+) tests?\b|Tests: (\d+),)"),
        (r"(?:^|[\s/])mvnw?(?=\s|$)", maven, r"(?m)^(?:\[\w+\] )?Tests run: (\d+), .*Skipped: \d+\s*$"),
        (r"^\s*ruby\s.*\.rb(?=\s|$)", ruby, r"(?m)^(\d+) (?:runs|tests), \d+ assertions\b"))


def last_part(command, tree):
    """Return (what runs last in a command, the word that hands more words on): a package script is looked up."""
    said, at = SPLITS.split(command)[-1].strip(), FOLDER.match(command)
    words = said.split()
    if words[:1] and words[0] in SCRIPTS:
        name = next((word for word in words[1:] if word not in ("run", "--silent", "-s")), "test")
        try:
            with open(os.path.join(tree, at.group(1) if at else "", "package.json"), encoding="utf-8") as handle:
                script = str(json.load(handle)["scripts"][name])
        except (OSError, ValueError, KeyError, TypeError):
            return "", []
        return SPLITS.split(script)[-1].strip(), ["--"] if words[0] == "npm" and "--" not in words else []
    return said, []


class Made(NamedTuple):
    """A command for one test, the count its runner prints, and whether the name can only be this test's."""

    line: str
    count: str
    exact: bool


def command(line, tree, name):
    """Return the command that runs only the named test the way `line` runs all, or None."""
    file, chain = titles.parts(name)
    said, joint = last_part(line, tree)
    if not chain or titles.FILLED.search(chain[-1]):
        return None
    at = FOLDER.match(line)
    if at:
        inside = at.group(1).removeprefix("./").rstrip("/") + "/"
        file = file.removeprefix(inside)
    for runner, words, count in WAYS:
        if re.search(runner, said):
            more = words(file, chain)
            loud = re.sub(r"\s(?:-q|--quiet)(?=\s|$)", "", line) if words is maven else line  # quiet, it counts nothing
            exact = words in (phpunit, maven)
            return Made(" ".join([loud, *joint, *map(shlex.quote, more)]), count, exact) if more else None
    return None


def counted(out, count):
    """Return how many tests a runner's output says it ran, or None when it does not say."""
    found = [int(number) for row in re.findall(count, out) for number in (row if isinstance(row, tuple) else (row,))
             if number]
    return sum(found) if found else None
