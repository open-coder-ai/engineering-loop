"""Pick the check areas for select_checks: load the areas and packs, then match a plan or a diff to them."""
import json
import os
import re
import unicodedata

import check_sizing
import loop_folder
import loop_git_text
import loop_paths
from check_sizing import changed_files, parse_block, sizing_line, task_id
from loop_md import stop
from select_checks_diff import changed_lines, diff_text
from select_checks_read import read_text

SENSITIVE = re.compile(r"^\s*-\s*Sensitive paths:\s*(.*)$", re.MULTILINE)
SENSITIVE_AREA = "security"
HEADER = re.compile(r"^<!--\s*area:\s*(\{.*\})\s*-->$")
SIZING_FLAGS = ("public_interface", "data_or_migration", "config_or_ci")
ASSUMED = ("data", "security", "ai")
HIDDEN_LIMIT = 4 * 1024 * 1024  # the size diff_text reads as text; a file beyond it is noted as not read


def load_areas(path, packs=None):
    """Return the areas file, plus the project's own check packs when a folder of them is given."""
    try:
        areas = json.loads(read_text(path, explicit=True))
    except ValueError as error:
        stop(f"{path} is not valid JSON: {error}")
    return {**areas, **load_packs(packs, areas)} if packs else areas


def pack_header(path):
    """Return the area entry in a pack's first line, `<!-- area: {...} -->`; stop with a line naming a bad pack."""
    first = (read_text(path).lstrip("\ufeff").splitlines() or [""])[0]
    found = HEADER.match(first.strip())
    if not found:
        stop(f"check pack {path}: the first line must be `<!-- area: {{\"paths\": [...], \"signals\": [...]}} -->`")
    try:
        entry = json.loads(found.group(1))
    except ValueError as error:
        stop(f"check pack {path}: the header is not valid JSON: {error}")
    if not isinstance(entry, dict) or set(entry) - {"paths", "signals", "sizing"}:
        stop(f"check pack {path}: the header holds only paths, signals and sizing")
    for key in ("paths", "signals"):
        value = entry.get(key, [])
        if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
            stop(f"check pack {path}: {key} must be a list of non-empty strings")
    if not entry.get("paths") and not entry.get("signals"):
        stop(f"check pack {path}: the header names no path and no signal, so it could never be selected")
    for signal in entry.get("signals", []):
        try:
            re.compile(signal)
        except re.error as error:
            stop(f"check pack {path}: the signal {signal!r} is not a regular expression: {error}")
    if "sizing" in entry and entry["sizing"] not in SIZING_FLAGS:
        stop(f"check pack {path}: sizing must be one of {', '.join(sorted(SIZING_FLAGS))}")
    return {"sizing": entry.get("sizing"), "paths": entry.get("paths", []), "signals": entry.get("signals", [])}


def load_packs(folder, built_in):
    """Return {name: area entry} for every pack in the project's checks folder; a built-in's name is refused.

    A symbolic link is no pack; a name that differs from a built-in's only in letter case is that built-in's.
    """
    found, taken = {}, {name.lower() for name in built_in}
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        if not name.endswith(".md") or os.path.islink(path) or not os.path.isfile(path):
            continue
        if name[:-3].lower() in taken:
            stop(f"check pack {path}: {name[:-3]} is a built-in area; name the pack differently")
        found[name[:-3]] = {**pack_header(path), "pack": path}
    return found


def readings(path):
    """Return the path, and what its names read as without odd signs: spaces and controls as a word break, or gone."""
    found = [path]
    for gap in ("_", ""):
        odd = "".join(gap if c.isspace() or unicodedata.category(c)[0] == "C" else c for c in path)
        found.append("/".join(part.strip("_") or part for part in odd.split("/")))
    return list(dict.fromkeys(found))


def matches(path, patterns):
    """Say whether a path matches an area or sensitive pattern, case folded: a renamed folder keeps its area."""
    folded = [pattern.casefold() for pattern in patterns]
    return any(check_sizing.matches(reading.casefold(), folded) for reading in readings(path))


def split_checks(paths, split, feature):
    """Return one split's check packs folder (the named split's, the feature's, or the only one); refuse a guess."""
    splits = loop_paths.split_dirs(paths)
    if feature:
        try:
            found = loop_paths.feature_dir(paths, feature)
        except loop_paths.NotSet as error:
            stop(str(error))
        if found is None:
            stop(f"there is no feature {feature} in {paths['folder']}")
        if split and split != os.path.basename(os.path.dirname(found)):
            stop(f"the feature {feature} is in split {os.path.basename(os.path.dirname(found))}, not {split}")
        split = os.path.basename(os.path.dirname(found))
    if split:
        if split not in splits:
            stop(f"there is no split {split} in {paths['folder']}")
        folder = os.path.join(splits[split], "checks")
        return folder if os.path.isdir(folder) else None
    holding = [name for name, folder in splits.items() if os.path.isdir(os.path.join(folder, "checks"))]
    if len(holding) > 1:
        stop(f"splits {', '.join(holding)} each hold check packs; name one with --split or --feature")
    return os.path.join(splits[holding[0]], "checks") if holding else None


def project_checks(repo, given, split=None, feature=None):
    """Return the folder of the project's check packs: the one given, else the project folder's, None when none."""
    if given:
        if not os.path.isdir(given):
            stop(f"{given} is not a folder")
        return given
    try:
        paths = loop_paths.resolve(repo)
        if paths.get("layout") == 2:
            return split_checks(paths, split, feature)
        folder = os.path.join(paths["folder"], "project", "checks")
    except loop_paths.NotSet:
        return None
    return folder if os.path.isdir(folder) else None


def areas_of_files(areas, files):
    """Return {area: the first file that selects it} for a list of paths."""
    found = {}
    for name, area in areas.items():
        hit = next((path for path in files if matches(path, area["paths"])), None)
        if hit:
            found[name] = hit
    return found


def sensitive_paths(repo, settings):
    """Return the owner's sensitive path patterns from the settings file; none when there is no file or no line."""
    named = settings is not None
    if settings is None:
        try:
            settings = loop_paths.resolve(repo)["settings"]
        except loop_paths.NotSet:
            return []
    if not os.path.exists(settings):
        return []
    found = SENSITIVE.search(read_text(settings, explicit=named))
    if not found:
        return []
    value = re.sub(r"<!--.*?-->", "", found.group(1)).strip().strip("[]")
    if value.lower() == "globs, or none":  # the template's own placeholder is no pattern
        return []
    patterns = [item.strip(" `") for item in value.split(",")]
    return [item for item in patterns if item and item.lower() != "none"]


def mark_sensitive(found, files, sensitive):
    """Select the security area, with its reason, when a file is one the owner listed as sensitive."""
    hit = next((path for path in files if matches(path, sensitive)), None)
    if hit:
        found[SENSITIVE_AREA] = f"sensitive path (settings file): {hit}"


def declared_checks(plan_text, task):
    """Return the area names on the task's `Checks:` line, lower-cased; none for `none` or a placeholder."""
    inside, names = False, []
    for line in plan_text.splitlines():
        if re.match(r"^ {0,3}#{1,3}(?:[ \t]|$)", line):
            inside = task_id(line) == task.upper()
        elif inside and (found := re.search(r"Checks:[ \t]*([^·\n]*)", line)):
            names += [item.strip(" `[]").lower() for item in found.group(1).split("<!--")[0].split(",")]
    return [name for name in names if name and name != "none" and not name.startswith("areas")]


def areas_of_plan(areas, plan_text, task, sensitive=()):
    """Return {area: why} for a task, from its sizing block's flags, the files it declares and its `Checks:` line."""
    block = parse_block(sizing_line(plan_text, task))
    found = {name: f"declared file {path}" for name, path in areas_of_files(areas, block["files"]).items()}
    for name, area in areas.items():
        if area.get("sizing") and block[area["sizing"]]:
            found.setdefault(name, f"sizing block says {area['sizing'].replace('_', ' ')}: yes")
    mark_sensitive(found, block["files"], sensitive)
    for name in declared_checks(plan_text, task):
        if name in areas:
            found.setdefault(name, "declared in Checks:")
    return found


def areas_of_diff(areas, repo, base, head, sensitive=()):
    """Return {area: why} for the real diff: changed paths, signals in lines it adds or removes, sensitive paths.

    Lines are scanned as they stream, never held. Where content was left unread (a text file beyond 2 MB, a cut git
    diff) its signals are unknown, so the data, security and ai areas are selected as if they had matched.
    """
    files = changed_files(repo, base, head)
    found = {name: f"changed file {path}" for name, path in areas_of_files(areas, files).items()}
    docs = areas.get("docs", {}).get("paths", [])
    unread = []
    output = diff_text(repo, base, head, unread)
    if not loop_folder.mode(repo):  # a text file git prints as binary is read as text, its removed lines too
        revisions = [base, head] if head else [base]
        hidden = loop_git_text.printed_binary(repo, revisions, "--no-renames", limit=HIDDEN_LIMIT)[0]
        output += loop_git_text.as_text(repo, revisions, hidden, "-U0", "--no-renames")
    assume = bool(unread)
    patterns = {name: re.compile("|".join(area["signals"]), re.IGNORECASE) for name, area in areas.items()
                if name not in found and area["signals"] and not (assume and name in ASSUMED)}
    for path, kind, text in changed_lines(output, repo, files, unread):
        if not patterns or matches(path, docs):
            continue
        for name in [name for name, pattern in patterns.items() if pattern.search(text)]:
            found[name] = f"{path} {kind}: {text.strip()[:80]}"
            del patterns[name]
    unknown = next((why for path, why in unread if path is None or not matches(path, docs)), None)
    for name, area in areas.items():
        if unknown and name in ASSUMED and name not in found and area["signals"]:
            found[name] = f"{unknown}: not read, so its content signals are assumed"
    mark_sensitive(found, files, sensitive)
    return found
