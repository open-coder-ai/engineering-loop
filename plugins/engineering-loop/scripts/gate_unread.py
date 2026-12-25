"""Gate: the shell constructs the gate does not read, refused unread, and the item session the driver marks."""
import os
import re

import gate_reads
import gate_reads_inert
import gate_reads_uses
from gate_reads_forms import NAMES, arithmetic, command_start, limit_substitutions
from gate_shell_quotes import is_sum

# The driver sets this in an item session's launch environment; the hook inherits it from the agent process, and a
# command the agent runs cannot change its parent's environment, so the agent cannot clear it from its shell.
ITEM_SESSION = "ENGINEERING_LOOP_ITEM_SESSION"
SHELLS = ("sh", "bash", "dash", "zsh", "ksh")
# The code a finding starts with when the run may go on by itself (the run skill reads it, and only at the start).
GO_ON = "[go-on] "
REFUSAL = (GO_ON + "the gate cannot read this command: {what} runs a command the gate does not see, or puts a "
           "reader's output where the gate's rules look (docs/gate-layers.md lists what is read). Plain forms: "
           "`echo \"$(a)\" > f` is `a > f`; `git grep \"$v\"` is `git grep -e \"$v\"`. Else write the command out "
           "without it: run the inner command first, as its own call, and put its output into this one as plain text; "
           "a commit message goes in a file with git commit -F, or in a heredoc with a quoted delimiter: "
           "git commit -F - <<'EOF'; text for a file goes in with the Write tool.")
POSITIONAL_REFUSAL = ("the gate cannot read this command: {shell} -c is given arguments after its script, which the "
                      "script reads as $0, $1 or \"$@\" and the gate does not see. Write the command out instead.")
WORD_BREAK = " \t\n;&|()<>"
MOVES = re.compile(r"(?:^|[;&|(\n])\s*(?:cd|pushd|popd)(?![\w.-])")


def item_session():
    """Say whether this hook runs in an item session the driver started: every repo then counts as known."""
    return os.environ.get(ITEM_SESSION) == "1"


def heredoc_bodies(text, end, pending, layout):
    """Read the heredoc bodies after the newline at end; return (constructs in them, index after them)."""
    found, index = [], end + 1
    for strip, delimiter, quoted in pending:
        lines = []
        while index < len(text):
            stop = text.find("\n", index)
            stop = len(text) if stop < 0 else stop
            line = text[index:stop]
            index = stop + 1
            if (line.lstrip("\t") if strip else line) == delimiter:
                break
            lines.append(line)
        found += [] if quoted else scan("\n".join(lines), body=True, layout=layout)[0]
    return found, index


def substitution(text, index):
    """Read the $(...), $((...)), backtick, <(...) or >(...) at index; return (kind, plain text or None, raw text,
    constructs in it, end)."""
    if text[index] == "`":
        stop = index + 1
        while stop < len(text) and text[stop] != "`":
            stop += 2 if text[stop] == "\\" else 1
        if stop >= len(text):
            return "`", None, "", [], len(text)
        raw = re.sub(r"\\([`$\\])", r"\1", text[index + 1:stop])
        nested, plain, _ = scan(raw)
        return "`", plain, raw, nested, stop + 1
    kind = "$((" if text.startswith("$((", index) and is_sum(text, index) else text[index:index + 2]
    nested, plain, stop = scan(text, index + 2, closing=True)
    if stop is None:
        return kind, None, "", nested, len(text)
    return kind, plain, text[index + 2:stop], nested, stop + 1


def scan(text, index=0, closing=False, body=False, layout=None):
    """Return (every construct, the text with heredoc bodies and comments taken out, index of the closing paren).

    $( and backticks unquoted, in double quotes or in the body of a heredoc whose delimiter is not quoted, and <( and
    >( unquoted, count; single quotes, $'...', comments and quoted heredocs are literal text. A heredoc body (body)
    reads quotes as text. With closing, the scan stops at the paren that ends a $(...). With a layout, the scan of a
    whole command keeps each substitution it meets ("subs") and where each simple command starts ("breaks").
    """
    found, plain, quote, pending, depth, start, braces = [], [], None, [], 0, True, 0
    while index < len(text):
        char = text[index]
        if quote in ("'", "$'"):
            step = 2 if quote == "$'" and char == "\\" else 1
            quote = None if char == "'" and step == 1 else quote
            plain.append(text[index:index + step])
            index += step
            continue
        if char == "\\":
            plain.append(text[index:index + 2])
            index, start = index + 2, False
            continue
        if text.startswith("$(", index) or char == "`" or not quote and not body and text.startswith(
                ("<(", ">("), index):
            kind, inner, raw, nested, end = substitution(text, index)
            found += [kind[:2] if kind != "`" else kind] + nested
            if layout is not None:
                layout["subs"].append({"kind": kind, "inner": inner, "raw": raw, "nested": nested, "start": index,
                                       "end": end, "quoted": quote == '"', "body": body})
            plain.append(" x ")
            index, start = end, False
            continue
        if quote == '"' or body:
            braces += 1 if text.startswith("${", index) else -1 if braces and char == "}" else 0
            quote = None if char == '"' and not body and not braces else quote
            plain.append(char)
            index += 1
            continue
        if char == "\n" and pending:
            more, index = heredoc_bodies(text, index, pending, layout)
            found, pending, start = found + more, [], True
            plain.append("\n")
            if layout is not None:
                layout["breaks"].append(index - 1)
            continue
        if char == "#" and start:
            stop = text.find("\n", index)
            index = len(text) if stop < 0 else stop
            continue
        if closing and char == ")" and depth == 0:
            return found, "".join(plain), index
        if text.startswith("$'", index):
            quote, start = "$'", False
            plain.append("$'")
            index += 2
            continue
        if text.startswith("<<<", index):  # a here-string: its word is read like any other, and lands on stdin
            plain.append("<<<")
            index, start = index + 3, False
            continue
        heredoc = gate_reads.HEREDOC.match(text, index) if text.startswith("<<", index) else None
        if heredoc:
            word = heredoc.group(2)
            delimiter = re.sub(r"\\(.)", r"\1", re.sub(r"'([^']*)'|\"([^\"]*)\"", r"\1\2", word))
            pending.append((heredoc.group(1) == "-", delimiter, bool(re.search(r"['\"\\]", word))))
            plain.append(text[index:heredoc.end()])
            index, start = heredoc.end(), False
            continue
        quote = char if char in "'\"" else quote
        depth += 1 if char == "(" else -1 if char == ")" else 0
        if layout is not None and char in ";&|\n()":
            layout["breaks"].append(index)
        start = char in WORD_BREAK
        plain.append(char)
        index += 1
    return found, "".join(plain), None if closing else index


def judged(text, folder=None, shadowed=False):
    """Return (constructs refused unread, the text with each computed value written in, each reader's own text).

    A substitution is read when it is one command or a pipeline of plain readers (gate_reads.sort): a value the gate
    computes in the folder (none when folder is None) is written in; another reader's output lands only where
    gate_reads_uses says. Any other construct, and a value after a cd or pushd in the command, is refused.
    shadowed: an outer command (the one whose sh -c, eval or trap runs this text) already shadows a name.
    """
    layout = {"subs": [], "breaks": [-1]}
    plain = scan(text, layout=layout)[1]
    unread, splices, inners, doubted = [], [], [], []
    if shadowed or gate_reads.shadows(plain):  # a name may run something else here, so no substitution is read
        return list(dict.fromkeys(sub["kind"][:2] if sub["kind"] != "`" else "`" for sub in layout["subs"])), text, []
    for sub in layout["subs"]:
        kind, inner = sub["kind"], sub["inner"]
        name = kind if kind in NAMES else "$("
        if kind == ">(" or inner is None:
            unread.append(name)
            continue
        if kind == "$((":
            # beside a command's output every binding of a name must give digits, else one literal number may do
            fed = any(other["kind"] != "$((" for other in layout["subs"])
            proved = gate_reads_inert.number_names(inner, text, text[:sub["start"]]) or not fed and arithmetic(
                inner, text[:sub["start"]])
            unread += [] if proved and not sub["nested"] and not gate_reads_inert.clouded(inner, text) else [name]
            continue
        if kind == "<(" or sub["nested"]:
            doubted.append((name, sub))
            continue
        if stand := None if sub["body"] else gate_reads_uses.argument_value(text, sub, layout["breaks"]):
            splices.append((sub["start"], sub["end"], stand))
            inners.append(sub["raw"])
            continue
        listed = gate_reads.for_list(text, sub, layout["breaks"])
        if listed is not None:  # a for loop's list: git's own path listing, or a variable that only gets printed
            if listed:
                inners.append(sub["raw"])
            else:
                doubted.append((name, sub))
            continue
        sort = gate_reads.sort(inner)
        inners += [sub["raw"]] if sort else []
        same = gate_reads.same_words(inner) if not sub["body"] else None
        if sort == "read" and not same and gate_reads_uses.assigned_to(text, sub, layout["breaks"]):
            continue  # name=$(reader): a variable no later command runs or passes on is only text
        if same and (same[1] == "anywhere" or gate_reads_uses.program_word(
                text, sub["start"], sub["end"], sub["quoted"], layout["breaks"])):
            splices.append((sub["start"], sub["end"], same[0]))  # read as the words it stands for
            continue
        if sort == "value" and not sub["body"] and folder is not None:
            begin = command_start(layout["breaks"], sub["start"]) + 1  # where its command starts
            moved = MOVES.search(text[:begin])
            value = None if moved else gate_reads.value(inner, folder, sub["quoted"])
            if value is None:
                (unread if moved else doubted).append(name if moved else (name, sub))
            else:
                splices.append((sub["start"], sub["end"], value))
        elif sort is None or sort == "read" and (sub["body"] or not gate_reads_uses.lands(
                text, sub["start"], sub["end"], sub["quoted"], layout["breaks"])):
            doubted.append((name, sub))
    if doubted:  # read all the same where the output reaches only commands that print it (gate_reads_inert)
        outer = [sub for sub in layout["subs"] if sub["kind"] != "$(("]
        readable = folder is None or gate_reads.value("git rev-parse --git-dir", folder, False) is not None
        held = readable and gate_reads_inert.stays_put(with_sums(text, layout["subs"]), shifted(outer, layout["subs"]))
        for name, sub in doubted:
            within, _, more = judged(sub["raw"], folder) if held and sub["nested"] else ([], "", [])
            if held and not within:
                inners += [sub["raw"], *more]
            else:
                unread.append(name)
    for begin, end, value in sorted(splices, reverse=True):
        text = text[:begin] + value + text[end:]
    return list(dict.fromkeys(unread)), text, list(dict.fromkeys(inners))


def sums(subs):
    """Return the $(( )) of the line itself; a here-document body's places are its own."""
    return [sub for sub in subs if sub["kind"] == "$((" and not sub["body"]]


def with_sums(text, subs):
    """Return the line with each $(( )) as a number."""
    for sub in sorted(sums(subs), key=lambda item: -item["start"]):
        text = text[:sub["start"]] + "1" + text[sub["end"]:]
    return text


def shifted(outer, subs):
    """Return the substitutions with their places as they are once each $(( )) is a number (with_sums)."""
    cut = [(sub["start"], sub["end"] - sub["start"] - 1) for sub in sums(subs)]
    return [{**sub, "start": sub["start"] - sum(n for at, n in cut if at < sub["start"]),
             "end": sub["end"] - sum(n for at, n in cut if at < sub["start"])} for sub in outer]


def shadowed(text):
    """Say whether a command text shadows a name (gate_reads.shadows); too many substitutions raise OutOfTime."""
    found, plain, _ = scan(text)
    limit_substitutions(len(found))
    return gate_reads.shadows(plain)


def constructs(text):
    """Return each construct in a command text that the gate refuses unread (values counted as read)."""
    return judged(text)[0]


def refusals(found):
    """Return the refusal for the constructs the gate refuses unread, else an empty list."""
    return [REFUSAL.format(what=", ".join(NAMES[item] for item in found))] if found else []


def shell_arguments(rest):
    """Return (index of the first word after a shell's options, whether -c was given): as loop_gate reads them."""
    index, command = 0, False
    while index < len(rest):
        token = rest[index]
        if token == "--":
            index += 1
            break
        if len(token) < 2 or token[0] not in "-+":
            break
        index += 1
        if token.startswith("--"):
            index += 1 if token in ("--rcfile", "--init-file") else 0
            continue
        for letter in token[1:]:
            index += 1 if letter in "oO" else 0
            command = command or letter == "c" and token[0] == "-"
    return index, command


def runs_shell(words, program_name):
    """Say whether the words run a shell or eval, directly or behind env or command (and their options)."""
    while words and program_name(words[0]) in ("env", "command"):
        words = words[1:]
        while words and (words[0].startswith("-") or "=" in words[0]):
            words = words[1:]
    return bool(words) and (program_name(words[0]) in SHELLS or words[0] == "eval")


def positional(tokens, program_name):
    """Return the shell's name when the words are sh|bash|dash|zsh|ksh -c SCRIPT with arguments after it, else None."""
    name = program_name(tokens[0]) if tokens else ""
    if name not in SHELLS:
        return None
    index, command = shell_arguments(tokens[1:])
    return name if command and index + 1 < len(tokens) - 1 else None
