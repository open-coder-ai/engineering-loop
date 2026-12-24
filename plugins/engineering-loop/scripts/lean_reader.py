"""The lean run's one reader: when it is wanted, the one Agent call that starts it, and what its reply says.

`order` writes the diff, the facts and the prompt into the run folder and notes the call in the loop's home. The Agent
hook keeps what the agent of exactly that call returns (agent_seal); `take` reads that, never a file of the lead's.
"""
import json
import os
import re

import agent_seal
import lean_reader_reply as replies
import loop_git
import loop_git_text
import model_choice
import run_log_reply
from lean_reader_reply import NotRead  # noqa: F401  what `take` raises
from loop_md import read_text, stop, write_atomic
from run_log_notice import blocks
from verify_record_base import text_sha256

FIRST, LOOK, AGENT = "reader", "reader-look", "reader-agent"
HERE = os.path.dirname(os.path.abspath(__file__))
LIMITS = os.path.join(HERE, "lean.json")
SIGNALS = ("public", "data", "security")
MAX_FILES = 5  # when lean.json says no other: the small path's size
DOCS = re.compile(r"(?i)(^|/)(readme|changelog|contributing|license|notice)(\.[a-z]+)?$"
                  r"|^docs/.*\.(md|rst|txt|png|svg)$")
TESTS = re.compile(r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]+$|(_test|\.test|\.spec)\.[A-Za-z0-9]+$")


def limits():
    """Return lean.json, or {} when it cannot be read."""
    try:
        with open(LIMITS, encoding="utf-8") as handle:
            found = json.load(handle)
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def listed(points, name):
    """Return the Files or Touches entries of points, given as the text of points.md or as a mapping."""
    if isinstance(points, str):
        line = re.search(rf"(?mi)^{name}:(.*)$", points)
        value = line.group(1) if line else ""
    else:
        value = (points or {}).get(name, "")
    words = value.split(",") if isinstance(value, str) else value or []
    return [str(word).strip() for word in words if str(word).strip().lower() not in ("", "none")]


def setting(path, label):
    """Return the text of the settings file's `- label:` line, comments and backticks dropped, or ''."""
    if not path or not os.path.isfile(path):
        return ""
    found = re.search(rf"(?m)^-\s*{re.escape(label)}:[ \t]*(.*)$", read_text(path))
    return found.group(1).split("<!--")[0].strip().strip("`[]") if found else ""


def quiet(changed, altered):
    """Say whether every changed file is a document or a new test: nothing there an input can reach."""
    names = [one.get("file") if isinstance(one, dict) else one for one in altered]
    return all(DOCS.search(name) or (TESTS.search(name) and name not in names) for name in changed)


def wanted(points, facts, settings, flags):
    """Return why a reader is to read this change, or '' when nobody is."""
    changed = list((facts.get("files") or {}).get("changed") or [])
    if not changed:
        return ""
    if (flags or {}).get("care"):
        return "you asked for it (--care)"
    if setting(settings, "Independent check").lower().startswith("always"):
        return "the settings file says Independent check: always"
    if quiet(changed, (facts.get("old_tests") or {}).get("changed") or []):
        return ""
    declared = [word.lower() for word in listed(points, "touches")]
    signals = [name for name in SIGNALS if name in declared or name in (facts.get("signals") or [])]
    if signals:
        return f"the change touches {', '.join(signals)}"
    most = limits().get("max_files", MAX_FILES)
    if not declared and len(listed(points, "files")) <= most < len(changed):
        return f"taken for a small task, but {len(changed)} files changed"
    return ""


def model(ctx):
    """Return the reader's model: the person's flag, the settings file's review group, then lean.json's middle one."""
    found = re.search(r"\breview\b\s*[:=]?\s*\[?([^\]\s·,]+)", setting(ctx.settings, "Models"))
    for name in ((ctx.flags or {}).get("model_review"), found and found.group(1),
                 (limits().get("models") or {}).get("middle")):
        chosen = model_choice.clean({"review": name or ""}).get("review")
        if chosen and model_choice.VALUE.fullmatch(chosen):
            return chosen
    stop("could not check: lean.json names no middle model and none is set for the review group")


def diff_of(repo, base, tree):
    """Return the change as text: base to the facts' tree, or to the work tree with its new files named."""
    git = loop_git.git
    held = tree and git(repo, "cat-file", "-e", f"{tree}^{{tree}}").returncode == 0
    ends = [base, tree] if held else [base]
    done = git(repo, *loop_git_text.options(), *loop_git_text.DIFF, *ends, "--")
    if done.returncode != 0:
        stop(f"could not check: git diff failed for the reader ({done.stderr.strip()[:200]})")
    text = done.stdout
    if not held:
        new = git(repo, "ls-files", "--others", "--exclude-standard", "-z").stdout.split("\0")
        text += "".join(f"\nNew file, not yet tracked (read it): {name!r}" for name in new if name)
    return text if text.strip() else "No difference from the base.\n"


def filled(name, values):
    """Return a prompt text file with each __TOKEN__ replaced once."""
    with open(os.path.join(HERE, name), encoding="utf-8") as handle:
        text = handle.read()
    return re.sub(r"__([A-Z]+)__", lambda found: values[found.group(1)], text)


def numbered(rows):
    """Return the rows asked about at the second look, one numbered line each."""
    return "\n".join(f"{number}. {one['file']}:{one['line']} input {one['input']}: {one['says']}"
                     for number, one in enumerate(rows, 1))


def inputs(ctx, facts, role, rows):
    """Write the diff, the facts and the prompt file; return the prompt file's path and each input file's hash."""
    folder = os.path.join(ctx.run, "reader")
    if os.path.islink(folder):
        stop(f"could not check: {folder} is a link")
    os.makedirs(folder, exist_ok=True)
    paths = {name: os.path.join(folder, f"{role}{end}").replace("\\", "/")
             for name, end in (("DIFF", ".diff"), ("FACTS", ".facts.json"), ("PROMPT", ".md"))}
    short = {"signals": facts.get("signals") or [], "files": facts.get("files") or {},
             "tests_altered_by_the_change": (facts.get("old_tests") or {}).get("changed") or []}
    values = {"DIFF": paths["DIFF"], "FACTS": paths["FACTS"], "REPO": ctx.repo.replace("\\", "/"),
              "ROWS": numbered(rows or [])}
    texts = {"DIFF": diff_of(ctx.repo, ctx.base, facts.get("tree")),
             "FACTS": json.dumps(short, indent=1) + "\n",
             "PROMPT": filled("lean_reader_look.txt" if rows else "lean_reader_prompt.txt", values)}
    for name, path in paths.items():
        if os.path.islink(path):
            stop(f"could not check: {path} is a link")
        write_atomic(path, texts[name])
    return paths["PROMPT"], {path: text_sha256(path) for path in paths.values()}


def order(ctx, why, rows=None):
    """Return the lines that start the reader; with `rows` (its own BLOCK rows), its one look at the repair."""
    import lean_record  # here: the record is only needed to order, never to judge or read
    facts = lean_record.get(ctx.spec, "facts")
    if not facts:
        stop("could not check: no facts are recorded for the reader")
    role = LOOK if rows else FIRST
    path, files = inputs(ctx, facts, role, rows)
    spec = ctx.spec.replace("\\", "/")
    spec = f'"{spec}"' if " " in spec else spec
    prompt = (f"RUN-LOG: spec={spec} stage=verify agent={AGENT}\n"
              f"Your inputs are in {path} . Read that file first, then do what it says.")
    if role == FIRST:  # a new first reading: an earlier look is no longer the one to take
        agent_seal.update(ctx.spec, lambda record: [record.get(key, {}).pop(LOOK, None)
                                                    for key in ("asked", "returned")])
    agent_seal.ask(ctx.spec, role, AGENT, prompt, path, files=files, rows=rows or [])
    return (f"A second pair of eyes: {why}.\n"
            f"DO: one Agent call, subagent_type engineering-loop:{AGENT}, model {model(ctx)}, in the foreground, "
            f"with exactly this prompt:\n{prompt}")


def reports(transcript):
    """Yield each thing an agent's transcript says it reported, oldest first."""
    for line in run_log_reply.rows(transcript):
        for block in blocks(line):
            given = block.get("input")
            if block.get("type") == "tool_use" and block.get("name") == "SubagentHandback" and isinstance(given, dict):
                yield str(given.get("message") or "")
            elif line.get("type") == "assistant" and block.get("type") == "text":
                yield str(block.get("text") or "")


def received(ctx, role):
    """Return what the hook kept of the reader's return, or None when it has kept nothing. Of a background reader,
    whose end no hook sees, the first whole report in its transcript: a later one could have been asked for."""
    entry = agent_seal.held(ctx.spec).get("returned", {}).get(role)
    if not entry:
        return None
    if not entry.get("background"):
        return entry.get("text") or ""
    for text in reports(entry.get("transcript")):
        try:
            replies.lines_of(text)
        except NotRead:
            continue
        return text
    return None


def strays(ctx):
    """Return the reply files for the reader in the run folder: the hook writes none, so someone else did."""
    try:
        names = os.listdir(ctx.run)
    except OSError:
        return []
    return sorted(name for name in names if name.startswith("reply-") and "reader" in name)


def take(ctx, reply=None):
    """Return the reader's rows, [] for nothing found; raise NotRead when there is no report of its own to read."""
    asked = agent_seal.held(ctx.spec).get("asked", {})
    role = LOOK if LOOK in asked else FIRST
    wrote = "; a reply file the hook did not write lies in the run folder and was not read" if strays(ctx) else ""
    if role not in asked:
        raise NotRead("no reader was asked for" + wrote)
    kept = received(ctx, role)
    if kept is None:
        raise NotRead("the hook has seen no whole reply from it" + wrote)
    try:
        rows = replies.look(kept, ctx.repo, asked[role]["rows"]) if role == LOOK else replies.report(kept, ctx.repo)
    except NotRead as why:
        raise NotRead(f"{why}{wrote}") from None
    if reply is not None and " ".join(reply.split()) != " ".join(kept.split()):
        rows.append(replies.note("a reply other than the reader's own was offered and not used"))
    if wrote:
        rows.append(replies.note(wrote.lstrip("; ")))
    return rows


def unread(why):
    """Return what the end says when no report could be read, also after the second ask."""
    return f"nobody but the author read this change, since {why}"

