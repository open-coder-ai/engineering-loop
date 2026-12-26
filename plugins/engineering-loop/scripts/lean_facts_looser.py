"""Whether the checks of an old test were surely made to ask less: one gone, or put in looser words on the same thing.

Every doubt is no: another value, a helper nobody here can read or a name that is not known is a second reader's.
"""
import builtins
import collections
import functools
import re
import unittest

from lean_facts_tests_lines import STRING

LOOSE = ("true", "notnone", "isa", "in", "expect toBeTruthy", "expect toBeDefined", "expect toContain",
         "expect toMatch", "expect not.toBeNull", "expect not.toBeUndefined")
EXACT = ("eq", "expect toBe", "expect toEqual", "expect toStrictEqual")
CONSTANT = re.compile(r"""Constant\(value=('(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*"|[^,()]+)""")
AGAINST = re.compile(r"\b(?:Not|NotEq|NotIn|IsNot|Lt|Gt|LtE|GtE)\(\)")
WRITTEN = re.compile(rf"{STRING}|\b\d[\w.]*|\b(?:true|false|null|nil|None|undefined)\b")
NAMED = re.compile(r"\b(?:Name|Attribute)\(")
IDENT = re.compile(r"\b(?:id|attr)='(\w+)'")
WORD = re.compile(r"[A-Za-z_]\w*")
# words that say how something is compared or read, never what it is
HOW = re.compile(r"^(?:self|this|t|assert\w*|Assert|expect\w*|to[A-Z]\w*|not|len|length|str|int|bool|float|list|dict"
                 r"|set|tuple|repr|isinstance|any|all|sorted|startswith|endswith|starts_with|ends_with|contains"
                 r"|includes|lower|upper|strip|search|match|fullmatch|re|is_empty|is_some|is_ok|ok|equal|strictEqual"
                 r"|deepEqual|deepStrictEqual|Equal\w*|NotNull|NotNil|NotEmpty|True|if|for|true|false|null|nil|None"
                 r"|undefined|pytest|approx|ANY|mock|anything|raises|raise_error|must_\w+|should)$")
FREE = {"0", "''", '""', "None", "True", "False", "null", "nil", "undefined", "true", "false", "'.*'", "'.+'"}
FALSY = re.compile(r"^(?:Constant\(value=(?:0|''|None|False)\)|(?:List|Tuple)\(elts=\[\].*|List\(ctx=.*|Dict\(\))$")
OPEN = re.compile(r"'(?:ANY|approx|isclose|anything)'|\bexpect\.(?:any\w*|\w+Containing|\w+Matching)\b|\bOr\(\)")
EXACT_LINE = re.compile(r"(?i)==|equal|_eq\b|\bsame\b|\.is\(|\bis_deeply\b")
LOOSE_LINE = re.compile(r"(?i)\bassert(?:!|\.ok|\.exists)?\s*\(|not_?(?:null|nil|empty)|is_?true|asserttrue|\.true\("
                        r"|contains|includes|refute_(?:nil|empty)|to be_truthy")
PATTERN = re.compile(r"(?i)^in$|(?<!not)regex|toMatch$|toContain$")  # the same check with less in it takes more
EMPTY = re.compile(r"^(?:List|Tuple|Dict|Set)\((?:elts=\[\], )?(?:ctx=Load\(\))?\)$")  # a list the test may have filled
NUMBER = re.compile(r"Constant\(value=(-?\d+(?:\.\d+)?)\)")


@functools.lru_cache(maxsize=4096)
def said(check):
    """Return (the written values, the operators against, whether anything is named) of a check."""
    text = " ".join(check[1:])
    if re.match(r"[A-Z]\w*\(", check[1]):  # a Python expression's dump
        return (collections.Counter(CONSTANT.findall(text)), sorted(AGAINST.findall(text)), bool(NAMED.search(text)))
    named = re.search(r"[A-Za-z_]", re.sub(STRING, "", text))
    return collections.Counter(WRITTEN.findall(text)), ["!"] * re.sub(STRING, "", text).count("!"), bool(named)


@functools.lru_cache(maxsize=4096)
def names(check):
    """Return the names a check speaks of, without those that only say how it compares."""
    text = " ".join(check[1:])
    dumped = re.match(r"[A-Z]\w*\(", check[1])
    return frozenset(name for name in (IDENT.findall(text) if dumped else WORD.findall(re.sub(STRING, "", text)))
                     if not HOW.match(name))


def bare(check):
    """Return (the conditions a check stands under, how it compares)."""
    under, _, how = check[0].rpartition(": ")
    return under, how


def trivial(check):
    """Say whether a check asks nothing of the code: it names nothing, or compares a thing with itself."""
    how, text = bare(check)[1], " ".join(check[1:])
    if how in ("case", "over") or how == "line" and not (EXACT_LINE.search(text) or LOOSE_LINE.search(text)):
        return False
    if re.match(r"_?[a-z]+[A-Z_]", how) and not hasattr(unittest.TestCase, how):  # a helper: who knows what it checks
        return False
    if how == "eq" and check[1] == check[2]:
        return not EMPTY.match(check[1])
    return not names(check)


def loose(check):
    """Say whether a check leaves open what the value is."""
    how, text = bare(check)[1], " ".join(check[1:])
    if OPEN.search(text):
        return True
    if how == "line":
        return bool(LOOSE_LINE.search(text)) and not EXACT_LINE.search(text)
    return how == "almost" or how in LOOSE and not (how == "true" and "Eq()" in re.sub("NotEq", "", text))


def within(old, new):
    """Say whether a check speaks of nothing the old one did not speak of; a part of a written text is no news."""
    left = said(new)[0] - said(old)[0]
    held = [value.strip("'\"`") for value in said(old)[0]]
    return names(new) <= names(old) and all(
        value in FREE or value[0] in "'\"`" and any(value.strip("'\"`").strip("^$") in one for one in held)
        for value in left)


def kind(name):
    """Return the built-in class of this name, else None."""
    found = getattr(builtins, name, None)
    return found if isinstance(found, type) else None


def widened(old, new):
    """Say whether the same check now takes any error or type above the one it named, or any error at all."""
    how = bare(old)[1]
    if how != bare(new)[1]:
        return False
    if how == "expect toThrow":
        return bool(old[2]) and not new[2]
    if not how.startswith("raises") and how != "isa":
        return False
    before, after = (IDENT.findall(check[2 if how == "isa" else 1])[:1] for check in (old, new))
    if not before or not after or before == after or not kind(after[0]):
        return False
    return issubclass(kind(before[0]) or Exception, kind(after[0]))


def bounds(old, new):
    """Say whether a check for more or less than a number now takes a wider range of them."""
    was, now = NUMBER.findall(old[1]), NUMBER.findall(new[1])
    if len(was) != len(now) or was[:-1] != now[:-1] or NUMBER.sub("", old[1]) != NUMBER.sub("", new[1]) or not was:
        return False
    if re.search(r"ops=\[GtE?\(\)\]", old[1]):
        return float(now[-1]) < float(was[-1])
    return bool(re.search(r"ops=\[LtE?\(\)\]", old[1])) and float(now[-1]) > float(was[-1])


def in_style(old, new):
    """Say whether equal to true, or to something empty, is only written as a plain check now."""
    if bare(old)[1] != "eq" or bare(new)[1] != "true":
        return False
    turned = new[1].startswith("UnaryOp(op=Not()")
    return any(FALSY.match(side) if turned else side == "Constant(value=True)" for side in old[1:])


def looser(old, new):
    """Say whether a new check stands for an old one and surely asks less of the same thing."""
    (under, how), (held, now) = bare(old), bare(new)
    if held and not under and (now, *new[1:]) == (how, *old[1:]):
        return True  # only under a condition, or its failure swallowed
    if trivial(new) or in_style(old, new):
        return False
    if widened(old, new):
        return True
    if how == now == "true" and bounds(old, new):
        return True
    if not within(old, new):
        return False
    lost = bool(said(old)[0] - said(new)[0])
    if how == now == "line" and " t." in old[1]:  # Go's own check is the condition above the error
        return "!=" in old[1] and "!=" not in new[1]
    if loose(new) and not loose(old):
        return True
    if how.startswith("raises") and now.startswith("raises"):  # the words of the error; the call itself stays
        return lost and old[2] == new[2]
    if how == now:
        return lost and bool(PATTERN.search(how)) and (how != "in" or old[1] == new[1])
    return lost and loose(new)


def spoken(old, others):
    """Say whether what an old check asked may still be asked by one of these: its values and names all stand there."""
    values = said(old)[0]
    asks = [one for one in others if not trivial(one) and (loose(old) or not loose(one)) and (
        bare(old)[0] or not bare(one)[0])]
    if any(not values - said(one)[0] and names(old) <= names(one) for one in asks):
        return True
    cases = [one for one in asks if bare(one)[1] == "case"]  # a table's row holds the values, one check the names
    checks = [one for one in asks if bare(one)[1] != "case"]
    if bare(old)[1] == "case":
        return any(not values - said(one)[0] for one in asks)
    return any(not values - said(one)[0] for one in cases) and any(names(old) <= names(one) | {"want"}
                                                                   for one in checks)


def weaker(old, new, elsewhere, covers, more):
    """Say whether an old test's checks surely ask less now.

    `new`: the checks that stand in its place; `elsewhere`: what other tests check since the change; `covers`: says
    whether one check asks all that another did; `more`: a call was added, which may hold a check."""
    same = collections.Counter(old) & collections.Counter(new)
    left, gone = list((collections.Counter(new) - same).elements()), []
    for check in (collections.Counter(old) - same).elements():
        found = next((one for one in left if covers(check, one)), None)
        if found is None:
            gone.append(check)
        else:
            left.remove(found)
    gone = [check for check in gone if not spoken(check, new) and not any(covers(check, one) for one in elsewhere)
            and not spoken(check, elsewhere)]
    if any(looser(check, one) for check in gone for one in left):
        return True
    return bool(gone) and not more and all(map(trivial, left))
