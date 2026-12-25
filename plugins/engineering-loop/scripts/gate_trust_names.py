"""Gate: the names a plugin script's word may be read from (split from gate_trust_scripts.py)."""
import re


def trust():
    """Return gate_trust (read when called, as gate_trust_scripts does)."""
    import gate_trust
    return gate_trust


LEADING = re.compile(r"""[ \t\n]*([A-Za-z_]\w*)=("[^"\n`\\]*"|'[^'\n]*'|[^\s'"|;&<>()`\\]+)[ \t]*(?:;(?!;)|\n)""")
# names a shell sets or reads itself: what the line gives them is not what a later word finds there
OWN_MEANING = re.compile(r"_|IFS|[FM]?PATH|CDPATH|(?:OLD)?PWD|S?RANDOM|SECONDS|LINENO|REPLY|EPOCH\w*|OPT\w+|BASH\w*"
                         r"|FUNCNAME|E?UID|PPID|GROUPS|ARGV|(?:PIPE)?STATUS", re.IGNORECASE)
# a plain call after the names: python, flags that take no value, one name, words with no shell syntax but `$NAME`
CALL = re.compile(r"""[ \t\n]*python3?(?:[ \t]+-[BEIOSsuqv]+)*[ \t]+(?:"\$\w+"|"\$\{\w+\}"|\$\w+|\$\{\w+\})"""
                  r"""(?:[ \t]+(?:"(?:[^"$`\\\n]|\$(?:[A-Za-z_]|\{\w+\}))*"|'[^'\n]*'|\$(?:[A-Za-z_]|\{\w+\})"""
                  r"""|[^\s'"|;&<>()`\\$#{}!*?\[\]])+)*[ \t]*(?:&&|;(?!;)|\n|$)""")
LONGEST = 4096  # characters of a value filled from other names


def script_names(text):
    """Return {name: value} for the names a script word may be read from: only those the line starts with, each a whole
    command `NAME=value` that ends in `;` or a line end, and only where nothing but plain calls (CALL) follows them."""
    held, at, use = {}, 0, trust().VARIABLE_USE
    while found := LEADING.match(text, at):
        name, value = found.groups()
        if value[0] != "'":
            value = use.sub(lambda one: held.get(one.group(1) or one.group(2), "$"), value)
        if name in held or OWN_MEANING.fullmatch(name) or "$" in value or len(value) > LONGEST:
            return {}
        held[name], at = value.strip("\"'"), found.end()
    while text[at:].strip(" \t\n"):
        found = CALL.match(text, at)
        if not found:
            return {}
        at = found.end()
    return held
