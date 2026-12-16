"""The plan template's version marker, which the plan stage's begin records."""
import os
import re

from loop_md import read_text

PLAN_TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "rules", "templates",
                             "plan.md")
TEMPLATE_MARK = re.compile(r"^<!-- template: ([\w-]+) -->[ \t]*$", re.MULTILINE)


def plan_template_version():
    """Return the version name the plan template carries in its marker line, or None when it carries none."""
    try:
        found = TEMPLATE_MARK.search(read_text(PLAN_TEMPLATE))
    except OSError:
        return None
    return found.group(1) if found else None
