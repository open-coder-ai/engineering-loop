"""A shell -c script's arguments that reach the plugin through a writer the script names (for gate_trust)."""
import os
import re

import gate_trust
import gate_unread
from gate_base import SHELLS
from gate_shell import inner_command, program_name

POSITIONAL_USE = re.compile(r"\$(?:[@*0-9]|\{[@*0-9])")
POSITIONAL_ZERO = re.compile(r"\$(?:0\b|\{0\})")
POSITIONAL_REDIRECT = re.compile(r">>?\s*[\"']?\$(?:[@*0-9]|\{[@*0-9])")
SCRIPT_WRITERS = frozenset(("cp", "ln", "install", "tee", "truncate", "touch", "mkdir", "mkfifo", "mknod", "dd", "sed",
                            "rsync", "rm", "mv", "chmod", "chattr", "chown", "chgrp", "setfacl", "shred", "unlink",
                            "rmdir", "tar", "scp"))


def positional_plugin(words, folder):
    """Return the refusal for a shell -c (the words of the whole command) whose arguments reach the plugin.

    `bash -c 'echo x | tee "$@"' _ <plugin file>` writes the file its argument names; the gate reads the script and the
    arguments apart, so no command it judges holds the path. The arguments after the script (braces expanded,
    $CLAUDE_SKILL_DIR and $CLAUDE_PLUGIN_ROOT filled, $0 left out unless the script reads it) are judged as the
    arguments of each writer the script names (a word of the writers list, an interpreter, or a redirect to a
    positional), and only when the script holds a positional ($@, $*, $1 ...). A script with no positional, or one that
    names no writer, reads them.
    """
    if program_name(words[0]) not in SHELLS or inner_command(words) is None:
        return []
    script, args = inner_command(words), words[gate_unread.shell_arguments(words[1:])[0] + 2:]
    if not args or not POSITIONAL_USE.search(script):
        return []
    names = {os.path.basename(word) for word in re.split(r"[\s;&|()<>`'\"{}]+", script) if word}
    found = [name for name in sorted(names) if name in SCRIPT_WRITERS]
    if any(gate_trust.language(name) for name in names) or POSITIONAL_REDIRECT.search(script):
        found.append("tee")  # an interpreter's code or a redirect writes what its words name: every word counts
    args = [gate_trust.filled(arg) for arg in (args if POSITIONAL_ZERO.search(script) else args[1:])]
    return list(dict.fromkeys(refusal for name in found for refusal in gate_trust.plugin_words(name, args, folder)))
