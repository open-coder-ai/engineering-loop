"""A shell -c script's arguments, put where the script uses them, or judged against its writers (for gate_trust)."""
import os
import re
import shlex

import gate_trust
import gate_unread
from gate_base import SHELLS
from gate_shell import inner_command, program_name

POSITIONAL_USE = re.compile(r"\$(?:[@*0-9]|\{[@*0-9])")
POSITIONAL_ZERO = re.compile(r"\$(?:0\b|\{0\})")
POSITIONAL_REDIRECT = re.compile(r">[>|]?\s*[\"']?\$(?:[@*0-9]|\{[@*0-9])")
SCRIPT_WRITERS = frozenset(("cp", "ln", "install", "tee", "truncate", "touch", "mkdir", "mkfifo", "mknod", "dd", "sed",
                            "rsync", "rm", "mv", "chmod", "chattr", "chown", "chgrp", "setfacl", "shred", "unlink",
                            "rmdir", "tar", "scp"))


PLUGIN_MARK = "engineering-loop plugin this gate runs from"  # in gate_trust.PLUGIN_REFUSAL
POSITION = re.compile(r"(\")?\\?\$(?:(\d)|\{(\d+)\}|([@*])|\{([@*])\})(\")?")
# What substitution cannot model: shift, set --, $#, ${@:2}, ${1:-x}, eval, a function, a loop over the arguments, a
# variable set from one, a positional inside a command substitution or fed by a here-string. Such a script keeps the
# conservative reading (positional_plugin).
POS = r"\$[@*\d{]"
UNMODELLED = re.compile(r"\bshift\b|\bset\s+--|\$#|\$\{(?:[@*#!]|\d+)[^}\d]|\beval\b|\(\)\s*\{|\bfunction\s+\w|"
                        r"\bfor\s+\w+\s+in\b[^;]*\$|\b\w+=[\"']?" + POS + r"|\$\(.*" + POS + r"|`[^`]*" + POS +
                        r"|<\(.*" + POS + r"|<<<.*" + POS)


def shell_parts(words):
    """Return (script, the arguments after it, $0 first) of a shell -c command's words, else None."""
    if not words or program_name(words[0]) not in SHELLS or inner_command(words) is None:
        return None
    return inner_command(words), words[gate_unread.shell_arguments(words[1:])[0] + 2:]


def positional_script(words):
    """Return the script of a shell -c with its arguments put where it uses them, or None when it has none to put.

    $1..$9 and ${N} become the argument (quoted), "$@", $@, $*, "$*" and ${@} the arguments after $0 joined by spaces,
    $0 the first argument (only where the script reads it); one with no such argument becomes empty. A positional
    inside a longer double-quoted word is put in unquoted. The caller judges the result with the rules every command
    gets, so an argument is judged as the word it becomes: a source of a copy only reads. None for a script with no
    positional or no argument, and for one that UNMODELLED names (positional_plugin judges it).
    """
    parts = shell_parts(words)
    if parts is None or not parts[1] or not POSITIONAL_USE.search(parts[0]) or UNMODELLED.search(parts[0]):
        return None
    args = parts[1]

    def put(found):
        number, many = found.group(2) or found.group(3), found.group(4) or found.group(5)
        raw = " ".join(args[1:]) if many else args[int(number)] if int(number) < len(args) else ""
        left, right = found.group(1), found.group(6)
        whole = bool(left and right)
        if many and bool(left) != bool(right) or '"' in raw and not whole and (many or not (left or right)):
            raise ValueError("a positional inside a longer double-quoted word")
        if whole or not (left or right):
            return " ".join(map(shlex.quote, args[1:])) if many else shlex.quote(raw) if raw else ""
        return (left or "") + re.sub(r'(["$`\\])', r"\\\1", raw) + (right or "")
    try:
        return POSITION.sub(put, parts[0])
    except ValueError:
        return None


def positional_plugin(words, folder):
    """Return the refusal for a shell -c (the words of the whole command) whose arguments reach the plugin.

    The conservative reading, for a script positional_script cannot model: every argument is judged as an argument of
    every writer the script names, so its place (a copy's source or destination) is lost.

    `bash -c 'echo x | tee "$@"' _ <plugin file>` writes the file its argument names; the gate reads the script and the
    arguments apart, so no command it judges holds the path. The arguments after the script (braces expanded,
    $CLAUDE_SKILL_DIR and $CLAUDE_PLUGIN_ROOT filled, $0 left out unless the script reads it) are judged as the
    arguments of each writer the script names (a word of the writers list, an interpreter, or a redirect to a
    positional), and only when the script holds a positional ($@, $*, $1 ...). A script with no positional, or one that
    names no writer, reads them.
    """
    parts = shell_parts(words)
    if parts is None or not parts[1] or not POSITIONAL_USE.search(parts[0]):
        return []
    script, args = parts
    names = {os.path.basename(word) for word in re.split(r"[\s;&|()<>`'\"{}]+", script) if word}
    found = [name for name in sorted(names) if name in SCRIPT_WRITERS]
    if any(gate_trust.language(name) for name in names) or POSITIONAL_REDIRECT.search(script):
        found.append("tee")  # an interpreter's code or a redirect writes what its words name: every word counts
    args = [gate_trust.filled(arg) for arg in (args if POSITIONAL_ZERO.search(script) else args[1:])]
    return list(dict.fromkeys(refusal for name in found for refusal in gate_trust.plugin_words(name, args, folder)))


def plugin_only(found):
    """Return the findings that are a write to the plugin: the rule that holds in every folder, known repo or not."""
    return [item for item in found if PLUGIN_MARK in item]
