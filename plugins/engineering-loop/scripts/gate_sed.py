"""Gate: the one sed shape that only reads, a line-range print."""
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
