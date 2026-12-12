"""Amendment record checks for check_backlog.py: the amendments.md blocks."""
import os
import re

from loop_md import read_text


AMENDMENTS = "amendments.md"
AMEND_RULE = (f"{AMENDMENTS} holds one block per re-pin: A1 opens approval 2, A2 opens approval 3 and so on; "
              "a feature-only change is not recorded here")
AMEND_PLACEHOLDERS = ("<title>", "<what changes>", "<why>", "<the amendable features this touches, or none>",
                      "<the new features that cover it, or none>")  # what project_run.py amend writes to be filled in
AMEND_FIELDS = ("Date", "Previous approval", "What", "Why", "Features changed", "Merged work")
AMEND_BLOCK = re.compile(r"^## (A(\d+): ?[^\n]*)\n(.*?)(?=^## |\Z)", re.MULTILINE | re.DOTALL)


def amendment_findings(folder, features):
    """Return the findings of a split's amendments.md: none when it has no such file (an unamended split is as before).

    A block is `## A<n>: title` with the six fields project_run.py amend writes. Refused: a heading that is no block,
    numbers that are not 1..n in order, a block still holding the skeleton's placeholders, a field missing or empty, a
    Date that is no day, a Previous approval that is not a sha256, and a Features changed word that names no feature of
    the split. Whether a named feature is merged is not known here: resume --approval refuses that.
    """
    path = os.path.join(folder, AMENDMENTS)
    if not os.path.lexists(path):
        return []
    text = read_text(path)
    found = [f"{AMENDMENTS}: '## {head[:60]}' is no amendment heading; write `## A<n>: <title>`"
             for head in re.findall(r"^## (.*)$", text, re.MULTILINE) if not re.match(r"A\d+: \S", head)]
    blocks = AMEND_BLOCK.findall(text)
    if not blocks:
        return found or [f"{AMENDMENTS}: holds no `## A<n>: <title>` block; project_run.py amend writes one"]
    numbers = [int(number) for _, number, _ in blocks]
    if numbers != list(range(1, len(numbers) + 1)):
        found.append(f"{AMENDMENTS}: the blocks are numbered {', '.join(f'A{one}' for one in numbers)}, not A1 to "
                     f"A{len(blocks)} in order. {AMEND_RULE}")
    for heading, number, body in blocks:
        found += block_findings(f"{AMENDMENTS} A{number}", heading, body, features)
    return found


def block_findings(label, heading, body, features):
    """Return the findings of one amendment block: its heading line (without `## `) and the lines after it."""
    found = [f"{label}: still holds the skeleton's `{one}`: fill it in" for one in AMEND_PLACEHOLDERS
             if one in heading + "\n" + body]
    fields = {}
    for name in AMEND_FIELDS:
        value = re.search(rf"^- {name}:(.*?)(?=^- |\Z)", body, re.MULTILINE | re.DOTALL)
        fields[name] = value.group(1).strip() if value else None
        if value is None:
            found.append(f"{label}: has no `- {name}:` line")
        elif not fields[name]:
            found.append(f"{label}: `- {name}:` is empty")
    if fields["Date"] and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", fields["Date"]):
        found.append(f"{label}: Date `{fields['Date'][:30]}` is not a day written YYYY-MM-DD")
    if fields["Previous approval"] and not re.fullmatch(r"[0-9a-f]{64}", fields["Previous approval"]):
        found.append(f"{label}: Previous approval is not a 64-digit sha256 (project_run.py amend writes it from "
                     "status.json; do not type it)")
    changed = fields["Features changed"] or ""
    words = [] if any(one in changed for one in AMEND_PLACEHOLDERS) else [  # a placeholder is reported as one, above
        word.lstrip("-") for word in re.split(r"[\s,;`]+", changed)]
    unknown = [word for word in dict.fromkeys(words) if word and word.lower() != "none" and word not in features]
    if unknown:
        found.append(f"{label}: Features changed names {', '.join(unknown)}, not a feature of the split "
                     f"({', '.join(sorted(features)) or 'it has none'}); write feature names separated by commas, "
                     "or none")
    return found
