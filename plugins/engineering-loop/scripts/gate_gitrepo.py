"""Find which repository and folder a git command acts on, for the loop gate."""
import functools
import gate_gitargs
import gate_layout2
import gate_lines
import gate_options
import gate_trust
import gate_unread
import json
import loop_paths
import os
import re
import shlex
import stat
import subprocess
import unicodedata
from gate_base import (
    BRACES, COMMIT_LONG_VALUES, COMMIT_VALUES, CannotCheck, EXPANSION, GITWORD, NETWORK_WORDS, OutOfTime, SHELLS,
    SPECS_FILES, SPEC_STATE_FILES, STATE_FILES, UNREAD_REF, WINDOWS, WRITE_VALUES, git, head_branch, loop_branch,
    names, read, secret_paths, specs_paths,
)
from gate_shell import (
    carried, drive_path, option_pairs, program_name, programs, shell_arguments, simple_commands, unwrapped,
    without_heredocs, words,
)
from gate_gitconfig import abbreviates, builtins, edits_in_place, injects_config, long_flags, new_repo_refusals


SHELL_SHEBANG = re.compile(rb"\b(?:ba|z|da|k)?sh\b")


SUBSTITUTION = re.compile(r"[$`]")


MODE_WORD = re.compile(r"[0-7]{3,4}|[ugoa]*[-+=][rwxXst]*(?:,[ugoa]*[-+=][rwxXst]*)*")


SCRIPT_LIMIT = 256 * 1024


OUTPUT_REFUSAL = "git diff, log or show with --output writes a file; a look at the changes writes none."


EXTERNAL_REFUSAL = "git diff, log or show with --ext-diff or --no-index runs a configured program or leaves the repo."


CONFIG_OPTION_REFUSAL = ("git -C with -c, --config-env or --exec-path can make git run a command (core.fsmonitor, "
                         "diff.external) under a rule that allows git -C: no agent passes them together.")


OUTPUT_WORDS = ("diff", "log", "show")


PACK_REFUSAL = "git network commands with --upload-pack, --receive-pack or --exec runs the program it names."


REMOTE_REFUSAL = ("git fetch, pull, push or ls-remote of a URL or a path: name a remote the repo has (origin), "
                  "never an address.")


FILE_REFUSAL = "git commit -F, --file or --template of a file outside the repo reads a file git does not track."


GIT_DIR_REFUSAL = "git -C of a .git folder or a path inside one acts on no work tree: use git -C of the repo."


REPO_OPTION_REFUSAL = ("git --git-dir, --work-tree or --namespace (or GIT_DIR, GIT_WORK_TREE, GIT_NAMESPACE) "
                       "moves the repo the command acts on: use git -C.")


BUILT_REFUSAL = "git -C with a $, a backtick or a {a,b} outside the -C folder: the command is built at run time."


OUTSIDE_REFUSAL = ("git diff, log or show of a path outside the repo reads a file git does not track "
                   "(an absolute, ~ or .. path, or two paths in a folder that is no repo).")


def moves_repo(options):
    """Say whether git's own options carry --git-dir, --work-tree or --namespace, or an abbreviation of one."""
    names = ("--git-dir", "--work-tree", "--namespace")
    return any(token.startswith("--") and len(token.split("=")[0]) >= 4 and any(
        name.startswith(token.split("=")[0]) for name in names) for token in options)


def in_git_dir(options, where):
    """Say whether a git command with a -C acts on a .git folder or inside one, which the gate cannot tie to a repo."""
    parts = os.path.realpath(where).replace("\\", "/").lower().split("/")
    return any(token.startswith("-C") for token in options) and ".git" in parts


def work_tree_top(where):
    """Return the real top of the git work tree a folder is in, or "" when it is in none."""
    top = (git(where, "rev-parse", "--show-toplevel", check=False) or "").strip() if os.path.isdir(where) else ""
    return os.path.realpath(top) if top else ""


def path_arguments(args):
    """Return the arguments of a git diff, log or show that name a path: all after --, else each non-option."""
    found, paths = [], False
    for token in args:
        if token == "--":
            paths = True
        elif paths or not token.startswith("-"):
            found.append(token)
    return found


def outside_paths(args, where):
    """Return the path arguments of a git diff, log or show that are absolute, start with ~ or climb with .., and
    that do not resolve inside the repo the command acts on (its top included)."""
    top = work_tree_top(where)
    found = []
    for token in path_arguments(args):
        plain = drive_path(os.path.expanduser(token))
        reaches = os.path.isabs(plain) or token.startswith("~") or ".." in re.split(r"[\\/]", token)
        real = os.path.realpath(os.path.join(where, plain))
        if reaches and not (top and (real == top or real.startswith(top + os.sep))):
            found.append(token)
    return found


def two_paths_outside_a_repo(word, args, where):
    """Say whether a git diff names two or more paths in a folder that is in no work tree (an implicit --no-index)."""
    return word == "diff" and len(path_arguments(args)) >= 2 and not work_tree_top(where)


def built_at_run_time(options, args, word):
    """Say whether a git -C command has a $ or backtick anywhere (a -C value included), a brace in a -C value, or a
    {a,b} in any other word."""
    folders = [value for flag, value in option_pairs(options) if flag == "-C"]
    values = [*options, word or "", *args]
    return (any(SUBSTITUTION.search(token) or BRACES.search(token) for token in values)
            or any(char in value for value in folders for char in "{}"))


def remote_names(where):
    """Return the remotes the repo a git command acts on has, always with origin."""
    listed = (git(where, "remote", check=False) or "").split() if os.path.isdir(where) else []
    return {*listed, "origin"}


def file_options(args):
    """Return the files a git commit reads its message from: the values of -F, --file, -t and --template."""
    found, index = [], 0
    while index < len(args) and args[index] != "--":
        token, value = args[index], None
        flags = long_flags([token])
        if flags and any(abbreviates(flags[0], name, least) for name, least in (("--file", 5), ("--template", 4))):
            value = token.partition("=")[2] if "=" in token else (args[index + 1] if index + 1 < len(args) else "")
        elif token.startswith("-") and not token.startswith("--"):
            for at, letter in enumerate(token[1:], 1):
                if letter in "Ft":
                    value = token[at + 1:] or (args[index + 1] if index + 1 < len(args) else "")
                    break
                if letter in "mCcu":
                    break
        if value is not None:
            found.append(value)
        index += 1
    return found


def outside_repo(paths, where):
    """Return the paths that do not resolve inside the work tree a command acts on (a lone - is stdin, not a path)."""
    top = work_tree_top(where)
    found = []
    for token in paths:
        real = os.path.realpath(os.path.join(where, drive_path(os.path.expanduser(token))))
        if token != "-" and not (top and (real == top or real.startswith(top + os.sep))):
            found.append(token)
    return found


def network_attacks(word, args, where):
    """Return the refusals for a git fetch, pull, push or ls-remote that runs a program or goes to an address."""
    found = []
    packs = (("--upload-pack", 3), ("--receive-pack", 3), ("--exec", 3))
    if any(abbreviates(flag, name, least) for flag in long_flags(args) for name, least in packs):
        found.append(PACK_REFUSAL)
    beside = known(where) or dry_run_sandbox(where) is not None
    if any(name not in remote_names(where) for name in gate_options.repositories(word, args, beside)):
        found.append(REMOTE_REFUSAL)
    return found


def git_attacks(word, options, args, where):
    """Return the refusals for a git command that can run a program or write a file whatever repo it is in."""
    found = []
    if any(token.startswith("-C") for token in options) and built_at_run_time(options, args, word):
        found.append(BUILT_REFUSAL)
    if word in OUTPUT_WORDS and outside_paths(args, where) or two_paths_outside_a_repo(word, args, where):
        found.append(OUTSIDE_REFUSAL)
    if injects_config(options):
        found.append(CONFIG_OPTION_REFUSAL)
    found += new_repo_refusals(word, options, args)
    if moves_repo(options):
        found.append(REPO_OPTION_REFUSAL)
    if in_git_dir(options, where):
        found.append(GIT_DIR_REFUSAL)
    if word in NETWORK_WORDS:
        found += network_attacks(word, args, where)
    if word == "commit" and outside_repo(file_options(args), where):
        found.append(FILE_REFUSAL)
    if word in OUTPUT_WORDS:
        flags = long_flags(args)
        if any(abbreviates(flag, "--output", 6) for flag in flags):
            found.append(OUTPUT_REFUSAL)
        if any(abbreviates(flag, "--ext-diff", 5) or flag == "--no-index" for flag in flags):
            found.append(EXTERNAL_REFUSAL)
    return found


@functools.lru_cache(maxsize=None)
def known(folder):
    """Say whether the loop knows this folder as a production repo: a specs repo is named for it.

    What the specs repo holds does not matter: a project folder the loop cannot read keeps the repo known, so
    every rule that needs it refuses rather than falls silent. So does a repo git cannot answer for (stuck_repo).
    """
    try:
        return loop_paths.configured(folder) or gate_trust.saved_link(folder) or bool(stuck_repo(folder))
    except (OSError, subprocess.SubprocessError):
        return bool(stuck_repo(folder))


def stuck_repo(folder):
    """Return why git cannot answer for the repo a folder is in, naming the reason and the way out; '' when it can.

    The repo is the nearest .git entry from the folder up, as git finds it (GIT_DIR names it when set). Git refusing
    to read it makes known() true: the folder is judged as a loop repo, and a git or gh command there is refused.
    """
    top = os.path.realpath(folder)
    while not os.path.lexists(os.path.join(top, ".git")) and top != os.path.dirname(top):
        top = os.path.dirname(top)
    dot_git = os.path.join(top, ".git")
    if not os.path.lexists(dot_git):
        if not os.environ.get("GIT_DIR"):
            return ""
        top = os.path.realpath(folder)
    dot_git = os.environ.get("GIT_DIR") or dot_git
    try:
        code, _, error = loop_paths.run_git(top, "rev-parse", "--git-dir")
    except (OSError, subprocess.SubprocessError) as failure:
        code, error = 1, f"git cannot be run ({type(failure).__name__}: {failure})"
    if code == 0:
        return ""

    def shown(value):
        """Return a value as one visible line: every control and format character (bidi marks, soft hyphen, tags)
        and the line and paragraph separators written as escapes."""
        def escape(char):
            code = ord(char)
            if unicodedata.category(char) not in ("Cc", "Cf", "Zl", "Zp"):
                return char
            return "\\x%02x" % code if code < 256 else "\\u%04x" % code if code < 0x10000 else "\\U%08x" % code

        return "".join(escape(char) for char in str(value))

    def arg(path):
        """Return a folder as a shell word for a printed command; the folder shown above when it needed escaping."""
        return "the folder shown above" if shown(path) != path else shlex.quote(path)

    line = shown((error.splitlines() or ["git failed"])[0])
    pointed = None
    if os.path.isfile(dot_git):  # as on the base, a .git file that cannot be read is not caught: the gate fails shut
        with open(dot_git, encoding="utf-8", errors="replace") as handle:
            pointed = handle.read(4096).strip().partition("gitdir:")[2].strip() or None
    try:  # these looks only pick the words: an entry that cannot be read falls back to the generic text, as on base
        loops = os.path.islink(dot_git) and not os.path.exists(dot_git)
        empty = os.path.isdir(dot_git) and not os.listdir(dot_git)
        head_is_folder = os.path.isdir(os.path.join(dot_git, "HEAD"))
    except OSError:
        loops = empty = head_is_folder = False
    try:
        leads_to = os.readlink(dot_git) if loops else ""
    except OSError:
        leads_to = ""
    named_top, named_git = shown(top), shown(dot_git)
    if "dubious ownership" in error:
        why = (f"git refuses {named_top}, which another user owns (dubious ownership); a person who trusts that "
               f"folder has to run git config --global --add safe.directory {arg(top)} ({line})")
    elif pointed and not os.path.exists(os.path.join(top, pointed)):
        missing = os.path.normpath(os.path.join(top, pointed))
        where = shown(missing)
        worktrees, modules = (os.sep + os.path.join(".git", name) + os.sep for name in ("worktrees", "modules"))
        if worktrees in missing + os.sep:
            main = missing.partition(worktrees)[0]
            fix = (f"a person has to run git worktree repair {arg(top)} from the repo this worktree belongs to (it "
                   f"was at {shown(main)}); if repair says it cannot find the repository, or that repo no longer "
                   f"exists, delete the file {named_git} instead: the folder keeps its files without history")
        elif modules in missing + os.sep:
            fix = (f"a person has to put {where} back; if it is lost, move this folder's files aside, run git "
                   "submodule update --init from the repo that directly contains this folder, and move the files "
                   "back (commits of this submodule that were never pushed are lost)")
        else:
            fix = f"a person has to restore that folder or delete the file {named_git}"
        why = f"{named_git} points to {where}, which does not exist ({line}); {fix}"
    elif os.environ.get("GIT_DIR"):
        why = (f"the GIT_DIR environment variable names {shown(dot_git)}, which git cannot read ({line}); a person "
               "has to unset GIT_DIR or set it to the .git folder of a repo")
    elif loops:
        why = (f"{named_git} is a link to {shown(leads_to)}, which leads nowhere or back to itself ({line}); a person "
               "has to delete that link and restore the repo there")
    elif empty:
        why = (f"{named_git} is an empty folder ({line}); a person has to delete it, then run "
               f"git -C {arg(top)} init -b <branch>, git -C {arg(top)} remote add origin <url>, "
               f"git -C {arg(top)} fetch origin, git -C {arg(top)} reset origin/<branch> (it keeps "
               f"every file as it is) and git -C {arg(top)} status to review, or "
               "clone the repo elsewhere and move the work in")
    elif head_is_folder:
        why = (f"{shown(os.path.join(dot_git, 'HEAD'))} is a folder where git needs a file ({line}); a person has "
               "to delete that folder and write the branch it names in a file of that name (ref: refs/heads/<branch>)")
    elif re.search(r"config", line):
        file = re.search(r"in file (\S+)|access '([^']+)'", error)
        named = shown(os.path.join(top, ''.join(file.groups(''))) if file else dot_git)
        why = (f"git cannot read the config file {named} ({line}); a person has to repair it: fix or remove the line "
               "git names")
    else:
        why = f"git cannot read the repo at {named_git} ({line}); a person has to repair it or clone the repo again"
    return why


def stuck_refusal(why):
    """Return the refusal for a git or gh command in a folder whose repo git cannot read (stuck_repo)."""
    return (f"cannot check: {why}. Until then git and gh commands here are refused (the loop cannot tell which rules "
            "apply); everything else is judged as in a loop repo with an active project.")


def stuck_note(folders, reason):
    """Return a line naming the unreadable repo as why a folder is judged as a loop repo, to end a refusal of a
    command that is no git or gh command; '' when no folder is stuck or the refusal already names it."""
    try:
        why = next((stuck_repo(folder) for folder in folders if stuck_repo(folder)), "")
    except Exception:  # noqa: BLE001 - the note is extra: the refusal stands when git or the clock fails here
        return ""
    return "" if not why or "cannot check:" in reason else (
        "\n- this folder is judged as a loop repo with an active project because git cannot read this repository: "
        f"{why}.")


def judges(folder):
    """Say whether the gate refuses what it cannot read here: an item session, a known repo or a dry run."""
    return gate_unread.item_session() or known(folder) or dry_run_sandbox(folder) is not None


def judges_config(folder, rule=None):
    """Say whether a config rule or a git -c setting is judged in this folder: any folder in an item session, else
    where the rule's own test holds (a known repo by default). The one switch every config rule goes through."""
    return gate_unread.item_session() or (rule or known)(folder)


def item_branch_known(folder):
    """Say whether a folder is a known repo on a branch item sessions work on (loop, project, detached HEAD)."""
    return gate_trust.item_branch(folder) and known(folder)


def refusable(folder):
    """Say whether the loop would judge a commit here: a known production repo, on a loop branch."""
    return loop_branch(folder) is not None and known(folder)


def nearest_folder(folder, token):
    """Return the folder that exists nearest to a path an argument names, from the folder a command runs in."""
    path = os.path.realpath(os.path.join(folder, token))
    parts = path.split(os.sep)
    if ".git" in parts:
        path = os.sep.join(parts[:parts.index(".git")]) or os.sep
    while path and not os.path.isdir(path) and path != os.path.dirname(path):
        path = os.path.dirname(path)
    return path


def hooks_folders(repo):
    """Return the folders git looks for hooks in for a repo: its own, and core.hooksPath when that is set."""
    found = []
    own = (git(repo, "rev-parse", "--git-path", "hooks", check=False) or "").strip()
    configured = (git(repo, "config", "--get", "core.hooksPath", check=False) or "").strip()
    top = (git(repo, "rev-parse", "--show-toplevel", check=False) or "").strip()
    for path, base in ((own, repo), (os.path.expanduser(configured), top or repo)):
        if path:
            found.append(os.path.realpath(os.path.join(base, path)))
    return found


def alias_of(folder, options, word, defined=None):
    """Return what the git alias for a subcommand says: -c alias.NAME=..., one defined earlier, or the repo's config."""
    wanted = word.lower()
    for flag, setting in option_pairs(options):
        key, _, value = setting.partition("=")
        if flag == "-c" and key.lower() == f"alias.{wanted}":
            return value
    if word in builtins() or not re.fullmatch(r"[\w.-]+", word):
        return None
    if defined and wanted in defined:
        return defined[wanted]
    value = git(folder, "config", "--get", f"alias.{word}", check=False)
    return value.strip() if value and value.strip() else None


def script_of(tokens):
    """Return (kind, word) when a command runs a shell script: a shell's file, source, or a path; stdin has no word."""
    program, rest = program_name(tokens[0]), tokens[1:]
    if program in SHELLS:
        index, command, stdin = shell_arguments(rest)
        if any(token in ("--version", "--help") for token in rest[:index]) or command:
            return None
        if stdin or index >= len(rest) or rest[index] == "/dev/stdin":
            return ("stdin", None)
        return ("shell", rest[index])
    if tokens[0] in ("source", ".") and rest:
        return ("stdin", None) if rest[0] == "/dev/stdin" else ("shell", rest[0])
    return ("exec", tokens[0]) if "/" in tokens[0] or "\\" in tokens[0] else None


def mentioned(head, handle):
    """Say whether git or gh appears in what was read of a file, and in the rest of it up to a limit."""
    found, tail, size = bool(GITWORD.search(head.decode("utf-8", errors="replace"))), head[-16:], len(head)
    while not found and size < 256 * SCRIPT_LIMIT:
        chunk = handle.read(1 << 20)
        if not chunk:
            return False
        size += len(chunk)
        found = bool(GITWORD.search((tail + chunk).decode("utf-8", errors="replace")))
        tail = chunk[-16:]
    return found or size >= 256 * SCRIPT_LIMIT


def read_script(path, kind):
    """Return (state, text, mentions): ok with its text; unread (too big, outside its folder, or not readable) with
    whether it names git; missing; or none when it is not a shell script."""
    try:
        real, folder = os.path.realpath(path), os.path.realpath(os.path.dirname(path) or ".")
        with open(real, "rb") as handle:
            head = handle.read(SCRIPT_LIMIT + 1)
            if kind == "exec":
                first = head.split(b"\n", 1)[0]
                if not (SHELL_SHEBANG.search(first) if first.startswith(b"#!") else path.endswith(".sh")):
                    return "none", "", False
            if b"\0" in head:
                return "none", "", False
            if real.startswith(folder + os.sep) and len(head) <= SCRIPT_LIMIT:
                text = head.decode("utf-8", errors="replace")
                return "ok", text, bool(GITWORD.search(text))
            return "unread", "", mentioned(head, handle)
    except (FileNotFoundError, NotADirectoryError, IsADirectoryError):
        return "missing", "", False
    except OSError:
        return "unread", "", False


def operands(args, short_values="", long_values=()):
    """Return the words of a git command's arguments that are not options or an option's value; after -- all are."""
    found, index = [], 0
    while index < len(args):
        token = args[index]
        index += 1
        if token == "--":
            return found + args[index:]
        if token.startswith("--"):
            index += 1 if token in long_values else 0
        elif token.startswith("-") and len(token) > 1:
            for position, letter in enumerate(token[1:], 1):
                if letter in short_values:
                    index += 1 if position == len(token) - 1 else 0
                    break
        else:
            found.append(token)
    return found


def amends(args):
    """Say whether git commit's arguments ask for --amend (or a prefix git takes for it), read up to --."""
    index = 0
    while index < len(args):
        token = args[index]
        index += 1
        if token == "--":
            return False
        if token.startswith("--"):
            flag = token.partition("=")[0]
            if len(flag) >= 4 and "--amend".startswith(flag):
                return True
            index += 1 if token in COMMIT_LONG_VALUES else 0
        elif token.startswith("-") and len(token) > 1:
            letters = token[1:]
            taken = next((at for at, letter in enumerate(letters) if letter in COMMIT_VALUES), None)
            index += 1 if taken is not None and taken == len(letters) - 1 else 0
    return False


NONBLOCK = os.O_NONBLOCK if os.name != "nt" else 0  # reading a message file must never wait
MESSAGE_BYTES = 65536  # of a commit message file read for its subject
HEREDOC_OPERATOR = re.compile(r"(?<!<)<<-?\s*(['\"]?)(\w+)\1")
CAT_HEREDOC = re.compile(r"\$\(\s*cat\s*<<-?\s*(['\"]?)(\w+)\1")


def heredoc_subject(source, delimiter=None):
    """Return the first line of the body of the heredoc on the git commit line of a command text, else None."""
    lines = source.split("\n")
    for at, line in enumerate(lines):
        operator = HEREDOC_OPERATOR.search(line) if "commit" in line else None
        if operator and delimiter in (None, operator.group(2)):
            for body in lines[at + 1:]:
                if body.strip() == operator.group(2):
                    return None
                if body.strip():
                    return body.strip()
    return None


def commit_subject(args, source, folder):
    """Return the subject (first line) of the message the arguments of git commit give, or None when it is not readable.

    It is read from the first -m, a -F file (up to MESSAGE_BYTES, from folder), a heredoc fed to -F -, or the heredoc
    of a $(cat <<EOF) message. None when git takes the message from an editor, another commit (-C, -c, --fixup), a
    pipe, a variable or a command, a file the same command writes, or a file that is not there.
    """
    index, kind, value = 0, None, None
    while index < len(args) and kind is None:
        token = args[index]
        index += 1
        if token == "--":
            break
        if token.startswith("--"):
            flag, equals, rest = token.partition("=")
            if flag in ("--message", "--file"):
                kind = "m" if flag == "--message" else "F"
                value = rest if equals else args[index] if index < len(args) else None
            elif flag in ("--reuse-message", "--reedit-message", "--fixup", "--squash"):
                return None
            else:
                index += 1 if not equals and flag in COMMIT_LONG_VALUES else 0
        elif token.startswith("-") and len(token) > 1:
            letters = token[1:]
            taken = next((at for at, letter in enumerate(letters) if letter in COMMIT_VALUES), None)
            letter = letters[taken] if taken is not None else ""
            if letter in ("c", "C"):
                return None
            if letter in ("m", "F"):
                kind, value = letter, letters[taken + 1:] or (args[index] if index < len(args) else None)
            elif letter:  # -t takes a value this reader does not use
                index += 1 if taken == len(letters) - 1 else 0
    if value is None or kind is None:
        return None
    if kind == "F" and value == "-":
        text = heredoc_subject(source)
    elif kind == "F":
        if source.count(value) > 1:  # the same command may write the file
            return None
        path = os.path.join(folder, os.path.expanduser(value))
        try:  # a regular file only: a pipe, a device or a socket would block the read
            if not stat.S_ISREG(os.stat(path).st_mode):
                return None
            descriptor = os.open(path, os.O_RDONLY | NONBLOCK)
            with os.fdopen(descriptor, "rb") as handle:
                text = handle.read(MESSAGE_BYTES).decode("utf-8", "replace").strip().partition("\n")[0].strip()
        except OSError:
            return None
    else:
        cat = CAT_HEREDOC.match(value)
        text = heredoc_subject(source, cat.group(2)) if cat else value.strip().partition("\n")[0].strip()
    return None if text is None or "$" in text or "`" in text else text


def moves_head(args, where):
    """Say whether git reset's arguments move HEAD: no path is named and the target is a commit other than HEAD.

    A target the gate cannot resolve is read as git reads it: a path, so HEAD stays.
    """
    if "--" in args or any(token.startswith("--pathspec-from-file") for token in args):
        return False
    named = [token for token in args if not token.startswith("-")]
    if len(named) != 1:  # none: HEAD itself; two or more: a commit and paths
        return False
    if EXPANSION.search(named[0]) or UNREAD_REF.search(named[0]):
        return True
    target = (git(where, "rev-parse", "--verify", "--quiet", f"{named[0]}^{{commit}}", check=False) or "").strip()
    head = (git(where, "rev-parse", "--verify", "--quiet", "HEAD", check=False) or "").strip()
    return bool(target) and target != head


def short_flags(args):
    """Return the letters of the short options in the arguments, each bundle read up to a letter with a value."""
    found = set()
    for token in args:
        if token == "--":
            break
        if token.startswith("-") and not token.startswith("--"):
            for letter in token[1:]:
                found.add(letter)
                if letter in COMMIT_VALUES:
                    break
    return found


def written_paths(program, args):
    """Return the paths a command writes or removes: for cp, ln and install the destination, else every path named."""
    if program == "redirect":
        return list(args)
    if program in ("sed", "perl", "ruby"):
        return [token for token in args if not token.startswith("-")] if edits_in_place(program, args) else []
    if program == "dd":
        return [token[3:] for token in args if token.startswith("of=")]
    if program == "rsync":
        return operands(args)[-1:]
    if program in ("rm", "mv", "chmod"):
        return [token for token in args if token[:1] != "-" and not (program == "chmod" and MODE_WORD.fullmatch(token))]
    if program in ("touch", "mkdir", "mkfifo", "mknod"):
        return [token for token in args if token[:1] != "-"]
    shorts, longs = WRITE_VALUES[program]
    given = operands(args, shorts, longs)
    if program in ("tee", "truncate"):
        return given
    for index, token in enumerate(args):
        if token in ("-t", "--target-directory") and index + 1 < len(args):
            return [args[index + 1]]
        if token.startswith("--target-directory="):
            return [token.split("=", 1)[1]]
        if token.startswith("-t") and not token.startswith("--") and len(token) > 2:
            return [token[2:]]
    if program == "ln" and len(given) == 1:
        return [re.split(r"[/\\]", given[0])[-1]]
    return given[-1:]


def directory_sources(program, args, folder):
    """Return the folders a recursive cp or rsync copies from, so a copy into the git folder can be judged."""
    recursive = short_flags(args) & set("rRa") or {"--recursive", "--archive"} & set(args)
    if program not in ("cp", "rsync") or not recursive:
        return []
    given = operands(args, *WRITE_VALUES["cp"]) if program == "cp" else operands(args)
    flags = ("--target-directory", "--target-directory=", "-t")
    targeted = program == "cp" and any(token.startswith(flags) for token in args)
    sources = given if targeted else given[:-1]
    paths = (os.path.realpath(os.path.join(folder, os.path.expanduser(token))) for token in sources)
    return [path for path in paths if os.path.isdir(path)]


def copy_sources(program, args, folder):
    """Return the real paths a cp, rsync or install copies from (all but the destination, or all with a -t folder)."""
    given = operands(args, *WRITE_VALUES[program]) if program in WRITE_VALUES else operands(args)
    flags = ("--target-directory", "--target-directory=", "-t")
    sources = given if any(token.startswith(flags) for token in args) else given[:-1]
    return [os.path.realpath(os.path.join(folder, os.path.expanduser(token))) for token in sources]


def sweep(args, where):
    """Return the untracked secret-named files a git add would stage: those -A or --all, a folder or a glob picks up."""
    read = gate_gitargs.read("add", args)
    specs = read.operands + read.paths
    everything = gate_gitargs.given("add", args, "all")
    if gate_gitargs.given("add", args, "update") and not everything:
        return []
    listed = []
    if specs:
        listed = names(git(where, "ls-files", "--others", "--exclude-standard", "-z", "--", *specs, check=False))
        listed += [spec for spec in specs if not spec.startswith(":")]
    elif everything:
        listed = names(git(loop_paths.production_root(where) or where, "ls-files", "--others", "--exclude-standard",
                           "-z", check=False))
    return secret_paths(listed)


def default_names(repo):
    """Return the names the default branch goes by: main, master, the settings' Default branch, origin's HEAD."""
    names = {"main", "master"}
    try:
        found = re.search(r"Default branch:\s*\[?([\w./-]+)", read(specs_paths(repo)["settings"]) or "")
        names |= {found.group(1)} if found else set()
    except CannotCheck:
        pass
    head = (git(repo, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD", check=False) or "").strip()
    return names | ({head.split("/", 1)[-1]} if head else set())


def outside_run(path, specs, project, run):
    """Return why staging or committing a path in the specs repo is refused during a run: not the run's own folder."""
    relative = gate_trust.relative(path, specs).replace(os.sep, "/")
    if os.path.basename(path) in SPECS_FILES and os.path.dirname(path) == project:
        return [f"specs repo: {relative} is not changed during a run; a project's settings and claim stay as they are."]
    if ".run" in relative.split("/"):
        return [f"specs repo: {relative} is a working file; .run/ is never committed to the specs repo."]
    if path != run and not path.startswith(run + os.sep):
        folder = gate_trust.relative(run, specs).replace(os.sep, "/")
        return [f"specs repo: {relative} is outside this run's folder {folder}/; stage and commit only that folder."]
    return []


def state_file(path, project, name=None):
    """Say whether a path is one of the loop's own state files of a project: the status, approval and tests lock files
    of its project/ folder, or the item.json, tests-lock.json and .run/run-log.jsonl of one of its spec folders (names
    compare casefolded)."""
    name = (name or os.path.basename(path)).casefold()
    folder = os.path.dirname(path)
    if gate_layout2.state_file(path, project, name):
        return True
    if name in STATE_FILES and folder.casefold() == os.path.join(project, "project").casefold():
        return True
    if name in SPEC_STATE_FILES:
        return os.path.dirname(folder) == project and os.path.basename(folder).casefold() != "project"
    spec = os.path.dirname(folder)
    return (name == "run-log.jsonl" and os.path.basename(folder).casefold() == ".run"
            and os.path.dirname(spec) == project)


def specs_projects(path):
    """Return the project folder a path is in when it lies inside a specs repo the person's settings name."""
    try:
        saved = loop_paths.load()
        named = [entry.get("specs") for entry in saved["projects"].values()] + [saved.get("default")]
    except loop_paths.NotSet:
        named = []
    found = []
    for top in {os.path.realpath(os.path.expanduser(str(value)))
                for value in (os.environ.get(loop_paths.ENV_SPECS), *named) if value}:
        relative = gate_trust.relative(path, top)
        if not relative.startswith("..") and os.sep in relative:
            found.append(os.path.join(top, relative.split(os.sep)[0]))
    return found


def number_in_use(path, projects):
    """Return the refusal for a write that makes a second spec folder with a number another folder of a project has."""
    for project in projects:
        relative = gate_trust.relative(path, project)
        first = relative.split(os.sep)[0]
        number = loop_paths.SPEC_FOLDER.match(first)
        if relative.startswith("..") or not number or os.path.isdir(os.path.join(project, first)):
            continue
        held = [name for found, name in loop_paths.numbered(project) if found == int(number.group(1))]
        if held:
            return [f"specs repo: {first} is a new spec folder, but {int(number.group(1)):03d} is already the number "
                    f"of {held[0]}: one number, one folder. Use the next spec number."]
    return []


def name_in_use(path, projects):
    """Return the refusal for a write that makes a second folder with a name another folder of a project has: a
    layout-1 spec number (number_in_use) or a layout-2 feature or split name, one folder for each, over every split."""
    found = number_in_use(path, projects)
    for project in dict.fromkeys(projects):
        found += gate_layout2.name_in_use(path, project)
    return found


def plain_name(token):
    """Return a path argument without a Windows device prefix (either slash form) and without trailing separators,
    dots and spaces."""
    if "\0" in token:
        raise ValueError("a path with a NUL byte")
    text = gate_trust.local_path(token, WINDOWS or os.path.sep == "\\")
    head, tail = os.path.split(text.rstrip("/\\") or text)
    stripped = tail.rstrip(" .")
    return os.path.join(head, stripped) if stripped and tail not in (".", "..") else text


def feeds_writer(command):
    """Say whether a command pipes words into xargs or parallel running a program that does not only read them, so
    the words of every piece count as that program's (find P | xargs rm)."""
    for tokens, _, _ in programs_flat(command):
        if program_name(tokens[0]) in ("xargs", "parallel"):
            run = carried(tokens)
            name = program_name(run[0][0]) if run and run[0] else "echo"
            if not gate_trust.reads_only(name, run[0][1:] if run else []):
                return True
    return False


def programs_flat(command):
    """Return each simple command's words as the splitter reads them, launchers not followed (for feeds_writer)."""
    found = []
    for depth, text, _ in simple_commands(without_heredocs(gate_lines.joined(command))):
        if depth in (1, -1):
            continue
        tokens = words(text)
        found += [(unwrapped(tokens), None, text)] if tokens and unwrapped(tokens) else []
    return found


DRY_RUN_RECORD = "dry-run-sandboxes.json"  # dry_run.SANDBOXES: the private record `start` keeps in the loop's home


def recorded_sandboxes():
    """Return the sandboxes dry_run.py start made, from its private record in the loop's home ({} when there is
    none or it cannot be read). The record is where the driver says what a sandbox is: a session cannot write the
    home, as it can the engineeringloop.* settings of a repo's own config, which therefore decide nothing here."""
    def read():
        """Return the real paths the record names."""
        try:
            with open(os.path.join(loop_paths.home(), DRY_RUN_RECORD), encoding="utf-8") as handle:
                found = json.load(handle)
        except (OSError, ValueError, loop_paths.NotSet):
            return []
        return [os.path.realpath(name) for name in found if isinstance(name, str) and name] \
            if isinstance(found, dict) else []
    cache = loop_paths.GIT_CACHE
    if cache is None:
        return read()
    return cache.setdefault(("dry-run record", loop_paths.home()), read())


def dry_run_sandbox(folder):
    """Return the sandbox folder when the folder is in one dry_run.py start made (its private record in the loop's
    home), else None. The repo's own engineeringloop.dryrun and .sandbox settings are not read: a session can write
    them, and a planted `sandbox=/` would widen what a dry run's push may reach."""
    real = os.path.realpath(folder)
    return next((place for place in recorded_sandboxes() if place != os.sep
                 and (real == place or real.startswith(place + os.sep))), None)


def inside(sandbox, url):
    """Say whether a remote's address is a folder on this machine inside the sandbox."""
    if re.match(r"^[\w+.-]+://", url) and not url.startswith("file://"):
        return False
    if re.match(r"^[^/\\]+@[^/]+:", url) or re.match(r"^[\w.-]+:[^/\\]", url):
        return False
    path = os.path.realpath(url[len("file://"):] if url.startswith("file://") else url)
    return (path + os.sep).startswith(os.path.realpath(sandbox) + os.sep)


def gitfile_dir(folder):
    """Return the git folder a gitfile (a file named .git holding `gitdir: <path>`) at or above a folder names, read as
    git reads it and without running git; None when the nearest .git is a folder, or there is none."""
    top = os.path.realpath(folder)
    for _ in range(64):
        entry = os.path.join(top, ".git")
        if os.path.isfile(entry):
            try:
                with open(entry, encoding="utf-8", errors="replace") as handle:
                    first = handle.readline(4096)
            except OSError:
                return None
            named = first[len("gitdir:"):].strip() if first.startswith("gitdir:") else ""
            return os.path.realpath(os.path.join(top, os.path.expanduser(named))) if named else None
        if os.path.lexists(entry) or os.path.dirname(top) == top:
            return None
        top = os.path.dirname(top)
    return None


def work_roots(folder):
    """Return the real tops of the repo a folder is in and, for a linked worktree, of the repo it belongs to, read from
    the file system as git finds them (a .git folder, or a gitfile and the commondir of the folder it names); no git
    runs, so the gate's count of git calls is not spent."""
    top = os.path.realpath(folder)
    for _ in range(64):
        entry = os.path.join(top, ".git")
        if os.path.isdir(entry):
            return [top]
        if os.path.isfile(entry):
            roots, named = [top], gitfile_dir(top)
            try:
                with open(os.path.join(named or "", "commondir"), encoding="utf-8") as handle:
                    common = os.path.realpath(os.path.join(named, handle.readline().strip()))
            except OSError:
                return roots
            return roots + ([os.path.dirname(common)] if os.path.basename(common) == ".git" else [])
        if os.path.dirname(top) == top:
            return []
        top = os.path.dirname(top)
    return []


def local_remotes(repo):
    """Return the real paths of the folders on this machine that a repo's remotes (url and pushurl) name: a path or
    a file:// address, a relative one read from the repo. The repo's own config file is read as text (no git runs; an
    include, and a url that git rewrites with url.*.insteadOf, are read as written or not at all)."""
    main = (work_roots(repo) or [repo])[-1]  # a linked worktree has the config of the repo it belongs to
    config = os.path.join(main, ".git", "config")
    found, section = [], ""
    try:
        with open(config, encoding="utf-8", errors="replace") as handle:
            lines = handle.read().splitlines()
    except OSError:
        return []
    pairs = []
    for line in lines:
        text = line.strip()
        if text.startswith("["):
            section = text.lower()
            if section.startswith(("[include]", "[includeif ")):  # a remote may be defined in the file it names
                listed = git(main, "config", "--get-regexp", r"^remote\..*\.(push)?url$", check=False)
                if listed is None and git(main, "config", "--list", check=False) is None:
                    raise CannotCheck(f"git config could not be read in {main}, whose config includes other files, "
                                      "so the remotes it names are not known")
                pairs = [(row.partition(" ")[0].rpartition(".")[2], row.partition(" ")[2]) for row in
                         (listed or "").splitlines()]
                break
            continue
        key, _, url = text.partition("=")
        if section.startswith("[remote ") and key.strip().lower() in ("url", "pushurl") and url.strip():
            pairs.append((key.strip().lower(), url.strip().strip('"')))
    for key, url in pairs:
        if not url:
            continue
        if re.match(r"^[\w+.-]+://", url) and not url.startswith("file://") or re.match(
                r"^[^/\\]+@[^/]+:|^[\w.-]+:[^/\\]", url):
            continue
        found.append(os.path.realpath(os.path.join(repo, url[len("file://"):] if url.startswith("file://") else url)))
    return [path for path in dict.fromkeys(found) if path != os.sep]


def pushed_to(folder, args, options=()):
    """Return the addresses a git push would send to, as git resolves them under the command's own -c options."""
    given = [word for flag, value in option_pairs(options) if flag == "-c" for word in ("-c", value)]
    addresses = []
    for name in gate_options.repositories("push", args) or ["origin"]:
        found = git(folder, *given, "remote", "get-url", "--push", "--all", name, check=False) or ""
        addresses += [line.strip() for line in found.splitlines() if line.strip()] or [name]
    return list(dict.fromkeys(addresses))


def named_elsewhere(repo, branches):
    """Return the loop branch a pull request command names when the repo is not on it, else None."""
    current = head_branch(repo)
    return next((name for name in branches if name != current), None)


def watching(repo):
    """Say whether the loop knows this folder, on any branch or a detached HEAD, or holds it in a dry run."""
    return known(repo) or dry_run_sandbox(repo) is not None


def watching_command(command, repo):
    """Say whether any folder a command acts in is one the loop judges or a dry run holds; true when time runs out, or
    when the command is too deep to split: one it cannot read."""
    try:
        return any(watching(folder) for _, folder, _ in programs(command, repo))
    except (OutOfTime, RecursionError):
        return True
    except Exception:  # noqa: BLE001 - a command the gate cannot split is not a reason to refuse it
        return False


def command_folders(command, repo):
    """Return the folder a command starts in and each folder it acts in."""
    try:
        return [repo, *(folder for _, folder, _ in programs(command, repo))]
    except Exception:  # noqa: BLE001 - a command the gate cannot split acts in the folder it starts in
        return [repo]
