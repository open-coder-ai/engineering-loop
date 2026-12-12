"""Shell git settings: config set at run time, words after a built subcommand, and xargs git reads."""
import re
import gate_config
from gate_base import GIT_VALUE_FLAGS, UNREAD_WORD
from gate_shell_words import program_name, subcommand


def placeholders(options):
    """Return what xargs replaces in its command: -I X, -IX, -i (the {} default), -iX, --replace[=X]."""
    found, at = set(), 0
    while at < len(options):
        token = options[at]
        if token == "-I" and at + 1 < len(options):
            found.add(options[at + 1])
            at += 1
        elif token.startswith("-I") and len(token) > 2:
            found.add(token[2:])
        elif token == "-i" or token == "--replace":
            found.add("{}")
        elif token.startswith(("-i", "--replace=")) and len(token) > 2:
            found.add(token.partition("=")[2] if token.startswith("--") else token[2:])
        at += 1
    return found


def xargs_git_unreadable(options, run):
    """Say whether a git that xargs runs has no subcommand written out, or a -I placeholder in (or as) its subcommand
    word, or sits in a shell -c string whose git subcommand holds the placeholder."""
    marks = placeholders(options)
    if program_name(run[0]) in ("sh", "bash", "dash", "zsh", "ksh") and "-c" in run:
        text = " ".join(run[run.index("-c") + 1:])
        return any(re.search(rf"\bgit\s+(?:-\S+\s+)*\S*{re.escape(mark)}", text) for mark in marks) or bool(
            re.search(r"\bgit\s*(?:$|[;|&])", text))
    if program_name(run[0]) != "git":
        return False
    word = subcommand(run[1:], GIT_VALUE_FLAGS)[1]
    return word is None or any(mark in word for mark in marks)


GIT_CONFIG_VARIABLE = re.compile(r"GIT_CONFIG_(?:COUNT|PARAMETERS|KEY_|VALUE_)")


def run_time_bindings(source):
    """Return {name: text} for the variables a command line sets to a literal text with `printf -v NAME 'text'` (a
    format with no % or backslash) or `read [-r] NAME <<< text`; other forms (stdin, a substitution) are not here."""
    found = {}
    word = r"((?:\"[^\"]*\"|'[^']*'|[^\s;|&\"'])+)"
    for match in re.finditer(rf"(?<![\w./$-])printf\s+-v\s+([A-Za-z_]\w*)\s+{word}\s*(?=[;|&\n]|$)", source):
        if not re.search(r"[%\\$`]", match.group(2)):
            found[match.group(1)] = re.sub(r"[\"']", "", match.group(2))
    for match in re.finditer(rf"(?<![\w./$-])read\s+(?:-[a-zA-Z]+\s+)*([A-Za-z_]\w*)\s*<<<\s*{word}", source):
        if not re.search(r"[$`\\]", match.group(2)):
            found[match.group(1)] = re.sub(r"[\"']", "", match.group(2))
    return found


def shell_words(source, at):
    """Return the words of the simple command that starts at `at` in a command text, up to its ; | & or newline: a
    $(...) or a backtick span is one `$`, quotes are dropped, a ${...} stays. The words the gate's own reading drops
    after a substitution are all here."""
    words, word, started, quote = [], [], False, ""
    while at < len(source):
        char = source[at]
        if quote == "'":
            quote, word = ("", word) if char == "'" else (quote, [*word, char])
        elif char == "\\" and at + 1 < len(source):
            word, started, at = [*word, source[at + 1]], True, at + 1
        elif char == "$" and source[at + 1:at + 2] == "(" or char == "`":
            depth, close, end = 0, ")" if char == "$" else "`", len(source) - 1
            for end in range(at + (2 if char == "$" else 1), len(source)):
                depth += (source[end] == "(") - (source[end] == ")" and depth > 0)
                if source[end] == close and (close == "`" or depth == 0 and source[end] == ")"):
                    break
            word, started, at = [*word, "$"], True, end
        elif char == '"':
            quote, started = ("" if quote == '"' else '"'), True
        elif char == "'" and quote != '"':
            quote, started = "'", True
        elif quote != '"' and char in ";|&\n)":
            break
        elif quote != '"' and char.isspace():
            if started:
                words.append("".join(word))
            word, started = [], False
        else:
            word, started = [*word, char], True
        at += 1
    return [*words, "".join(word)] if started else words


def words_after_a_built_subcommand(source):
    """Return, for each `git` of a command text whose subcommand word is built at run time (a substitution, a variable,
    a brace), the words that follow that word: the gate reads them as if the subcommand were config."""
    found = []
    for match in re.finditer(r"(?<![\w./$-])git(?=\s)", source):
        words, at = shell_words(source, match.end()), 0
        while at < len(words) and words[at].startswith("-"):
            at += 2 if words[at] in ("-c", "-C", "--git-dir", "--work-tree", "--namespace", "--config-env") else 1
        if at < len(words) and UNREAD_WORD.search(words[at]):
            found.append(words[at + 1:])
    return found


def stdin_config(run):
    """Say whether a command that xargs or parallel runs is a git config that may write, its words from stdin."""
    if program_name(run[0]) != "git":
        return False
    index, word = subcommand(run[1:], GIT_VALUE_FLAGS)
    return word == "config" and gate_config.parse(run[2 + index:]).action not in ("get", "list")
