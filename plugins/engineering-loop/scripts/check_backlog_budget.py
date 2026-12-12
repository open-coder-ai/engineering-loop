"""Budget checks for check_backlog.py: the budget lines of preflight.md and the settings they write."""
import bisect
import decimal
import re

from check_backlog_text import budget_bad, budget_minus, item_hours, preflight_field, preflight_value


UNSAFE = re.compile("[\x00-\x1f\x7f\x85\u2028\u2029]")


def budget_tokens(value, unit):
    """Return ([the first value written before a unit], why) in one linear pass, as project_run.py reads the first.

    A value is exactly one bracketed group, or a bare run (cut at spaces, the middle dot and , ( ) / ; :) holding a
    digit or ending in none. A unit word with no value in front is prose. why names a word glued onto a unit after a
    value (tokens2): project_run.py reads that as the unit.
    """
    value = value or ""
    hits = list(re.finditer(unit, value, re.IGNORECASE))
    if not hits:
        return [], ""
    starts = [run.start() for run in re.finditer(r"[^\s\u00b7\[\],()/;:]+", value)]
    opens, closes, digits = (
        [mark.start() for mark in re.finditer(pattern, value)] for pattern in (r"\[", r"\]", r"\d"))
    found = []
    for hit in hits:
        end = hit.start()
        while end and value[end - 1].isspace():
            end -= 1
        if end and value[end - 1] == "]":
            index = bisect.bisect_left(opens, end - 1) - 1
            opened = opens[index] if index >= 0 else 0
            whole = index >= 0 and closes[bisect.bisect_right(closes, opened)] == end - 1
            token = value[opened + 1:end - 1].strip() if whole else value[opened:end]
        elif end and value[end - 1] not in "\u00b7[,()/;:":
            begin = starts[bisect.bisect_right(starts, end - 1) - 1]
            first = bisect.bisect_left(digits, begin)
            numeric = first < len(digits) and digits[first] < end
            if not numeric and value[max(begin, end - 4):end].lower() != "none":
                continue
            token = value[begin:end]
            if numeric and begin > 1 and value[begin - 1] in ",()/;:" and value[begin - 2] in "0123456789.":
                reach = begin - 1
                while reach and value[reach - 1] in "0123456789.,()/;:":
                    reach -= 1
                token = value[reach:end]
        else:
            continue
        found.append(token)
        word = re.compile(r"\w*").match(value, hit.end()).group(0)
        if word:
            return found, f"`{value[hit.start():hit.end()]}{word}` after a value is not the unit `{unit}`"
        return found, ""
    return found, ""


def budget_count(value, unit):
    """Return the number before a unit in a budget line, None for 'none', 'absent' unless there is one plain number."""
    found, why = budget_tokens(value, unit)
    if why or len(found) != 1 or not re.fullmatch(r"\d+(?:\.\d+)?|none", found[0], re.IGNORECASE):
        return "absent"
    return None if found[0].lower() == "none" else float(found[0])


def budget_runs(budget):
    """Return the whole, positive number of agent runs per item a Budget line names, None when it names none."""
    found, why = budget_tokens(budget, "agent runs")
    try:
        whole = not why and len(found) == 1 and re.fullmatch(r"\d+", found[0])
        return int(found[0]) if whole and int(found[0]) > 0 else None
    except ValueError:
        return None


def budget_note(value, unit):
    """Return ': <what is wrong>' naming the word or value that budget_count refused, or '' when nothing names it."""
    found, why = budget_tokens(value, unit)
    odd = [token for token in found if not re.fullmatch(r"\d+(?:\.\d+)?|none", token, re.IGNORECASE)]
    why = why or (f"`{odd[0]}` is not a plain number" if odd else "")
    return f": {why}" if why else ""


def settings_lines(preflight):
    """Return ([(label, value)] the approved preflight.md sets, findings), read as check reads them."""
    budget = re.search(r"^\s*-\s*Budget:\s*(.*)$", preflight, re.MULTILINE)
    found = {"Project budget": budget.group(1).split("<!--")[0].strip() if budget else None}
    for label in ("Project branch", "Time limit per item", "Stop after", "Rule tests"):
        value = preflight_value(preflight, label)
        value = value.split("<!--")[0].strip() if value else value
        found[label] = f"`{value}`" if label == "Rule tests" and value and value.lower() != "none" else value
    runs = budget_runs(found["Project budget"] or "")
    lines, problems = [], []
    for label in ("Project branch", "Time limit per item", "Budget", "Stop after", "Rule tests"):
        if any(f"{label}:" in line and UNSAFE.search(line.rstrip("\r")) for line in preflight.split("\n")):
            problems.append(f"preflight.md: {label} holds a control character; it cannot go in the settings file")
    if problems:
        return lines, problems
    for label in ("Project branch", "Time limit per item", "Project budget", "Stop after", "Rule tests"):
        value = found[label]
        if value:
            lines.append((label, value))
        if label == "Project budget" and runs:
            cap = budget_count(found["Project budget"], "tokens")
            typed = budget_tokens(found["Project budget"], "tokens")[0]
            cap = "none" if cap in (None, "absent") else format(decimal.Decimal(typed[0]), "f").split(".")[0]
            lines.append(("Budget per run", f"[{runs}] agent runs \u00b7 [{cap}] tokens"))
    return lines, problems


def budget_named(value, unit, none_ok=True):
    """Return ': <the token budget_count refused>' for a unit on a Budget line, so no refusal is left unnamed."""
    note = budget_note(value, unit)
    if note:
        return note
    minus = budget_minus(value, unit)
    if minus:
        return f": `{minus}` is negative"
    if not none_ok and budget_count(value, unit) is None:
        return f": `none` is not allowed before `{unit}` here; write a number"
    hit = re.search(unit, value, re.IGNORECASE)
    if not hit:
        return f": no number in front of `{unit}`"
    words = value[:hit.start()].split()[-1:]  # the word before the unit, found without a backtracking pattern
    shown = f"{words[0]} {hit.group(0)}" if words else hit.group(0)
    if budget_count(value, unit) not in (None, "absent"):
        return f": `{shown}` is not a positive number" + ("" if unit in ("hours", "usd") else " that is whole")
    return f": `{shown}` has no plain number"


def budget_problems(budget):
    """Return what is wrong with a Budget line's value: the one verdict project_run.py shares with the approval."""
    found = []
    for unit, none_ok in (("sessions", False), ("tokens", True), ("hours", True)):
        number = budget_count(budget, unit)
        minus = budget_minus(budget, unit)
        if (number is None and not none_ok) or budget_bad(number, unit != "hours") or minus:
            found.append(f"preflight.md: Budget has no positive number of {unit}{' or none' if none_ok else ''}"
                         + budget_named(budget, unit, none_ok))
    if budget_runs(budget) is None:
        found.append("preflight.md: Budget has no positive whole number of agent runs per item"
                     + budget_named(budget, "agent runs"))
    if re.search(r"usd", budget, re.IGNORECASE):
        number = budget_count(budget, "usd")
        minus = budget_minus(budget, "usd")
        if budget_bad(number) or minus:
            found.append("preflight.md: Budget has a usd cap that is not a positive number or none"
                         + budget_named(budget, "usd"))
    return found


def budget_findings(text):
    """Return the findings for the Budget line's sessions, tokens, hours and the per-item time limit."""
    found = []
    line = re.search(r"^\s*-\s*Budget:\s*(.*)$", text, re.MULTILINE)
    budget = line.group(1).split("<!--")[0].strip() if line else None
    if budget is not None:
        found += budget_problems(budget)
    line = re.search(r"^\s*-\s*Per session:\s*(.*)$", text, re.MULTILINE)
    session = line.group(1).split("<!--")[0].strip() if line else None
    for unit in (("turns", "usd") if session is not None else ()):
        number = budget_count(session, unit)
        if re.search(r"-\s*\d", session) or budget_bad(number, unit == "turns"):
            found.append(f"preflight.md: Per session has no positive {'whole ' if unit == 'turns' else ''}number of "
                         f"{unit} or none" + budget_note(session, unit))
    limit = preflight_field(text, "Time limit per item")
    if limit is not None and item_hours(limit) is None:
        found.append("preflight.md: Time limit per item has no positive number of hours")
    return found
