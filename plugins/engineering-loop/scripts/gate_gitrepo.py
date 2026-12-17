"""Find which repository and folder a git command acts on, for the loop gate."""
import gate_lines
import gate_options
import gate_trust
import gate_unread
import os
import re
from gate_base import CannotCheck, OutOfTime, WINDOWS, git, head_branch, loop_branch, read, specs_paths
from gate_shell import (
    carried, option_pairs, program_name, programs, simple_commands, unwrapped, without_heredocs, words,
)
from gate_gitconfig import builtins
from gate_gitrepo_known import (  # noqa: F401
    DRY_RUN_RECORD, dry_run_sandbox, folder_projects, folder_record_error, folder_root, inside, known,
    recorded_sandboxes, stuck_refusal, stuck_repo,
)
from gate_gitrepo_attacks import (  # noqa: F401
    BUILT_REFUSAL, CONFIG_OPTION_REFUSAL, EXTERNAL_REFUSAL, FILE_REFUSAL, GIT_DIR_REFUSAL, OUTPUT_REFUSAL,
    OUTPUT_WORDS, OUTSIDE_REFUSAL, PACK_REFUSAL, REMOTE_REFUSAL, REPO_OPTION_REFUSAL, SUBSTITUTION, built_at_run_time,
    file_options, git_attacks, in_git_dir, moves_repo, network_attacks, outside_paths, outside_repo, path_arguments,
    remote_names, two_paths_outside_a_repo, work_tree_top,
)
from gate_gitrepo_scripts import SCRIPT_LIMIT, SHELL_SHEBANG, mentioned, read_script, script_of  # noqa: F401
from gate_gitrepo_commits import (  # noqa: F401
    CAT_HEREDOC, HEREDOC_OPERATOR, MESSAGE_BYTES, NONBLOCK, amends, commit_subject, heredoc_subject, moves_head,
    index_only, operands, short_flags,
)
from gate_gitrepo_paths import MODE_WORD, directory_sources, sweep, written_paths  # noqa: F401
from gate_gitrepo_specs import name_in_use, number_in_use, outside_run, specs_projects, state_file  # noqa: F401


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




def plain_name(token):
    """Return a path argument without a Windows device prefix (either slash form) and without trailing separators,
    dots and spaces."""
    if "\0" in token:
        raise ValueError("a path with a NUL byte")
    text = gate_trust.local_path(token, WINDOWS or os.path.sep == "\\")
    head, tail = os.path.split(text.rstrip("/\\") or text)
    stripped = tail.rstrip(" .")
    if not stripped or tail in (".", ".."):
        return text
    joined = os.path.join(head, stripped)
    base = text.rstrip("/\\") or text
    return base if joined.replace("\\", "/") == base.replace("\\", "/") else joined  # keep the given slashes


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
    """Say whether the loop knows this folder, on any branch or a detached HEAD, holds it in a dry run, or records it
    as a folder-mode project."""
    return known(repo) or dry_run_sandbox(repo) is not None or folder_root(repo) is not None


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
