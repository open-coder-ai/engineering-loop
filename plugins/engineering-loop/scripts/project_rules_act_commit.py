"""Say whether a git commit will certainly have no sign-off."""
import os
import re

import project_rules_act as act
import project_rules_act_push as push_rules

VALUES = {"m": "message", "F": "file", "C": "reuse", "c": "reedit", "t": "template"}
LONG_VALUES = ("message", "file", "reuse-message", "reedit-message", "template", "author", "date", "trailer", "fixup",
               "squash", "cleanup", "pathspec-from-file")
NO_COMMIT = {"dry-run", "short", "porcelain", "long", "help"}
ELSEWHERE = {"fixup", "squash", "file", "reuse", "reedit", "template", "reuse-message", "reedit-message"}
HOOKS = ("prepare-commit-msg", "commit-msg")
ADDS = re.compile(rb"signoff|sign-off|signed-off-by|interpret-trailers", re.IGNORECASE)


def read(args):
    """Return (signed, names of the options given, messages) of the words after `git commit`."""
    signed, given, messages, index = False, set(), [], 0
    while index < len(args) and args[index] != "--":
        word = args[index]
        index += 1
        if word.startswith("--"):
            name, equals, value = word[2:].partition("=")
            if name in LONG_VALUES and not equals:
                value = args[index] if index < len(args) else ""
                index += 1
            signed = {"signoff": True, "no-signoff": False}.get(name, signed)
            given.add(name)
            messages += [value] if name == "message" else []
        elif word.startswith("-"):
            for at, letter in enumerate(word[1:], 1):
                if letter in VALUES:
                    value = word[at + 1:]
                    if not value and index < len(args):
                        value, index = args[index], index + 1
                    given.add(VALUES[letter])
                    messages += [value] if letter == "m" else []
                    break
                if letter in "uS":
                    break
                signed = signed or letter == "s"
                given.add("help" if letter == "h" else letter)
    return signed, given, messages


def hooks_folder(root):
    """Return the folder the person's git takes hooks from; the read prefix overrides it, so ask each file."""
    for scope in ("--local", "--global"):
        named = push_rules.git(root, "config", scope, "--get", "core.hooksPath")
        if named:
            return os.path.join(root, os.path.expanduser(named))
    common = push_rules.git(root, "rev-parse", "--git-common-dir")
    return os.path.join(root, common, "hooks") if common else None


def adds_it_itself(root):
    """Say whether a hook or a template of this repository can put the sign-off in."""
    folder = hooks_folder(root)
    paths = [os.path.join(folder, name) for name in HOOKS] if folder else []
    template = push_rules.git(root, "config", "--get", "commit.template")
    paths += [os.path.join(root, os.path.expanduser(template))] if template else []
    for path in paths:
        try:
            with open(path, "rb") as handle:
                if ADDS.search(handle.read(65536)):
                    return True
        except OSError:
            pass
    return False


def signed_later(rest):
    """Say whether the line goes on to add the sign-off."""
    for _, _, _, verb, _, args in rest:
        if verb == "rebase" and "--signoff" in args:
            return True
        if verb == "commit" and "--amend" in args and read(args)[0]:
            return True
    return False


def hits(command, root, args, rest, rules):
    """Return the sign-off rule this commit breaks, for the one flag to repair."""
    wanted = [rule for rule in rules if rule["kind"] == "signoff"]
    if not wanted or "signed-off-by" in command.lower():
        return []
    signed, given, messages = read(args)
    if signed or given & (NO_COMMIT | ELSEWHERE) or ("amend" in given and not messages):
        return []
    if any(text.startswith(("$", "`")) and "<<" not in text for text in messages):
        return []
    if signed_later(rest) or adds_it_itself(root):
        return []
    return [act.hit(wanted[0], "commit without a sign-off", "sign-off", "deny")]
