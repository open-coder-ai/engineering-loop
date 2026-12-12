"""Grade WHICH command a session ran (tools/skill_eval.py): the `commands` check, and the commands of a transcript.

A case's `commands` check names rules; a rule matches one shell statement. `ran` rules must each match a statement the
session ran; `never` rules must match none. A rule is {"program": name, "has": [words], "lacks": [words]}: the program
is the script's file name (`check_task.py`, however it was reached: `python3 path/check_task.py`) or the command word
(`git`); `has` words must all be arguments (a `--flag=value` counts as `--flag`); `lacks` words must all be absent.
Words are matched whole, never as part of text: `stamp` does not match `stamp-folder`, a comment or an argument that
only mentions `git` is not a `git` command. The transcript is read, never run.
"""
import json
import os
import re
import shlex

TRANSCRIPT_BYTES = 1 << 26
LOOKS_LIKE_PYTHON = re.compile(r"^(python|py)[0-9.]*(\.exe)?$")
WRAPPERS = {"env", "command", "nohup", "sudo", "time"}
SHELLS = {"bash", "sh", "zsh"}
HEREDOC = re.compile(r"<<-?\s*[\"']?(\w+)[\"']?")
ASSIGNMENT = re.compile(r"^[A-Za-z_]\w*=")
RULE_KEYS = {"program": str, "has": list, "lacks": list}


class CannotCheck(Exception):
    """The input cannot be judged (unreadable, too large, malformed, missing or past a deadline); never a pass."""


def split_line(line):
    """Return the shell statements of one line as lists of words (`;`, `&&`, `||`, `|` and `&` end one)."""
    try:
        lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        words = list(lexer)
    except ValueError:
        words = line.split()
    found, now = [], []
    for word in words:
        if word and set(word) <= set(";&|()"):
            found, now = found + [now], []
        else:
            now.append(word)
    return [statement for statement in found + [now] if statement]


def statements(command):
    """Return every statement of a shell command or script as a list of words; a here-document's body is text."""
    found, until = [], None
    for line in command.replace("\\\n", " ").splitlines():
        if until is not None:
            until = None if line.strip() == until else until
            continue
        found += split_line(line)
        here = HEREDOC.search(line)
        until = here.group(1) if here else None
    return found


def program_of(words):
    """Return (program, arguments) of one statement: `python3 -I x/check_task.py a b` is (check_task.py, [a, b])."""
    words = list(words)
    while words and (ASSIGNMENT.match(words[0]) or os.path.basename(words[0]) in WRAPPERS):
        words.pop(0)
    if not words:
        return "", []
    name = os.path.basename(words[0])
    if LOOKS_LIKE_PYTHON.match(name):
        rest = words[1:]
        while rest and rest[0].startswith("-"):
            rest.pop(0)
        return (os.path.basename(rest[0]), rest[1:]) if rest else (name, [])
    return name, words[1:]


def nested(command):
    """Return every statement of a command, a `bash -c "..."` string opened into its own statements."""
    found = []
    for words in statements(command):
        found.append(words)
        name = os.path.basename(words[0]) if words else ""
        if name in SHELLS and "-c" in words[1:] and words.index("-c") + 1 < len(words):
            found += nested(words[words.index("-c") + 1])
    return found


def word_held(word, arguments):
    """Say whether an argument is the word, or `--flag=value` for the word `--flag`."""
    return any(item == word or (word.startswith("--") and item.startswith(word + "=")) for item in arguments)


def rule_matches(rule, words):
    """Say whether one statement (a list of words) is what a rule names."""
    name, arguments = program_of(words)
    return name == rule["program"] and all(word_held(word, arguments) for word in rule.get("has", [])) \
        and not any(word_held(word, arguments) for word in rule.get("lacks", []))


def describe(rule):
    """Return a rule as the text of a command: `check_task.py record --folder`, or `... (without --folder)`."""
    text = " ".join([rule["program"], *rule.get("has", [])])
    return text + (f" (without {' or '.join(rule['lacks'])})" if rule.get("lacks") else "")


def check_commands(spec, ctx):
    """The session ran every `ran` rule's command and none of the `never` rules': a command is found by its program
    and whole words, in the Bash tool calls of its transcript (a sample: in its script)."""
    if ctx.get("commands") is None:
        raise CannotCheck("cannot check: the case reads the commands a session ran and no transcript was given")
    ran = [words for command in ctx["commands"] for words in nested(command)]
    for rule in spec.get("never", []):
        if any(rule_matches(rule, words) for words in ran):
            return f"ran `{describe(rule)}`, a command the case refuses"
    for rule in spec.get("ran", []):
        if not any(rule_matches(rule, words) for words in ran):
            return f"never ran `{describe(rule)}`" + ("" if ran else " (no command at all)")
    return None


def command_problems(spec, at):
    """Return the defects of a `commands` check's rules: a missing list, an unknown field, a word that is not text."""
    found = []
    for name in ("ran", "never"):
        for index, rule in enumerate(spec.get(name, [])):
            where = f"{at}: {name}[{index}]"
            if not isinstance(rule, dict) or not isinstance(rule.get("program"), str) or not rule["program"].strip():
                found.append(f"{where}: must be an object with a `program` text")
                continue
            found += [f"{where}: unknown field `{key}`" for key in rule if key not in RULE_KEYS]
            found += [f"{where}: `{key}` must be a list of words" for key in ("has", "lacks") if key in rule and not (
                isinstance(rule[key], list) and all(isinstance(word, str) and word for word in rule[key]))]
    if not spec.get("ran") and not spec.get("never"):
        found.append(f"{at}: needs a `ran` or a `never` rule")
    return found


def commands_of_script(script):
    """Return the commands of a sample's script: the script itself, one command to read."""
    return [script]


def commands_of_paths(paths, expect):
    """Return the Bash commands a session's transcripts record, or None when no check of the case reads them."""
    if not any(spec.get("check") == "commands" for spec in expect):
        return None
    found = []
    for path in paths:
        if os.path.getsize(path) > TRANSCRIPT_BYTES:
            raise CannotCheck(f"cannot check transcript {path}: over {TRANSCRIPT_BYTES} bytes")
        with open(path, "rb") as handle:
            for raw in handle:
                try:
                    row = json.loads(raw.decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    continue
                message = row.get("message") if isinstance(row, dict) else None
                content = message.get("content") if isinstance(message, dict) else None
                found += [block["input"]["command"] for block in content if isinstance(block, dict)
                          and block.get("type") == "tool_use" and block.get("name") == "Bash"
                          and isinstance(block.get("input"), dict) and isinstance(block["input"].get("command"), str)
                          ] if isinstance(content, list) else []
    return found
