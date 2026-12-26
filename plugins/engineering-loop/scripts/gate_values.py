"""Gate: read a call's own assignments, function calls and substitutions as bash runs them, or leave the line alone.

Two readings are made beside the gate's own. written_out() is the call with each settled, derived $NAME written in and
each function body in the place of its calls; it is given only for a line in a small grammar, where nothing can change a
value unseen. holed() is the call with each substitution as one word: its text where that is plain from the line,
else a word nothing settles, so that the words beside it are read as words of the same command.
"""
import os
import re

import gate_lines
import gate_unread
import interpreter
from gate_commands import COMMAND_ENV, LOCALE_ENV, RECORDED_ENV
from gate_values_line import LIMIT, NAME, SETTLED, Line, Unread
from gate_values_run import Run

UNKNOWN = "${__gate_unknown__}"
# The findings the second reading of substitutions adds: what a line writes, removes or sets, wherever it points.
KEPT = ("engineering-loop plugin this gate runs from", "loop's own state", "loop settings:", "driver record:",
        "protected record", "verify checkout", "grants a person gives", "VAR=value assignment",
        "names a command git or a program runs", "GIT_DIR")


# An assignment that may not run: after && or ||, or in a branch or a loop body.
CONDITIONAL = re.compile(rf"(?:&&|\|\||(?<![\w.-])(?:then|else|do))[ \t\n]*({NAME})\+?=")
VALUE = r"""(?:"[^"]*"|'[^']*'|[^\s;&|()<>"'`$])*"""  # a literal value, as the gate keeps one


def written_out(command):
    """Return the command with each function call written out, and each value the gate cannot read itself (one built
    from another variable or from a function's argument) written in where it is used; else None.

    Every use of a name the line assigns is settled, or nothing is given: the gate takes each literal assignment it
    meets as the value, a conditional one too. A body is written where it is called even after &&, and a call's
    redirection as `: > file` behind it: the text may run more than bash does, never less.
    """
    if len(command) > LIMIT or "=" not in command and "()" not in command.replace(" ", ""):
        return None
    try:
        line = Line(gate_lines.joined(command))
        if any(re.search(rf"(?<![\w./-]){name}(?![\w./-])", inner) for inner in line.inners for name in line.functions):
            return None
        run = Run(line)
        run.run(line.commands)
        if set(line.functions) - run.called or run.open & run.assigned:
            return None
    except (Unread, RecursionError):
        return None
    text = "".join(run.out)
    return None if text == command else text


def printed(inner):
    """Return the words a substitution prints where its own text says them (echo, printf %s, a named path), else
    None."""
    words = inner.split()
    if words[:1] == ["echo"]:
        words = words[2:] if words[1:2] == ["-n"] else words[1:]
    elif words[:1] == ["printf"] and len(words) > 2 and re.fullmatch(r"""["']?%s(?:\\n)?["']?""", words[1]):
        words = words[2:]
    elif words[:1] in (["ls"], ["realpath"], ["readlink"]) and len(words) > 1:
        itself = words[0] != "ls" or "-d" in words  # ls of a folder prints what it holds, not its name
        words = [word for word in words[1:] if not word.startswith("-")]
        if not itself and not all(os.path.isabs(word) and os.path.isfile(word) for word in words):
            return None
    else:
        return None
    plain = [word.strip("\"'") for word in words]
    return " ".join(plain) if plain and all(SETTLED.match(word) for word in plain) else None


def holed(command, depth=0):
    """Return the command with each substitution as one word, and += before a git variable read as =."""
    text = command
    if ("$(" in command or "`" in command) and len(command) <= LIMIT:
        layout = {"subs": [], "breaks": [-1]}
        gate_unread.scan(command, layout=layout)
        for sub in reversed(layout["subs"]):
            if sub["kind"] in ("$(", "`") and not sub["body"]:
                said = printed(holed(sub["raw"], depth + 1)) if depth < 4 else None
                text = text[:sub["start"]] + (UNKNOWN if said is None else said) + text[sub["end"]:]
        inert = rf"""\b({LOCALE_ENV.pattern[1:-1]}|{RECORDED_ENV.pattern[1:-1]})="?{re.escape(UNKNOWN)}"?"""
        text = re.sub(inert, r"\1=C", text)
    names = "|".join(COMMAND_ENV)
    return re.sub(rf"(?<![\w$])(GIT_\w+|{names})\+=", r"\1=", text)


def doubted(command):
    """Return the command with every literal value of a name forgotten where one of its assignments may not run and it
    has another: the gate would take the last one written."""
    text = command
    for name in dict.fromkeys(CONDITIONAL.findall(command)):
        assigned = rf"(?<![\w$]){name}="
        if len(re.findall(assigned, command)) > 1:
            text = re.sub(assigned + VALUE + r"(?=[\s;&|)]|$)", lambda _: f"{name}={UNKNOWN}", text)
    return text


HELD_BACK = ("{0} was not run: the only {0} on PATH is inside a folder this command acts in, and the gate runs no "
             "program from such a folder")


def judged(command, cwd, read):
    """Return read's findings for a command (all_readings); where a program was passed over, say that it was."""
    try:
        return all_readings(command, cwd, read)
    except FileNotFoundError as error:
        for name, signs in (("git", ("git is not installed", "git was not found")), ("gh", ("gh was not found",))):
            if str(error).startswith(signs) and interpreter.present(name):
                raise FileNotFoundError(HELD_BACK.format(name)) from error
        raise


def all_readings(command, cwd, read):
    """Return read's findings for a command, with those of its two other readings.

    Where the command can be written out, what is found there is added, and a refusal that quotes a $ or a
    substitution and does not come again there is dropped: the gate has now read what it could not.
    """
    found = read(command, cwd)
    plain = written_out(command)
    if plain is not None:
        again = read(plain, cwd)
        found = [item for item in found if item in again or "$" not in item] + again
    elif (unsure := doubted(command)) != command:
        found += [item for item in read(unsure, cwd) if "cannot tell whether" in item]
    base = command if plain is None else plain
    other = holed(base)
    if other != base:
        found += [item for item in read(other, cwd) if any(mark in item for mark in KEPT)]
    return list(dict.fromkeys(found))
