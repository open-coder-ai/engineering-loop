"""Name the forms of a git push that rewrite or delete what a remote holds: force, mirror, prune and delete."""
import re

import gate_options

FORCING = {"--force": 5, "--force-with-lease": 5, "--force-if-includes": 5, "--mirror": 4, "--prune": 5,
           "--delete": 4}
REFUSAL = ("git push {what}: an agent never forces a push or deletes a remote branch, so what a remote holds is "
           "never rewritten. Make a new commit instead; an item branch is never rewritten.")
UNREADABLE = ("git push with a word the gate cannot read (a variable, a substitution, a glob, a brace list, a "
              "backslash or an odd quote): write the push out literally.")
LITERAL = re.compile(r"[A-Za-z0-9_./:@=+,%-]+")
PUSHES = ("push", "send-pack", "http-push", "git-push", "git-send-pack", "git-http-push")
UNREADABLE_OPTIONS = ("git with an option the gate cannot read before its subcommand (a variable, a substitution, a "
                      "glob, a quote or a space): write the options out literally.")
STDIN = ("git run by xargs or parallel as a push, or with no subcommand written out, takes its words from stdin, "
         "where the gate cannot read them: write the push out literally.")
RISKY_KEY = re.compile(
    r"^(?:alias\..+|remote\..+|url\..+|push\..+|branch\..+\.(?:push)?remote|diff\.external|"
    r"core\.(?:sshcommand|pager|editor|hookspath|fsmonitor)|sequence\.editor|.+\.helper)$", re.IGNORECASE)
VALUE_OPTIONS = ("-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--exec-path", "--attr-source")
PUSH_WORD = re.compile(r"(?<![\w-])(?:push|send-pack|http-push)(?![\w-])")
PROGRAM_REFUSAL = ("git -c {key} with push in its value is a git option that runs a push, and the gate does not read "
                   "what it runs.")
CONFIG_ENV = "git --config-env takes its value from the environment, where the gate cannot read it."


def abbreviation(flag, names):
    """Return the long option in names that the flag is, or an abbreviation of at least its least length, else None."""
    return next((name for name, least in names.items() if len(flag) >= least and name.startswith(flag)), None)


def split_push(args):
    """Return (flags, words) of a git push's arguments: each option as typed, and the words that are neither."""
    flags, words, index = [], [], 0
    while index < len(args):
        token = args[index]
        index += 1
        if token == "--":
            words += args[index:]
            break
        if token.startswith("--"):
            name = token.split("=", 1)[0]
            known = gate_options.resolve(name, gate_options.LONG["push"])
            index += 1 if gate_options.LONG["push"].get(known) == "=" and "=" not in token else 0
            flags.append(name)
        elif token.startswith("-") and len(token) > 1:
            for position, letter in enumerate(token[1:], 1):
                if letter == "o":
                    index += 1 if position == len(token) - 1 else 0
                    break
                flags.append("-" + letter)
        else:
            words.append(token)
    return flags, words


def spec_forms(specs):
    """Return what a refspec list does to history: a leading + forces the ref, an empty source deletes it."""
    found = []
    for spec in specs:
        source, colon, destination = spec.lstrip("+").partition(":")
        if spec.startswith("+"):
            found.append(f"the forcing refspec {spec}")
        elif colon and not source and destination:
            found.append(f"the deleting refspec {spec}")
    return found


def forms(args, configured=()):
    """Return what a git push does that rewrites or deletes remote history: its flags, refspecs and configured ones.

    configured is what remote.<name>.push, remote.<name>.mirror or push.default sends when the push names no refspec.
    """
    flags, words = split_push(args)
    state = {}
    for flag in flags:
        negated = flag.startswith("--no-") and abbreviation("--" + flag[5:], FORCING)
        if flag in ("-f", "-d", "-D"):
            state["--force" if flag == "-f" else "--delete"] = True
        elif negated:
            state[negated] = False  # git reads its options in order: the last of --x and --no-x wins
        elif flag.startswith("--") and abbreviation(flag, FORCING):
            state[abbreviation(flag, FORCING)] = True
    found = [name for name, on in state.items() if on]
    repo = any(abbreviation(flag, {"--repo": 5}) for flag in flags)
    found += spec_forms(words if repo else words[1:])
    found += [f"{form} (remote.<name>.push)" for form in spec_forms(configured)]
    found += ["--mirror (remote.<name>.mirror)"] if "--mirror" in configured else []
    return list(dict.fromkeys(found))


def refusal(args, configured=()):
    """Return the one-line refusal for a git push that forces, mirrors, prunes or deletes, else an empty list."""
    found = forms(args, configured)
    return [REFUSAL.format(what="with " + ", ".join(found))] if found else []


def literal(text, start=True):
    """Say whether the text is plain: letters, digits and - _ . / : @ = + , %, and ~ or ^ anywhere but first."""
    return all(LITERAL.fullmatch(char) or char in "~^" and not (start and index == 0)
               for index, char in enumerate(text))


def raw_words(text):
    """Return (value, plain) for each word of a command's text, or None when a quote is not closed.

    The value is the word with its quotes removed. It is plain when every character outside single quotes is literal.
    """
    found, index, size = [], 0, len(text)
    while index < size:
        if text[index].isspace():
            index += 1
            continue
        value, plain, start = "", True, index
        while index < size and not text[index].isspace():
            char = text[index]
            if char in "'\"":
                end = text.find(char, index + 1)
                if end < 0:
                    return None
                inner = text[index + 1:end]
                plain = plain and (char == "'" or not re.search(r"[$`\\]", inner))
                value, index = value + inner, end + 1
            else:
                plain = plain and literal(char, index == start)
                value, index = value + char, index + 1
        found.append((value, plain))
    return found


def unreadable(args, text):
    """Say whether a push has a word that is not plain literal text: the words after push in the command's text.

    A push that comes from an alias has no such word in the text, so the arguments themselves must be plain.
    """
    raw = raw_words(text)
    if raw is None:
        return True
    start = next((at for at, (value, _) in enumerate(raw) if value in PUSHES), None)
    if start is None:
        return not all(literal(token, False) for token in args)
    return not all(plain for _, plain in raw[start + 1:])


def options_unreadable(text, options, word):
    """Say whether git's own options before its subcommand, or the subcommand, are not plain literal text.

    The words are read from the command's text, quotes and all, as push words are; when the text cannot be lined up
    with the options, the options themselves must be plain. The value of -C is a folder and may be any path.
    """
    raw = raw_words(text)
    start = next((at for at, (value, _) in enumerate(raw or []) if value == "git" or value.endswith("/git")), None)
    if start is None:
        words = [(token, literal(token, False)) for token in [*options, word or ""]]
    else:
        words = raw[start + 1:]
    skip = pending = False
    for value, plain in words:
        if skip:
            skip = False
        elif value == "-C":
            skip = True
        elif value.startswith("-C"):
            continue
        elif not plain:
            return True
        elif pending:
            pending = False
        elif value in VALUE_OPTIONS:
            pending = True
        elif not value.startswith("-") and start is not None:
            return False
    return False


def program_settings(settings):
    """Return the refusals for -c settings (key=value) whose value, with its quotes taken out, names a push."""
    found = []
    for setting in settings:
        key, _, value = setting.partition("=")
        if PUSH_WORD.search(re.sub(r"['\"\\\\]", "", value)):
            found.append(PROGRAM_REFUSAL.format(key=key))
    return found
