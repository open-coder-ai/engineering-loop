"""Write docs/assets/skills-and-agents.json, the picture of every skill and agent, from the plugin itself.

python3 tools/gen_skills_picture.py          write the json
python3 tools/gen_skills_picture.py --check  fail when the json differs from what the plugin gives now
Then: node docs/assets/engineering-loop.mjs skills-and-agents, and python3 tools/gen_skills_picture.py --record.
Nothing in the picture is typed by hand: the names and words are the plugin's, the groups are those of
skills/rules/models.md, the geometry is worked out here.
"""
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SKILLS = os.path.join(ROOT, "plugins", "engineering-loop", "skills")
ASSETS = os.path.join(ROOT, "docs", "assets")
GUARDRAILS = os.path.join(ROOT, "plugins", "engineering-loop", "guardrails")
GUARDS_H = 36
SUNRISE_H = 84  # the strip under all words where the renderer draws the sunrise
PACK = "loop-basics"  # the guard-scan pack whose checks are counted (the tests name it through this, not by id)
NAME = "skills-and-agents"
WIDTH, MARGIN, GAP, COLUMNS = 838, 9, 6, 5
SKILL_TOP, LINE_H, CHIP_H, CHIP_GAP, TWO_LINE_H = 57, 19, 30, 6, 46
LINE_CHARS, CHIP_CHARS, MAX_LINES, KEY_H = 17, 13, 4, 170
TOP = 128  # where the first section starts, under the heading
# palette colour of each group; none is gold, which means the person
GROUPS = {"explore": "explore_sign", "write": "agent_sign", "review": "unsure", "lead": "agent_ink"}
# The order a person meets the skills, in rows: the start, the five stages, what stands around the loop.
ROWS = (("start here", ("setup", "idea-to-pr", "run", "quick", "project-lead")),
        ("the five stages", ("spec", "plan", "build", "verify", "ship")),
        ("around the loop", ("dry-run", "retro", "import-spec", "rules")),  # one column short: the key takes it
        ("harden code you have", ("harden",)))
LEADS = ("idea-to-pr", "run", "quick", "project-lead")  # the skills that start a whole loop, in the lead's colour
FILLS = {"spec": "spec", "plan": "plan", "build": "build", "verify": "verify", "ship": "ship"}
CUTS = (" in ", " for ", " from ", " with ", " across ", " against ", " by ")  # where a cut may fall besides a comma


def read(path):
    """Return the text of a file."""
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def front(path):
    """Return the name and the description in a file's front matter."""
    head = read(path).split("---")[1]
    found = {key: re.search(rf"^{key}: (.*)$", head, re.M).group(1).strip() for key in ("name", "description")}
    found["description"] = found["description"].strip('"').replace('\\"', '"')
    return found


def wrap(text):
    """Return text broken into lines of at most LINE_CHARS characters (a longer word stays whole)."""
    lines, now = [], ""
    for word in text.split():
        if now and len(now) + 1 + len(word) > LINE_CHARS:
            lines, now = lines + [now], ""
        now = f"{now} {word}".strip()
    return lines + [now]


def few_words(description):
    """Return a skill's few words: its first sentence, ended on a whole phrase, in at most MAX_LINES short lines.

    The sentence, less any parentheses, is used whole when it fits. Otherwise it is cut before the last comma, semicolon
    or colon that leaves it fitting; failing that before the last small joining word that does; failing that at a word
    boundary with an ellipsis.
    """
    text = re.sub(r"^EXPERIMENTAL\. ", "", description)
    text = re.sub(r"^Stage \d of the engineering loop\. ", "", text)
    text = re.sub(r"\s*\([^)]*\)", "", text)
    text = re.split(r"\. ", text)[0].rstrip(".")
    fits = lambda part: len(wrap(part)) <= MAX_LINES  # noqa: E731
    if fits(text):
        return wrap(text)
    for marks in (re.compile(r"[,;:]"), re.compile("|".join(re.escape(cut) for cut in CUTS))):
        ends = [found.start() for found in marks.finditer(text)]
        good = [text[:end].rstrip(",;: ") for end in ends if fits(text[:end].rstrip(",;: "))]
        if good:
            return wrap(good[-1])
    words = text.split()
    while len(words) > 1 and not fits(" ".join(words) + "..."):
        words.pop()
    return wrap(" ".join(words) + "...")


def groups_of_agents():
    """Return {agent name: group} from the explore, write and review bullets of rules/models.md."""
    found, group = {}, None
    for line in read(os.path.join(SKILLS, "rules", "models.md")).split("\n"):
        start = re.match(r"- \*\*(explore|write|review|lead)\*\*:", line)
        if start:
            group = start.group(1)
        elif line.startswith("- "):
            group = None
        if group in ("explore", "write", "review"):
            for name in re.findall(r"[a-z]+(?:-[a-z]+)*-agent", line):
                found[name] = group
    return found


def plugin():
    """Return the plugin's skills (name, words, folder) and agents (name, group, skill)."""
    groups, skills, agents = groups_of_agents(), {}, []
    for folder in sorted(os.listdir(SKILLS)):
        path = os.path.join(SKILLS, folder, "SKILL.md")
        if os.path.isfile(path):
            skills[folder] = few_words(front(path)["description"])
            folder_agents = os.path.join(SKILLS, folder, "agents")
            for entry in sorted(os.listdir(folder_agents)) if os.path.isdir(folder_agents) else []:
                name = front(os.path.join(folder_agents, entry))["name"]
                if name not in groups:
                    raise SystemExit(f"{name} is in no group of skills/rules/models.md")
                agents.append({"name": name, "skill": folder, "group": groups[name]})
    return skills, agents


def chip_lines(name):
    """Return an agent's name without -agent, on one line, or on two when it would not fit the chip."""
    short = name[:-len("-agent")]
    if len(short) <= CHIP_CHARS:
        return [short]
    parts = short.split("-")
    best = min(range(1, len(parts)), key=lambda at: abs(len("-".join(parts[:at])) - len("-".join(parts[at:]))))
    return ["-".join(parts[:best]) + "-", "-".join(parts[best:])]


def guard_counts():
    """Return (always-on guards, scan checks): the refuses rows of prevent.json, the checks of the loop-basics pack."""
    with open(os.path.join(GUARDRAILS, "prevent.json"), encoding="utf-8") as handle:
        guards = len(json.load(handle)["refuses"])
    with open(os.path.join(GUARDRAILS, "packs.json"), encoding="utf-8") as handle:
        packs = {pack["id"]: pack for pack in json.load(handle)["packs"]}
    return guards, len(packs[PACK]["checks"])


def build():
    """Return the picture's json as a dict."""
    skills, agents = plugin()
    ordered = [name for _, row in ROWS for name in row]
    if sorted(ordered) != sorted(skills):
        raise SystemExit(f"the rows name {sorted(ordered)}, the plugin has {sorted(skills)}: update ROWS")
    width = (WIDTH - 2 * MARGIN - (COLUMNS - 1) * GAP) // COLUMNS
    boxes, chips, sections, y, key = [], [], [], TOP, None
    number = 0
    for label, row in ROWS:
        sections.append({"label": label, "x": MARGIN, "y": y})
        y += 14
        tallest = 0
        high = SKILL_TOP + LINE_H * max(len(skills[name]) for name in row) - 2
        for column, name in enumerate(row):
            number += 1
            x = MARGIN + column * (width + GAP)
            boxes.append({"n": number, "name": name, "lines": skills[name], "x": x, "y": y, "w": width, "h": high,
                          "fill": FILLS.get(name, "agent" if name in LEADS else "shared")})
            at = y + high + CHIP_GAP
            for agent in [a for a in agents if a["skill"] == name]:
                lines = chip_lines(agent["name"])
                height = CHIP_H if len(lines) == 1 else TWO_LINE_H
                chips.append({"name": agent["name"], "skill": name, "group": agent["group"], "lines": lines,
                              "x": x + 10, "y": at, "w": width - 10, "h": height})
                at += height + CHIP_GAP
            tallest = max(tallest, at - y)
        short = key is None and len(row) < COLUMNS
        if short:
            key = {"x": MARGIN + (COLUMNS - 1) * (width + GAP), "y": y, "w": width, "h": KEY_H}
        y += max(tallest, high, KEY_H if short else 0) + 18
    guards, checks = guard_counts()
    text = f"{guards} always-on guards \u00b7 {checks} scan checks"
    band = {"text": text, "counts": {"guards": guards, "checks": checks},
            "x": MARGIN, "y": y, "w": WIDTH - 2 * MARGIN, "h": GUARDS_H}
    return {"_": "The picture of every skill and agent of the plugin (skills-and-agents.svg), written by "
                 "tools/gen_skills_picture.py from the plugin's own files and drawn by engineering-loop.mjs; "
                 "tests/test_skills_picture.py checks it against the plugin and its svg against its recorded hash.",
            "layout": "catalog", "width": WIDTH, "height": y + GUARDS_H + 8 + SUNRISE_H, "eyebrow": "Skills and agents",
            "headline": [{"t": f"{len(skills)} skills. "}, {"t": f"{len(agents)} agents.", "accent": True}],
            "counts": {"skills": len(skills), "agents": len(agents)}, "groups": GROUPS,
            "key": key, "legend": {"agents": "agent model group", "lead": "lead, runs skills"},
            "guards": band, "sections": sections, "skills": boxes, "agents": chips}


def digest(path):
    """Return the sha256 of a file."""
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def text_digest(path):
    """Return the sha256 of a text file, however a checkout wrote its line ends."""
    return hashlib.sha256(read(path).encode("utf-8")).hexdigest()


def source_hash():
    """Return the sha256 of what the picture is drawn from: the json, the renderer and the palette."""
    both = hashlib.sha256()
    for name in (NAME + ".json", "engineering-loop.mjs", "mould.mjs", "to-svg.mjs", "palette.json"):
        both.update(digest(os.path.join(ASSETS, name)).encode())
    return both.hexdigest()


def main(argv):
    """Write, check or record; return the exit code."""
    target = os.path.join(ASSETS, NAME + ".json")
    text = json.dumps(build(), indent=1, ensure_ascii=False) + "\n"
    if "--record" in argv:
        with open(os.path.join(ASSETS, NAME + ".hash.json"), "w", encoding="utf-8") as handle:
            drawn = text_digest(os.path.join(ASSETS, NAME + ".svg"))
            json.dump({"source": source_hash(), "picture": drawn}, handle, indent=1)
            handle.write("\n")
        return 0
    if "--check" in argv:
        if not os.path.isfile(target) or read(target) != text:
            print(f"{NAME}.json is not what the plugin gives: run python3 tools/gen_skills_picture.py")
            return 1
        return 0
    with open(target, "w", encoding="utf-8") as handle:
        handle.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
