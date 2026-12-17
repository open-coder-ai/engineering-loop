"""Read a program's options the way it does: clustered short letters, attached values, unique long prefixes."""
import re

TAR_VALUED = "CfFIKLNTXbgHVMPQ"  # tar's short options that take a value, for the cluster they end or sit in
TAR_PROGRAMS = frozenset({"tar", "bsdtar", "gtar"})


def value_of(args, short, long, valued="", prefix=1):
    """Return the value an option is given in args, or None: `-x v`, `-xv`, `-rx v`, `--long v`, `--lon=v`.

    valued lists the other short letters that take a value, so a letter after one is its value, not an option; a long
    option is read when what is typed is a prefix of it, at least prefix characters long. Read up to --."""
    index = 0
    while index < len(args):
        token = args[index]
        index += 1
        if token == "--":
            break
        if token.startswith("--"):
            flag, equals, value = token.partition("=")
            if long and len(flag) >= 2 + prefix and long.startswith(flag[2:]):
                return value if equals else args[index] if index < len(args) else None
        elif token.startswith("-") and len(token) > 1:
            letters = token[1:]
            for at, letter in enumerate(letters):
                if letter == short or letter in valued:
                    rest = letters[at + 1:]
                    if letter == short:
                        return rest or (args[index] if index < len(args) else None)
                    index += 0 if rest else 1
                    break
    return None


def target_directory(args):
    """Return the folder cp, mv or install is given with -t or --target-directory (in a cluster too), else None."""
    return value_of(args, "t", "target-directory", "Sgmo")


def tar_old_style_value(args, letter):
    """Return the value of a letter in tar's old style (`tar xvCf dir a.tar`, no dash): its values come in order."""
    if not args or args[0].startswith("-") or not re.fullmatch(r"[A-Za-z]+", args[0]):
        return None
    index = 1
    for each in args[0]:
        if each in TAR_VALUED:
            if each == letter:
                return args[index] if index < len(args) else None
            index += 1
    return None


def operands_of(args, long_values=(), short_values=""):
    """Return the words of a command's arguments that are not options or an option's value, and all after --.

    A long option in long_values takes the next word unless it is given with =; it is read by a unique prefix too."""
    found, index = [], 0
    while index < len(args):
        token = args[index]
        index += 1
        if token == "--":
            return found + args[index:]
        if token.startswith("--"):
            flag, equals, _ = token.partition("=")
            named = [name for name in long_values if name == flag[2:]] or [
                name for name in long_values if len(flag) > 2 and name.startswith(flag[2:])]
            index += 1 if named and not equals and len(named) == 1 else 0
        elif token.startswith("-") and len(token) > 1:
            for position, letter in enumerate(token[1:], 1):
                if letter in short_values:
                    index += 1 if position == len(token) - 1 else 0
                    break
        else:
            found.append(token)
    return found
