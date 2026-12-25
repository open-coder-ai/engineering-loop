"""Refuse a project_step.py or project_run.py command whose environment names another loop home or specs repo than
the session's own, and a run_in_checkout.py or run_in_worktree.py command that sets what the driver sets for an item
session (ENGINEERING_LOOP_ALLOWED, ENGINEERING_LOOP_FEATURE, CLAUDE_PROJECT_DIR).

A step reads its records (state.json, status.json) from ENGINEERING_LOOP_HOME and the specs repo. A command that
sets either to a folder the caller wrote could hand a step a forged record. So the variable may not be set for a
step: as a prefix (VAR=x python project_step.py ...), through env (env VAR=x ..., env -u VAR, env -i), or by an
earlier assignment, export or unset in the same command line. A value equal to the session's own passes. Where the
session sets no ENGINEERING_LOOP_HOME the loop's home is a folder in the person's home folder, so HOME (and
USERPROFILE) may not be set for a step either. Not seen: a variable set by a file the shell sources, by `declare`
or `set -a`, by `export -n`, `read` or `printf -v` and a later export, by `export VAR+=` or an export whose name a
variable holds, a step run through xargs or from an interpreter's own code, a copy of the script under another
name, or a variable set inside a script the command runs (gate-layers.md).
"""
import os
import re
import shlex

import loop_paths
import person_step

OWN_NAMES = {"run_in_checkout.py": ("ENGINEERING_LOOP_ALLOWED",),  # what the driver sets for an item session: the
             "run_in_worktree.py": ("ENGINEERING_LOOP_FEATURE", "CLAUDE_PROJECT_DIR")}  # script reads it from the env
SCRIPTS = ("project_step.py", "project_run.py", "check_backlog.py", "loop_features.py", "close_review.py",
           "preflight_accept.py") + tuple(OWN_NAMES)  # + grant
NAMES = ("ENGINEERING_LOOP_HOME", loop_paths.ENV_SPECS)
EVERY_NAME = NAMES + ("HOME", "USERPROFILE") + tuple(name for names in OWN_NAMES.values() for name in names)
HOME_NAMES = ("HOME", "USERPROFILE")  # where the loop's home is when ENGINEERING_LOOP_HOME is not set
NOTED = "<step-env>"  # in the gate's variables: {name: value or None} of each earlier assignment, export or unset
REFUSAL = ("{script} with {name} set in the command: a step reads its records from the session's own loop home and "
           "specs repo. Run it without setting {name} (as a prefix, through env, or by an earlier export, "
           "assignment or unset in the same command line).")
OWN_REFUSAL = ("{script} with {name} set in the command: the driver sets {name} for an item session, and the script "
               "runs what it names. Run it without setting {name} (as a prefix, through env, or by an earlier "
               "export, assignment or unset in the same command line).")


def refusal(script, name):
    """Return the refusal for a step run with one of the variables changed."""
    own = name in OWN_NAMES.get(script, ())
    return (OWN_REFUSAL if own else REFUSAL).format(script=script, name=name)


def same(name, value):
    """Say whether a value given to one of the variables is the session's own."""
    own = os.environ.get(name)
    if value is None or "$" in value or "`" in value:
        return False
    if name in HOME_NAMES:
        return own is not None and os.path.realpath(value) == os.path.realpath(own)
    if own is None:
        return name == NAMES[0] and os.path.realpath(os.path.expanduser(value)) == os.path.realpath(loop_paths.home())
    return value == own or os.path.realpath(os.path.expanduser(value)) == os.path.realpath(os.path.expanduser(own))


def long_form(word, full):
    """Say whether a word is GNU env's long option `full` or an abbreviation of it (--uns=NAME, --ignore-env): env
    takes any prefix of an option name that no other option shares, and an ambiguous one makes env fail, so a prefix
    that clears or unsets is read as the whole option."""
    name = word.partition("=")[0]
    return len(name) >= 3 and name.startswith("--") and full.startswith(name)


def short_cluster(word):
    """Return (the option letters of a cluster of env's short options, the value of its -u) for a word such as -i,
    -0i, -iu or -uNAME; a letter that takes a value (u, C, S, a) ends the letters, and what follows it is its value."""
    if not re.fullmatch(r"-[0-9A-Za-z_]+", word):
        return "", ""
    letters = ""
    for at, char in enumerate(word[1:], 1):
        letters += char
        if char in "uCSa":
            return letters, word[at + 1:] if char == "u" else ""
    return letters, ""


def prefixes(full):
    """Return a regex that matches the long option `full` and each abbreviation of it down to --x (GNU env)."""
    return "(?:" + "|".join(re.escape(full[:size]) for size in range(3, len(full) + 1)) + ")(?![\\w-])"


def noted(variables, setting=None, unset=()):
    """Note in the gate's variables each of the two names an assignment, an export or an unset changes."""
    kept = dict(variables.get(NOTED) or {})
    kept.update({name: value for name, value in (setting or {}).items() if name in EVERY_NAME})
    kept.update({name: None for name in unset if name in EVERY_NAME})
    if kept:
        variables[NOTED] = kept


def changed(raw, tokens, env, variables):
    """Return (script, variable) when a simple command runs a step with one of the two variables changed, else None.

    raw: its words as typed; tokens: the same unwrapped; env: its NAME=value prefix; variables: the gate's.
    """
    try:
        called = person_step.script_call(tokens, SCRIPTS) if tokens else None
    except (IndexError, ValueError):
        called = None
    if not called:
        return None
    names = (NAMES if NAMES[0] in os.environ else NAMES + HOME_NAMES) + OWN_NAMES.get(called[0], ())
    given = {**(variables.get(NOTED) or {}), **{name: value for name, value in env.items() if name in names}}
    for name in names:
        if name in given and not same(name, given[name]):
            return called[0], name
    if raw and os.path.basename(raw[0]).lower() in ("env", "env.exe"):
        for at, word in enumerate(raw[1:], 1):
            letters, value = short_cluster(word)
            if word == "-" or "i" in letters or long_form(word, "--ignore-environment"):
                return called[0], NAMES[0]
            unsets = long_form(word, "--unset")
            named = raw[at + 1] if ("u" in letters and not value or unsets and "=" not in word) \
                and at + 1 < len(raw) else word.partition("=")[2] if unsets and "=" in word else value or None
            if named in names:
                return called[0], named
            if word.partition("=")[0] in names and not same(*word.partition("=")[::2]):
                return called[0], word.partition("=")[0]
            if not word.startswith("-") and "=" not in word:
                break
    return None


MARKERS = ("CLAUDECODE", "AI_AGENT", "CHOCK_AGENT_COMMIT")  # what tells a person's step it runs in an agent's shell
_M = "(?:" + "|".join(MARKERS) + ")"
CLEARING = re.compile(
    r"\benv\b(?!:)[^|;&\n]*\s(?:-[0A-Za-z]*i[0A-Za-z]*(?![\w-])|-(?=\s)|"
    + prefixes("--ignore-environment") + ")"  # env -i
    r"|\benv\b[^|;&\n]*\s(?:-[0A-Za-z]*u\s*|" + prefixes("--unset") + r"[= ]\s*)['\"]?" + _M + r"\b"  # env -u NAME
    r"|\bunset\b[^|;&\n]*\b" + _M + r"\b"  # unset NAME
    r"|\bexport\b[^|;&\n]*\s-[A-Za-z]*n[A-Za-z]*\s[^|;&\n]*\b" + _M + r"\b"  # export -n NAME
    r"|\b(?:declare|typeset)\b[^|;&\n]*\s(?:\+[A-Za-z]*x|-[A-Za-z]*n)[A-Za-z]*\s[^|;&\n]*\b" + _M + r"\b"  # +x, -n
    r"|(?<![A-Za-z0-9_])" + _M + r"\+?=(?!1(?:[\s;&|)]|$))"  # NAME= or NAME=anything but CLAUDECODE's own 1
)
_INTERPRETER = r"(?:python[\d.]*|py|node(?:js)?|ruby|perl|php|deno|bun|lua|bash|sh|zsh|dash|ksh)"
_RUN = r"(?<![\w.-])" + _INTERPRETER  # a command word, not the extension of a file name (lift.py, run.sh)
CODE_NAMING = re.compile(
    _RUN + r"\b[^|;&\n]*\s-[A-Za-z]*[ceE]\b"  # inline code: python -c, node -e, perl -e, bash -c
    r"|" + _RUN + r"\b[^;&\n]*<<"  # a heredoc or here-string fed to an interpreter
    r"|\|\s*" + _INTERPRETER + r"\b(?:\s+-\S*)*\s*(?:[;&|\n]|\Z)")  # a script piped into an interpreter's stdin
SCRIPT_WRITTEN = re.compile(r"\.(?:py|php|lua|sh|bash|zsh)\b[^;&\n]*<<")  # a heredoc written to a script
ENVIRONMENT = re.compile(r"environ|process\.env|\bENV\b")
# What does more to an environment than a plain read of it, whichever name it is given at run time.
WHOLE_DICT = re.compile(
    r"\.\s*(?:pop|popitem|clear|update|items|copy|__delitem__|__setitem__)\s*\(|\bdel\s|\bdict\s*\(")
TOUCHES = re.compile(
    r"\*\*\s*(?:\w+\.)*environ\b|\benviron\s*(?:\[[^\]\n]*\]\s*)?(?:[+|]?=(?!=))|\b(?:putenv|unsetenv|setenv|delenv)\b"
    r"|[(,]\s*env\s*=(?!=)|\bunset\b|\benv\s+-|\bdelete\s+process\.env")


SEARCHES = re.compile(r"(?<![\w.-])(?:grep|rg)(?![\w.-])")


def touches_environment(text):
    """Say whether a script's text does more to an environment than read it: removes, copies, rewrites or replaces."""
    return bool(TOUCHES.search(text) or ENVIRONMENT.search(text) and WHOLE_DICT.search(text))


CLEARING_REFUSAL = ("person step: this command clears or changes the marker that tells a person's step it runs in an "
                    "agent's shell ({marker}); a person's step ({step}) is a person's, at a terminal, and no "
                    "agent command needs it. Run it without setting, blanking or unsetting {marker} (env -u, env -i, "
                    "NAME=, unset).")


def linked_step(command):
    """Return the name of a person's step script that a word of the command is a link to or a copy of (the same real
    path, or the same bytes, as the plugin's own file), else None: a step under another name is still the step."""
    folder = os.path.dirname(os.path.abspath(person_step.__file__))
    ours = {name: os.path.realpath(os.path.join(folder, name)) for name in person_step.STEPS}
    for word in dict.fromkeys(re.findall(r"""[^\s'"<>|;&()=]+""", command)):
        path = os.path.realpath(os.path.expanduser(word))
        if not os.path.isfile(path) or os.path.getsize(path) > 2_000_000:
            continue
        for name, real in ours.items():
            if path == real:
                return name
            try:
                with open(path, "rb") as mine, open(real, "rb") as theirs:
                    if mine.read() == theirs.read():
                        return name
            except OSError:
                continue
    return None


# the programs a line with a text search may hold beside it, for the search's pattern to be left out
BESIDE = ("grep", "rg", "head", "tail", "wc", "cat", "ls", "echo")
RUNS_OPTION = ("--pre", "-O", "--open-files-in-pager")  # an option of a search that starts a program


def without_patterns(command):
    """Return the line with the pattern of each plain text search taken out: what a search looks for changes nothing.

    Only for a line that is nothing but searches and a few programs that print, joined by ; && || or a pipe, with no
    substitution, redirection, assignment or second line. Any other line is returned as it is, and read whole."""
    if not SEARCHES.search(command) or re.search(r"[$`<>\n\\(){}]", command):
        return command
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|")
        lexer.whitespace_split, lexer.commenters = True, ""
        tokens = list(lexer)
    except ValueError:
        return command
    said, words = [], []
    for token in [*tokens, ";"]:
        if token not in (";", "&&", "||", "|"):
            if set(token) <= set(";&|"):
                return command
            words.append(token)
            continue
        start = 2 if words[:2] == ["git", "grep"] else 1 if words[:1] in (["grep"], ["rg"]) else 0
        if words and not (start or words[0] in BESIDE) or any(word.startswith(RUNS_OPTION) for word in words):
            return command
        if start:
            at = next((at for at in range(start, len(words)) if not words[at].startswith("-")), None)
            words = words if at is None else words[:at] + words[at + 1:]
        said += [shlex.join(words), token]
        words = []
    return " ".join(said)


def clearing(command):
    """Return the refusal for a command line that clears or sets an agent marker (CLAUDECODE, AI_AGENT,
    CHOCK_AGENT_COMMIT), whatever the command runs (owner decision, 2026-12-17): a wrapper script, a link or a copy of
    a step, xargs and `env -i git commit` (which hides the agent from the loop's git hooks) are no way round it, and
    no correct agent command clears the markers. In a shell -c or `script -c` string too. A text reading."""
    command = without_patterns(command or "")
    found = CLEARING.search(command)
    if not found and CODE_NAMING.search(command):
        found = re.search(_M, command or "")  # an interpreter's code that names a marker can pop it
    if not found and SCRIPT_WRITTEN.search(command):  # a script this command writes may be run by it
        found = touches_environment(command) and re.search(_M, command)
    if not found:
        return []
    step = next((name for name in person_step.STEPS if name in command), None) or linked_step(command) or "any step"
    marker = next((name for name in MARKERS if name in found.group(0)), None) or next(
        (name for name in MARKERS if name in command), MARKERS[0])
    return [CLEARING_REFUSAL.format(marker=marker, step=step)]
