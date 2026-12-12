"""Keep a known production repo known by its saved link, and guard the files and settings that configure it."""
import functools
import os
import re
import subprocess

import gate_config
import gate_folders
import loop_paths

CONFIG_REFUSAL = ("git {what}: the remotes, url rewrites, push remote, includes and core.worktree are the git settings "
                  "of a known production repo that name where it pushes, and only a person changes them.")
MOVED_REFUSAL = ("Engineering loop: refused. git reports {top} as the top of the production repo in {real} "
                 "(core.worktree is set): the gate knows a repo by the folder it sits in, so it judges nothing here "
                 "until a person unsets core.worktree.")
FILE_REFUSAL = ("{name} is not changed by an agent ({how}): a known production repo's git settings, git hooks and "
                "Claude Code settings configure every later session; a person changes them.")
REMOTE_ACTIONS = ("add", "rename", "remove", "rm", "set-url")
IDENTITY_KEY = re.compile(r"^(?:remote\..+\.(?:url|pushurl)|core\.worktree|url\..+\.(?:pushinsteadof|insteadof)|"
                          r"remote\.pushdefault|branch\..+\.(?:pushremote|remote)|include\.path|includeif\..+\.path)$",
                          re.IGNORECASE)
# Settings whose value is a command git runs later, on its own: set in a known repo, they run what the gate never read.
RUNS_KEY = re.compile(r"^(?:core\.(?:sshcommand|fsmonitor|pager|editor|askpass|gitproxy|alternaterefscommand)|"
                      r"sequence\.editor|diff\.external|diff\..+\.(?:textconv|command)|merge\..+\.driver|"
                      r"credential(?:\..+)?\.helper|filter\..+\.(?:clean|smudge|process)|gpg(?:\..+)?\.program|"
                      r"gpg\.ssh\.defaultkeycommand|(?:merge|diff)tool\..+\.cmd|sendemail\.sendmailcmd|"
                      r"browser\..+\.cmd|pager\..+|remote\..+\.(?:uploadpack|receivepack)|uploadpack\.packobjectshook|"
                      r"protocol\..+\.allow|protocol\.allow)$", re.IGNORECASE)
# The settings a fetch, pull, push or ls-remote uses to reach the remote by running a program, or to allow one.
TRANSPORT_KEY = re.compile(r"^(?:core\.(?:sshcommand|gitproxy|askpass)|remote\..+\.(?:uploadpack|receivepack)|"
                           r"protocol\..+\.allow|protocol\.allow|credential(?:\..+)?\.helper)$", re.IGNORECASE)
TRANSPORT_REFUSAL = ("git {word} with -c {key}: the setting runs a program to reach the remote (or allows one), which "
                     "the gate never reads. Run it without the setting.")
RUNS_REFUSAL = ("git config {key} names a command git runs later on its own, which the gate never reads: in a known "
                "production repo only a person sets it.")
IDENTITY_SECTION = re.compile(r"^(?:remote(?:\..+)?|core|url\..+|branch\..+|include|includeif\..+)$", re.IGNORECASE)
CLAUDE_SETTINGS = ("settings.json", "settings.local.json")
# The plugin this gate runs from (an installed copy, or a checkout), with symbolic links resolved.
PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
PLUGIN_REFUSAL = ("{name} is in the engineering-loop plugin this gate runs from, or holds it ({how}): its scripts, "
                  "hooks and skills judge every later command, so no agent session changes them; a person updates "
                  "the plugin.")
WRITES = (
    re.compile(r"""open\s*\([^)]*,\s*(?:mode\s*=\s*)?['"][rbt]*[wax+]|\bwrite_(?:text|bytes)\s*\(|\.write\s*\(|"""
               r"""\bjson\.dump\s*\(|\b(?:unlink|remove|rename|replace|truncate|rmtree|copyfile|copy|copy2|move|"""
               r"""symlink|link|chmod)\s*\("""),
    re.compile(r"\b(?:write(?:Text)?File|appendFile|createWriteStream|copyFile|rename|unlink|rmSync|rm|truncate|"
               r"symlink|link|cp|cpSync|writeSync|chmod)(?:Sync)?\s*\(|\bopenSync\s*\([^)]*['\"][wa]|"
               r"\bDeno\.(?:write|remove|rename|create|open|truncate|copy|symlink|link|chmod)\w*"),
    re.compile(r"""['"]\s*\+?(?:>|>>|\+<)|\b(?:unlink|rename|truncate|symlink|link|sysopen|copy|move|chmod)\b"""),
    re.compile(r"""\b(?:File|IO)\.(?:write|binwrite|open|new|delete|unlink|rename|truncate|symlink|link|chmod)\b|"""
               r"""\bFileUtils\b|['"][wa]b?\+?['"]"""),
)
WORD = re.compile(r"""'([^'\n]*)'|"([^"\n]*)"|([^\s'"()\[\]{},;=|&<>`]+)""")
MAX_WORDS = 400
CACHE = None  # a dict while one hook call runs: git's answers do not change within it


def cached(key, compute):
    """Return compute(), kept for the length of one hook call when the hook has turned the cache on."""
    if CACHE is None:
        return compute()
    if key not in CACHE:
        CACHE[key] = compute()
    return CACHE[key]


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


SCRIPT_VARIABLES = ("CLAUDE_SKILL_DIR", "CLAUDE_PLUGIN_ROOT")
VARIABLE_USE = re.compile(r"\$(?:\{(\w+)\}|(\w+))")
HEREDOC_START = re.compile(r"<<-?\s*\\?(['\"]?)([A-Za-z_]\w*)\1")
RUNS_SCRIPT = re.compile(r"""(?P<lead>^|[;&|(]|\b(?:then|do|else))\s*python[\d.]*(?:[ \t]+-[BEIOSsuqv]+)*[ \t]+"""
                         r"""(?P<script>"[^"\n]*"|'[^'\n]*'|[^\s'"|;&<>()`]+)""")
VARIABLE_SET = re.compile(r"\beval\b|\b(?:unset|read|export|declare|typeset|local|readonly|mapfile|readarray)\b[^\n]*"
                          r"\bCLAUDE_(?:SKILL_DIR|PLUGIN_ROOT)\b|\bCLAUDE_(?:SKILL_DIR|PLUGIN_ROOT)\s*\+?=|printf\s+-v")


def plugin_script(word, text):
    """Return the real path of the plugin script a python command's script word names, else None.

    The word must be absolute once ${CLAUDE_SKILL_DIR} or ${CLAUDE_PLUGIN_ROOT} is filled from the hook's own
    environment (no other variable, no glob, no substitution, a name the command never sets), and must resolve to an
    existing file under the scripts folder of the plugin this gate runs from. A name that is unset, or that leads
    anywhere else, is not a plugin script: it stays a word as before.
    """
    word = word[1:-1] if word[:1] in "\"'" and word[-1:] == word[:1] else word
    for found in VARIABLE_USE.finditer(word):
        name = found.group(1) or found.group(2)
        if name not in SCRIPT_VARIABLES or not os.environ.get(name) or VARIABLE_SET.search(text):
            return None
    word = VARIABLE_USE.sub(lambda found: os.environ.get(found.group(1) or found.group(2), ""), word)
    if not os.path.isabs(word) or re.search(r"[$`*?\[\]{}~\\]", word):
        return None
    path, scripts = os.path.realpath(word), folded(os.path.join(PLUGIN_ROOT, "scripts")) + os.sep
    return path if os.path.isfile(path) and folded(path).startswith(scripts) else None


def without_plugin_scripts(text):
    """Return the command text with the script word of each `python <plugin script>` command left out.

    Running a plugin script is not writing it: the script word of a command whose program is python and whose script
    is one of the plugin's own (plugin_script) is dropped, so the reply piped into `save-findings` that happens to
    name an action (move, link, copy) does not make the script's own path a written path. Only that one word goes:
    every other word, a second mention of the script included, is judged as before. A heredoc body is data and is
    left as it is.
    """
    lines, waiting = text.split("\n"), []
    for number, line in enumerate(lines):
        if waiting:
            waiting = waiting[1:] if line.strip() == waiting[0] else waiting
            continue
        for found in reversed(list(RUNS_SCRIPT.finditer(line))):
            if plugin_script(found.group("script"), text):
                line = line[:found.start("script")] + line[found.end("script"):]
        lines[number] = line
        waiting = [name for _, name in HEREDOC_START.findall(line.replace("<<<", "   "))]
    return "\n".join(lines)


def filled(text):
    """Return text with $NAME and ${NAME} of CLAUDE_SKILL_DIR and CLAUDE_PLUGIN_ROOT filled from the hook's own
    environment, as the shell fills them before an interpreter reads its code; any other name, and a name that is
    unset or empty, stays as written."""
    def fill(found):
        name = found.group(1) or found.group(2)
        return (os.environ.get(name) or found.group(0)) if name in SCRIPT_VARIABLES else found.group(0)
    return VARIABLE_USE.sub(fill, text)


def written_words(text):
    """Return the words of a command text that runs an interpreter and writes, as paths; nothing when it only reads.

    Flags are not parsed: every quoted string and bare word of the whole command, its heredoc bodies and what is
    piped in included, is a candidate, and a perl mode prefix (>, >>, +<) is dropped. A path the code builds at run
    time (os.path.join, +, pathlib's /) is not seen. The script word of `python <plugin script>` is not a candidate.
    ${CLAUDE_SKILL_DIR} and ${CLAUDE_PLUGIN_ROOT} are read as the hook's environment fills them, in code too.
    """
    if not any(pattern.search(text) for pattern in WRITES):
        return []
    text = filled(without_plugin_scripts(text))
    found, pending = [], [text]
    while pending and len(found) < MAX_WORDS * 4:
        for single, double, bare in WORD.findall(pending.pop()):
            word = (single or double or bare).strip()
            if single or double:
                pending.append(word)
            word = word.lstrip("+<>|&").strip()
            if word and len(word) < 4096 and "\0" not in word and not word.startswith("-"):
                found.append(os.path.expanduser(word))
    return list(dict.fromkeys(found))[:MAX_WORDS]


def git_places(folder):
    """Return (git dir, common git dir, the top git reports, the top the .git folder sits in); Nones outside a repo."""
    def ask(*args):
        try:
            done = loop_paths.run_in(folder, ["rev-parse", *args], capture_output=True, text=True,
                                     encoding="utf-8", errors="surrogateescape", check=False, timeout=60)
        except (OSError, subprocess.SubprocessError, loop_paths.NotSet):
            return None
        return done.stdout.splitlines() if done.returncode == 0 else None

    def compute():
        lines = ask("--absolute-git-dir", "--path-format=absolute", "--git-common-dir", "--show-toplevel")
        lines = lines or ask("--absolute-git-dir", "--path-format=absolute", "--git-common-dir")
        if not lines or len(lines) < 2:
            return None, None, None, None
        gitdir, common = os.path.realpath(lines[0]), os.path.realpath(lines[1])
        main = os.path.dirname(common) if os.path.basename(common).casefold() == ".git" else None
        top = os.path.realpath(lines[2]) if len(lines) > 2 and lines[2] else main
        return gitdir, common, top, main
    return cached(("places", folder), compute)


def roots_of(folder):
    """Return the work tree tops a repo has: the one git reports and the one its .git folder sits in."""
    _, _, top, main = git_places(folder)
    return [root for root in dict.fromkeys((top, main)) if root]


def saved_link(folder):
    """Say whether a saved link or the specs variable names the repo by a top its config cannot move.

    core.worktree moves what git reports as the top; a remote rename or a new url changes the key. The folder the
    repo's .git sits in, and the root a person saved, do not change with them. As for loop_paths.configured, the
    specs variable or a saved default names a repo that does not hold the specs repo; this reads that from the top
    the .git folder sits in, which core.worktree cannot move.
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
    main = git_places(folder)[3]
    if not named or not main:
        return False
    path = os.path.realpath(os.path.expanduser(str(named)))
    return path != main and not path.startswith(main + os.sep)


def worktree_configured(folder):
    """Say whether the repo's own config may set core.worktree, read from the file without running git.

    A config with an include, or a .git that is a file, is not read here and counts as set: git is asked then.
    """
    here = os.path.realpath(folder)
    while True:
        dot = os.path.join(here, ".git")
        if os.path.isfile(dot):
            return True
        if os.path.isdir(dot):
            try:
                with open(os.path.join(dot, "config"), encoding="utf-8", errors="replace") as handle:
                    text = handle.read()
            except OSError:
                return True
            return bool(re.search(r"^\s*(?:worktree\s*=|\[\s*include)", text, re.IGNORECASE | re.MULTILINE))
        if os.path.dirname(here) == here:
            return True
        here = os.path.dirname(here)


def moved_top(folder, known):
    """Return the refusal when core.worktree moves a saved repo's top away from the folder its .git sits in, else ''.

    Only a repo saved by its own project entry counts, never one named only by a default or the specs variable, so
    a dotfiles setup with core.worktree is left alone. A linked worktree or a submodule is not read as moved.
    """
    try:
        roots = {entry.get("root") for entry in loop_paths.load()["projects"].values() if entry.get("specs")}
    except (loop_paths.NotSet, OSError, ValueError):
        return ""
    if not roots or not worktree_configured(folder):
        return ""
    gitdir, _, top, _ = git_places(folder)
    if gitdir is None or top is None or os.path.basename(gitdir).casefold() != ".git":
        return ""
    real = os.path.realpath(os.path.dirname(gitdir))
    if top == real or not ({real, top} & roots):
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
    def compute():
        try:
            done = loop_paths.asked_git(folder, "symbolic-ref", "--quiet", "HEAD")
        except (OSError, subprocess.SubprocessError):
            return True
        if done.returncode != 0:
            return os.path.isdir(folder)
        name = done.stdout.strip()
        name = name[len("refs/heads/"):] if name.startswith("refs/heads/") else name  # the full ref, not --short
        return name.startswith(("loop/", "project/"))  # any name under loop/, not only a valid feature name
    return cached(("branch", folder), compute)


def own_configs(folder):
    """Return the real paths of the repo's own git config files: config and both config.worktree files."""
    gitdir, common, _, _ = git_places(folder)
    if common is None:
        return set()
    return {os.path.join(common, "config"), os.path.join(common, "config.worktree"),
            os.path.join(gitdir, "config.worktree")}


def shared_configs(folder):
    """Return the real paths of the global, XDG and system git config files, which configure this repo too: a
    --file naming one is read as --global or --system. git var names them where it can (git 2.42 or later)."""
    def compute():
        home = os.environ.get("HOME") or os.path.expanduser("~")
        xdg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
        names = [os.path.join(home, ".gitconfig"), os.path.join(xdg, "git", "config"), "/etc/gitconfig",
                 os.environ.get("GIT_CONFIG_GLOBAL"), os.environ.get("GIT_CONFIG_SYSTEM")]
        for name in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM"):
            try:
                done = loop_paths.run_in(folder, ["var", name], capture_output=True, text=True,
                                         encoding="utf-8", errors="surrogateescape", check=False, timeout=60)
            except (OSError, subprocess.SubprocessError, loop_paths.NotSet):
                continue
            names += done.stdout.splitlines() if done.returncode == 0 else []
        return {os.path.realpath(home_path(name)) for name in names if name}
    return cached(("shared", folder), compute)


def config_refusal(args, folder="."):
    """Return the refusal for a git config write of a setting that names or re-points a remote, core.worktree, or a
    command git runs later (core.sshCommand, a credential helper, a filter, ...).

    git writes the last --file (or -f) it is given; when that is not one of the repo's own config files it is a file
    like any other and passes. The command is read once, by gate_config, in its 2.46 and older forms alike.
    """
    parsed = gate_config.parse(args)
    if other_file(parsed, folder):
        return []
    if not gate_config.writes(parsed):
        return []
    keys = parsed.names
    if parsed.action in ("rename-section", "remove-section"):
        return [CONFIG_REFUSAL.format(what=f"config {parsed.action} {keys[0]}")] \
            if keys and IDENTITY_SECTION.match(keys[0]) else []
    if parsed.action == "edit":
        return [CONFIG_REFUSAL.format(what="config --edit")]
    if keys and IDENTITY_KEY.match(keys[0]):
        return [CONFIG_REFUSAL.format(what=f"config {keys[0]}")]
    if keys and RUNS_KEY.match(keys[0]):
        return [RUNS_REFUSAL.format(key=keys[0])]
    return []


def other_file(parsed, folder):
    """Say whether a parsed git config command writes a file other than the repo's own, global or system config: the
    last --file it is given, as git writes it."""
    named = parsed.files[-1] if parsed.files else None
    return named is not None and os.path.realpath(os.path.join(folder, home_path(named))) \
        not in own_configs(folder) | shared_configs(folder)


def remote_refusal(args):
    """Return the refusal for a git remote command that adds, renames, removes or re-points a remote."""
    action = next((token for token in args if not token.startswith("-")), None)
    return [CONFIG_REFUSAL.format(what=f"remote {action}")] if action in REMOTE_ACTIONS else []


def folded(path):
    """Return a path as the file system matches it: case folded, trailing dots and spaces dropped from each part."""
    return os.sep.join(part.rstrip(" .") if part not in (".", "..") else part for part in path.split(os.sep)).casefold()


def home_path(value):
    """Return a path with a leading ~ read as git reads it: HOME first, then the user's profile folder (Windows)."""
    if value == "~" or value.startswith(("~/", "~\\")):
        return (os.environ.get("HOME") or os.path.expanduser("~")) + value[1:]
    return os.path.expanduser(value)


def hooks_path(common, top):
    """Return the real path of the hooks folder core.hooksPath names, as git reads it; None when unset.

    git itself is asked (git config --get --path), so a comment, a quote, an include or a section git reads
    differently from a hand parser cannot hide the value; ~ is expanded by git with HOME, and a relative path is
    read against the work tree top, as git reads it. common is kept for the cache key.
    """
    try:
        done = loop_paths.run_in(top, ["config", "--get", "--path", "core.hooksPath"], capture_output=True,
                                 text=True, encoding="utf-8", errors="surrogateescape", check=False, timeout=60)
    except (OSError, subprocess.SubprocessError, loop_paths.NotSet):
        return None
    value = done.stdout.strip() if done.returncode == 0 else ""
    return os.path.realpath(os.path.join(top, home_path(value))) if value else None


DEVICE = re.compile(r"^[\\/]{2}[?.][\\/](UNC[\\/])?", re.IGNORECASE)


def local_path(path, windows=None):
    r"""Return a path without a Windows device prefix, in either slash form: \\?\, //?/, \\.\ and //./ name the
    same file as the path after them, and \\?\UNC\ the share after it. Elsewhere only the backslash form is
    dropped, as before; //?/ is an ordinary folder there."""
    windows = os.path.sep == "\\" if windows is None else windows
    found = DEVICE.match(path) if windows or path.startswith("\\\\") else None
    if not found:
        return path
    return ("\\\\" if found.group(1) else "") + path[found.end():]


def relative(path, start):
    """Return os.path.relpath(path, start), or a path outside start (..) when the two are on other drives or mounts,
    where relpath raises."""
    try:
        return os.path.relpath(path, start)
    except ValueError:
        return os.pardir + os.path.sep + path


def in_plugin(path, above=False):
    """Say whether a real path is the plugin root this gate runs from or inside it (with above, also a folder that
    holds the plugin root)."""
    root, mine = folded(PLUGIN_ROOT), folded(path).rstrip(os.sep) or os.sep
    return mine == root or mine.startswith(root + os.sep) or above and root.startswith(mine.rstrip(os.sep) + os.sep)


def developing(folder):
    """Say whether a command here is the plugin's own development: the plugin root is inside the repo this folder
    is in, and that repo is off an item branch (a feature branch or the default one)."""
    _, _, top, main = git_places(folder)
    tops = [root for root in dict.fromkeys((top, main)) if root]
    return any(in_plugin(top, above=True) and not in_plugin(top) for top in tops) and not item_branch(tops[0])


def plugin_refusal(paths, folder, how):
    """Return the refusal for writes that reach the plugin this gate runs from, from any folder, known repo or not,
    unless the command is the plugin's own development."""
    if not paths or developing(folder):
        return []
    return [PLUGIN_REFUSAL.format(name=paths[0], how=how)]


# Programs whose words a person or a skill gives only to read them: they never count as writing the plugin root.
READ_ONLY = ("cat", "less", "more", "head", "tail", "ls", "stat", "wc", "grep", "egrep", "fgrep", "rg", "ag", "diff",
             "cmp", "file", "tree", "du", "df", "realpath", "readlink", "basename", "dirname", "pwd", "echo", "printf",
             "test", "[", "[[", "true", "false", "which", "type", "sha256sum", "sha1sum", "md5sum", "cksum", "sort",
             "uniq", "cut", "tr", "jq", "column", "nl", "od", "xxd", "hexdump", "strings", "man", "help")
GIT_READS = ("log", "show", "diff", "status", "ls-files", "rev-parse", "cat-file", "blame", "grep", "ls-tree")
FIND_WRITES = ("-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprint0", "-fprintf", "-fls")
TRANSFERS = ("cp", "ln", "install", "rsync", "mv", "scp")
ROOT_REMOVERS = ("rm", "mv", "chmod", "chown", "chattr", "setfacl", "mount", "umount", "find", "shred", "rmdir")
TREE_WRITERS = ("checkout", "restore", "reset", "stash", "clean", "apply", "am", "merge", "pull", "rebase",
                "cherry-pick", "revert", "switch", "rm", "mv")


def reads_only(program, args, git_word=None):
    """Say whether a command only reads its words: a program on the read-only list, find with no action that
    writes or runs, or git log, show, diff, status and the other git reads."""
    if program == "git":
        return git_word in GIT_READS
    if program == "find":
        return not set(FIND_WRITES) & set(args)
    return program in READ_ONLY


def tar_places(words):
    """Return what a tar command writes: the folder it extracts into (-C, --directory, only when it extracts) and
    the archive it creates or changes (-f, --file, only when it writes one); bundles are read in order."""
    found, index, letters = [], 0, ""
    while index < len(words):
        word = words[index]
        index += 1
        name, equals, value = word.partition("=")
        if name in ("--directory", "--file"):
            if not equals and index < len(words):
                value, index = words[index], index + 1
            found.append(("C" if name == "--directory" else "f", value))
        elif name in ("--extract", "--get", "--create", "--append", "--update", "--concatenate", "--delete"):
            letters += {"--extract": "x", "--get": "x", "--delete": "r"}.get(name, "c")
        elif re.fullmatch(r"-?[A-Za-z]+", word) and (word.startswith("-") or index == 1):
            letters += word.lstrip("-")
            for letter in word.lstrip("-"):
                if letter in "fC" and index < len(words):
                    found.append((letter, words[index]))
                    index += 1
    extracts, writes = "x" in letters, bool(set(letters) & set("cruA"))
    return [value for kind, value in found if kind == "C" and extracts or kind == "f" and writes]


@functools.lru_cache(maxsize=None)
def declared(path):
    """Return the subcommand names a script declares with a literal add_parser("name") or add_parser('name')."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            text = handle.read()
    except OSError:
        return frozenset()
    return frozenset(double or single for double, single in
                     re.findall(r"""add_parser\(\s*(?:"([^"\n]+)"|'([^'\n]+)')""", text))


def subcommand_slot(args, folder):
    """Return the index in args of the one word that may be a subcommand of a plugin script, or None.

    That is the word right after the script, when the script is an existing file in the plugin root's scripts folder
    and the word is bare (no separator, not . or .., no glob, $, backtick, ~, : or { }, no trailing dot or space),
    names no file or folder in the folder, and is a name the script declares with a literal add_parser.
    """
    at = next((index for index, word in enumerate(args) if not word.startswith("-")), None)
    if at is None or at + 1 >= len(args) or re.search(r"[$`*?\[~]", args[at]):
        return None
    script = os.path.realpath(os.path.join(folder, args[at]))
    word = args[at + 1]
    scripts = folded(os.path.join(PLUGIN_ROOT, "scripts")) + os.sep
    if not (os.path.isfile(script) and folded(script).startswith(scripts)):
        return None
    bare = word and not re.search(r"[/\\$`*?\[\]{}~:]|^-|[. ]$", word) and word not in (".", "..")
    return at + 1 if bare and not os.path.lexists(os.path.join(folder, word)) and word in declared(script) else None


def plugin_words(program, args, folder):
    """Return the refusal for a command whose words reach the plugin root, for any program that does not only read.

    A word (an option's value too, braces expanded; a glob or a built word from its literal folder) that resolves to
    the root, a path under it, or exactly a folder above it counts as writing it, with these readings: tar counts
    only the folder it extracts into and the archive it writes; an interpreter or shell only reads its script; a
    copy (cp, ln, install, scp, rsync without --remove or --del) only reads its sources; the destination of a copy
    or a move counts as a folder above the root only when what it copies would land on the way to the root (a
    source of that name, the source's contents with a trailing /. or /, or -T); / counts only for removers.
    """
    words = expanded = [word for arg in args for word in gate_folders.braces(arg)]
    if program == "tar":
        words = tar_places(words)
    else:
        words = [word.partition("=")[2] if word.startswith("--") else word for word in words
                 if not word.startswith("-") or word.startswith("--") and "=" in word]
    slot = False
    if language(program) or program in ("sh", "bash", "dash", "zsh", "ksh"):
        slot = bool(language(program)) and subcommand_slot(expanded, folder) is not None
        words = words[1:]
    transfer = program in TRANSFERS
    copies = program in ("cp", "ln", "install", "scp") or program == "rsync" and not any(
        word.startswith(("--remove", "--del")) for word in args)
    contents = any(word in ("-T", "--no-target-directory") or re.fullmatch(r"-[a-zA-Z]*T[a-zA-Z]*", word)
                   for word in args) or any(re.search(r"[/\\]\.?$", word) for word in words[:-1])
    hits = []
    for at, word in enumerate(words):
        if slot and at == 0:
            continue
        word = re.sub(r"^\$(?:HOME\b|\{HOME\})", "~", word)
        cut = re.search(r"[$`*?\[]", word)
        word = os.path.dirname(word[:cut.start()]) or "." if cut else word
        path = os.path.realpath(os.path.join(folder, home_path(word)))
        last = at == len(words) - 1
        if in_plugin(path):
            hits += [] if copies and not last else [path]
        elif in_plugin(path, above=True):
            if path == os.sep and program not in ROOT_REMOVERS or copies and not last:
                continue
            below = os.path.relpath(PLUGIN_ROOT, path).split(os.sep)[0]
            if not (transfer and last) or contents or any(
                    os.path.basename(other.rstrip("/\\")) == below for other in words[:at]):
                hits.append(path)
    return plugin_refusal(hits, folder, program)


POSITIONAL_USE = re.compile(r"\$(?:[@*0-9]|\{[@*0-9])")
POSITIONAL_ZERO = re.compile(r"\$(?:0\b|\{0\})")
POSITIONAL_REDIRECT = re.compile(r">>?\s*[\"']?\$(?:[@*0-9]|\{[@*0-9])")
SCRIPT_WRITERS = frozenset(("cp", "ln", "install", "tee", "truncate", "touch", "mkdir", "mkfifo", "mknod", "dd", "sed",
                            "rsync", "rm", "mv", "chmod", "chattr", "chown", "chgrp", "setfacl", "shred", "unlink",
                            "rmdir", "tar", "scp"))


def positional_plugin(script, args, folder):
    """Return the refusal for a shell -c whose arguments after its script reach the plugin through the script.

    `bash -c 'echo x | tee "$@"' _ <plugin file>` writes the file its argument names; the gate reads the script and the
    arguments apart, so no command it judges holds the path. The arguments (braces expanded, $CLAUDE_SKILL_DIR and
    $CLAUDE_PLUGIN_ROOT filled, $0 left out unless the script reads it) are judged as the arguments of each writer
    the script names (a word of the writers list, an interpreter, or a redirect to a positional), and only when the
    script holds a positional ($@, $*, $1 ...). A script with no positional, or one that names no writer, reads them.
    """
    if not args or not POSITIONAL_USE.search(script):
        return []
    words = {os.path.basename(word) for word in re.split(r"[\s;&|()<>`'\"{}]+", script) if word}
    names = [name for name in sorted(words) if name in SCRIPT_WRITERS]
    if any(language(name) for name in words) or POSITIONAL_REDIRECT.search(script):
        names.append("tee")  # an interpreter's code or a redirect writes what its words name: every word counts
    args = [filled(arg) for arg in (args if POSITIONAL_ZERO.search(script) else args[1:])]
    found = []
    for name in names:
        found += plugin_words(name, args, folder)
    return list(dict.fromkeys(found))


def plugin_tree(word, args, where, folder):
    """Return the refusal for a git command that rewrites work tree files of the plugin root: one that writes the
    tree (checkout, restore, reset, stash, ...) in a repo inside the plugin root or holding it, with no pathspec or a
    pathspec that lands in it."""
    top = git_places(where)[2]
    if word not in TREE_WRITERS or not top or not in_plugin(top, above=True):
        return []
    specs = args[args.index("--") + 1:] if "--" in args else [token for token in args if not token.startswith("-")] \
        if word in ("restore", "rm", "mv") else None
    if specs is not None:
        landed = [os.path.realpath(os.path.join(where, spec)) for spec in specs]
        if not any(in_plugin(path, above=True) for path in landed):
            return []
    return plugin_refusal([top], folder, f"git {word}")


def protected(paths, folder, how, known, hooks_of=None):
    """Return the refusals for writes to a known repo's git config, its hooks folders or its .claude settings.

    The settings of both the top git reports (a linked worktree's own) and the main top are guarded; the hooks
    folders (the repo's own and core.hooksPath) only where item sessions work. A path that cannot be one of these
    costs one git call per folder in a hook call, and asks nothing else.
    """
    found = []
    _, here_common, here_top, here_main = git_places(folder)
    here = [root for root in dict.fromkeys((here_top, here_main)) if root]
    here_hooks = [os.path.join(here_common, "hooks"),
                  cached(("hookspath", here_common), lambda: hooks_path(here_common, here[0]))] if here else []
    for token in paths:
        path = os.path.realpath(os.path.join(folder, local_path(token)))
        mine = folded(path)
        if in_plugin(path):
            refusal = plugin_refusal([path], folder, how)
            found += refusal
            if refusal:
                continue
        if any(hooks and mine.startswith(folded(hooks) + os.sep) for hooks in here_hooks) and item_branch(here[0]) \
                and cached(("known", tuple(here)), lambda: any(known(root) for root in here)):
            found.append(FILE_REFUSAL.format(name=path, how=how))
            continue
        near = path
        while near and not os.path.isdir(near) and near != os.path.dirname(near):
            near = os.path.dirname(near)
        gitdir, common, top, main = git_places(near)
        tops = [root for root in dict.fromkeys((top, main)) if root]
        if common is None or not tops:
            continue
        guarded = own_configs(near) | {os.path.join(root, ".claude", name) for root in tops for name in CLAUDE_SETTINGS}
        hit = mine in {folded(name) for name in guarded}
        if not hit:
            configured = cached(("hookspath", common), lambda: hooks_path(common, tops[0]))
            folders = [os.path.join(common, "hooks"), configured]
            hit = any(hooks and mine.startswith(folded(hooks) + os.sep) for hooks in folders) and item_branch(tops[0])
        if hit and cached(("known", tuple(tops)), lambda: any(known(root) for root in tops)):
            found.append(FILE_REFUSAL.format(name=relative(path, tops[0]).replace(os.sep, "/"), how=how))
    return list(dict.fromkeys(found))
