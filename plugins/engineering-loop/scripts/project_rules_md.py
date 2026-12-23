"""Cut a markdown file into the plain sentences that could be rules, leaving out code, quotes and examples."""
import re

MAX_LINE = 2000
MAX_PARAGRAPH = 4000
MAX_SENTENCE = 240
FENCE = re.compile(r"\s{0,3}(`{3,}|~{3,})")
HEADING = re.compile(r"\s{0,3}(#{1,6})\s+(.*)")
ITEM = re.compile(r"(\s*)(?:[-*+]|\d{1,3}[.)])\s+(\[[ xX]\](?:\s+|$))?(.*)")
UNDERLINE = re.compile(r"\s{0,3}(=+|-+)\s*")
SPAN = re.compile(r"`([^`]*)`")
LINK = re.compile(r"!?\[([^\[\]]{0,200})\]\(([^()\s]{0,300})\)")
MARKS = re.compile(r"\*\*|__|(?<![\w/])[*_](?=\w)|(?<=[\w.!?:])[*_](?![\w/])")
STOP = re.compile(r"(?<=[.!?])\s+(?=[A-Z§\[(])")


class Sentence:
    """One sentence: where it starts, its text with each code span as §n, the spans, and what surrounds it."""

    def __init__(self, line, text, spans, raw, lead, headings):
        self.line, self.text, self.spans, self.raw = line, text, spans, raw
        self.lead, self.headings, self.after = lead, headings, ""


def without_comments(lines):
    """Return the lines with HTML comments blanked, the line count kept."""
    out, inside = [], False
    for line in lines:
        kept, at = [], 0
        while at < len(line):
            end = line.find("-->" if inside else "<!--", at)
            if not inside:
                kept.append(line[at:] if end < 0 else line[at:end])
            if end < 0:
                break
            at, inside = end + (3 if inside else 4), not inside
        out.append("".join(kept))
    return out


class Reader:
    """Walk a file's lines and keep the paragraphs and list items that are plain prose."""

    def __init__(self):
        self.blocks, self.current, self.headings = [], [], []
        self.lead, self.lead_indent, self.in_list, self.fence = "", -1, False, ""
        self.task = None

    def close(self):
        """Finish the paragraph or item being read."""
        if not self.current:
            return
        number, _, indent, is_item = self.current[0][:4]
        text = "\n".join(part[1] for part in self.current)
        boxed = len(self.current[0]) > 4
        self.current = []
        if self.task is not None and indent <= self.task:
            self.task = None
        if boxed and self.task is None:
            self.task = indent
        if self.task is not None:  # a task-list item and what hangs under it: a to-do or a form, not a rule
            return
        lead = self.lead if is_item and indent >= self.lead_indent else ""
        if len(text) <= MAX_PARAGRAPH and "``" not in text and "§" not in text:
            self.blocks.append((number, text, lead, tuple(title for _, title in self.headings)))
        if text.rstrip().rstrip("*_").endswith(":"):
            self.lead, self.lead_indent = text, indent
        elif not is_item:
            self.lead, self.lead_indent = "", -1

    def heading(self, level, title):
        """Open a section, closing the ones at its level and below."""
        self.close()
        self.headings = [held for held in self.headings if held[0] < level] + [(level, title)]
        self.lead, self.in_list, self.task = "", False, None

    def take(self, number, line):
        """Read one line."""
        fence = FENCE.match(line)
        if self.fence:
            if fence and fence[1].startswith(self.fence) and not line[fence.end():].strip():
                self.fence = ""
            return
        if fence or len(line) > MAX_LINE:
            self.close()
            self.fence = fence[1] if fence else ""
            return
        stripped = line.strip()
        indent = len(line) - len(line.lstrip(" \t"))
        heading, item = HEADING.match(line), ITEM.match(line)
        if not stripped:
            self.close()
        elif heading:
            self.heading(len(heading[1]), heading[2].strip(" #"))
        elif UNDERLINE.fullmatch(line) and len(self.current) == 1 and not self.current[0][3]:
            title, self.current = self.current[0][1], []
            self.heading(1 if stripped[0] == "=" else 2, title.strip())
        elif stripped.startswith((">", "|", "<")):
            self.close()
        elif indent >= 4 and not self.current and not self.in_list:
            return
        elif item:
            self.close()
            self.in_list = True
            self.current = [(number, item[3], len(item[1]), True) + (("box",) if item[2] else ())]
        else:
            if not self.current and indent == 0:
                self.in_list = False
            self.current.append((number, stripped, indent, False))


def blocks(text):
    """Return (line, text, lead-in, headings) of each prose paragraph and list item."""
    lines = text.lstrip("\ufeff").replace("\r\n", "\n").split("\n")
    start = 0
    if lines and lines[0] == "---" and "---" in lines[1:]:
        start = lines.index("---", 1) + 1
    reader = Reader()
    for number, line in enumerate(without_comments(lines)[start:], start + 1):
        reader.take(number, line)
    reader.close()
    return reader.blocks


def plain(text):
    """Return (text with code spans as §n and emphasis removed, the spans)."""
    spans = []

    def hold(found):
        spans.append(" ".join(found[1].split()))
        return f"§{len(spans) - 1}"

    held = SPAN.sub(hold, text.replace("’", "'"))
    held = LINK.sub(lambda found: found[1] + (" ://" if "://" in found[2] else ""), held)
    return MARKS.sub("", held), spans


def sentences(text):
    """Return the sentences of a file, each with the line it starts on."""
    found = []
    for number, block, lead, headings in blocks(text):
        flat, spans = plain(block)
        cuts = [0] + [match.end() for match in STOP.finditer(flat)] + [len(flat)]
        made = []
        for begin, end in zip(cuts, cuts[1:]):
            words = " ".join(flat[begin:end].split())
            if not words or len(words) > MAX_SENTENCE:
                continue
            raw = re.sub(r"§(\d+)", lambda held: f"`{spans[int(held[1])]}`", words)
            if len(raw) <= MAX_SENTENCE and raw.isprintable():
                made.append(Sentence(number + flat.count("\n", 0, begin), words, spans, raw, lead, headings))
        for first, second in zip(made, made[1:]):
            first.after = second.text
        found += made
    return found
