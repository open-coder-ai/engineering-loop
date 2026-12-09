"""The gate's commit-time refusal of a lint, formatter, type-checker or test-runner config change no plan task lists."""
import re

import check_tool_configs as tools
from gate_base import CannotCheck

HEADING = re.compile(r"^ {0,3}#{1,3}(?:[ \t]|$)")
FILES = re.compile(r"files\b[^\[\]·]*?\d+\s*:?\s*([^·→\]]*)", re.IGNORECASE)


def declared_files(plan_text):
    """Return every file entry the sizing blocks of all tasks in plan.md list; an unreadable block adds none."""
    found, inside = [], False
    for line in plan_text.splitlines():
        if HEADING.match(line):
            inside = re.match(r"^ {0,3}###[ \t]+T[0-9]+(?![0-9A-Za-z_])", line, re.IGNORECASE) is not None
        elif inside and "Sizing:" in line:
            facts = line.split("Sizing:", 1)[1].replace("->", "→").partition("→")[0].replace("[", "")
            for part in facts.split("·"):
                if part.strip().lower().startswith("files"):
                    match = FILES.match(part.strip())
                    found += [name.strip(" `") for name in (match.group(1) if match else "").split(",")
                              if name.strip(" `")]
    return found


def rule_tool_configs(repo, plan_text):
    """Refuse a change to a listed tool config file or section that no task's sizing block in plan.md lists."""
    try:
        names, sections, skipped = tools.load_configs(tools.CONFIGS_FILE)
        files = tools.pair_moves(repo, "HEAD", tools.changes(repo, "HEAD", None),
                                 lambda path: tools.listed(path, names, sections, skipped))
        refused, cannot, _ = tools.check(repo, "HEAD", None, files, declared_files(plan_text), names, sections, skipped)
    except SystemExit as error:  # loop_md.stop: the list or git could not be read
        raise CannotCheck("the tool config check could not read its list or git") from error
    except (tools.CannotCheck, tools.NotChecked) as error:
        raise CannotCheck(str(error)) from error
    if cannot and not refused:
        raise CannotCheck("tool configs: " + "; ".join(cannot[:5]))
    return [f"tool configs: {path} {what}, and no task in plan.md lists it. Add it to a plan task, or leave it."
            for path, what in refused]
