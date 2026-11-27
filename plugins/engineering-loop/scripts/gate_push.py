"""Name the forms of a git push that rewrite or delete what a remote holds: force, mirror, prune and delete."""
import re

FORCING = {"--force": 5, "--force-with-lease": 5, "--force-if-includes": 5, "--mirror": 4, "--prune": 5,
           "--delete": 4}
VALUES = {"--push-option": 7, "--repo": 5, "--receive-pack": 6, "--exec": 4}
REFUSAL = ("git push {what}: an agent never forces a push or deletes a remote branch, so what a remote holds is "
           "never rewritten. Make a new commit instead; an item branch is never rewritten.")
EXPANSION = re.compile(r"[$`]")
SAFE_QUOTED = re.compile(r"^(?:--[A-Za-z][\w-]*=|-o)")
VALUE_NEXT = re.compile(r"^(?:--push-option|-[A-Za-z0-9]*o)$")
DEFAULT = re.compile(r"\$\{[\w@*#?!$-]*(?:\[[^\]]*\])?:?[-=+?]([^{}$`]*)\}")
PLAIN = re.compile(r"\$\{[^{}$`]*\}|\$\([^()$`]*\)|`[^`$]*`|\$\w+|\$[@*#?!$0-9-]")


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
            index += 1 if abbreviation(name, VALUES) and "=" not in token else 0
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


def bare(word):
    """Return the word with every expansion taken out; a ${NAME:-default} keeps its default text, nested ones too."""
    previous = None
    while previous != word:
        previous = word
        word = DEFAULT.sub(r"\1", word)
        if word == previous:
            word = PLAIN.sub("", word)
    return word


def forms(args, configured=()):
    """Return what a git push does that rewrites or deletes remote history: its flags, refspecs and configured ones.

    configured is what remote.<name>.push, remote.<name>.mirror or push.default sends when the push names no refspec.
    """
    args = [part.strip("}") for token in args for part in bare(token).split() or [""]]
    flags, words = split_push(args)
    found = []
    for flag in flags:
        if flag in ("-f", "-d"):
            found.append("--force" if flag == "-f" else "--delete")
        elif flag.startswith("--") and abbreviation(flag, FORCING):
            found.append(abbreviation(flag, FORCING))
    repo = any(abbreviation(flag, {"--repo": 5}) for flag in flags)
    found += spec_forms(words if repo else words[1:])
    found += [f"{form} (remote.<name>.push)" for form in spec_forms(configured)]
    found += ["--mirror (remote.<name>.mirror)"] if "--mirror" in configured else []
    return list(dict.fromkeys(found))


def refusal(args, configured=()):
    """Return the one-line refusal for a git push that forces, mirrors, prunes or deletes, else an empty list."""
    found = forms(args, configured)
    return [REFUSAL.format(what="with " + ", ".join(found))] if found else []


def expanded(args, text=""):
    """Say whether a push word holds a variable or a substitution that can hide a flag or a refspec.

    The value of an option is let through when its whole word is in double quotes in the command's text, as
    "--push-option=$X" or -o "$X": a quoted expansion stays one word and the option name is written out.
    """
    value = False
    for token in args:
        wanted, value = value, bool(VALUE_NEXT.match(token))
        if EXPANSION.search(token) and not (f'"{token}"' in text and (wanted or SAFE_QUOTED.match(token))):
            return True
    return False
