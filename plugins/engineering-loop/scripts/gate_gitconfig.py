"""Read git configuration words and options on a command line for the loop gate."""
import fnmatch
import functools
import gate_commands
import gate_config
import gate_trust
import re
import subprocess
from gate_base import BARE_REFUSAL, COMMIT_VALUES, EVAL_WORD, UNREAD_WORD
from gate_shell import option_pairs, run_time_bindings, shell_words


EXEC_OFF = re.compile(r"^[ugoa]*-[rwXst]*x|^[ugoa]*=[rwXst]*(?:,|$)")


INCLUDE_KEY = re.compile(r"^include(?:if\..+)?\.path$", re.IGNORECASE)


BARE_KEY = re.compile(r"core\.bare\Z", re.IGNORECASE)


INCLUDE_REFUSAL = ("git -c include.path (or includeIf) reads settings from a file the gate does not read, which can "
                   "set core.bare: in a loop repo only a person includes a file.")


CODE_OPTION_REFUSAL = ("git -c {key} (or --config-env) sets a key that runs a command or widens what git trusts, from "
                       "outside the files the gate reads: in a loop repo only a person sets it.")


IFS_WORD = re.compile(r"(?<![A-Za-z0-9_])IFS(?![A-Za-z0-9_])")


PROTECTED_TEXT = re.compile(
    r"core\.(?:bare|worktree|hookspath|sshcommand|fsmonitor)|include(?:if\.[^\s]*)?\.path|extensions\.refstorage|"
    r"remote\.[^\s.]*\.(?:push)?url|url\.[^\s]*\.insteadof", re.IGNORECASE)  # keys the gate guards


KEY_UNRESOLVED_REFUSAL = ("git config {word}: the key of this write is built from a variable the line assigns, and it "
                          "cannot be settled to something other than core.bare (or it settles to core.bare). Write the "
                          "key out.")


BACKSTOP_REFUSAL = ("the line names a git setting the gate guards ({key}) and runs git with a subcommand that is not "
                    "written out ({word}): the gate cannot tell whether it is config. Write the subcommand out.")


def config_pairs(args):
    """Return the key and values a git config command names, its subcommand and options left out (gate_config)."""
    return gate_config.parse(args).names


def config_alias(args):
    """Return (name, expansion) when a git config command defines an alias, else None."""
    parsed = gate_config.parse(args)
    given = parsed.names if parsed.action in (None, "set") else []
    found = re.fullmatch(r"alias\.(.+)", given[0], re.IGNORECASE) if len(given) >= 2 else None
    return (found.group(1).lower(), given[1]) if found else None


def sets_hooks_path(args):
    """Say whether a git config command writes core.hooksPath: sets, adds, replaces or unsets it."""
    parsed = gate_config.parse(args)
    return gate_config.key(parsed).lower() == "core.hookspath" and gate_config.writes(parsed)


def writes_config(args):
    """Say whether a git config command writes: a key and a value, or an unset, add, replace, edit or section change."""
    return gate_config.writes(gate_config.parse(args))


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
            return DYNAMIC_REFUSAL.format(how=how, what=what)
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


def bare_option(options):
    """Return the refusal for a -c of git's own options (or GIT_CONFIG_*, which become one) that names core.bare or
    includes a file, which can set it; [] when there is none."""
    for flag, setting in option_pairs(options):
        key = setting.partition("=")[0].strip()
        if flag == "-c" and BARE_KEY.match(key):
            return [BARE_REFUSAL]
        if flag == "-c" and INCLUDE_KEY.match(key):
            return [INCLUDE_REFUSAL]
        value = setting.partition("=")[2] if "=" in setting else None
        if LOCAL_IGNORED.match(key):
            continue  # a -c safe.directory is a common CI command: git then reads a repo another user owns (a limit)
        if flag == "-c" and code_setting(key, value) or flag == "--config-env" and code_key(key):
            return [CODE_OPTION_REFUSAL.format(key=key)]
    return []


# The sections that hold a setting the loop guards (a remote, a command git runs, an include, an alias, the push
# settings, core): in --global or --system they reach every repo, the loop repo's own included.
GUARDED_SECTION = re.compile(
    r"^(?:core|remote|url|branch|include|includeif|credential|diff|merge|filter|gpg|sequence|difftool|mergetool|"
    r"sendemail|browser|pager|protocol|uploadpack|alias|push|extensions|interactive|gc|ssh|web|help|instaweb|guitool|"
    r"man|trailer|hook|lfs|init|safe|tar|imap)$", re.IGNORECASE)
# Keys whose value is code git or git-lfs runs (a trailer or hook command, an lfs transfer agent, a template folder
# whose hooks every new repo copies) or a folder git trusts (safe.directory). Section and key are case-insensitive, the
# subsection (which may hold dots) is not read as a name.
CODE_KEY = re.compile(
    r"^(?:trailer\..+\.(?:command|cmd)|hook\..+\.(?:command|event)|lfs\.customtransfer\..+\.path|"
    r"lfs\.standalonetransferagent|init\.templatedir|safe\.directory|tar\..+\.command|imap\.tunnel)$", re.IGNORECASE)
SUBMODULE_SECTION = re.compile(r"^submodule(?:\..*)?$", re.IGNORECASE)  # a rename into it can carry an update command
SUBMODULE_UPDATE = re.compile(r"^submodule\..+\.update$", re.IGNORECASE)  # a value starting with ! is a command
# The sections only the new keys put in GUARDED_SECTION: removing or renaming one away only narrows it.
CODE_SECTION = re.compile(r"^(?:trailer|hook|lfs|init|safe|tar|imap)$", re.IGNORECASE)
LOCAL_IGNORED = re.compile(r"^safe\.directory$", re.IGNORECASE)
GUARDED_KEY = re.compile(
    r"^(?:core\.(?:bare|hookspath|worktree)|extensions\..+|remote\..+\.(?:push|mirror)|push\.default)$|"
    + CODE_KEY.pattern, re.IGNORECASE)


def guarded_key(key):
    """Say whether a key written to the person's global or system config can change what the loop guards in a repo:
    core.bare, a hooks path, an include, a remote or url rewrite, a command git runs, an alias, the push settings. A
    key with run-time parts is one when its section is guarded and its last word is built, or the key with each part
    read as a plain name is; `user.${K}` and `branch.$b.rebase` are not."""
    key = key.strip()
    section = key.partition(".")[0]
    if "." not in key or UNREAD_WORD.search(section):
        return True
    if UNREAD_WORD.search(key):
        if GUARDED_SECTION.match(section) and UNREAD_WORD.search(key.rpartition(".")[2]):
            return True
        key = RUNTIME_PART.sub("x", key)
    return bool(GUARDED_KEY.match(key) or INCLUDE_KEY.match(key) or gate_trust.IDENTITY_KEY.match(key)
                or gate_trust.RUNS_KEY.match(key) or gate_commands.runs(key, None))


def code_key(key):
    """Say whether a key is one that runs code or widens trust (CODE_KEY), in any scope. A run-time part of the key is
    read as a plain name: `trailer.$n.command` is one, `user.${K}` is not."""
    key = key.strip()
    return bool(CODE_KEY.match(RUNTIME_PART.sub("x", key) if UNREAD_WORD.search(key) else key))


def code_setting(key, value):
    """Say whether setting a key to a value runs code or widens trust: a CODE_KEY, or a submodule update that begins
    with ! (a command; a mode like rebase is not one). No value (an unset, a -c without =) is no command."""
    key = key.strip()
    if code_key(key):
        return True
    plain = RUNTIME_PART.sub("x", key) if UNREAD_WORD.search(key) else key
    return bool(SUBMODULE_UPDATE.match(plain)) and value is not None and value.lstrip().startswith("!")


def guarded_section(name, away=False):
    """Say whether renaming or removing a section of the global or system config can touch a guarded setting. away: the
    name is only removed or renamed away from, which cannot add a code key, so the sections of CODE_SECTION pass."""
    first = name.strip().partition(".")[0]
    return bool(UNREAD_WORD.search(first) or GUARDED_SECTION.match(first) and not (away and CODE_SECTION.match(first)))


def widens_config(args):
    """Say whether a git config command writes an include path or a key that runs code or widens trust (CODE_KEY, in any
    scope), or writes the person's global or system settings in a
    way that can reach what the loop guards in a repo: a guarded key, a section that holds one, an edit of the file, a
    word the gate cannot read. Another key (user.name, color.ui) there cannot change what the loop guards."""
    parsed = gate_config.parse(args)
    if not gate_config.writes(parsed) and parsed.action != "edit":
        return False
    if INCLUDE_KEY.match(gate_config.key(parsed)):
        return True
    key = gate_config.key(parsed)
    if parsed.action == "rename-section":
        target = parsed.names[1].strip() if len(parsed.names) > 1 else ""
        into_core = re.fullmatch(r"core(?:\..*)?", target, re.IGNORECASE)
        if (guarded_section(target) or SUBMODULE_SECTION.match(target)) and not into_core:
            return True  # a key written to a harmless section moves into one that runs it (core: bare_write's)
    elif parsed.action == "unset" and code_key(key) and not parsed.unreadable:
        return False  # removing a code key only narrows what git runs
    elif code_setting(key, parsed.names[1] if len(parsed.names) > 1 else None) and not (
            LOCAL_IGNORED.match(key.strip()) and not {"global", "system"} & set(parsed.scopes) and not parsed.files):
        return True  # git ignores safe.directory in a repo's own config, so only a wider write of it is refused
    if not {"global", "system"} & set(parsed.scopes):
        return False
    if parsed.action == "edit" or parsed.unreadable or parsed.files or not parsed.names:
        return True
    if parsed.action in ("rename-section", "remove-section"):
        return any(guarded_section(name, away=True) for name in parsed.names[:2])
    return guarded_key(parsed.names[0])


def edits_in_place(program, args):
    """Say whether a sed or perl command edits its files in place: -i alone or in a bundle, --in-place."""
    values = "efl" if program == "sed" else "eErICFx" if program == "ruby" else "eEMmIFxCdD"
    for token in args:
        if token == "--":
            break
        if token.startswith("--in-place") and program == "sed":
            return True
        if token.startswith("-") and not token.startswith("--"):
            for letter in token[1:]:
                if letter == "i":
                    return True
                if letter in values:
                    break
    return False


def removes_exec(args):
    """Say whether a chmod command takes the execute bit away: -x, a=rw, or an octal mode without it."""
    for token in args:
        if EXEC_OFF.search(token):
            return True
        if re.fullmatch(r"[0-7]{3,4}", token) and all(int(digit) % 2 == 0 for digit in token[-3:]):
            return True
    return False


def skips_hooks(word, args):
    """Say whether a git commit or push is told to skip git hooks: --no-verify, or -n on a commit; the last wins."""
    index, skips = 0, False
    while index < len(args):
        token = args[index]
        index += 1
        if token == "--":
            break
        if len(token) > 4 and token.startswith("--no-v") and "--no-verify".startswith(token):
            skips = True
        elif token == "--verify":
            skips = False
        if word == "commit" and token.startswith("-") and not token.startswith("--"):
            for position, letter in enumerate(token[1:], 1):
                if letter == "n":
                    skips = True
                if letter in COMMIT_VALUES:
                    index += 1 if position == len(token) - 1 else 0
                    break
        elif token in ("-m", "-F", "--message", "--file", "--author", "--date", "-t", "--template"):
            index += 1
    return skips


@functools.lru_cache(maxsize=None)
def builtins():
    """Return the names of git's own commands, which no alias can replace."""
    result = subprocess.run(["git", "--list-cmds=builtins"], capture_output=True, text=True,
                            encoding="utf-8", errors="replace", check=False, timeout=30)
    listed = result.stdout.split() if result.returncode == 0 else []
    return frozenset(listed) | {"commit", "push", "status", "add", "diff", "log", "checkout", "branch", "merge", "pull"}


def long_flags(args):
    """Return each long option of a git command's arguments before any --, without its =value."""
    found = []
    for token in args:
        if token == "--":
            break
        if token.startswith("--"):
            found.append(token.split("=", 1)[0])
    return found


def abbreviates(flag, name, least):
    """Say whether a flag is the long option name or an abbreviation of it at least `least` characters long."""
    return len(flag) >= least and name.startswith(flag)


def injects_config(options):
    """Say whether git's own options carry -c (apart or attached), --config-env or --exec-path beside a -C."""
    return any(token.startswith("-C") for token in options) and any(
        token.startswith("-c") or token.startswith(("--config-env", "--exec-path")) for token in options)


NEW_REPO_WORDS = ("clone", "init")
# What git clone and git init take a value for: the short letters (-c is clone's --config) and the long names. A long
# flag may be shortened to a few letters that name it alone, as git itself reads it.
NEW_REPO_SHORT = {"clone": "bocuj", "init": "b"}
NEW_REPO_LONG = {
    "clone": ("--config", "--template", "--branch", "--origin", "--upload-pack", "--depth", "--reference",
              "--reference-if-able", "--separate-git-dir", "--jobs", "--filter", "--shallow-since", "--shallow-exclude",
              "--server-option", "--bundle-uri", "--ref-format", "--revision"),
    "init": ("--template", "--separate-git-dir", "--initial-branch", "--object-format", "--ref-format", "--shared")}
NEW_REPO_CONFIG_REFUSAL = ("git {word} sets {key}, a key that runs a command or widens what git trusts, in the new "
                           "repo before anything else runs there. Clone without it and set what you need after.")
NEW_REPO_TEMPLATE_REFUSAL = ("git {word} --template copies a folder into the new repo, hooks and config included, "
                             "which run code the gate does not read. Run it without --template.")


def new_repo_options(word, args):
    """Return (settings, templates) a git clone or git init is given: each -c, --config key=value and each --template
    folder, in the separated and attached forms, read before any -- and past the value of another option."""
    settings, templates, index = [], [], 0
    while index < len(args):
        token = args[index]
        index += 1
        if token == "--":
            break
        if token.startswith("--"):
            flag, equals, value = token.partition("=")
            name = next((name for name in NEW_REPO_LONG[word] if abbreviates(flag, name, 4)), None)
            if name is None:
                continue
            if not equals and name != "--shared" and index < len(args):
                value, index = args[index], index + 1
            elif not equals:
                continue
            if name == "--config":
                settings.append(value)
            elif name == "--template":
                templates.append(value)
        elif token.startswith("-") and len(token) > 1:
            for position, letter in enumerate(token[1:], 2):
                if letter not in NEW_REPO_SHORT[word]:
                    continue
                value = token[position:]
                if not value and index < len(args):
                    value, index = args[index], index + 1
                if letter == "c" and word == "clone":
                    settings.append(value)
                break
    return settings, templates


HELPER_KEY = re.compile(r"^credential(?:\..+)?\.helper$", re.IGNORECASE)
HOOKS_KEY = re.compile(r"^core\.hookspath$", re.IGNORECASE)
HELPER_NAME = re.compile(r"[A-Za-z0-9_-]+\Z")  # git runs git-credential-<name> from its own folder or the PATH


def inert_value(key, value):
    """Say whether a -c value of a code key runs nothing of the agent's: an empty value resets the key, /dev/null as a
    hooks path turns hooks off, and a credential helper that is a bare name (no !, no path, no space) is a plain helper
    git ships. core.editor=vim is not one of these: it persists in the new repo's config and runs when git opens an
    editor, so it stays refused (gate_commands lets only true, : and cat through)."""
    value = value.strip()
    return (not value or HOOKS_KEY.match(key) is not None and value == "/dev/null"
            or HELPER_KEY.match(key) is not None and HELPER_NAME.match(value) is not None)


def code_pair(flag, setting):
    """Say whether a -c (or --config-env) setting of a new repo runs code or widens trust: a key of the code-key list
    (code_setting), a command key the gate refuses to set (gate_commands.runs), or an include. safe.directory is ignored
    in a repo's own config, as bare_option reads it."""
    key, equals, value = setting.partition("=")
    key = key.strip()
    if LOCAL_IGNORED.match(key) or flag == "-c" and equals and inert_value(key, value):
        return False
    return bool(INCLUDE_KEY.match(key) or code_setting(key, value if equals and flag == "-c" else None)
                or gate_commands.setting_refusals([(flag, setting)]))


def new_repo_refusals(word, options, args):
    """Return the refusals for a git clone or git init that puts code in the new repo: a -c or --config of a code key
    (on the command or before it, init.templateDir included) or a --template folder. Read with the same code-key list as
    the config write rules; a plain clone, --depth, --branch, a -c of another key and a plain init pass."""
    if word not in NEW_REPO_WORDS:
        return []
    settings, templates = new_repo_options(word, args)
    given = [("-c", setting) for setting in settings] + [(flag, setting) for flag, setting in option_pairs(options)
                                                           if flag in ("-c", "--config-env")]
    for flag, setting in given:
        if code_pair(flag, setting):
            return [NEW_REPO_CONFIG_REFUSAL.format(word=word, key=setting.partition("=")[0].strip())]
    return [NEW_REPO_TEMPLATE_REFUSAL.format(word=word)] if any(templates) else []
