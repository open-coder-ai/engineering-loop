"""Gate: the one sed shape that only reads (a line-range print), and the one for loop that does."""
import re

QUIET = ("-n", "--quiet", "--silent")
PRINT = re.compile(r"(?:\d+|\$)(?:,(?:\d+|\$))?p")  # 1,40p  5p  10,$p  $p: a line range printed, nothing else


def prints_only(args):
    """Say whether a sed command is exactly a line-range print: only -n, --quiet or --silent as options, one script of
    the form N,Mp (no w, e, r, s or y command, no -i, -f, -e, -s or combined flags), then the files it reads."""
    words = list(args)
    while words and words[0] in QUIET:
        words.pop(0)
    return len(words) >= 1 and bool(PRINT.fullmatch(words[0])) and not any(
        word.startswith("-") and word != "-" for word in words[1:])


# A whole command line that is one loop over written-out files whose every command reads: sed -n N,Mp, cat, head,
# tail, wc or echo, of the loop's own variable. No glob, other variable, redirect, pipe or command beside it.
_VAR = r'"\$(?:(?P=var)(?!\w)|\{(?P=var)\})"'
_ECHO = r'echo(?: +(?:' + _VAR + r'|"[^"$`\\]*(?:\$(?P=var)(?!\w)[^"$`\\]*)?"|[\w=.-]+))*'
_READ = r'(?:sed -n ' + PRINT.pattern + r' +' + _VAR + r'|(?:cat|head|tail|wc)(?: +-[a-z]*(?: ?\d+)?)* +' + _VAR \
    + r'|' + _ECHO + r')'
READ_LOOP = re.compile(r'\s*for (?P<var>[a-z_]\w*) in(?: +[\w./][\w./+-]*)+ *[;\n]\s*do\s+' + _READ
                       + r'(?: *[;\n]\s*' + _READ + r')* *[;\n]\s*done\s*;?\s*', re.ASCII)
