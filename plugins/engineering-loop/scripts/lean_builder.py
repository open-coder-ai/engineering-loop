"""Who builds a lean run, and the words that order the build and each fix."""
import glob
import json
import os
import re
from types import SimpleNamespace

import lean_place
import model_choice
import onboard_detect
from loop_md import clean_text, read_text, write_atomic
from onboard_rules import settings_commands

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
AGENT = "engineering-loop:coder-agent"
CHANGE = " To change it: add --model-write [name], or write it on the settings file's Models line."


def table(name="lean.json"):
    """Return a JSON file beside this module."""
    return json.loads(read_text(os.path.join(SCRIPTS, name)))


def shown_path(*parts):
    """Return a path with forward slashes, as a printed line and a prompt write it."""
    return os.path.join(*parts).replace("\\", "/")


def client(env=None):
    """Return the client the run is in, by the variable it gives its commands; `other` when none is seen."""
    env = os.environ if env is None else env
    return next((name for name, key in table()["client_env"].items() if env.get(key)), "other")


def transcript_of(env):
    """Return the session's transcript file, found by the session id the client gives its commands, or ''."""
    session = env.get("CLAUDE_CODE_SESSION_ID", "")
    if not re.fullmatch(r"[A-Za-z0-9-]+", session):
        return ""
    home = env.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    found = glob.glob(os.path.join(glob.escape(home), "projects", "*", session + ".jsonl"))
    return found[0] if len(found) == 1 else ""


def session_model(ctx=None, env=None):
    """Return the model of the latest answer in the session's transcript, or "" when it cannot be known."""
    path = transcript_of(os.environ if env is None else env)
    model = ""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if '"assistant"' not in line or '"model"' not in line:
                    continue
                try:
                    said = json.loads(line)
                    name = said["message"]["model"]
                    own = said["type"] == "assistant" and not said.get("isSidechain")
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
                if own and isinstance(name, str) and name and not name.startswith("<"):
                    model = name
    except OSError:
        return ""
    return model


def default_model(size, client_name=None):
    """Return the client's model for `small` or `middle`, or "": the session's own. The one way to lean.json's names."""
    return (table()["models"].get(client_name or client()) or {}).get(size, "")


def bare(name):
    """Return a model name in lower case without its context-size mark."""
    return re.sub(r"\[[^\]]*\]$", "", str(name or "").strip().lower())


def family(name):
    """Return the family a full model id or a short name belongs to, or None when it is not known."""
    return next((one for one in table()["families"]
                 if re.search(rf"(?:^|[-./]){one}(?:$|[-@.:])", bare(name))), None)


def same_model(wanted, session):
    """Say whether the session already runs the wanted model: a family name takes any id of it."""
    if not session:
        return False
    if bare(wanted) in table()["families"]:
        return family(session) == bare(wanted)
    return bare(wanted) == bare(session)


def settings_write(settings):
    """Return the write group's model on the settings file's Models line, or None when it names none."""
    if not settings or not os.path.isfile(settings):
        return None
    line = re.search(r"(?m)^-\s*Models:(.*)$", read_text(settings))
    text = line.group(1).split("<!--")[0] if line else ""
    found = re.search(r"\bwrite\b\s*[:=]?\s*`?\[?([^\]\s·,`]+)", text)
    return model_choice.clean({"write": found.group(1)}).get("write") if found else None


def named_model(settings, flags):
    """Return the model the person named for writing (a flag beats the settings file), or None."""
    given = SimpleNamespace(**{key: value for key, value in (flags or {}).items() if key.startswith("model_")})
    name = model_choice.clean(model_choice.from_args(given)).get("write") or settings_write(settings)
    if name and not model_choice.VALUE.fullmatch(name):
        raise model_choice.Refused(f"{name!r} is not a model name (letters, digits and . _ : [ ] -, up to 64)")
    return name


def not_small(points, files, touches):
    """Return why the task is not small, in plain words, or ''."""
    most = table()["small"]
    said = [touches] if isinstance(touches, str) else list(touches or ())
    areas = [one.strip() for item in said for one in item.split(",") if one.strip().lower() not in ("", "none")]
    count = len({one.strip() for one in files or () if one.strip()})
    if areas:
        return "it touches " + ", ".join(areas)
    if len(points) > most["points"]:
        return f"{len(points)} points"
    if not count:
        return "no files named"
    return f"{count} files" if count > most["files"] else ""


def choose(points, files, touches, settings, flags, session_model, client_name=None):
    """Return {small, model, who, why}: who builds, on which model, and the line the person reads."""
    reason = not_small(points, files, touches)
    small = not reason
    named = named_model(settings, flags)
    model = named or default_model("small" if small else "middle", client_name)
    who = "self" if not model or same_model(model, session_model) else "helper"
    size = "Small" if small else reason[0].upper() + reason[1:]
    if named:
        why = f"You named {named}: " + ("this session runs it and builds." if who == "self" else "it builds.")
    elif not model:
        why = f"{size}: this session's own model builds."
    elif who == "self":
        why = f"{size}: this session already runs the {'small' if small else 'middle'} model and builds."
    else:
        why = "Small: the small model builds." if small else f"The middle model builds: {reason}."
    return {"small": small, "model": model, "who": who, "why": why + CHANGE}


def spelled(repo, path):
    """Return the file at this repo path as the disk spells it, whatever the case asked for, or ''."""
    folder, _, name = path.rpartition("/")
    try:
        there = sorted(os.listdir(os.path.join(repo, folder)))
    except OSError:
        return ""
    found = next((one for one in there if one.lower() == name.lower()), "")
    full = f"{folder}/{found}" if folder else found
    return full if found and os.path.isfile(os.path.join(repo, full)) else ""


def leaves(repo, path):
    """Say whether a file of the project is a link to somewhere outside it."""
    inside = os.path.join(os.path.realpath(repo), "")
    return not os.path.realpath(os.path.join(repo, path)).startswith(inside)


def candidates(files=()):
    """Return the paths a rules file may stand at: the root's for agents, a named file's folders', contributors'."""
    rules = table()["rules"]
    first = [name for name in rules["root"] if "contributing" not in name.lower()]
    nested = [f"{folder}/{name}" for one in files for folder in folders_above(one) for name in rules["nested"]]
    return first + nested + [name for name in rules["root"] if name not in first]


def linked_out(repo, files=()):
    """Return the rules files that link outside the project: they are not read."""
    found = dict.fromkeys(filter(None, (spelled(repo, path) for path in candidates(files))))
    return [path for path in found if leaves(repo, path)]


def folders_above(name):
    """Return the folders between a named file and the root, nearest first; none for a path that leaves the repo."""
    parts = name.strip().strip("`").replace("\\", "/").split("/")
    if ".." in parts or os.path.isabs(name.strip()) or ":" in parts[0]:
        return []
    parts = [part for part in parts[:-1] if part not in ("", ".")]
    return ["/".join(parts[:depth]) for depth in range(len(parts), 0, -1)]


def rule_names(repo, files=()):
    """Return the rules files to read, in the order of `candidates`; none that links outside the project."""
    found = dict.fromkeys(filter(None, (spelled(repo, path) for path in candidates(files))))
    return [path for path in found if not leaves(repo, path)][:table()["rules"]["most"]]


def run_lines(ctx, label, key):
    """Return how this project runs its tests or lint: the settings file's line, else what its files show."""
    found = settings_commands(ctx.settings, (label,))
    if not found:
        seen = onboard_detect.commands(ctx.repo).get(key)
        found = [seen["command"]] if seen else []
    return " and ".join(f"`{one}`" for one in found) or "no command is set. Find how this project does it."


def filled(lines, values):
    """Return template lines with each __TOKEN__ replaced, in one pass: a value's own text is never read again."""
    return re.sub(r"__([A-Z]+)__", lambda found: str(values[found.group(1)]), "\n".join(lines))


def prompt_path(ctx, name):
    """Return the path of a prompt file of the run, in its neutral place."""
    return shown_path(lean_place.folder(ctx.spec), name)


def keep(ctx, name, text):
    """Write a prompt file and return its path."""
    path = prompt_path(ctx, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    write_atomic(path, text + "\n")
    return path


def helper_call(ctx, choice, path):
    """Return the helper's model and the two lines of its prompt."""
    spec = lean_place.folder(ctx.spec)
    spec = f'"{spec}"' if " " in spec else spec
    model = family(choice["model"]) or choice["model"]
    return (f"{AGENT}, model {model}, in the foreground, with exactly these two lines:\n"
            f"RUN-LOG: spec={spec} stage=build agent={AGENT.split(':')[1]}\n"
            f'Read "{path}" and do what is written there.')


def order(ctx, choice):
    """Write the build's prompt file and return the DO text: build it yourself, or the Agent call."""
    sheet = read_text(os.path.join(ctx.run, "points.md"))
    touches = list(re.finditer(r"(?m)^Touches:.*\n?", sheet))
    if touches:
        sheet = sheet[:touches[-1].start()] + sheet[touches[-1].end():]
    files = re.findall(r"(?m)^Files:(.*)$", sheet)
    files = files[-1].split(",") if files else ()
    outside = ", ".join(clean_text(name) for name in linked_out(ctx.repo, files))
    note = f"\nDO: tell the person: {outside} links outside the project and is not read." if outside else ""
    lines = table()
    path = keep(ctx, "build.md", filled(lines["prompt"], {
        "REPO": shown_path(ctx.repo), "SHEET": sheet.strip(),
        "RULES": ", ".join(rule_names(ctx.repo, files)) or "none",
        "TESTS": run_lines(ctx, "Unit tests", "unit"), "LINT": run_lines(ctx, "Lint / format / type check", "lint"),
        "SECONDS": lines["run_seconds"], "SHOWN": shown_path(ctx.run, "shown.md")}))
    if choice["who"] == "self":
        return f'DO: build it yourself: read "{path}" and do what is written there.{note}'
    return "DO: start " + helper_call(ctx, choice, path) + note


def capped(rows, most):
    """Return the rows as at most `most` lines, the last saying how many were left out."""
    lines = [line for row in rows for line in f"- {row}".splitlines() if line.strip()]
    if len(lines) <= most:
        return "\n".join(lines)
    return "\n".join(lines[:most - 1] + [f"({len(lines) - most + 1} more lines not shown)"])


def again(ctx, choice, rows, tries=1):
    """Write the fix file and return the DO line that sends the same builder back to it."""
    lines = table()
    build = prompt_path(ctx, "build.md")
    path = keep(ctx, "fix.md", filled(lines["fix"], {
        "TRY": tries, "TRIES": lines["tries"], "ROWS": capped(rows, lines["rows"]), "BUILD": f'"{build}"',
        "SHOWN": shown_path(ctx.run, "shown.md")}))
    said = f"Try {tries} of {lines['tries']}. Find the cause first."
    if choice["who"] == "self":
        return f'DO: {said} Read "{path}" and fix it yourself.'
    return (f"DO: {said} Send your helper the last line below with SendMessage.\n"
            "Without SendMessage or that helper, start " + helper_call(ctx, choice, path))
