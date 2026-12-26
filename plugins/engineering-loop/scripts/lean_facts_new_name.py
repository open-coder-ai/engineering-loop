"""Whether a test failed without the change only because a name the change brings was not there yet, and the points
that nothing better shows."""
import re

import lean_facts_red as red
from lean_facts_looser import kind

SAID = "a test of new code: before the change it failed only because {} was not there"
NEW_CODE = "new-code"  # a point's "by": every test that shows it is one
# the line of an error that says a name is not there; what it is missing from, where the text says it
RECEIVER = r"(?:'(?P<of>\w+)' object|module '[\w.]+'|type object '\w+')"
ABSENT = re.compile("|".join((
    rf"AttributeError: {RECEIVER} has no attribute '(\w+)'",
    r"NameError: name '(\w+)' is not defined",
    r"ImportError: cannot import name '(\w+)'",
    r"ModuleNotFoundError: No module named '([\w.]+)'",
    r"TypeError: [\w.<>]+\(\) got an unexpected keyword argument '(\w+)'",
    r"TypeError: (?:\([\w ,.]*?\.)?(\w+)\)? is not a function",
    r"TypeError: [\w.]+\.(\w+) is not a (?:function|constructor)",
    r"ReferenceError: (\w+) is not defined", r"does not provide an export named '(\w+)'",
    r"Cannot find module '([^'\n]+)'",
    r"\bundefined: (?:\w+\.)?(\w+)", r"\.(\w+) undefined \(", r"cannot find [\w ,]+ `(?:\w+::)*(\w+)`",
    r"undefined (?:local variable or )?method [`'](\w+[?!]?)'", r"uninitialized constant (?:\w+::)*(\w+)",
    r"Call to undefined (?:function|method) (?:[\w\\]+::)?(\w+)\(", r"Class \"(?:\w+\\)*(\w+)\" not found")))
MORE = re.compile(r"TypeError: ([\w.<>]+)\(\) takes [\w ]+ positional arguments? but \d+ (?:was|were) given")
WRONG = re.compile(r"AssertionError|\bassert\b")


def only(err, names, added):
    """Return the name that was missing when nothing else is wrong in this failure's text, else "".

    `names`: the words the change's code adds; `added`: the files it adds."""
    err = err[-red.READ:]
    found = next(reversed(list(ABSENT.finditer(err))), None)
    more = next(reversed(list(MORE.finditer(err))), None)
    if found is None and more is None or WRONG.search(err, (found or more).end()):
        return ""  # it went on, and then a result was wrong
    if found is None:
        return f"an argument of `{more[1].rpartition('.')[2]}`"
    if found["of"] and (found["of"] == "NoneType" or kind(found["of"])):  # the code gave back something else
        return ""
    name = next(one for key, one in enumerate(found.groups(), 1) if one and key != ABSENT.groupindex["of"])
    here = name in names or red.module_added(name, added) or red.stem(name) in map(red.stem, added)
    return f"`{red.stem(name) if '/' in name else name}`" if here else ""


def unsure(facts):
    """Return the points only tests of new code show, and those whose tests surely check little: a reader's to judge."""
    return [point for point in facts.get("points") or [] if point.get("by") == NEW_CODE or point.get("little")]


def why(facts):
    """Return the reason to have those points read, or ""."""
    found = unsure(facts)
    new = all(point.get("by") == NEW_CODE for point in found)
    said = "a test of new code" if new else "a test that checks little"
    return f"{', '.join(point['id'] for point in found)} {'is' if len(found) == 1 else 'are'} shown only by {said}" \
        if found else ""
