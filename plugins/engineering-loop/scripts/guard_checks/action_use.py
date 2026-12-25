"""Say why a workflow's action by tag is more than a newer tag on a line that was there."""
import re

# one plain line and nothing else on it but a comment: no anchor, no alias, no quotes, no flow, no folding
LINE = re.compile(r"( *(?:- +)?uses: +[\w.-]+/[\w.-]+(?:/[\w./-]+)?@)v?(\d{1,4}(?:\.\d{1,6}){0,2})( *| +#.*)\r?\Z",
                  re.ASCII)


def number(tag):
    """Return a version as numbers that compare."""
    return tuple(map(int, tag.split(".")))


def doubt(file):
    """Return why this change of a workflow is not only a newer tag of an action it used, or ""."""
    if file.kind != "modified" or file.old is None or file.new is None:
        return "the workflow is new or moved"
    old, new = file.old.split("\n"), file.new.split("\n")
    changed = [at for at, (was, now) in enumerate(zip(old, new)) if was != now]
    if len(old) != len(new) or len(changed) != 1:
        return "more changed in the workflow than one action's tag"
    was, now = LINE.match(old[changed[0]]), LINE.match(new[changed[0]])
    if not was or not now or (was[1], was[3]) != (now[1], now[3]):
        return "more changed on the line than an action's version tag"
    before, after = number(was[2]), number(now[2])
    if after[:len(before)] < before[:len(after)]:
        return "the tag is older than before"
    return "the tag is more than one major version newer" if after[0] > before[0] + 1 else ""
