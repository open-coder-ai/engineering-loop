"""Read the variables a command line assigns and the git config keys they build, for the loop gate."""
import fnmatch
import gate_config
import re
from gate_base import EVAL_WORD
from gate_gitconfig_runtime import EXPANDED, IFS_WORD, could_name
from gate_shell import shell_words


KEY_UNRESOLVED_REFUSAL = ("git config {word}: the key of this write is built from a variable the line assigns, and it "
                          "cannot be settled to something other than core.bare (or it settles to core.bare). Write the "
                          "key out.")


def plain_text(source):
    """Return a command text as bash reads its words: quotes, backslashes and the $ of $'...' dropped, so that a
    backslash-split, quote-split or ANSI-C-split spelling of IFS all read IFS."""
    return re.sub(r"\$(?=['\"])|[\\'\"]", "", source)


def ifs_touched(source):
    """Say whether a command line may change IFS, in any spelling, or runs an eval beside a git config (whose
    expansions are then read at run time): every unquoted expansion in it is a run-time part."""
    text = plain_text(source)
    return bool(IFS_WORD.search(text)) or bool(EVAL_WORD.search(text) and re.search(r"config", text))


def assigned_names(source):
    """Return the variable names a command line assigns (NAME=, NAME+=, an array, a declaration, a for or read), and
    the marks @ and * when it sets the positional words (set -- ...)."""
    text = plain_text(source)
    names = set(re.findall(r"(?<![\w$])([A-Za-z_]\w*)\+?=", text))
    names |= set(re.findall(r"\b(?:declare|local|export|readonly|typeset|for|read)\s+(?:-\w+\s+)*([A-Za-z_]\w*)", text))
    names |= set(re.findall(r"printf\s+-v\s+([A-Za-z_]\w*)", text))
    for chunk in re.findall(r"\b(?:read|mapfile|readarray)\b([^;|&\n]*)", text):
        names |= {word for word in re.findall(r"[A-Za-z_]\w*", chunk) if len(word) > 1 or word.isupper()}
    return names | ({"@", "*"} if re.search(r"(?<![\w-])set\s+(?:--|[^;|&\n]+)|(?<![\w-])shift\b", text) else set())


LITERAL_WORD = re.compile(r"[^\s$`*?\[\]{}()<>|&;\\]*\Z")


def literal(word):
    """Say whether a word holds no expansion, glob or brace: it is what it says."""
    return LITERAL_WORD.match(word) is not None


def known_values(name, source):
    """Return the literal values a variable can have in a command line (a scalar, an array, a for list, `set --`), as
    a list of its words, or None when any binding of it is not literal (read, printf -v, mapfile, a substitution)."""
    positional = name in ("@", "*") or name.isdigit()
    if positional:
        found = re.findall(r"(?<![\w-])set\s+--\s*([^;|&\n]*)", source)
        if not found or any(not literal("".join(re.findall(r"[^\s'\"]+", chunk))) for chunk in found):
            return None
        return [part for chunk in found for part in shell_words("x " + chunk, 1)] or None
    if re.search(rf"(?:read|printf\s+-v|mapfile|readarray)\b[^;|&\n]*(?<![\w$]){re.escape(name)}\b", source):
        return None
    values = None
    for match in re.finditer(rf"(?<![\w$]){re.escape(name)}(\+?)=(\([^)]*\)|(?:\"[^\"]*\"|'[^']*'|[^\s;|&\"'])*)|"
                             rf"\bfor\s+{re.escape(name)}\s+in\s+([^;\n]*)", source):
        plus, value, loop = match.group(1), match.group(2), match.group(3)
        if loop is not None:
            words_ = shell_words("x " + loop, 1)
            values = words_
        elif value.startswith("("):
            words_ = shell_words("x " + value[1:-1], 1)
            values = [*(values or []), *words_] if plus else words_
        else:
            text_ = re.sub(rf"\$\{{{re.escape(name)}\}}|\${re.escape(name)}\b", "\x00", re.sub(r"[\"']", "", value))
            if "\x00" in text_:  # the variable's own earlier value inside its new one: k="${k}re"
                words_ = [text_.replace("\x00", old) for old in (values or [""])]
                values = words_
            else:
                words_ = [text_]
                values = [(old + words_[0]) for old in (values or [""])] if plus else words_
        if any(not literal(word) for word in words_):
            return None
    return values


def not_resolved(word, source):
    """Say whether a subcommand word cannot be settled: it names a variable the line assigns and its literal values
    are unknown, an operator other than the default (${X:-}, ${X-}) or the element forms is applied, or one of the
    literal values is or begins with config; or it is a glob that can match config. Plain literal values (a for list,
    a literal array, X=status, X+=, set -- words) are resolved, and refused only if one of them is config."""
    if re.search(r"[?*\[]", word) and not re.search(r"\$", word):
        return fnmatch.fnmatchcase("config", word)
    referenced = re.findall(r"\$\{?!?([A-Za-z_]\w*|[@*]|\d)", word)
    if not referenced:
        return False
    assigned = assigned_names(source)
    if re.search(r"\$\{!", word):
        return bool(assigned)
    for name in referenced:
        if name not in assigned and not (name.isdigit() or name in ("@", "*")):
            continue
        values = known_values(name, source)
        plain = re.fullmatch(rf"\$\{{?{re.escape(name)}(?:\[[@*0]\])?(?::?-[^}}]*)?\}}?", word.strip("\"'"))
        if values is None or not plain:
            return name in assigned or (name in ("@", "*") and "set" in source)
        if any((value.split() or [""])[0] == "config" for value in values[:1] if True) or any(
                (value.split() or [""])[0] == "config" for value in values):
            return True
    return False


def config_key_problem(source, judged):
    """Return a refusal text for a `git config` write in a command line whose key word is built from a variable the
    line assigns and cannot be settled, or settles to core.bare; '' when every such key is plain or resolves to
    something else. A read (no value, --get*, --list) is never refused here."""
    assigned = assigned_names(source)
    for match in re.finditer(r"(?<![\w./$-])git(?=\s)", source):
        rest = shell_words(source, match.end())
        at = 0
        while at < len(rest) and rest[at].startswith("-"):
            at += 2 if rest[at] in ("-c", "-C", "--git-dir", "--work-tree", "--namespace", "--config-env") else 1
        if rest[at:at + 1] != ["config"]:
            continue
        parsed = gate_config.parse(rest[at + 1:])
        if not gate_config.writes(parsed) or not parsed.names or "$" not in parsed.names[0]:
            continue
        key = parsed.names[0]
        named = [name for name in EXPANDED.findall(key) if name in assigned]
        if not named:
            continue  # an unassigned name: the pattern test of could_name judges it
        candidates = [key]
        for name in named:
            values = known_values(name, source)
            if values is None:
                return KEY_UNRESOLVED_REFUSAL.format(word=key)
            candidates = [re.sub(rf"\$\{{{re.escape(name)}\}}|\${re.escape(name)}\b", value, word)
                          for word in candidates for value in values]
        if any("$" in word for word in candidates):
            return KEY_UNRESOLVED_REFUSAL.format(word=key)
        if any(could_name(word, "core.bare") for word in candidates) and (bool(parsed.files) or judged):
            return KEY_UNRESOLVED_REFUSAL.format(word=key)
    return ""
