"""The card a person reads before the first run in a project, and its three lines before every later one.

Every line is about the run at hand: the real branch, folders and commands, and no step that will not come."""
import json
import os

import loop_paths
import project_rules_state as state
import records_place
from gate_base import git
from loop_md import clean_text, read_text

HERE = os.path.dirname(os.path.abspath(__file__))
OPEN, CLOSE = "--- card ---", "--- end of card ---"  # around the printed card; the person sees neither


def table():
    """Return the card's words."""
    return json.loads(read_text(os.path.join(HERE, "onboard_card.json")))


def filled(text, **slots):
    """Return a text with its __NAME__ marks filled in."""
    for name, value in slots.items():
        text = text.replace(f"__{name.upper()}__", value)
    return text


def coded(text):
    """Return a value as code: one line, no backtick of its own."""
    return "`" + clean_text(str(text)).replace("`", "'") + "`"


def path_shown(path):
    """Return a path as code, with forward slashes."""
    return coded(path.replace("\\", "/"))


def main_branch(repo):
    """Return the project's default branch as setup would write it."""
    import onboard_make  # here: setup's steps load the gate
    return clean_text(onboard_make.default_branch(records_place.main_root(loop_paths.production_root(repo) or repo)))


def place(words, specs, why, root):
    """Return where the notes lie, as the card says it."""
    kind = "" if records_place.own_place(os.path.realpath(specs), records_place.main_root(root)) else why or "saved"
    return filled(words["place"][kind], path=path_shown(specs))


def card(repo, name, plan, commands, full=False, note="", limits=None):
    """Return the card's lines for a first run. `plan`: onboard.project's; `commands`: the test commands found; `note`:
    words after the notes' place; `limits`: (runs, tokens), said on the full path, where they stop a run."""
    words, rows = table(), table()["rows"]
    end = words["end"] if plan["is_repo"] and git(repo, "remote", check=False) else words["end_no_remote"]
    steps = list(words["full" if full else "light"])
    if not full and not commands:
        steps[2] = words["light_no_tests"]
    slots = {"branch": f"`loop/{clean_text(name)}`" if name else "`loop/` and a short name", "end": end,
             "main": main_branch(repo) if plan["is_repo"] else "main",
             "place": place(words, plan["specs"], plan["why"], plan["root"]) + note,
             "home": path_shown(loop_paths.home())}
    shown = [rows["code"], rows["notes_full" if full else "notes_light"], rows["home"],
             rows["hooks" if plan["hooks"] else "own_hooks"]]
    lines = [f"**{words['title']}**", "", f"**{words['how']}**"]
    lines += [f"{number}. {filled(step, **slots)}" for number, step in enumerate(steps, 1)]
    lines += ["", "| " + " | ".join(words["table"]) + " |", "|---|---|"]
    lines += [filled("| " + " | ".join(row) + " |", **slots) for row in shown]
    lines += ["", filled(words["tests"], tests=" and ".join(map(coded, commands))) if commands else words["tests_ask"]]
    lines += [filled(words["limit"], runs=str(limits[0]), tokens=f"{int(limits[1]):,}")] if full and limits else []
    lines += [words["models"] if full else words["helpers"], "",
              words["change" if plan["hooks"] else "change_own_hooks"], "", words["ask"]]
    return lines


def framed(lines):
    """Return the card as printed for the lead: its lines between two marks."""
    return "\n".join([OPEN, *lines, CLOSE])


def again(repo, name, commands, specs, main):
    """Return the three lines before every later run; `main`: the default branch its settings name."""
    words = table()
    tests = " and ".join(map(coded, commands)) or "no command is set"
    return [filled(line, branch=f"`loop/{clean_text(name)}`", main=clean_text(main), tests=tests,
                   place=place(words, specs, "", loop_paths.production_root(repo)))
            for line in words["again"]]


def for_project(repo):
    """Return where a larger project keeps its records."""
    main = records_place.main_root(loop_paths.production_root(repo) or os.path.realpath(repo))
    beside, name = main + "-specs", os.path.basename(main) + "-specs"
    return [filled(line, path=path_shown(beside), repository=clean_text(name)) for line in table()["project"]]


def command(args, project):
    """The card of a full run, or with --again its three lines, or with --project where a larger project's records
    go. Makes nothing in the project."""
    import lean_facts
    import lean_open
    import lean_setup
    import onboard_detect
    if args.project:
        print("\n".join(for_project(args.repo)))
        return 0
    if args.again:
        paths = loop_paths.locate(args.repo)
        commands = lean_facts.settings_commands(paths["settings"], lean_facts.TESTS)
        print("\n".join(again(args.repo, args.name or "[feature]", commands, paths["specs"],
                              lean_open.default_branch(paths["settings"]))))
        return 0
    plan = lean_setup.planned(args.repo, project)
    unit = onboard_detect.commands(plan["root"]).get("unit")
    limits = (80, onboard_detect.table()["first_run_tokens"])
    print(framed(card(plan["root"], args.name, plan, [unit["command"]] if unit else [], True,
                      lean_setup.gone(args.repo), limits)))
    mark()
    return 0


def add(commands, project):
    """Add `card` to onboard.py's commands; `project` is its own folder reader."""
    said = commands.add_parser("card", help="print what a full run does and where things go, for the person to read "
                               "before setup; makes nothing in the project")
    said.add_argument("--name", help="the feature's name, for its branch")
    said.add_argument("--again", action="store_true", help="the three lines before a later run")
    said.add_argument("--project", action="store_true", help="where a project of several features keeps its records")
    said.set_defaults(run=lambda args: command(args, project))
    return said


def mark(session=None):
    """Keep that a card was printed for this session, so that the stop hook can tell once when nobody showed it."""
    session = session or os.environ.get("CLAUDE_CODE_SESSION_ID")
    if session:
        state.save(state.place("rules-sessions", "card " + session), {"printed": True})


def said(transcript, title):
    """Say whether an answer or a question of the lead in the session's transcript holds the card's title; None when
    the transcript cannot be read."""
    try:
        with open(transcript, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if title not in line or '"assistant"' not in line:
                    continue
                entry = json.loads(line)
                content = (entry.get("message") or {}).get("content") if entry.get("type") == "assistant" else None
                parts = [content] if isinstance(content, str) else [
                    part.get("text") or "" if part.get("type") == "text" else json.dumps(part.get("input") or {})
                    for part in content or [] if isinstance(part, dict) and part.get("type") in ("text", "tool_use")]
                if any(title in part for part in parts):
                    return True
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    return False


def dropped(event):
    """Return, once, the reason to hold a stop when the card was printed in this session and never shown, else ''."""
    session = event.get("session_id")
    path = state.place("rules-sessions", "card " + session) if session else ""
    if not path or event.get("stop_hook_active") or not state.load(path).get("printed"):
        return ""
    words = table()
    state.save(path, {"printed": False})
    if words["title"] in str(event.get("last_assistant_message") or ""):
        return ""
    return words["missing"] if said(event.get("transcript_path") or "", words["title"]) is False else ""
