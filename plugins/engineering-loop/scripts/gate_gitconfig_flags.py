"""Read the options of a git, sed, perl or chmod command line and of git clone and git init, for the loop gate."""
import re
from gate_base import COMMIT_VALUES


EXEC_OFF = re.compile(r"^[ugoa]*-[rwXst]*x|^[ugoa]*=[rwXst]*(?:,|$)")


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
