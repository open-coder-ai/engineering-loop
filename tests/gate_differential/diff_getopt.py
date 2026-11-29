"""Gate differential harness: GNU getopt_long as the stand-in wrappers read their options."""


def getopt(args, short, longs, permute=False):
    """GNU getopt_long: short spec like 'u:h::x', longs {name: 0|1|2}; return (options, rest) or raise ValueError."""
    options, rest, index = [], [], 0
    stop = short.startswith("+")
    short = short.lstrip("+")
    kinds = {}
    for at, letter in enumerate(short):
        if letter == ":":
            continue
        kinds[letter] = 2 if short[at + 1:at + 3] == "::" else 1 if short[at + 1:at + 2] == ":" else 0
    while index < len(args):
        word = args[index]
        index += 1
        if word == "--":
            rest += args[index:]
            break
        if word.startswith("--"):
            name, eq, value = word[2:].partition("=")
            matches = [long for long in longs if long == name] or [long for long in longs if long.startswith(name)]
            if len(matches) != 1:
                raise ValueError(f"bad option {word}")
            kind = longs[matches[0]]
            if kind == 1 and not eq:
                if index >= len(args):
                    raise ValueError("missing value")
                value, index = args[index], index + 1
            options.append(("--" + matches[0], value if kind else None))
        elif word.startswith("-") and len(word) > 1:
            at = 1
            while at < len(word):
                letter = word[at]
                if letter not in kinds:
                    raise ValueError(f"bad option -{letter}")
                if kinds[letter] == 0:
                    options.append(("-" + letter, None))
                    at += 1
                    continue
                value = word[at + 1:]
                if not value and kinds[letter] == 1:
                    if index >= len(args):
                        raise ValueError("missing value")
                    value, index = args[index], index + 1
                options.append(("-" + letter, value or None))
                break
        else:
            if stop or not permute:
                rest += args[index - 1:]
                break
            rest.append(word)
    return options, rest
