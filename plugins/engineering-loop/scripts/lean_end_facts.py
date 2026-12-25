"""Small readings of a lean run's facts, and the cleaning of words that reach a person or GitHub."""
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = "a rule of this plugin: "  # begins a guard row that no rule of the project's own made
SCRIPTS = "scripts not known: "  # begins a packages row on a lock file that does not say what runs at an install
RED_BEFORE = "it was red before the change too"  # lean_facts' words for lint that was red at the base
# folders of one machine; a path below one is cut to its last name, wherever the text is made
MACHINE = re.compile(r"(?<![\w.:/-])(?:(?:~|/(?:home|Users|root|tmp|var|private|mnt|workspace|opt|srv|builds|__w))"
                     r"(?:/[^\s/\\:'\"`|()\]]+)+|(?:\b[A-Za-z]:|\\\\[\w.-]+)(?:[\\/][^\s/\\:'\"`|()\]]+)+)")
SIGN_IN = re.compile(r"\b((?:https?|ssh|git)://)[^/@\s]+@")  # the user and token of a hosted address
# an address on a person's machine: user@host:/path, user@host:~/path, user@host:name.git, ssh to a home folder
ON_MACHINE = re.compile(r"(?<![\w.-])[\w.-]+@[\w.-]+:(?:[/~][^\s'\"`|()]*|[^\s'\"`|()/:]+\.git\b)"
                        r"|\bssh://[^\s'\"`|()]*?/(?:home|Users|~)[^\s'\"`|()]*")
MENTION = re.compile(r"(?<![\w`])@[A-Za-z][\w/-]*")


def last_name(path):
    """Return the last name of a path."""
    return re.split(r"[\\/]", path)[-1]


def scrub(text):
    """Return the text with no path of this computer, no machine's address and nothing that signs in to a host."""
    text = SIGN_IN.sub(r"\1", ON_MACHINE.sub("[remote]", str(text)))
    home = os.path.expanduser("~")
    if len(home) > 3:  # a home folder kept somewhere MACHINE does not know
        below = rf"(?<![\w.:/-]){re.escape(home)}(?![\w.-])(?:[/\\][^\s/\\:'\"`|()\]]+)*"
        text = re.sub(below, lambda found: "~" if found.group(0) == home else last_name(found.group(0)), text)
    return MACHINE.sub(lambda found: last_name(found.group(0)), text)


def one_line(text):
    """Return the text on one line; its spaces stay, for a request may quote them."""
    return re.sub(r"[^\S ]+", " ", re.sub(r"\s*[\r\n\v\f\x1c-\x1e\x85\u2028\u2029]\s*", " ", str(text))).strip()


def marked(text):
    """Return the text with every quotation whose spaces a page would swallow (at an end, or two in a row) in code
    marks; what stands in code marks stays."""
    def mark(found):
        said = found.group(0)
        return f"`{said}`" if said[0] != "`" and re.search(r'\A" | "\Z|  ', said) else said
    return re.sub(r'`[^`]*`|"[^"`]*"', mark, text)


def cut(text, limit):
    """Return the text on one line, cut at a word with "..." when it is longer than the limit."""
    text = one_line(text)
    if len(text) <= limit:
        return text
    kept = text[:limit + 1].rsplit(" ", 1)[0] if " " in text[:limit + 1] else text[:limit]
    return kept.rstrip(" ,.;:") + "..."


def safe(text, limit=160):
    """Return words from a person, a file or an agent as one harmless line: no marker, no mention, no local path."""
    text = str(text).replace("<!--", "").replace("-->", "")
    return cut(MENTION.sub(lambda found: f"`{found.group(0)}`", scrub(text)), limit)


def sentence(text, limit=200):
    """Return words as a sentence of their own: a capital first and a stop at the end; a name or a command stays."""
    said = safe(text, limit)
    said = said[:1].upper() + said[1:] if re.match(r"[a-z]+[ ,]", said) else said
    return said if not said or said[-1] in ".!?" else said + "."


def words():
    """Return the text templates."""
    with open(os.path.join(HERE, "lean_end_words.json"), encoding="utf-8") as handle:
        return json.load(handle)


def fill(name, /, **slots):
    """Fill the __TOKEN__ words of a template, in one pass, so a value cannot name a token."""
    return re.sub(r"__([A-Z]+)__", lambda found: str(slots[found[1].lower()]), words()[name])


def old_state(facts):
    """Return pass, fail or not-run for the old tests; anything else unknown is not-run."""
    state = (facts.get("old_tests") or {}).get("state")
    return state if state in ("pass", "fail") else "not-run"


def timed_out(facts):
    """Return the suite's time limit when a run of every test did not end, else the seconds of the first command
    stopped at its limit, else None."""
    if held := ((facts.get("old_tests") or {}).get("slow") or {}).get("seconds"):
        return held
    return next((row.get("seconds", 0) for row in facts.get("commands") or [] if row.get("end") == "time"), None)


def ids(facts, state):
    """Return the ids of the points in this state."""
    return [point["id"] for point in facts.get("points") or [] if point["state"] == state]


def open_points(facts):
    """Return what is open among the points, as words, or ''."""
    held = [f"{ident} is not done" for ident in ids(facts, "not-done")]
    held += [f"{ident} is not shown by a test" for ident in ids(facts, "not-shown")]
    if not (facts.get("points") or []):
        return "no point of the request was checked"
    return ", ".join(held)


def guard_errors(facts):
    """Return the findings of the plugin's and the project's rules that block, as words."""
    return [safe(line.removeprefix("error: "), 300) for line in facts.get("guard") or []
            if str(line).startswith("error: ")]


def package_lines(facts, most):
    """Return the lines on packages: the new ones, the files not read, and where an install may run code unsaid."""
    rows = [str(row) for row in facts.get("packages") or []]
    kinds = (("packages", ""), ("unchecked", "not checked: "), ("scripts", SCRIPTS))
    marks = tuple(mark for _, mark in kinds if mark)
    held = {name: [row[len(mark):] for row in rows if (row.startswith(mark) if mark else not row.startswith(marks))]
            for name, mark in kinds}
    return [fill(name, names=", ".join(safe(one, 100) for one in found[:most])
                 + (f" and {len(found) - most} more" if len(found) > most else ""))
            for name, found in held.items() if found]


def guard_lines(facts, most):
    """Return the first findings that block, each with whose rule it is."""
    return [fill("guard_plugin" if line.startswith(PLUGIN) else "guard", says=line.removeprefix(PLUGIN))
            for line in guard_errors(facts)[:most]]


def guard_first(facts):
    """Return the headline's words for findings that block: whose rules refuse part of the change."""
    whose = {line.startswith(PLUGIN) for line in guard_errors(facts)}
    return [fill(name) for name, plugin in (("guard_first", False), ("guard_plugin_first", True)) if plugin in whose]


def lint_red(facts):
    """Say whether lint fails and did not fail like that before the change."""
    lint = facts.get("lint") or {}
    return lint.get("state") == "fail" and lint.get("why") != RED_BEFORE


def lint_unrun(facts):
    """Say why the project's lint command did not run; "" when it ran, or when there is none."""
    lint = facts.get("lint") or {}
    return safe(lint.get("why") or "", 200) if lint.get("unrun") else ""


def unrun_words(facts):
    """Return a step's sentence for a lint that did not run, so "checked" is never read of it; else ""."""
    why = lint_unrun(facts)
    return fill("step_unrun", why=why.rstrip(".")) if why else ""


def new_red(facts):
    """Return what the change brings that is red: each new or changed test, and each command that ends red."""
    found = facts.get("new_tests") or {}
    return [row["test"] for row in found.get("red") or []] + [f"`{row['command']}`"
                                                              for row in found.get("errors") or []]


def no_pull_request(facts):
    """Say whether the facts forbid publishing: a secret, a broken old test, a red new one or a rule's refusal."""
    return bool(facts.get("secrets") or (facts.get("old_tests") or {}).get("broken") or new_red(facts)
                or facts.get("unasked") or guard_errors(facts))


def changed_tests(facts):
    """Return the old tests the request asked to change, each {"test", "how", "point"}."""
    return (facts.get("old_tests") or {}).get("changed") or []


def lacks_lines(facts, most):
    """Return the line on tests that need ignored build output a clean copy lacks, and what would build it there."""
    held = facts.get("lacks")
    if not held:
        return []
    names = [", ".join(safe(name, 100) for name in held[key][:most])
             + (f" and {len(held[key]) - most} more" if len(held[key]) > most else "") for key in ("needs", "tests")]
    how = ""
    if held.get("failed"):
        how = fill("lacks_failed", why=safe(held["failed"], 200))
    elif held.get("offer"):
        how = fill("lacks_offer", line=safe(held["offer"], 100))
    return [fill("lacks", needs=names[0], names=names[1], how=how)]


def kind_lines(facts, most):
    """Return the lines of ordinary cases: a lint that passed, the time limit, why old tests are red, a package."""
    old, lint = facts.get("old_tests") or {}, facts.get("lint") or {}
    out = [fill("lint_pass")] if lint.get("state") == "pass" else []
    if timed_out(facts) is not None:
        out.append(fill("slow_setting"))
    if reasons := [f"{safe(name, 100)}: {safe(why, 100)}" for name, why in (old.get("reasons") or {}).items()]:
        more = f"; and {len(reasons) - most} more" if len(reasons) > most else ""
        out.append(fill("red_why", names="; ".join(reasons[:most]) + more))
    if missing := facts.get("missing_package"):
        how = fill("install_with", line=safe(missing["install"], 100)) if missing.get("install") else ""
        out.append(fill("not_installed", name=safe(missing["name"], 80), how=how))
    return out


def listed(names, limit=3):
    """Return the first names and how many more there are."""
    held = [safe(name, 100) for name in names[:limit]]
    return ", ".join(held) + (f" and {len(names) - limit} more" if len(names) > limit else "")


def passed(rows, unrun=()):
    """Return that the old tests pass, leaving out those the change removed or rewrote; `unrun`: suites not run."""
    removed = sum(row.get("how") == "removed" for row in rows)
    said = [f"{n} {'was' if n == 1 else 'were'} {how}" for n, how in ((removed, "removed"),
            (len(rows) - removed, "changed")) if n]
    return fill("old_pass_but", what=" and ".join(said)) if rows else fill(
        "old_pass_ran" if unrun else "old_pass")


def slow_line(slow):
    """Return the one sentence for a suite that did not end within its limit: what is not known, and what did run."""
    kinds_of = (("slow_whole", "whole"), ("slow_old", "old"), ("slow_new", "new"))
    did = [fill(name, names=listed(slow[key])) for name, key in kinds_of if slow.get(key)]
    return fill("slow_suite", s=slow["seconds"], did=" and ".join(did) or words()["slow_none"])
