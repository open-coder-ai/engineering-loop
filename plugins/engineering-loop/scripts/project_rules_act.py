"""Say which tool call breaks which written rule; when that is not certain, say nothing."""
import os
import re

TRIGGER = re.compile(r"\b(?:push|commit)\b|\b(?:npm|pnpm|yarn|bun|uv|poetry|cargo)\b[^\n]*\b(?:add|install|i)\b")
FOLDER_WORD = re.compile(r"""(?:\b(?:cd|pushd)|(?<![\w-])-C|--(?:git-dir|work-tree)[= ])\s*(?:--\s+)?"""
                         r"""("[^"\n]*"|'[^'\n]*'|[^\s;&|()"']+)""")
EDITS = ("Edit", "Write", "MultiEdit")


def find_root(path):
    """Return the work tree a path is in, or None: the nearest folder at or above it that holds .git."""
    folder = os.path.realpath(path)
    while True:
        if os.path.exists(os.path.join(folder, ".git")):
            return folder
        parent = os.path.dirname(folder)
        if parent == folder:
            return None
        folder = parent


def relative(path, root):
    """Return path below root with forward slashes, or None; a drive path is compared without case, as Windows does."""
    path, root = path.replace("\\", "/"), root.replace("\\", "/").rstrip("/") + "/"
    drive = re.match(r"[A-Za-z]:", root)
    if not (path.lower().startswith(root.lower()) if drive else path.startswith(root)):
        return None
    rest = path[len(root):]
    return None if not rest or ".." in rest.split("/") else rest


def targets(command, cwd):
    """Return the folders a command line may act in: its own and each one a cd or -C names, read without a parser."""
    found = [cwd]
    for word in FOLDER_WORD.findall(command):
        word = os.path.expanduser(word.strip("\"'"))
        for base in (found[-1], cwd):
            folder = os.path.join(base, word)
            if os.path.isdir(folder):
                found.append(folder)
                break
    return found


def hit(rule, action, subject, decision="ask", key=None):
    """Return one action that breaks one rule."""
    return {"rule": rule, "action": action, "subject": subject, "decision": decision,
            "key": key or f"{rule['kind']}:{rule['file']}:{rule['line']}:{subject}"}


def bash(command, cwd, rules_of):
    """Return the hits of a Bash command; the shell parser is loaded only where a folder it may act in has rules."""
    if not TRIGGER.search(command):
        return []
    roots = [find_root(folder) for folder in targets(command, cwd)]
    if not any(rule["kind"] != "note" for root in dict.fromkeys(roots) if root for rule in rules_of(root)):
        return []
    import project_rules_act_git
    return project_rules_act_git.hits(command, cwd, rules_of)


def edit(tool, data, root, rules):
    """Return (hits, notes) of a file edit: notes are the note rules that name the file."""
    target = data.get("file_path") or ""
    name = relative(os.path.realpath(target) if os.path.isabs(target) else target, root)
    if name is None:
        return [], []
    hits, notes = [], []
    for rule in rules:
        if rule["kind"] in ("path", "note"):
            held = next((one for one in rule["names"] if one and covers(root, one, name)), None)
            if held and rule["kind"] == "path":
                hits.append(hit(rule, f"edit of {name}", name))
            elif held:
                notes.append((rule, name))
        elif rule["kind"] == "deps":
            import project_rules_act_deps
            added = project_rules_act_deps.edited(tool, data, root, name, rule)
            if added:
                hits.append(hit(rule, "new dependency " + ", ".join(added), added[0]))
    return hits, notes


def covers(root, rule_path, name):
    """Say whether a rule's path is the file, or a folder the file is in."""
    if os.name == "nt":
        rule_path, name = rule_path.lower(), name.lower()
    return name == rule_path or (os.path.isdir(os.path.join(root, rule_path)) and name.startswith(rule_path + "/"))
