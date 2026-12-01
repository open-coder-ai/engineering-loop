"""Read the options a git command lists in its own help (git <command> --help-all), hidden ones included."""
import re
import subprocess

LINE = re.compile(r"^\s{2,}(?:-(\w), )?(?:--(\[no-\])?([\w-]+)|-(\w))(\S*)( [<(])?")


def help_options(command):
    """Return ({short letter: kind}, {long name: kind}) git lists for a command, each --no- form too.

    A kind is "" (no value), "=" (a value, attached or the next word) or "?" (a value only after "=").
    """
    result = subprocess.run(["git", *command.split(), "--help-all"], capture_output=True, text=True, check=False)
    shorts, longs = {}, {}
    for line in (result.stdout + result.stderr).splitlines():
        found = LINE.match(line)
        if not found:
            continue
        short, negatable, name, alone, tail, value = found.groups()
        kind = "?" if tail.startswith("[=") else "=" if value else ""
        for letter in (short, alone):
            if letter:
                shorts[letter] = kind
        if name:
            longs[name] = kind
            if negatable:
                longs["no-" + name] = ""
    return shorts, longs
