"""Refuse a spec and plan that are not one small, low-risk task: the quick path's sizing rule, enforced."""
import json
import os
import re

from check_sizing import FLAGS, parse_block, sizing_line, task_id
from loop_md import read_text, requirement_rows, section

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "quick_path.json")
MANY_MODULES = re.compile(r",|&|\band\b|\+", re.IGNORECASE)


def limits():
    """Return the quick path's limits from quick_path.json."""
    return json.loads(read_text(DATA))


def entry_text(plan_text, task):
    """Return the lines of one task's entry under '## Tasks'."""
    lines, inside = [], False
    for line in section(plan_text, "Tasks"):
        if task_id(line):
            inside = task_id(line) == task
        if inside:
            lines.append(line)
    return "\n".join(lines)


def block_findings(block):
    """Return why a parsed sizing block is not a small task; empty when it is."""
    most = limits()["max_files"]
    found = []
    if block["path"] != "small":
        found.append("its sizing path is full (the quick path takes only a small task)")
    if block["count"] > most or len(block["files"]) > most:
        found.append(f"it touches {max(block['count'], len(block['files']))} files (a small task has at most {most})")
    if MANY_MODULES.search(block["module"]):
        found.append(f"its module is '{block['module']}' (a small task is in one module)")
    found += [f"its sizing says {name} (a small task says no)" for name, key in FLAGS if block[key]]
    return found


def risk_findings(entry):
    """Return why a task entry is high risk or has no risk line; empty when it is marked low and names no high area."""
    said = re.search(r"Risk:[ \t]*\[?[ \t]*(\w+)", entry, re.IGNORECASE)
    if not said:
        return ["it has no 'Risk:' line (the quick path needs the task marked normal)"]
    found = [f"it is marked Risk: {said.group(1).lower()} (high-risk work takes the full path)"
             ] if said.group(1).lower() != "normal" else []
    checks = (re.search(r"Checks:[ \t]*([^\n·]*)", entry, re.IGNORECASE) or [None, ""])[1].lower()
    risky = [name for name in limits()["high_risk_checks"] if re.search(rf"\b{name}\b", checks)]
    return found + ([f"its Checks line names {', '.join(risky)} (high-risk areas take the full path)"] if risky else [])


def findings(spec_text, plan_text):
    """Return the findings that make this spec and plan more than one small, low-risk task; empty when it is not."""
    most = limits()
    requirements = len({req_id for req_id, _ in requirement_rows(spec_text, "Requirements")})
    tasks = list(dict.fromkeys(task for task in map(task_id, section(plan_text, "Tasks")) if task))
    found = []
    if requirements > most["max_requirements"]:
        found.append(f"not small: {requirements} requirements (the quick path takes up to {most['max_requirements']})")
    if len(tasks) != most["max_tasks"]:
        found.append(f"not small: {len(tasks)} task(s) (the quick path takes exactly {most['max_tasks']})")
    for task in tasks:
        try:
            block = parse_block(sizing_line(plan_text, task))
        except SystemExit:
            found.append(f"{task}: its sizing block cannot be read (fill it in as the plan template says)")
            continue
        found += [f"{task}: {why}" for why in block_findings(block) + risk_findings(entry_text(plan_text, task))]
    return found
