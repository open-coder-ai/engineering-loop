"""When the plugin's own files may be written: in its source checkout and nowhere else.

The exception holds only when the top of the repository the command runs in holds this very plugin at
plugins/engineering-loop, the marketplace file lies at that top, both that file and the plugin's manifest are committed
there, and the plugin lies under no client's folder. In doubt, and on any git error, there is no exception.
"""
import os
import subprocess

import loop_paths
from gate_shell_words import option_pairs

SOURCE_FILES = (".claude-plugin/marketplace.json", "plugins/engineering-loop/.claude-plugin/plugin.json")
CLIENT_FOLDERS = (".claude", ".cursor", ".codex", ".devin", ".factory", ".kimi", ".kimi-code", ".gemini", ".goose",
                  ".opencode", ".copilot", ".agents", ".antigravity", ".codeium", ".windsurf")
CLIENT_PAIRS = (("plugins", "cache"), ("plugins", "marketplaces"), (".config", "goose"), (".config", "opencode"),
                (".config", "devin"), ("block", "goose"))
CLIENT_VARIABLES = ("CLAUDE_CONFIG_DIR", "CODEX_HOME")  # where the environment puts a client's folder
INIT_VALUES = ("-b", "--initial-branch", "--template", "--object-format", "--ref-format", "--separate-git-dir")
CLONE_VALUES = ("-b", "--branch", "-o", "--origin", "-c", "--config", "-u", "--upload-pack", "-j", "--jobs", "--depth",
                "--reference", "--reference-if-able", "--separate-git-dir", "--template", "--filter", "--shallow-since",
                "--shallow-exclude", "--server-option", "--bundle-uri", "--revision", "--ref-format")
NO_REPO = ("{name} holds the engineering-loop plugin this gate runs from, or lies in it ({how}): make the repository "
           "in a folder of its own; only a person makes one here, in their own terminal.")


def trust():
    """Return gate_trust (read when called: it imports this module, and a test patches its PLUGIN_ROOT)."""
    import gate_trust
    return gate_trust


def under_a_client(root):
    """Say whether a real path lies in a folder a coding client keeps its plugins or settings in."""
    t = trust()
    parts = t.folded(root).casefold().split(os.sep)
    if any(part in CLIENT_FOLDERS for part in parts) or any(pair in CLIENT_PAIRS for pair in zip(parts, parts[1:])):
        return True
    named = [os.environ.get(name) for name in CLIENT_VARIABLES]
    mine = t.folded(root).casefold() + os.sep
    return any(mine.startswith(t.folded(os.path.realpath(folder)).casefold().rstrip(os.sep) + os.sep)
               for folder in named if folder)


def source_checkout(top):
    """Say whether a repository top is the source checkout of the plugin this gate runs from."""
    t = trust()
    held = os.path.realpath(os.path.join(top, "plugins", "engineering-loop"))
    if t.folded(held) != t.folded(t.PLUGIN_ROOT) or under_a_client(t.PLUGIN_ROOT):
        return False
    if not os.path.isfile(os.path.join(top, SOURCE_FILES[0])):
        return False
    try:
        done = loop_paths.run_in(top, ["ls-tree", "--name-only", "-z", "HEAD", "--", *SOURCE_FILES],
                                 capture_output=True, text=True, encoding="utf-8", errors="surrogateescape",
                                 check=False, timeout=60)
    except (OSError, subprocess.SubprocessError, loop_paths.NotSet):
        return False
    return done.returncode == 0 and set(filter(None, done.stdout.split("\0"))) == set(SOURCE_FILES)


def developing(folder):
    """Say whether a command here is the plugin's own development: its source checkout, off an item branch."""
    t = trust()
    top = t.git_places(folder)[2]
    return bool(top) and t.cached(("source", top), lambda: source_checkout(top)) and not t.item_branch(top)


def holds(path):
    """Say whether a repository made at a path would have the plugin in its work tree, or lie inside the plugin."""
    path = os.path.realpath(path)
    if os.path.basename(path).casefold() == ".git":
        path = os.path.dirname(path)
    return trust().in_plugin(path, above=True)


def operands(args, valued):
    """Return (the words that are no option, the values of --separate-git-dir) of git init or git clone."""
    words, apart, at = [], [], 0
    while at < len(args):
        word, at = args[at], at + 1
        name, equals, value = word.partition("=")
        if word == "--":
            return words + args[at:], apart
        if name == "--separate-git-dir":
            apart.append(value if equals else args[at] if at < len(args) else "")
        if word.startswith("-"):
            at += word in valued
        else:
            words.append(word)
    return words, apart


def new_repo(word, before, after, folder):
    """Return the refusal for git init or git clone that would make a repository around the plugin, however the folder
    is named: -C, --git-dir, --work-tree, an operand or --separate-git-dir."""
    if word not in ("init", "clone"):
        return []
    t = trust()
    base, named = folder, []
    for flag, value in option_pairs(before):
        if flag == "-C" and value:
            base = os.path.join(base, t.home_path(value))
        elif flag in ("--git-dir", "--work-tree") and value:
            named.append(value)
    words, apart = operands(list(after), INIT_VALUES if word == "init" else CLONE_VALUES)
    if word == "init":
        named += words[:1] or ([] if named else ["."])
    elif words:
        url = words[0].rstrip("/\\")
        named.append(words[1] if len(words) > 1 else os.path.basename(url).removesuffix(".git") or ".")
    for name in [*named, *apart]:
        path = os.path.join(base, t.home_path(name))
        if holds(path):
            return [NO_REPO.format(name=os.path.realpath(path), how=f"git {word}")]
    return []


def new_git(path, how):
    """Return the refusal for a write that makes a .git entry, not there before, around the plugin."""
    parts = path.split(os.sep)
    for at, part in enumerate(parts):
        if part.casefold() == ".git" and at:
            above = os.sep.join(parts[:at]) or os.sep
            if not os.path.lexists(os.sep.join(parts[:at + 1])) and trust().in_plugin(above, above=True):
                return [NO_REPO.format(name=path, how=how)]
    return []
