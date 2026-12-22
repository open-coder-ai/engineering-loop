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


# A whole command line that is one loop over written-out files (under a one-letter root set in the same line, if any)
# whose every command reads: sed -n N,Mp, cat, head, tail, wc or echo, of the loop's own variable. No glob, other
# variable, redirect, pipe or command beside it, so no file word holds a blank or a glob and a bare $f is that word.
_PATH = r'[\w./][\w./+-]*'
_USE = r'\$(?:(?P=var)(?!\w)|\{(?P=var)\})'
_VAR = r'(?:' + _USE + r'|"' + _USE + r'")'
_ECHO = r'echo(?: +(?:' + _VAR + r'|"[^"$`\\]*(?:' + _USE + r'[^"$`\\]*)?"|[\w=.-]+))*'
_READ = r'(?:sed -n ' + PRINT.pattern + r' +' + _VAR + r'|(?:cat|head|tail|wc)(?: +-[a-z]*(?: ?\d+)?)* +' + _VAR \
    + r'|' + _ECHO + r')'
READ_LOOP = re.compile(r'\s*(?:(?P<root>[A-Z])=' + _PATH + r' *[;\n]\s*)?for (?P<var>[a-z_]\w*) in(?: +(?:' + _PATH
                       + r'|(?(root)(?:\$(?P=root)|\$\{(?P=root)\})/[\w./+-]*|(?!))))+ *[;\n]\s*do\s+' + _READ
                       + r'(?: *[;\n]\s*' + _READ + r')* *[;\n]\s*done\s*;?\s*', re.ASCII)
