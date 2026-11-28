"""Keep a known production repo known by its saved link, and guard the files and settings that configure it."""
import os
import re
import subprocess

import loop_paths

CONFIG_REFUSAL = ("git {what}: the remotes and core.worktree are the git settings of a known production repo that "
                  "name it, and only a person changes them.")
MOVED_REFUSAL = ("Engineering loop: refused. git reports {top} as the top of the production repo in {real} "
                 "(core.worktree is set): the gate knows a repo by the folder it sits in, so it judges nothing here "
                 "until a person unsets core.worktree.")
FILE_REFUSAL = ("{name} is not changed by an agent ({how}): a known production repo's git settings, git hooks and "
                "Claude Code settings configure every later session; a person changes them.")
REMOTE_ACTIONS = ("add", "rename", "remove", "rm", "set-url")
IDENTITY_KEY = re.compile(r"^(?:remote\..+\.(?:url|pushurl)|core\.worktree)$", re.IGNORECASE)
IDENTITY_SECTION = re.compile(r"^(?:remote(?:\..+)?|core)$", re.IGNORECASE)
CONFIG_SUBCOMMANDS = {"set": True, "unset": True, "rename-section": True, "remove-section": True, "edit": True,
                      "get": False, "list": False}
CLAUDE_SETTINGS = ("settings.json", "settings.local.json")
WRITES = {
    "python": re.compile(r"""open\s*\([^)]*,\s*(?:mode\s*=\s*)?['"][rbt]*[wax+]|\bwrite_(?:text|bytes)\s*\(|"""
                         r"""\.write\s*\(|\bjson\.dump\s*\(|\b(?:unlink|remove|rename|replace|truncate|rmtree|"""
                         r"""copyfile|copy|copy2|move|symlink|link|chmod)\s*\("""),
    "node": re.compile(r"\b(?:writeFile|appendFile|createWriteStream|copyFile|rename|unlink|rmSync|rm|truncate|"
                       r"symlink|link|cp|cpSync|writeSync|chmod)(?:Sync)?\s*\(|\bopenSync\s*\([^)]*['\"][wa]"),
    "perl": re.compile(r"""['"]\s*\+?(?:>|>>|\+<)|\b(?:unlink|rename|truncate|symlink|link|sysopen|copy|move|"""
                       r"""chmod)\b"""),
    "ruby": re.compile(r"""\b(?:File|IO)\.(?:write|binwrite|open|new|delete|unlink|rename|truncate|symlink|link|"""
                       r"""chmod)\b|\bFileUtils\b|['"][wa]b?\+?['"]|\.write\s*\(|<<"""),
}
CODE_FLAGS = {"python": re.compile(r"^-[A-Za-z]*c$"), "node": re.compile(r"^(?:-e|-p|--eval|--print|-pe)$"),
              "perl": re.compile(r"^-[A-Za-z]*[eE]$"), "ruby": re.compile(r"^-[A-Za-z]*e$")}
LITERAL = re.compile(r"""'([^'\n]*)'|"([^"\n]*)\"""")


def language(program):
    """Return which interpreter a program name is, or None for any other program."""
    if re.fullmatch(r"python[\d.]*|py|pypy[\d.]*", program):
        return "python"
    if program in ("node", "nodejs", "bun", "deno"):
        return "node"
    if re.fullmatch(r"perl[\d.]*", program):
        return "perl"
    if re.fullmatch(r"ruby[\d.]*", program):
        return "ruby"
    return None


def one_liner(program, tokens):
    """Return (language, code) of an interpreter's inline program (python -c, node -e, perl -e, ruby -e), else None."""
    kind = language(program)
    if kind is None:
        return None
    for index, token in enumerate(tokens[1:-1], 1):
        if CODE_FLAGS[kind].match(token):
            return kind, tokens[index + 1]
        if kind == "node" and token.startswith(("--eval=", "--print=")):
            return kind, token.split("=", 1)[1]
    return None


def written_literals(kind, code):
    """Return the quoted strings of an inline program that writes a file, as paths (a perl mode prefix dropped)."""
    if not WRITES[kind].search(code):
        return []
    found = []
    for single, double in LITERAL.findall(code):
        text = (single or double).strip().lstrip("+<>|&").strip()
        if text and len(text) < 4096 and "\0" not in text:
            found.append(os.path.expanduser(text))
    return list(dict.fromkeys(found))


def git_places(folder):
    """Return (git dir, common git dir, work tree top) for the repo a folder is in or under; Nones outside one."""
    def ask(*args):
        try:
            done = subprocess.run(["git", "-C", folder, "rev-parse", *args], capture_output=True, text=True,
                                  encoding="utf-8", errors="surrogateescape", check=False, timeout=60)
        except (OSError, subprocess.SubprocessError):
            return None
        return done.stdout.strip() if done.returncode == 0 and done.stdout.strip() else None
    gitdir = ask("--absolute-git-dir")
    if gitdir is None:
        return None, None, None
    common = ask("--path-format=absolute", "--git-common-dir") or gitdir
    gitdir, common = os.path.realpath(gitdir), os.path.realpath(common)
    top = os.path.dirname(common) if os.path.basename(common).casefold() == ".git" else ask("--show-toplevel")
    return gitdir, common, os.path.realpath(top) if top else None


def roots_of(folder):
    """Return the work tree tops a repo has: the one git reports and the one its .git folder sits in."""
    found = [loop_paths.production_root(folder)]
    common = git_places(folder)[1]
    if common and os.path.basename(common).casefold() == ".git":
        found.append(os.path.realpath(os.path.dirname(common)))
    return [root for root in dict.fromkeys(found) if root]


def saved_link(folder):
    """Say whether a saved link or the specs variable names the repo by a top its config cannot move.

    core.worktree moves what git reports as the top; a remote rename or a new url changes the key. The folder the
    repo's .git sits in, and the root a person saved, do not change with them.
    """
    try:
        saved = loop_paths.load()
    except loop_paths.Unreadable:
        return True
    except (OSError, ValueError):
        return False
    roots = roots_of(folder)
    if any(entry.get("root") in roots and entry.get("specs") for entry in saved["projects"].values()):
        return True
    named = os.environ.get(loop_paths.ENV_SPECS) or saved.get("default")
    if not named:
        return False
    path = os.path.realpath(os.path.expanduser(str(named)))
    return any(path != root and not path.startswith(root + os.sep) for root in roots[1:])


def moved_top(folder, known):
    """Return the refusal when core.worktree moves a known repo's top away from the folder its .git sits in, else ''.

    A linked worktree or a submodule keeps its git folder elsewhere and is not read as moved.
    """
    gitdir = git_places(folder)[0]
    if gitdir is None or os.path.basename(gitdir).casefold() != ".git":
        return ""
    real, top = os.path.realpath(os.path.dirname(gitdir)), loop_paths.production_root(folder)
    if top is None or top == real or not (known(real) or known(top)):
        return ""
    return MOVED_REFUSAL.format(top=top, real=real)


def unreadable_links(paths, how, names):
    """Return the refusal for a write to a file named like loop state while the saved links cannot be read.

    Without the links the gate cannot tell whose project folder a path is in, so it refuses by the name alone.
    """
    hits = [token for token in paths if os.path.basename(str(token)).rstrip(" .").casefold() in names]
    if not hits:
        return []
    try:
        loop_paths.load()
    except loop_paths.Unreadable:
        return [f"loop state: {os.path.basename(hits[0])} is named like the loop's own state, and the saved links "
                f"(repos.json) cannot be read, so the gate cannot tell whose it is ({how}). {loop_paths.REPAIR}."]
    except (OSError, ValueError):
        return []
    return []


def item_branch(folder):
    """Say whether a repo is where an item session works: a loop or project branch, or a detached HEAD."""
    try:
        done = subprocess.run(["git", "-C", folder, "symbolic-ref", "--quiet", "--short", "HEAD"], capture_output=True,
                              text=True, encoding="utf-8", errors="surrogateescape", check=False, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return True
    if done.returncode != 0:
        return os.path.isdir(folder)
    return bool(re.match(r"^(?:loop/\d+-|project/)", done.stdout.strip()))


def config_refusal(args, writes, keys):
    """Return the refusal for a git config command that changes a remote's url, a pushurl, or core.worktree."""
    command = keys[0] if keys and keys[0] in CONFIG_SUBCOMMANDS else None
    if command:
        writes, keys = CONFIG_SUBCOMMANDS[command], keys[1:]
    if not writes:
        return []
    named = keys
    section = next((token for token in ("--rename-section", "--remove-section") if token in args), None)
    section = section or (command if command in ("rename-section", "remove-section") else None)
    if section:
        return [CONFIG_REFUSAL.format(what=f"config {section} {named[0]}")] \
            if named and IDENTITY_SECTION.match(named[0]) else []
    if command == "edit" or any(token in ("-e", "--edit") for token in args):
        return [CONFIG_REFUSAL.format(what="config --edit")]
    if named and IDENTITY_KEY.match(named[0]):
        return [CONFIG_REFUSAL.format(what=f"config {named[0]}")]
    return []


def remote_refusal(args):
    """Return the refusal for a git remote command that adds, renames, removes or re-points a remote."""
    action = next((token for token in args if not token.startswith("-")), None)
    return [CONFIG_REFUSAL.format(what=f"remote {action}")] if action in REMOTE_ACTIONS else []


def guarded_files(folder, hooks=()):
    """Return (the repo's top, its git config files, its hooks folders, its Claude settings files), real paths."""
    gitdir, common, top = git_places(folder)
    if common is None or top is None:
        return None, (), (), ()
    configs = (os.path.join(common, "config"), os.path.join(common, "config.worktree"),
               os.path.join(gitdir, "config.worktree"))
    folders = (os.path.join(common, "hooks"), *hooks)
    claude = tuple(os.path.join(top, ".claude", name) for name in CLAUDE_SETTINGS)
    return top, configs, folders, claude


def folded(path):
    """Return a path as the file system matches it: case folded, trailing dots and spaces dropped from each part."""
    return os.sep.join(part.rstrip(" .") if part not in (".", "..") else part for part in path.split(os.sep)).casefold()


def protected(paths, folder, how, known, hooks_of=lambda top: ()):
    """Return the refusals for writes to a known repo's git config, git hooks or .claude settings files."""
    found = []
    for token in paths:
        path = os.path.realpath(os.path.join(folder, token))
        parts = [part.casefold() for part in path.split(os.sep)]
        if ".git" not in parts and ".claude" not in parts and not any(part.endswith(".git") for part in parts):
            continue
        near = path
        while near and not os.path.isdir(near) and near != os.path.dirname(near):
            near = os.path.dirname(near)
        top, configs, folders, claude = guarded_files(near)
        if top is None or not known(top):
            continue
        folders = (*folders, *hooks_of(top)) if item_branch(top) else ()
        mine = folded(path)
        hit = mine in {folded(name) for name in (*configs, *claude)} or any(
            mine.startswith(folded(hooks) + os.sep) for hooks in folders)
        if hit:
            found.append(FILE_REFUSAL.format(name=os.path.relpath(path, top).replace(os.sep, "/"), how=how))
    return list(dict.fromkeys(found))
