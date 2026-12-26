"""Refuse a command line that runs code built at run time beside a protected git setting, for the loop gate."""
import gate_config
import re
from gate_base import EVAL_WORD
from gate_gitconfig_runtime import IFS_WORD
from gate_gitconfig_text import known_values, plain_text
from gate_heredoc import write_hint
from gate_shell import run_time_bindings, shell_words


PROTECTED_TEXT = re.compile(
    r"core\.(?:bare|worktree|hookspath|sshcommand|fsmonitor)|include(?:if\.[^\s]*)?\.path|extensions\.refstorage|"
    r"remote\.[^\s.]*\.(?:push)?url|url\.[^\s]*\.insteadof", re.IGNORECASE)  # keys the gate guards


BACKSTOP_REFUSAL = ("the line names a git setting the gate guards ({key}) and runs git with a subcommand that is not "
                    "written out ({word}): the gate cannot tell whether it is config. Write the subcommand out.")


SHELL_NAME = r"(?:ba|da|z|k|fi|a|tc|c)?sh"


DYNAMIC = (
    EVAL_WORD,
    re.compile(rf"(?<![\w.-]){SHELL_NAME}(?![\w-])\s+(?:[^;|&\n]*?\s)?-[a-zA-Z]*c(?![\w-])"),  # a shell -c
    re.compile(rf"\|&?\s*(?:(?:sudo|env|exec|command|nohup)\s+(?:-\S+\s+)*)*(?:\S*/)?{SHELL_NAME}(?![\w.-])"),  # | sh
    re.compile(rf"(?<![\w.-]){SHELL_NAME}(?![\w-])[^;|&\n]*<<"),  # a here-string or heredoc into a shell
    re.compile(r"(?<![\w./-])(?:source|\.)\s+(?:<\(|\$\(|`)"),  # source of a substitution or a process substitution
    re.compile(r"(?<![\w-])set\s+--(?:\s[^;|&\n]*)?\$"),  # set -- followed by an expansion
    re.compile(r"\$\{![A-Za-z_]"),  # an indirect expansion
)


DYNAMIC_REFUSAL = ("the line runs code built at run time ({how}) and names a protected git setting or a git config "
                   "write anywhere in it ({what}), so the gate cannot tell what it runs. Write the command out, and "
                   "split a read of the setting into its own command.")


def dynamic_execution(text):
    """Return the first way a command text runs code built at run time: an eval or a shell -c whose text holds an
    expansion (a literal text is read as it is written), a pipe or a here-string into a shell, a source of a
    substitution, `set --` followed by an expansion, an indirect expansion; '' if none."""
    for index, pattern in enumerate(DYNAMIC):
        for found in pattern.finditer(text):
            if index > 1 or re.search(r"[$`]|<\(", text[found.end():]):
                return found.group(0).strip()[:40]
    return ""


def config_write_in(text):
    """Say whether a text spells a `git ... config` that writes a key that is not a plain literal word: the key built
    (core.%s, $k) or several words, or a write action. A key that is one literal word that no protected key matches
    (user.name) cannot set a protected one."""
    for match in re.finditer(r"\bgit\b[^;|&\n]*?\bconfig\b([^;|&\n)`]*)", text):
        parsed = gate_config.parse(shell_words("x " + match.group(1), 1))
        if parsed.action in ("get", "list") or not (gate_config.writes(parsed) or len(parsed.names) > 1):
            continue
        key = parsed.names[0] if parsed.names else ""
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]*", key) or PROTECTED_TEXT.search(key):
            return True
    return False


def only_held_literals(line):
    """Say whether every eval of a line runs one quoted variable that the line sets to a literal text (printf -v, read
    <<<, NAME=), and the line never names IFS: the text is parsed as a command line, which splitting does not change."""
    text = plain_text(line)
    if IFS_WORD.search(text):
        return False
    evals = list(re.finditer(r"(?<![\w./$-])eval(?![\w])", line))
    if not evals or len(evals) != len(EVAL_WORD.findall(text)):
        return False
    bound = run_time_bindings(line)
    for found in evals:
        held = re.match(r"\s+\"\$\{?([A-Za-z_]\w*)\}?\"\s*(?:[;&|\n]|$)", line[found.end():])
        if not held or held.group(1) not in bound and known_values(held.group(1), line) is None:
            return False
    return True


def backstop(source):
    """Say whether a line names a protected git setting (core.bare, include.path, ...) and runs git with a subcommand
    that is not a plain literal word (a variable, a substitution, a glob, an xargs placeholder, a function argument):
    the gate cannot tell whether that is config. Ordinary lines never name these keys. An eval or a shell -c whose
    text names a key inside a substitution, or whose text is a variable the line cannot settle, is refused too."""
    text = plain_text(source)
    key = PROTECTED_TEXT.search(text)
    how = dynamic_execution(text)
    if how:  # code built at run time, and a protected key or a config write anywhere in the line: refuse the line
        what = key.group(0) if key else ("git config" if config_write_in(text) else "")
        if what:
            return DYNAMIC_REFUSAL.format(how=how, what=what) + write_hint(source)
    if not key:
        return ""
    for match in re.finditer(r"(?<![\w./$-])git(?=\s|$)", source):
        words = shell_words(source, match.end())
        if {"--get", "--get-all", "--get-regexp", "--list", "-l", "get"} & set(words):
            continue  # a read is never refused here
        at = 0
        while at < len(words) and words[at].startswith("-"):
            at += 2 if words[at] in ("-c", "-C", "--git-dir", "--work-tree", "--namespace", "--config-env") else 1
        subcommand_word = words[at] if at < len(words) else None
        if subcommand_word is None or not re.fullmatch(r"[a-z][a-z0-9-]*", subcommand_word):
            return BACKSTOP_REFUSAL.format(key=key.group(0), word=subcommand_word or "none")
    return ""
