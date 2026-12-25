"""Check the spec's Size line against its requirement count and the plan's task count, and print the size class."""
import argparse
import os
import re
import sys

from check_sizing import parse_block, sizing_line, task_id
from loop_md import console_replace, read_text, requirement_rows, section, stop

CLASSES = ("small", "normal", "large")
LIMITS = {"small": (3, 1), "normal": (20, 8)}  # the most requirements and tasks each class holds; more is large
LEGACY = {"quick": "small"}  # the word the Size line used before the classes
FIX_ROUNDS = {"small": 1, "normal": 2, "large": 2}  # fix rounds after the critic or the challenger; Limits in rules
NUMBER_WORDS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
                "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty")
TENS = ("twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
COMPOUND = re.compile(rf"\b({'|'.join(TENS)})-(one|two|three|four|five|six|seven|eight|nine)\b", re.IGNORECASE)
COUNT = re.compile(r"(\w+)(?:\s*(?:-|–|—|to|or)\s*(\w+))?\s+tasks?", re.IGNORECASE)


def number(word):
    """Return the integer a digit string or a number word up to ninety-nine (joined, as twentyone) names, or None."""
    word = word.lower()
    if word.isascii() and word.isdigit():
        return int(word)
    if word in NUMBER_WORDS:
        return NUMBER_WORDS.index(word)
    for index, tens in enumerate(TENS):
        if word.startswith(tens) and word[len(tens):] in NUMBER_WORDS[1:10]:
            return 20 + 10 * index + NUMBER_WORDS.index(word[len(tens):])
    return None


def class_of(requirements, tasks):
    """Return the size class of a spec with this many requirements and tasks."""
    for name in CLASSES[:-1]:
        most_requirements, most_tasks = LIMITS[name]
        if requirements <= most_requirements and tasks <= most_tasks:
            return name
    return "large"


def size_line(spec_text):
    """Return the first non-empty line under '## Size' without its brackets, or None."""
    for line in section(spec_text, "Size"):
        if line.strip():
            return line.strip().replace("[", "").replace("]", "")
    return None


def parse_size(line):
    """Return (class, fewest tasks, most tasks) from 'small | normal | large · N tasks · why', or a refusal text."""
    parts = [part.strip() for part in re.split(r"\s*[·|]\s*", line.replace("[", "").replace("]", ""))]
    named = LEGACY.get(parts[0].lower(), parts[0].lower())
    if named not in CLASSES:
        return f"spec.md Size line starts with '{parts[0]}': write small, normal or large"
    parts = [COMPOUND.sub(lambda hit: hit.group(1) + hit.group(2), part) for part in parts]  # twenty-one: one number
    found = next((COUNT.search(part) for part in parts[1:] if COUNT.search(part)), None)
    fewest = number(found.group(1)) if found else None
    most = number(found.group(2)) if found and found.group(2) else fewest
    if fewest is None or most is None or fewest < 1 or most < fewest:
        return ("spec.md Size line names no task count: write '[class] · [n] tasks · [why]' "
                "(n or a range such as 5-6)")
    return named, fewest, most


def most_tasks(spec_text):
    """Return the most tasks the spec's Size line says, or None when it cannot be read."""
    parsed = parse_size(size_line(spec_text) or "")
    return None if isinstance(parsed, str) else parsed[2]


def findings(spec_text, plan_text=None, fixes=()):
    """Return (findings, class, requirements, tasks): the Size line against the spec's counts and the plan's tasks, bar
    its `fixes`, the tasks a failed verify added (check_fix_tasks)."""
    line = size_line(spec_text)
    if line is None:
        return ["spec.md has no Size line (write '[class] · [n] tasks · [why]' under '## Size')"], None, 0, 0
    parsed = parse_size(line)
    if isinstance(parsed, str):
        return [parsed], None, 0, 0
    named, fewest, most = parsed
    requirements = len({req_id for req_id, _ in requirement_rows(spec_text, "Requirements")})
    tasks = most
    found = []
    if plan_text is not None:
        tasks = len({task for task in map(task_id, section(plan_text, "Tasks")) if task} - set(fixes))
        if not fewest <= tasks <= most:
            said = str(fewest) if fewest == most else f"{fewest}-{most}"
            beside = f" beside {len(fixes)} fix task(s)" if fixes else ""
            found.append(f"plan.md has {tasks} task(s){beside} but the spec's Size line says {said}: change the Size "
                         "line (spec.md then changes, as the rules say) or the plan, so they agree; a fix task after a "
                         "failed verify is not counted when it names only requirements verify.md fails")
    derived = class_of(requirements, tasks)
    if derived != named:
        found.append(f"the spec's Size line says {named}, but {requirements} requirement(s) and {tasks} task(s) "
                     f"make it {derived} (small: up to {LIMITS['small'][0]} requirements and {LIMITS['small'][1]} "
                     f"task; normal: up to {LIMITS['normal'][0]} and {LIMITS['normal'][1]}; more is large)")
    return found, derived, requirements, tasks


def fix_tasks(spec_dir, spec_text, plan_text):
    """Return {task: what failed} for the plan's tasks beyond the Size line that a failed verify ordered."""
    most = most_tasks(spec_text) if plan_text else None
    if most is None:
        return {}
    import check_fix_tasks  # at the call: only a plan's check reads the run log and verify.md
    return check_fix_tasks.ordered(spec_dir, plan_text, most)


def lone_task_is_small(plan_text):
    """Say whether the plan's only task takes the small path and is not high risk; False when unsure."""
    ids = list(dict.fromkeys(task for task in map(task_id, section(plan_text, "Tasks")) if task))
    if len(ids) != 1:
        return False
    try:
        small = parse_block(sizing_line(plan_text, ids[0]))["path"] == "small"
    except SystemExit:
        return False
    return small and not re.search(r"Risk:\s*\[?\s*high", plan_text, re.IGNORECASE)


def report(name, plan_text=None):
    """Return the lines that say what the class decides: the critic and challenger rounds."""
    rounds = FIX_ROUNDS[name]
    lone = name == "small" and plan_text is not None and lone_task_is_small(plan_text)
    undecided = name == "small" and plan_text is None  # at the spec stage no plan says how many tasks there are
    challenger = ("skipped (small class, one small task)" if lone else
                  f"up to {rounds} fix round(s), or skipped when the plan has one small task (the plan stage decides)"
                  if undecided else f"up to {rounds} fix round(s); a round with no blocking finding ends it")
    return [f"spec critic: up to {rounds} fix round(s), then stop; a round with no blocking finding ends the review",
            "plan challenger: " + challenger,
            "never skipped by size: tests first, red records, the security review, the plan reviewer, the verifier"]


def main(argv=None):
    """Run the check; exit 0 when the Size line agrees with the counts, 1 when not, 2 when files cannot be read."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec_dir", help="the spec folder in the specs repo")
    parser.add_argument("--stage", choices=("spec", "plan"), default="plan",
                        help="spec: Size line against spec.md; plan (default): also against plan.md's tasks")
    args = parser.parse_args(argv)
    spec_text = read_text(os.path.join(args.spec_dir, "spec.md"))
    plan_text = read_text(os.path.join(args.spec_dir, "plan.md")) if args.stage == "plan" else None
    fixes = fix_tasks(args.spec_dir, spec_text, plan_text)
    if not requirement_rows(spec_text, "Requirements"):
        stop("spec.md has no requirement rows (R1, R2, ...) under '## Requirements'")
    found, name, requirements, tasks = findings(spec_text, plan_text, fixes)
    if found:
        print(f"size: fail ({len(found)} finding(s))")
        for finding in found:
            print(f"- {finding}")
        return 1
    print(f"size: pass ({name}: {requirements} requirement(s), {tasks} task(s))")
    for line in report(name, plan_text):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
