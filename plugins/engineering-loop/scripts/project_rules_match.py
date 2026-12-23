"""Say which kind of rule a sentence is, or none: whole sentences only, dropped when anything is unsure."""
import json
import os
import re

PATTERNS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "project_rules.json")
PATH = re.compile(r"(?!/)[\w.@+-]+(?:/[\w.@+-]+)*/?")
MARK = re.compile(r"§(\d+)")


class Patterns:
    """The patterns of the JSON file, their __SLOT__ words filled in and compiled."""

    def __init__(self, path=PATTERNS):
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        slots = data["slots"]

        def build(pattern):
            for _ in range(3):
                for name, value in slots.items():
                    pattern = pattern.replace(f"__{name}__", value)
            return re.compile(pattern)

        self.files = data["files"]
        self.literals = data["literals"]
        self.kinds = {kind: [build(one) for one in group] for kind, group in data["kinds"].items()}
        self.permits = {kind: [build(one) for one in group] for kind, group in data["permits"].items()}
        self.waives = {kind: [build(one) for one in group] for kind, group in data["waives"].items()}
        self.drop = {name: build(value) for name, value in data["drop"].items()}


def normal(patterns, sentence):
    """Return the text the patterns read: lower case, known commands as words, lead-in joined, end mark off."""
    def literal(held):
        return patterns.literals.get(sentence.spans[int(held[1])].lower(), held[0])

    text = MARK.sub(literal, sentence.text).lower().rstrip(" .!;")
    lead = " ".join(sentence.lead.lower().replace("*", "").replace("_", "").split())
    if lead:
        if patterns.drop["negating_lead"].fullmatch(lead):
            text = f"never {text}"
        elif not patterns.drop["neutral_lead"].fullmatch(lead):
            return ""
    return text


def unsure(patterns, sentence, text):
    """Say whether the sentence is conditional, quoted, about somewhere else or in a section for someone else."""
    drop = patterns.drop
    if not text or any(drop["heading"].search(title.lower()) for title in sentence.headings):
        return True
    bare = drop["neutral_phrase"].sub(" ", text)
    return bool(drop["condition"].search(bare) or drop["elsewhere"].search(bare) or drop["quote"].search(text)
                or drop["qualifier_next"].match(sentence.after.lower()))


def clauses(text):
    """Return the whole sentence and its first clause, or each part of a list of nevers."""
    parts = text.split(", ")
    if len(parts) > 1 and all(part.startswith(("never ", "do not ", "don't ")) for part in parts):
        return tuple(parts)
    first = re.split(r";| [—–-] ", text, maxsplit=1)[0].rstrip(" .")
    return (text, first) if first != text else (text,)


def spans_of(sentence, words):
    """Return the text of each code span the §n words name."""
    return [sentence.spans[int(number)] for number in MARK.findall(words or "")]


def paths_of(spans):
    """Return the spans that could name a file or folder of this repository, as tree paths."""
    found = []
    for span in spans:
        path = span.removeprefix("./")
        if PATH.fullmatch(path) and ".." not in path.split("/"):
            found.append(path.rstrip("/"))
    return found


def branch_of(sentence, words, default):
    """Return the branch a slot names, '' for none written, or None when it cannot be told."""
    if not words:
        return ""
    name = words.removeprefix("the ").removesuffix(" branch")
    if name in ("default", "main") and words.endswith("branch"):
        return default
    if MARK.fullmatch(name):
        name = sentence.spans[int(name[1:])]
        if name not in ("main", "master") and name != default:
            return None
    return name


def match(patterns, sentence, default):
    """Return (kind, what it names) for a sentence that is one of the five kinds of rule, or None."""
    text = normal(patterns, sentence)
    if unsure(patterns, sentence, text):
        return None
    for kind, group in patterns.kinds.items():
        for clause in clauses(text):
            for pattern in group:
                found = pattern.fullmatch(clause)
                if not found:
                    continue
                held = found.groupdict()
                if kind == "path":
                    return kind, paths_of(spans_of(sentence, held["paths"]))
                if kind in ("push", "force"):
                    branch = branch_of(sentence, held.get("branch"), default)
                    if branch is None or (kind == "push" and branch != default) or (held.get("branch") and not branch):
                        return None
                    return kind, [branch] if branch else []
                return kind, []
    return None


def note(patterns, sentence):
    """Return the paths a must or never sentence names, for a line to show and nothing more."""
    text = normal(patterns, sentence)
    if unsure(patterns, sentence, text) or not patterns.drop["must"].search(text):
        return []
    if patterns.drop["describes"].search(text):
        return []
    return paths_of(spans_of(sentence, sentence.text))


def opposites(patterns, sentences, kinds):
    """Return (kind, paths) for each sentence that allows what a rule of one of these kinds forbids."""
    found = []
    for sentence in sentences if kinds else ():
        raw = sentence.raw.lower().replace("`", "")
        for clause in re.split(r"[;,]| [—–-] | but ", raw):
            clause = clause.strip(" .!")
            negated = patterns.drop["negated"].search(clause)
            for kind in kinds:
                allowed = not negated and any(one.search(clause) for one in patterns.permits.get(kind, ()))
                if allowed or any(one.search(clause) for one in patterns.waives.get(kind, ())):
                    found.append((kind, paths_of(spans_of(sentence, sentence.text))))
    return found
