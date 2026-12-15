"""Gate: small readers of a command's text the reading rules share: a date's format, mktemp's template, where a
simple command starts and ends, and a splitter that counts its work against the hook's clock."""
import bisect
import re
import shlex

import gate_base_clock
from gate_base_clock import CLOCK, OutOfTime

# date's format, as a value the gate may stand in for anywhere: conversions and separators, no literal letter (a
# literal could spell a program's name), and no option but -u and -d STRING.
DATE_FORMAT = re.compile(r"^\+(?:%[-_0^#]?[A-Za-z%]|[-:_./ ,T0-9])+$")

TEXT_FILTERS = ("cut", "tr", "grep")  # read their input and write to stdout, whatever the options

ORDERERS = ("sort", "uniq")  # the same, without -o, --output, --compress-program and uniq's output file

MKTEMP_TEMPLATE = re.compile(r"^(?:/tmp/|/var/tmp/)?[A-Za-z0-9_.-]*X{3,}[A-Za-z0-9_.-]*$")

STAND_IN_TEMP = "/tmp/tmp.XXXXXXXXXX"


def command_start(breaks, start):
    """Return the last break before start. breaks is sorted: scan adds each one as it reads on, in order."""
    return breaks[bisect.bisect_left(breaks, start) - 1]

def command_end(breaks, end, length):
    """Return the first break at or after end, else length."""
    index = bisect.bisect_left(breaks, end)
    return breaks[index] if index < len(breaks) else length

def dates(rest):
    """Say whether the words after date only name a time to show: -u, -d STRING, and format words starting with +."""
    index = 0
    while index < len(rest):
        word = rest[index]
        if word in ("-d", "--date"):
            index += 1
            if index >= len(rest):
                return False
        elif not (word in ("-u", "--utc") or word.startswith(("+", "--date="))):
            return False
        index += 1
    return True

def date_value(rest):
    """Return the stand-in for a date that prints one formatted time (digits, names and separators), else None."""
    formats = [word for word in rest if word.startswith("+")]
    return "1" if dates(rest) and len(formats) == 1 and DATE_FORMAT.match(formats[0]) else None

def temp_template(rest):
    """Return the path mktemp makes when it is made under the temporary folder (the stand-in for it), else None."""
    flags = [word for word in rest if word.startswith("-")]
    named = [word for word in rest if not word.startswith("-")]
    if not set(flags) <= {"-d", "-t"} or len(named) > 1:
        return None
    if not named:
        return STAND_IN_TEMP
    if not MKTEMP_TEMPLATE.match(named[0]) or ".." in named[0]:
        return None
    return named[0] if named[0].startswith("/") else f"/tmp/{named[0]}" if "-t" in flags else None

def ticking_split(text):
    """Return shlex.split(text), counting each character read against the hook's clock (OutOfTime when it is spent)."""
    lexer = shlex.shlex(gate_base_clock.TickingText(text), posix=True)
    lexer.whitespace_split, lexer.commenters = True, ""
    return list(lexer)


MAX_SUBSTITUTIONS = 200  # one call's command and process substitutions the gate reads; a hand-written call holds < 20


def limit_substitutions(count):
    """Refuse a command with more substitutions than the gate reads, in the hook's one line for a command over its time
    (every substitution is a command the gate runs the rules on, so the time grows with their number)."""
    if count > MAX_SUBSTITUTIONS:
        CLOCK["expired"] = True
        raise OutOfTime(f"the command holds {count} command or process substitutions and the gate reads at most "
                        f"{MAX_SUBSTITUTIONS} in one call")


def filter_reads(name, rest):
    """Return whether a text filter reads only (cut, tr, grep; sort and uniq without an output file), None for any
    other program."""
    if name in TEXT_FILTERS:
        return True
    if name in ORDERERS:
        return not any(word.startswith(("--output", "--compress")) or word == "--" or (
            word.startswith("-") and not word.startswith("--") and "o" in word) for word in rest) and (
                name == "sort" or len([word for word in rest if not word.startswith("-")]) <= 1)
    return None
