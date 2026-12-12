"""Read the run-time parts (variables, globs, substitutions) of a git config command line for the loop gate."""
import gate_config
import re
from gate_base import UNREAD_WORD


INCLUDE_KEY = re.compile(r"^include(?:if\..+)?\.path$", re.IGNORECASE)



IFS_WORD = re.compile(r"(?<![A-Za-z0-9_])IFS(?![A-Za-z0-9_])")



# The principle of every rule below that reads a git config command: any expansion the reader cannot resolve with
# certainty is treated as a run-time part, which can be anything, core.bare included. A value known from an assignment
# in the same line is resolved (and split as bash splits it) only while IFS is untouched; an unknown one, a quoted one
# in the key place, or any one with IFS changed, is a wildcard (a key) or a refusal (an option or a subcommand).
RUNTIME_PART = re.compile(r"\\.*|\$\{[^}]*\}?|\$\([^)]*\)?|\$\w+|\$[@*#?!$-]|`[^`]*`?|\[[^\]]*\]?|\{[^}]*\}?|[*?$`{\[]")


EXPANDED = re.compile(r"\$\{?(\w+)")


SUBSTITUTED = re.compile(r"\$(?!\w|\{)|`")  # what is left of a $(...) or a backtick once the gate has read the line


def unquoted_expansions(text):
    """Return the names of the variables a command's text expands outside quotes, and "(" for an unquoted $(...) or
    backtick: the words bash splits at blanks. A $'...' word is quoted (its escapes are not expansions)."""
    found, at, quote, ansi = set(), 0, "", False
    while at < len(text):
        char = text[at]
        if quote == "'":
            at += 1 if char == "\\" and ansi else 0
            quote = "" if char == "'" and not (at and text[at - 1] == "\\" and ansi) else quote
        elif char == "\\":
            at += 1
        elif quote == '"':
            quote = "" if char == '"' else quote
        elif char in "'\"":
            quote, ansi = char, False
        elif char == "$" and text[at + 1:at + 2] == "'":
            quote, ansi, at = "'", True, at + 1
        elif char == "`":
            found.add("(")
        elif char == "$":
            named = re.match(r"\$\{?(\w+)", text[at:])
            found.add(named.group(1) if named else "(")
        at += 1
    return found


def resplit(args, text):
    """Return a git config command's words as bash splits them. A word of the options, an option's value or the key that
    holds blanks and is not written out in quotes in the text came from an unquoted expansion: it is several words.
    The values after the key stay as they are."""
    if not unquoted_expansions(text):
        return args
    for _ in range(3):
        values = list(gate_config.parse(args).names[1:])
        words, changed = [], False
        for token in args:
            if token in values:
                values.remove(token)
                words.append(token)
            elif re.search(r"\s", token) and not re.search(rf"(?<![=\w])([\"']){re.escape(token)}\1", text):
                words += token.split()
                changed = True
            else:
                words.append(token)
        args = words
        if not changed:
            break
    return args


def could_name(word, whole, expanded=frozenset()):
    """Say whether a config key or section word names `whole` (core.bare or core), case folded as git does. A word with
    run-time parts (a variable, a substitution, a glob, a brace, an escape of $'...') is a pattern, each part any text,
    and an escape ends it (a NUL does): `core.$X`, `$K` and `c${O}re.bare` can name core.bare; `user.${K}` and
    `submodule.$name.url` cannot. With an unquoted expansion in it (`expanded`: the names unquoted_expansions found)
    bash may split it, so only the text before its first run-time part must begin `whole`."""
    word = word.strip()
    if not UNREAD_WORD.search(word):
        return re.fullmatch(re.escape(whole), word, re.IGNORECASE) is not None
    if any(name in expanded for name in EXPANDED.findall(word)) or "(" in expanded and SUBSTITUTED.search(word):
        first = UNREAD_WORD.search(word)
        return whole.startswith(word[:first.start()].lower())
    pattern = ".*".join(re.escape(part) for part in RUNTIME_PART.split(word))
    return re.fullmatch(pattern, whole, re.IGNORECASE) is not None


def standalone(token, text):
    """Say whether a word is written in a command's text as a word of its own (not in an assignment or in quotes)."""
    return re.search(rf"(?:^|(?<=[\s;|&(])){re.escape(token)}(?=$|[\s;|&)])", text) is not None


def resolved_word(token, text, strict=False):
    """Say whether a word is in no way written in a command's text (not as a word, not in quotes, no $ left in it): it
    is what an assignment or an eval's text resolved it to."""
    if "$" in token or standalone(token, text):
        return False
    return strict or not re.search(rf"([\"']){re.escape(token)}\1", text)  # under an eval a quoted value splits too


def plain_config_read(args, text=None):
    """Say whether a git config command only reads: --get*, --list, or one literal key with no value. With the text,
    every word must be written out in it (a word that came out of an expansion may be several)."""
    parsed = gate_config.parse(args)
    return parsed.action in ("get", "list") or (
        parsed.action is None and len(parsed.names) == 1 and not UNREAD_WORD.search(parsed.names[0])
        and (text is None or all(standalone(token, text) for token in args)))


def config_unread_word(args, expanded=frozenset(), hypothetical=False):
    """Return the first word of a git config command that is built at run time and can mean what the gate guards, else
    ''. An option word (--fil$(echo e), $A) is one whatever it holds, and so is the value of an option when it holds an
    unquoted expansion (bash splits it). A key or a section word is one when, as a pattern, it can name core.bare (or
    core); a plain read (--get*, --list) is none.

    The value of the key is free: `git config user.name "$NAME"` passes. A quoted option value is free (--file "$F").
    """
    parsed = gate_config.parse(args)
    if parsed.action in ("get", "list"):
        return ""
    for token in args:
        if token == "--":
            break
        if token.startswith("-") and UNREAD_WORD.search(token.partition("=")[0]):
            return token
    odd = "" if hypothetical else next(iter(parsed.unreadable), "")  # judged as config's words, not as config's
    if parsed.action in ("rename-section", "remove-section"):
        keys, whole = (parsed.names[:2] if parsed.action == "rename-section" else parsed.names[:1]), "core"
    else:
        keys, whole = parsed.names[:1], "core.bare"
    word = next((name for name in keys if UNREAD_WORD.search(name) and could_name(name, whole, expanded)), "")
    spare = list(parsed.names)
    for token in args:  # an option's value (--file F, --type T, --file=F) is split by bash when it is unquoted
        value = token.partition("=")[2] if token.startswith("--") else token
        if token in spare:
            spare.remove(token)
        elif UNREAD_WORD.search(value) and not word and not odd and (
                any(name in expanded for name in EXPANDED.findall(value))
                or "(" in expanded and SUBSTITUTED.search(value)):
            word = token
    return odd or word


def bare_write(args, expanded=frozenset()):
    """Return (named, filed) for a git config command that writes what can be core.bare: the key, or a section renamed
    into or out of core (or removed, with --file), each read as could_name reads it, run-time parts included.
    filed: --file, -f or --file= is given, so the write may land in any repo's config (a link made by the same command,
    a glob, a variable, stdin): named and filed together refuse it in any folder."""
    parsed = gate_config.parse(args)
    filed = bool(parsed.files)
    if not gate_config.writes(parsed):
        return False, filed
    names = [name.strip() for name in parsed.names]
    if filed and (parsed.action == "edit" or names and INCLUDE_KEY.match(names[0])):
        return True, filed  # --edit with a file opens an editor of the agent's choosing; an include may name core.bare
    if parsed.action == "rename-section":
        keys, whole = names[:2], "core"
    elif parsed.action == "remove-section" and filed:
        keys, whole = names[:1], "core"
    else:
        keys, whole = names[:1], "core.bare"
    return any(could_name(name, whole, expanded) for name in keys), filed
