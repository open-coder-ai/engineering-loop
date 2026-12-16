"""Preflight checks 7, 8, 9, 12 and 13: outside programs, keys, guardrails, sensitive paths and budget."""
import json
import os
import re
import shutil

import check_backlog
import interpreter
import select_checks
from loop_md import section
from preflight_base import approve_hint, no_gh, plain, raw, read, run, unnamed


VERSION = re.compile(r"\d+(?:\.\d+)*")
NAME = re.compile(r"^([A-Z][A-Z0-9_]{1,63})(?:\s*\([^()]*\))?$")
WORDS = re.compile(r"^[A-Za-z]+(?: [A-Za-z]+)+$")


def version_of(program, cwd):
    """Return a program's version (a name or the words of a command) as a tuple of numbers, or None."""
    for flag in ("--version", "-V", "version"):
        code, out = run([*([program] if isinstance(program, str) else program), flag], cwd, 30)
        found = VERSION.search(out) if code == 0 else None
        if found:
            return tuple(int(part) for part in found.group().split("."))
    return None


NEW_PROGRAM = re.compile(r"`?[A-Za-z][\w.+-]*`?(?:\s+\d[\d.]*(?:\s.*)?)?")


def program_entries(text):
    """Return each outside program's entry, its name first. An entry ends at a semicolon, and at a comma when what
    follows is a program (`git, gh`; `git, python3 3.9`); `python, 3.9 or later` and a note after a comma stay one."""
    entries = []
    for part in text.split(";"):
        current = []
        for piece in (item.strip() for item in part.split(",")):
            if piece and current and not NEW_PROGRAM.fullmatch(piece):
                current[-1] += " " + piece
            elif piece:
                current.append(piece)
        entries += current
    return entries


def check_programs(ctx):
    """Check 7: each outside program is present at its minimum version; entries are separated by semicolons."""
    value = raw(ctx["pre"], "Outside programs")
    if unnamed(value):
        return "skipped", "preflight.md names no outside program"
    failed, count = [], 0
    for entry in program_entries(plain(value)):
        words = entry.split()
        count += 1
        name, wanted = words[0].strip("`"), VERSION.search(entry[len(words[0]):])
        command = [name] if shutil.which(name) else interpreter.words() if re.fullmatch(r"python3?", name) else None
        if command is None or shutil.which(command[0]) is None:
            failed.append(f"{name} is not installed")
        elif wanted:
            minimum = tuple(int(part) for part in wanted.group().split("."))
            found = version_of(command, ctx["root"])
            if found is None:
                failed.append(f"{name} prints no version to compare with {wanted.group()}")
            elif found < minimum:
                failed.append(f"{name} is {'.'.join(map(str, found))}, below {wanted.group()}")
    if failed:
        return "fail", "; ".join(failed) + "; a person must install or upgrade it, locally and in CI"
    return "pass", f"{count} outside program(s) present at their minimum version"


def secret_names(ctx):
    """Return the names of the repository's CI secrets from gh, or an empty set when gh cannot say."""
    code, out = run([*ctx["gh"], "secret", "list", "--json", "name"], ctx["root"], 60)
    try:
        return {item["name"] for item in json.loads(out)} if code == 0 else set()
    except (ValueError, KeyError, TypeError):
        return set()


def check_keys(ctx):
    """Check 8: each key named is an environment variable or a CI secret; names only, a value is never printed."""
    value = raw(ctx["pre"], "Keys and accounts")
    if unnamed(value):
        return "skipped", "preflight.md names no key or account"
    parts = [part.strip() for part in re.split(r"[,;]", plain(value)) if part.strip()]
    entries, skipped = [], 0
    for part in parts:
        found = NAME.match(part)
        if found:
            entries.append(found.group(1))
        elif WORDS.match(part):
            skipped += 1
        else:
            return "fail", ("an entry of 'Keys and accounts' is not a key name (capital letters, digits, "
                            "underscores); it may be a value, so it is not shown. A person must write names only, "
                            "and rotate any key pasted")
    note = f"; {skipped} entry(ies) not a key name, not checked" if skipped else ""
    if not entries:
        return "skipped", "no key name to check" + note
    missing = [name for name in entries if not os.environ.get(name)]
    if missing:
        missing = [name for name in missing if name not in secret_names(ctx)]
    if missing:
        note += "; CI secrets not checked: no gh" if no_gh(ctx) else ""
        return "fail", (f"not set as an environment variable or a CI secret: {', '.join(missing)}; a person must set "
                        "each one (values are never shown here)" + note)
    return "pass", f"{len(entries)} named key(s) present (names only)" + note


def allowed_names(text):
    """Return the dependency names under '## Allowed dependencies' in decisions.md."""
    lines = section(text, "Allowed dependencies")
    body = re.sub(r"<!--.*?-->", "", "\n".join(lines), flags=re.DOTALL)
    names = [item.strip(" `[]-*") for item in re.split(r"[,\n]", body)]
    return [name for name in names if name and name.lower() not in ("none", "names, or none")]


def check_guardrails(ctx):
    """Check 9: the guardrails are as stated, and each allowed dependency is on the allowlist where one is used."""
    text, root = ctx["pre"], ctx["root"]
    guards = plain(raw(text, "Guardrails")).lower()
    policies = [] if unnamed(raw(text, "Policies")) else [p.strip() for p in plain(raw(text, "Policies")).split(",")]
    problems, verified = [], []
    if guards.startswith("repo"):
        lock = read(os.path.join(root, "chock.lock"))
        try:
            packs = {pack["id"] for pack in json.loads(lock)["packs"]} if lock else None
        except (ValueError, KeyError, TypeError):
            packs = None
        if packs is None:
            problems.append("no readable chock.lock: a person must run guardrails/setup_guardrails.py")
        else:
            missing = [policy for policy in policies if policy not in packs]
            problems += [f"policies not in chock.lock: {', '.join(missing)}"] if missing else []
            verified.append(f"{len(policies)} policy id(s) in chock.lock")
    if plain(raw(text, "Dependency allowlist")).lower().startswith("in place"):
        allow = read(os.path.join(root, ".chock", "dependency-allowlist.txt"))
        decisions = read(os.path.join(ctx["folder"], "decisions.md")) or ""
        if allow is None:
            problems.append("no .chock/dependency-allowlist.txt: a person must create it")
        else:
            listed_names = {line.strip().lower() for line in allow.splitlines() if line.strip()
                            and not line.lstrip().startswith("#")}
            absent = [name for name in allowed_names(decisions) if name.lower() not in listed_names]
            problems += [f"allowed in decisions.md but not on the allowlist: {', '.join(absent)}"] if absent else []
            verified.append("allowlist covers decisions.md")
    if problems:
        return "fail", "; ".join(problems) + "; a person must fix it, then approve again if a project file changed"
    if not verified:
        return "skipped", "nothing to check from the repo (agent-level or no guardrails, no allowlist)"
    return "pass", "; ".join(verified)


def rules_sensitive_list(text):
    """Return the sensitive path patterns written under '## Sensitive paths' in rules.md, in order, once each."""
    body = re.sub(r"<!--.*?-->", "", "\n".join(section(text, "Sensitive paths")), flags=re.DOTALL)
    if body.strip().strip("[]").strip().lower() in ("", "none", "globs, or none"):
        return []
    names = [re.sub(r"^[-*]\s+", "", item.strip()).strip(" `[]") for item in re.split(r"[,\n]", body)]
    return list(dict.fromkeys(name for name in names if name and name.lower() != "none"))


def rules_sensitive(text):
    """Return the sensitive path patterns written under '## Sensitive paths' in rules.md."""
    return set(rules_sensitive_list(text))


def check_sensitive(ctx):
    """Check 12: the sensitive paths in the settings file equal those in rules.md."""
    import sync_settings  # it reads rules.md with this module's reader
    rules = read(os.path.join(ctx["folder"], "rules.md"))
    if rules is None or not os.path.isfile(ctx["settings"]):
        return "fail", f"rules.md or the settings file is missing; a person must approve: {approve_hint()}"
    want, have = rules_sensitive(rules), set(select_checks.sensitive_paths(None, ctx["settings"]))
    if want != have:
        diff = sorted(want ^ have)
        return "fail", (f"the settings file and rules.md differ on sensitive paths ({', '.join(diff)}); a person "
                        f"must copy rules.md's list into the settings file, as intake does, with: "
                        f"{sync_settings.command(ctx['folder'])}")
    return "pass", f"{len(want)} sensitive path pattern(s) match in the settings file and rules.md"


def check_budget(ctx):
    """Check 13: the budget and stop lines are in the settings file, as the approved preflight.md states them."""
    where = ctx.get("run_settings") or ctx["settings"]  # a split keeps its own budget and stop lines
    text = read(where)
    if text is None:
        return "fail", f"the settings file {where} is missing; a person must approve: {approve_hint()}"
    lines, problems = check_backlog.settings_lines(ctx["pre"])
    if problems:
        return "fail", "; ".join(problems)
    wanted = dict(lines)
    problems = [f"'{label}' is missing from preflight.md" for label in ("Project budget", "Time limit per item")
                if label not in wanted]
    for label, value in lines:
        found = re.search(rf"^-\s*{re.escape(label)}:\s*(.*)$", text, re.MULTILINE)
        have = found.group(1).split("<!--")[0].strip() if found else None
        if have is None:
            problems.append(f"'{label}' is not in the settings file")
        elif have != value:
            problems.append(f"'{label}' differs between the settings file and preflight.md")
    if problems:
        return "fail", "; ".join(problems) + f"; a person must approve again: {approve_hint()}"
    return "pass", f"{len(lines)} settings line(s) match preflight.md, budget and stop lines included"
