"""The short setup's facts file, the commands the settings file names, and the line that runs a plugin script."""
import json
import os
import re

import interpreter

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "onboard_short.json")


def facts():
    """Return the facts file of the short setup."""
    with open(DATA, encoding="utf-8") as handle:
        return json.load(handle)


def settings_commands(settings, labels, text=None):
    """Return the commands of these settings lines; `none` and a placeholder are no command. `text`: the file's, as it
    was read before; then no file is read."""
    if text is None and os.path.isfile(settings):
        with open(settings, encoding="utf-8", errors="replace") as handle:
            text = handle.read()
    text, found = text or "", []
    for label in labels:
        value = "".join(re.findall(rf"(?m)^-[ \t]*{re.escape(label)}:(.*)$", text)[:1]).split("<!--")[0]
        inside = value.split("`")[1::2] if "`" in value else [value]
        found += [one.strip() for one in inside if one.strip() not in ("", "none") and one.strip()[0] != "["]
    return list(dict.fromkeys(found))


def script_line(script, *words):
    """Return a command line for one of the plugin's scripts, run with this machine's Python."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), script)
    return interpreter.script_command(path, *words)
