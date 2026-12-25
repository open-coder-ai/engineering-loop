"""Gate: two things a text of code does that its words do not show: it hands a file-changing function on, or builds a
path from the home folder."""
import os
import re

# a file-changing function named but not called here: handed on as a key or to map, or held under another name
HANDED_ON = (
    re.compile(r"\b(?:os|shutil|Path)\.(?:remove|unlink|rmdir|rmtree|removedirs|rename|renames|replace|truncate|chmod|"
               r"chown|move|copy|copy2|copyfile|copytree|symlink|link|makedirs|mkdir)\b(?![ \t]*\()"),
    re.compile(r"(?:\b(?:map|starmap|filter|reduce)[ \t]*\(|\bkey[ \t]*=)[ \t]*"
               r"(?:remove|unlink|rmtree|rmdir|rename|truncate)\b"),
)
HOME_SOURCE = re.compile(r"Path\.home\(\)|expanduser[ \t]*\(|\bHOME\b|\bUSERPROFILE\b")
# literal pieces the code joins: given to join, set side by side with / or +, or a chain of joinpath calls
PIECES = re.compile(r"""(?:['"][\w./-]*['"][ \t]*(?:[,/+]|\)[ \t]*\.joinpath\()[ \t]*)+['"][\w./-]*['"]""")
PIECE = re.compile(r"""['"]([\w./-]*)['"]""")


def from_home(text, words):
    """Return the paths of a text that builds them from the home folder and a plain ending: the home folder before
    each word that is one, and before the literal pieces joined."""
    if not HOME_SOURCE.search(text):
        return []
    joined = ["/".join(piece.strip("/") for piece in PIECE.findall(run) if piece.strip("/"))
              for run in PIECES.findall(text)]
    home = os.path.expanduser("~")
    return [os.path.join(home, end.strip("/")) for end in [*words, *joined]
            if ("/" in end or end.startswith(".")) and re.fullmatch(r"[\w./-]+", end) and re.search(r"\w", end)]
