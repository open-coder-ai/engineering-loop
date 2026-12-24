"""Whether a pull request's body holds the end block once, unchanged and in sight."""
import re


def anonymous(line):
    """Return a marker line without its ids, so an older block's marker counts as this one's."""
    return re.sub(r"[0-9a-f]{40,64}", "#", line.strip())


def hidden(before):
    """Say whether the text ahead of the block opens a comment, a code fence or a folded part it does not close."""
    before = re.sub(r"(?s)<!--.*?-->", "", before)
    opened = any(len(re.findall(rf"(?i)<{tag}\b", before)) > len(re.findall(rf"(?i)</{tag}\s*>", before))
                 for tag in ("details", "pre", "code", "template", "script", "style"))
    return "<!--" in before or opened or len(re.findall(r"(?m)^ {0,3}(?:```|~~~)", before)) % 2 == 1


def holds(text, block):
    """Say whether the body holds the end block once, unchanged, at a line's start and in sight."""
    text, block = text.replace("\r\n", "\n"), block.replace("\r\n", "\n").strip()
    if not block or text.count(block) != 1:
        return False
    lines = [anonymous(line) for line in text.split("\n")]
    ends = block.split("\n")[0], block.split("\n")[-1]
    at = text.index(block)
    return all(lines.count(anonymous(end)) == 1 for end in ends) and text[at - 1:at] in ("", "\n") \
        and not hidden(text[:at])
