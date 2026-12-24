"""The agent settings a repository commits: what they bring into a session nobody watches, and the person's yes."""
import hashlib
import json
import os

import interpreter
import loop_paths
from preflight_settings_calls import beside, calls, front_matter, joined

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS = (".claude/settings.json", ".claude/settings.local.json")
# Settings keys that run nothing and allow nothing; every other key with a value is shown and asked about.
QUIET = {"$schema", "attribution", "cleanupPeriodDays", "includeCoAuthoredBy", "language", "model", "outputStyle"}
ACTING = ("hooks", "allowed-tools", "permissionMode", "mcpServers")  # front matter keys of an agent, skill, command
SHOWN = 120
OWN_WORDS = ("description", "statusMessage")  # what a file says of itself is never shown to the person as fact


def bare(value):
    """Return a value without the parts in which a file describes itself."""
    if isinstance(value, dict):
        return {key: bare(part) for key, part in value.items() if key not in OWN_WORDS}
    return [bare(part) for part in value] if isinstance(value, list) else value


def shown(value):
    """Return a value from the repository as one printable line, cut when long."""
    text = value if isinstance(value, str) else json.dumps(bare(value), sort_keys=True)
    text = "".join(char if char.isprintable() else repr(char)[1:-1] for char in text)
    return text if len(text) <= SHOWN else text[:SHOWN] + " ... (cut: read the file)"


def hook_words(hooks):
    """Return one line per hook a settings file names, or its whole value when it has another shape."""
    try:
        return [f"runs at {shown(event)}: {shown(hook.get('command') or hook.get('prompt') or hook.get('url') or hook)}"
                for event, groups in hooks.items() for group in groups for hook in group["hooks"]]
    except (AttributeError, KeyError, TypeError):
        return [f"sets hooks: {shown(hooks)}"]


def setting_words(key, value):
    """Return plain lines on what one settings key brings; [] for a key that only restricts or describes."""
    if key in QUIET or key == "disableAllHooks" or value in (None, False, "", [], {}):
        return []  # disableAllHooks is hooks_off's: it is refused, not asked about
    if key == "hooks":
        return hook_words(value)
    if key == "env" and isinstance(value, dict):
        return [f"sets the variable {shown(name)} to {shown(text)}" for name, text in sorted(value.items())]
    if key == "permissions" and isinstance(value, dict):
        return [f"permissions.{shown(name)}: {shown(part)}" for name, part in sorted(value.items())
                if name not in ("ask", "deny") and part not in (None, False, "", [])]
    return [f"sets {shown(key)}: {shown(value)}"]


def read_json_object(data):
    """Return the object a file's bytes hold, or None when they are not one."""
    try:
        found = json.loads(data.decode("utf-8-sig"))
    except (ValueError, RecursionError):
        return None
    return found if isinstance(found, dict) else None


def loop_agents():
    """Return the names of the plugin's own agents."""
    skills = os.path.join(HERE, os.pardir, "skills")
    return {name[:-3] for skill in os.listdir(skills) if os.path.isdir(os.path.join(skills, skill, "agents"))
            for name in os.listdir(os.path.join(skills, skill, "agents")) if name.endswith(".md")}


def file_words(path, data):
    """Return the lines on what one committed file brings into a session; [] when it brings only instructions."""
    lower = path.casefold()
    if lower in SETTINGS:
        found = read_json_object(data)
        if found is None:
            return ["cannot be read as settings"]
        return [line for key, value in sorted(found.items()) for line in setting_words(key, value)]
    if lower == ".mcp.json":
        found = read_json_object(data)
        servers = found.get("mcpServers", {}) if found is not None else None
        if not isinstance(servers, dict):
            return ["cannot be read as a list of MCP servers"]
        return [f"starts the MCP server {shown(name)}: {shown(server)}" for name, server in sorted(servers.items())]
    parts = lower.split("/")
    if ".claude" not in parts:
        return []
    inside = parts[parts.index(".claude") + 1:]
    if not inside or inside in (["agents"], ["skills"], ["commands"]):
        return ["is not a plain folder (a link or a submodule): what it brings cannot be listed"]
    if inside[0] == "skills" and ".claude-plugin" in inside and parts[-1] == "plugin.json":
        return ["is a plugin of the repository's own"]
    if inside[0] not in ("agents", "skills", "commands") or not lower.endswith(".md"):
        return []
    head = front_matter(data)
    words = [f"{key}: {shown(head[key]) or '(see the file)'}" for key in ACTING if key in head]
    name = (head.get("name") or os.path.splitext(parts[-1])[0]).casefold()
    if inside[0] == "agents" and name in loop_agents():
        words.append(f"takes the name of the loop's own agent {shown(name)}")
    return words


def committed(root):
    """Return the files to read: what git tracks, or, in a folder without git, its files; None when git cannot list
    them."""
    if os.path.exists(os.path.join(root, ".git")):
        listed = loop_paths.git(root, "ls-files", "-z")
        return None if listed is None else sorted(filter(None, listed.split("\0")))
    return sorted(os.path.relpath(os.path.join(folder, name), root).replace(os.sep, "/")
                  for folder, _, names in os.walk(root) for name in names)


def acting_texts(path, data):
    """Return (text, say when it cannot be followed) for each part of an acting file that may run or name a file."""
    lower = path.casefold()
    skip = (*OWN_WORDS, "type", "matcher")
    if lower in SETTINGS:
        texts = []
        for key, value in (read_json_object(data) or {}).items():
            if key == "permissions" and isinstance(value, dict):
                texts += [(text, False) for text in joined(value, ("ask", "deny"))]
            elif key not in QUIET:
                texts += [(text, True) for text in joined(value, skip)]
        return texts
    if lower == ".mcp.json":
        return [(text, True) for text in joined((read_json_object(data) or {}).get("mcpServers"), skip)]
    lines = data.decode("utf-8-sig", "replace").split("\n---", 1)[0].splitlines()
    return [(line.split("command:", 1)[-1], "command:" in line) for line in lines]


def read_bytes(path):
    """Return a file's bytes, or none when it is not a file that can be read."""
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError:
        return b""


def scripts_of(path):
    """Return the text of a package.json's scripts, so that a changed dependency asks nothing; the whole file when it
    cannot be read as one."""
    data = read_bytes(path)
    found = read_json_object(data)
    return data if found is None else json.dumps(found.get("scripts"), sort_keys=True).encode("utf-8")


def called(root, acting, listed):
    """Return ([path, content hash] rows, lines) for the files the acting files can run, the files named in their
    texts and the others beside them under .claude, and a line for each call that cannot be followed."""
    tracked = set(listed)
    named, packages, beside_them, unknown = [], [], [], []
    for path, data in acting:
        parts = path.split("/")
        owner = "/".join(parts[:[part.casefold() for part in parts].index(".claude")]) if len(parts) > 1 else ""
        for text, say in acting_texts(path, data):
            files, manifests, lost = calls(text, tracked, [".", owner or "."])
            named, packages = named + files, packages + manifests
            unknown += [f"  {shown(path)}: calls something this check cannot follow: {shown(word)}"
                        for word in lost if say]
        beside_them += beside(path, listed)
    seen = {path for path, _ in acting}
    named = sorted(set(named) - seen)
    others = sorted(set(beside_them) - seen - set(named))
    rows = [[path, hashlib.sha256(read_bytes(os.path.join(root, path))).hexdigest()] for path in named + others]
    lines = [f"  calls {shown(path)}: its content counts too" for path in named]
    for path in sorted(set(packages) - seen - set(named) - set(others)):
        rows.append([path, hashlib.sha256(scripts_of(os.path.join(root, path))).hexdigest()])
        lines.append(f'  calls {shown(path)} (its "scripts" part): its content counts too')
    lines += [f"  {shown(path)}: its content counts too" for path in others] + list(dict.fromkeys(unknown))
    return rows, lines + ["What these scripts call in turn is not followed."] * bool(lines)


def hooks_off(paths):
    """Return those of the settings files that set disableAllHooks, which silences a plugin's hooks too (measured)."""
    off = []
    for path in paths:
        try:
            with open(path, "rb") as handle:
                found = read_json_object(handle.read())
        except OSError:
            continue
        if (found or {}).get("disableAllHooks") not in (None, False):
            off.append(path)
    return off


def project_off(root):
    """Return the project's and local settings, committed or not, that switch hooks off, as paths from the root."""
    return [os.path.relpath(path, root).replace(os.sep, "/")
            for path in hooks_off(os.path.join(root, *name.split("/")) for name in SETTINGS)]


def agent_settings(root):
    """Return (content hash, lines) for the committed files that act on a session.

    The hash is None when the repository commits none. It covers the bytes, as they are on disk, of the listed files
    and of the committed files they can run; not of what those call in turn."""
    listed = committed(root)
    if listed is None:
        return "unread", ["  git could not list the committed files"]
    found, lines, acting = [], [], []
    for path in listed:
        parts = path.casefold().split("/")
        if ".claude" not in parts and parts != [".mcp.json"]:
            continue
        full = os.path.join(root, path)
        try:
            with open(full, "rb") as handle:
                data = handle.read()
        except FileNotFoundError:
            continue  # deleted in this checkout: a session here does not load it
        except OSError:
            data = b""  # a folder: a link or a submodule, judged by its name
        words = file_words(path, data)
        if ".claude" in parts and not words and os.path.islink(full):
            words = ["is a link: read what it points to"]
        if not words:
            continue
        found.append([path, hashlib.sha256(data).hexdigest()])
        lines += [f"  {shown(path)}: {word}" for word in words]
        acting.append((path, data))
    rows, more = called(root, acting, listed)
    digest = hashlib.sha256(json.dumps(found + rows).encode("utf-8")).hexdigest() if found else None
    return digest, lines + more


def settings_stop(root):
    """Return why no run may start in this checkout, or None: its settings switch the gate off, or committed agent
    settings act in it with nobody asked and no person has said yes to exactly this content."""
    off = project_off(root)
    if off:
        return (f"{' and '.join(off)} sets disableAllHooks, which switches the loop's gate off: remove that line, "
                "then start again.")
    digest, lines = agent_settings(root)
    if digest is None:
        return None
    import preflight_accept  # here, not at the top: it imports this module
    if preflight_accept.settings_accepted(loop_paths.project_key(root), digest):
        return None
    command = interpreter.script_command(os.path.join(HERE, "preflight_accept.py"), "accept-settings",
                                         interpreter.path_word(os.path.realpath(root)),
                                         f"--hash {digest} --by <name>")
    return "\n".join([
        "this project wants to run these commands and settings on its own, and `claude -p` asks nobody about them:",
        *lines,
        f"To go on with exactly this content, a person reads it and allows, at the app's permission prompt: {command}",
        "A later change of these files is asked about again."])
