"""The allow rules quick setup offers a person to add; nothing here writes a setting."""
import json
import os
import re

import interpreter

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "onboard_quick.json")
PLAIN_COMMAND = re.compile(r"[\w./:=,+@-]+(?: [\w./:=,+@-]+)*")  # no quoting, operator or pattern


def facts():
    """Return the facts file of the quick path's setup."""
    with open(DATA, encoding="utf-8") as handle:
        return json.load(handle)


def settings_commands(settings, labels):
    """Return the commands of these settings lines; `none` and a placeholder are no command."""
    text = ""
    if os.path.isfile(settings):
        with open(settings, encoding="utf-8", errors="replace") as handle:
            text = handle.read()
    found = []
    for label in labels:
        value = "".join(re.findall(rf"(?m)^-[ \t]*{re.escape(label)}:(.*)$", text)[:1]).split("<!--")[0]
        inside = value.split("`")[1::2] if "`" in value else [value]
        found += [one.strip() for one in inside if one.strip() not in ("", "none") and one.strip()[0] != "["]
    return list(dict.fromkeys(found))


def script_line(script, *words):
    """Return a command line for one of the plugin's scripts, spelled as quick_context.command spells it."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), script)
    return interpreter.script_command(path, *words)


def allow_rules():
    """Return the Claude Code allow rules for the plugin's own script calls of a quick run."""
    return [script_line(*words) + " *" for words in facts()["allow"]]


def rule_path(folder):
    """Return a folder as a Read or Edit rule writes an absolute one, with two leading slashes (a Windows drive as a
    folder), or '' where a character of it would be read as a pattern."""
    path = folder.replace("\\", "/")
    if re.match(r"[A-Za-z]:/", path):
        path = f"/{path[0].lower()}{path[2:]}"
    return "" if set("*?[]()") & set(path) else "/" + path


def more_rules(tests, specs, project):
    """Return (allow, ask, edit): the further rules a person may add, never push, gh, the approval, an interpreter
    alone, sed, cp or run_in_checkout.py. `edit` is offered only with `ask`, which keeps the loop's records asking."""
    held = facts()["no_rule"]
    rules = ["Bash(git add -- *)", "Bash(git commit -s -m *)"]
    rules += [f"Bash({one} *)" for one in dict.fromkeys(tests) if PLAIN_COMMAND.fullmatch(one)
              and one.split()[0] not in held["first"] and one not in held["alone"]]
    rules += [f"Bash({script_line(*words)} *)" for words in facts()["read_only"]]
    plugin, own = os.path.dirname(os.path.dirname(os.path.abspath(__file__))), os.path.join(specs, project)
    working = os.path.join(specs, ".run")
    rules += [f"Read({rule_path(folder)}/**)" for folder in (plugin, own, working) if rule_path(folder)]
    ask = [f"Edit({rule_path(specs)}/**/.run/{name})" for name in facts()["asked"] if rule_path(specs)]
    edit = [f"Edit({rule_path(folder)}/**)" for folder in (own, working) if ask and rule_path(folder)]
    return rules, ask, edit


ASKED_IN_AUTO = ("Bash(git push *)", "Bash(gh pr create *)")


def rules_block(tests, specs, project):
    """Return the lines that offer allow rules: the loop's own three, then the further ones, apart."""
    allow, ask, edit = more_rules(tests, specs, project)
    guarded = ["Now add these under ASK, not Allow, and before the Edit rules below. They keep the record of old "
               "failures and the reviews asking:", *(f"    {rule}" for rule in ask),
               "Only with the ASK rules above in place, add these under Allow:", *(f"    {rule}" for rule in edit)]
    return ["Claude Code now usually starts in auto mode. There you are asked for the brief's approval and for real "
            "questions, not for each step, and the push and the pull request run without a question, because you asked "
            "for a pull request.",
            "To be asked before those two, add these under ASK with /permissions; they ask in auto mode too (setup "
            "never writes your settings):",
            *(f"    {rule}" for rule in ASKED_IN_AUTO),
            "The rest is for Manual mode, where each step asks. To be asked less often there, add allow rules.",
            "These three cover the loop's own scripts. The first also runs your tests and lint, so code the agent "
            "wrote then runs without a question:",
            *(f"    Bash({rule})" for rule in allow_rules()),
            "More, if you want. What you give up: when the tests run, code the agent wrote runs too, without a "
            "question first, and commits on your computer and edits of the loop's planning files are not asked about.",
            *(f"    {rule}" for rule in allow),
            *(guarded if edit else []),
            "In Manual mode the brief's approval, every push and every gh command still ask. The rules name this "
            "plugin version's folder: add them again after an update."]
