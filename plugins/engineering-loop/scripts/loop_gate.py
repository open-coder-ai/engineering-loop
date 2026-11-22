"""Refuse a commit, pull request or merge on a loop/ branch of a production repo that breaks one of the loop's rules."""
import argparse
import datetime
import json
import os
import re
import shlex
import subprocess
import sys

import check_tests_locked
import loop_paths
import verify_record

BRANCH = re.compile(r"^loop/(\d+)-")
TESTS_COMMIT = re.compile(r"^\[\d+\] T\d+ tests:")
LOOP_FILE = re.compile(r"^(\.engineering-loop\.md$|specs/\d+-[^/]+/(spec\.md|plan\.md|verify\.md|run-summary\.md|\.run/))")
LOOP_REF = re.compile(r"^(?:[\w.-]+:)?(loop/\d+-[\w.-]+)$")
MERGE_ENDPOINT = re.compile(r"pulls/\d+/merge\b")
WRAPPERS = ("sudo", "env", "command", "time", "exec", "nohup")
KEYWORDS = ("if", "then", "else", "elif", "do", "while", "until", "!", "{", "}")
SHELLS = ("bash", "sh", "zsh", "dash", "ksh")
REDIRECT = re.compile(r"&?(?:<<<|<<-?|>>|>\||<>|>|<)(?:&(\d+-?|-)?)?")
HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_]\w*)\1")
GIT_VALUE_FLAGS = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path")
GH_VALUE_FLAGS = ("-R", "--repo")
MERGE_VALUE_FLAGS = ("-b", "--body", "-F", "--body-file", "-t", "--subject", "-A", "--author-email",
                     "--match-head-commit", *GH_VALUE_FLAGS)


class CannotCheck(Exception):
    """The gate could not read what it needs, so it has no verdict."""


def git(repo, *args, check=True):
    """Return a git command's output, or None when it fails and check is off."""
    result = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True,
                            errors="surrogateescape", check=False, timeout=120)
    if result.returncode != 0:
        if check:
            raise CannotCheck(f"git {' '.join(args)}: {result.stderr.strip()}")
        return None
    return result.stdout


def names(output):
    """Return the paths in NUL-separated git output."""
    return [name for name in (output or "").split("\0") if name]


def loop_branch(repo):
    """Return the spec number when the repo is on a loop/[nnn]-[slug] branch, else None."""
    branch = git(repo, "symbolic-ref", "--quiet", "--short", "HEAD", check=False)
    found = BRANCH.match((branch or "").strip())
    return found.group(1) if found else None


def specs_paths(repo):
    """Return where this production repo's specs live, or stop the check when nobody has said."""
    try:
        return loop_paths.resolve(repo)
    except loop_paths.NotSet as error:
        raise CannotCheck(str(error)) from error


def read(path):
    """Return a file's text, or None when it is absent."""
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return None


def base_commit(repo, paths):
    """Return the commit where the branch left the default branch."""
    candidates = []
    found = re.search(r"Default branch:\s*\[?([\w./-]+)", read(paths["settings"]) or "")
    if found:
        candidates += [f"origin/{found.group(1)}", found.group(1)]
    remote_head = git(repo, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD", check=False)
    if remote_head:
        candidates.append(remote_head.strip())
    for ref in [*candidates, "origin/main", "main", "origin/master", "master"]:
        base = git(repo, "merge-base", "HEAD", ref, check=False)
        if base:
            return base.strip()
    raise CannotCheck(f"cannot find the default branch to compare with (set 'Default branch' in {paths['settings']})")


def tests_locks(repo, base):
    """Return {file: the last '[nnn] T[nn] tests:' commit on the branch that changed it}."""
    locks = {}
    log = git(repo, "log", "--reverse", "--format=%H%x09%s", f"{base}..HEAD")
    for line in log.splitlines():
        commit, _, subject = line.partition("\t")
        if TESTS_COMMIT.match(subject):
            changed = git(repo, "diff-tree", "--no-commit-id", "--name-only", "--no-renames", "-r", "-z", commit)
            locks.update({name: commit for name in names(changed)})
    return locks


def rule_lock_file(repo, folder, against_head):
    """Tests stay as they were locked: every file in the spec folder's tests lock still has its recorded content."""
    try:
        _, changed = check_tests_locked.lock_problems(repo, folder, "HEAD" if against_head else None)
    except SystemExit as error:
        raise CannotCheck(f"{check_tests_locked.lock_path(folder)} is not a tests lock written by 'lock'") from error
    return [
        f"tests locked: {name} {why}. Restore it; a locked test changes only through "
        "check_tests_locked.py lock with --reason and --approved-by, and then verification is run again."
        for name, why in sorted(changed.items())
    ]


def has_lock(folder):
    """Say whether the spec folder keeps a tests lock."""
    return folder is not None and os.path.exists(check_tests_locked.lock_path(folder))


def rule_tests_locked(repo, base, against_head):
    """Without a tests lock: a file from a tests commit must still match that commit."""
    findings = []
    for name, commit in sorted(tests_locks(repo, base).items()):
        revisions = [commit, "HEAD"] if against_head else [commit]
        if names(git(repo, "diff", "--name-only", "--no-renames", "-z", *revisions, "--", f":(literal){name}")):
            findings.append(
                f"tests locked: {name} differs from the tests commit {commit[:7]} that locked it. "
                "Restore it; a test changes only in a new '[nnn] T[nn] tests: ...' commit."
            )
    return findings


def rule_no_loop_files(changed):
    """Loop files never enter the production repo: specs, plans, settings and working files live in the specs repo."""
    found = sorted(name for name in changed if LOOP_FILE.match(name))
    if found:
        return [
            f"loop files: {', '.join(found)} must not be in the production repo. "
            "Move them to the specs repo (loop_paths.py show prints where)."
        ]
    return []


def rule_spec_first(folder, number, changed):
    """No code without a spec: the production repo changes only when spec.md and plan.md exist in the specs repo."""
    if not changed:
        return []
    missing = [name for name in ("spec.md", "plan.md") if folder is None or read(os.path.join(folder, name)) is None]
    if missing:
        where = folder or f"a {number}-[slug] folder in the specs repo"
        return [f"spec first: the production repo changed but {where} has no {' or '.join(missing)}. Write it first."]
    return []


def rule_verified(repo, folder, changed, merge):
    """Verified: verify.md is well formed, is about this commit, spec and tests, and to merge is all pass."""
    if not changed:
        return []
    if folder is None:
        return ["verified: the spec folder has no verify.md. Run the verify stage first."]
    try:
        return [f"verified: {finding}" for finding in verify_record.findings(folder, repo, merge, not merge)]
    except verify_record.CannotCheck as error:
        raise CannotCheck(str(error)) from error


def rule_pushed(repo, changed):
    """What is merged is what was checked: the branch has an upstream and it is at the same commit."""
    if not changed:
        return []
    upstream = git(repo, "rev-parse", "--verify", "--quiet", "@{u}", check=False)
    if not upstream:
        return ["remote: the branch has no upstream. Push the branch first; a pull request holds what is pushed."]
    if upstream.strip() != git(repo, "rev-parse", "HEAD").strip():
        return [
            "remote: local and remote differ. Push or pull so both are at the commit that was verified, "
            "then check again."
        ]
    return []


def default_remote_ref(repo, paths):
    """Return the default branch's remote-tracking ref, or None when the repo has not fetched one."""
    candidates = []
    found = re.search(r"Default branch:\s*\[?([\w./-]+)", read(paths["settings"]) or "")
    if found:
        candidates.append(f"origin/{found.group(1)}")
    remote_head = git(repo, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD", check=False)
    if remote_head:
        candidates.append(remote_head.strip())
    for ref in [*candidates, "origin/main", "origin/master"]:
        if git(repo, "rev-parse", "--verify", "--quiet", f"refs/remotes/{ref}", check=False):
            return ref
    return None


def rule_base(repo, paths, changed):
    """The branch holds the default branch as last fetched, so what was verified is what the merge produces."""
    if not changed:
        return []
    ref = default_remote_ref(repo, paths)
    if ref is None:
        return ["base: the default branch has no remote-tracking ref here. Fetch it, then check again."]
    if git(repo, "merge-base", "--is-ancestor", ref, "HEAD", check=False) is None:
        return [
            f"base: {ref} has moved past this branch. Bring the branch up to date with it (a merge commit), "
            "verify again, push, then check again."
        ]
    return []


def rule_specs_recorded(paths, folder):
    """The record is complete before merge: the spec folder, working files aside, is committed in the specs repo."""
    if folder is None:
        return []
    working = os.path.join(folder, ".run")
    pending = git(paths["specs"], "status", "--porcelain", "--", folder, f":(exclude){working}")
    if pending:
        return [f"specs repo: {folder} has changes that are not committed. Commit them in the specs repo."]
    return []


def mark_hook_seen(repo):
    """Note in the person's own folder that the gate ran as a hook for this production repo; never under .run/."""
    try:
        root = loop_paths.production_root(repo)
        if root is None or loop_branch(repo) is None:
            return
        path = os.path.join(loop_paths.home(), "hook-seen.json")
        try:
            seen = json.loads(read(path) or "{}")
            repos = dict(seen["repos"])
        except (ValueError, KeyError, TypeError):
            repos = {}
        try:
            calls = int(repos[root]["calls"])
        except (KeyError, ValueError, TypeError):
            calls = 0
        now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        repos[root] = {"seen": now, "calls": calls + 1}
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            json.dump({"repos": repos}, handle, indent=2, sort_keys=True)
            handle.write("\n")
    except OSError:
        return


def rule_lock_kept(folder, history=None, unreadable=True, repo=None):
    """A tests lock that was committed in the specs repo cannot be removed or emptied, or have a version unreadable."""
    if folder is None:
        return []
    try:
        dropped = check_tests_locked.dropped_from_lock(folder, history, unreadable, repo)
    except SystemExit as error:
        raise CannotCheck(f"{check_tests_locked.lock_path(folder)} is not a tests lock written by 'lock'") from error
    return [
        f"tests locked: {entry}. A committed tests lock is never removed, emptied or edited by hand; restore it "
        "from the specs repo, and change a locked test only through check_tests_locked.py lock."
        for entry in dropped
    ]


def check(repo, event, command="", tests_commit=False, asked=False):
    """Return the findings for an event; off a loop branch none, unless a pull request or merge check was asked for."""
    number = loop_branch(repo)
    if number is None:
        if asked and event != "commit":
            raise CannotCheck("not on a loop branch: nothing was checked")
        return []
    paths = specs_paths(repo)
    folder = loop_paths.spec_dir(paths, number)
    base = base_commit(repo, paths)
    if event == "commit":
        pending = names(git(repo, "diff", "--name-only", "--no-renames", "-z", "HEAD"))
        pending += names(git(repo, "ls-files", "--others", "--exclude-standard", "-z"))
        findings = rule_no_loop_files(pending) + rule_spec_first(folder, number, pending)
        findings += rule_lock_kept(folder, repo=repo)
        if has_lock(folder):
            findings += rule_lock_file(repo, folder, against_head=False)
        elif not (tests_commit or re.search(r"\[\d+\] T\d+ tests:", command)):
            findings += rule_tests_locked(repo, base, against_head=False)
        return findings
    changed = names(git(repo, "diff", "--name-only", "--no-renames", "-z", base, "HEAD"))
    findings = rule_lock_kept(folder, repo=repo)
    findings += rule_lock_file(repo, folder, True) if has_lock(folder) else rule_tests_locked(repo, base, True)
    findings += rule_no_loop_files(changed)
    findings += rule_spec_first(folder, number, changed)
    findings += rule_verified(repo, folder, changed, merge=event == "merge")
    findings += rule_pushed(repo, changed)
    if event == "merge":
        findings += rule_base(repo, paths, changed) + rule_specs_recorded(paths, folder)
    return findings


def deny(reason):
    """Print the refusal in the form Claude Code and Copilot read from a pre-tool hook."""
    decision = {"permissionDecision": "deny", "permissionDecisionReason": reason}
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", **decision}, **decision}))


def words(text):
    """Return a shell fragment split into words; whitespace-split when its quoting cannot be read."""
    try:
        return shlex.split(text)
    except ValueError:
        return text.split()


def redirect_end(command, index):
    """Return where the redirection that starts at index ends, its file or word included; a bare fd copy has none."""
    found = REDIRECT.match(command, index)
    end = found.end()
    if found.group(1):
        return end
    while end < len(command) and command[end] in " \t":
        end += 1
    if command[end:end + 1] == "(":
        return found.end()
    quote = None
    while end < len(command):
        char = command[end]
        if quote:
            quote = None if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char.isspace() or char in ";|&()<>":
            break
        end += 1
    return end


def simple_commands(command):
    """Return (depth change, text) pieces: the command cut at unquoted ; && || | & newlines and parentheses.

    Redirections (>file, 2>&1, &>file, |&) are left out: they are not the command's arguments.
    """
    pieces, text, quote, index = [], "", None, 0
    while index < len(command):
        char = command[index]
        if quote:
            if char == "\\" and quote == '"' and index + 1 < len(command):
                text += command[index:index + 2]
                index += 2
                continue
            if char == quote:
                quote = None
            text += char
        elif char in "'\"":
            quote = char
            text += char
        elif char == "\\" and index + 1 < len(command):
            text += command[index:index + 2]
            index += 1
        elif char in "<>" or char == "&" and command[index + 1:index + 2] == ">" and command[index - 1:index] != "&":
            text = re.sub(r"(?<!\S)\d+$", "", text)
            index = redirect_end(command, index)
            continue
        elif char == "&" and command[index - 1:index] == "|":
            pass
        elif char in ";|&\n()":
            pieces.append((0, text))
            if char in "()":
                pieces.append((1 if char == "(" else -1, ""))
            text = ""
        else:
            text += char
        index += 1
    pieces.append((0, text))
    return pieces


def without_heredocs(command):
    """Return the command with every heredoc body removed: those lines are data, not commands."""
    kept, waiting = [], []
    for line in command.split("\n"):
        if waiting:
            if line.strip() == waiting[0]:
                waiting.pop(0)
            continue
        kept.append(line)
        waiting = [found.group(2) for found in HEREDOC.finditer(line.replace("<<<", "   "))]
    return "\n".join(kept)


def unwrapped(tokens):
    """Return the words of a simple command without leading shell keywords, wrappers, their flags and assignments."""
    while tokens:
        if tokens[0] in KEYWORDS or re.match(r"^\w+=", tokens[0]):
            tokens = tokens[1:]
        elif tokens[0] in WRAPPERS:
            tokens = tokens[1:]
            while tokens and tokens[0].startswith("-"):
                tokens = tokens[1:]
        else:
            break
    return tokens


def inner_command(tokens):
    """Return the command text a shell -c or an eval runs, or None when the words are neither."""
    program, rest = os.path.basename(tokens[0]), tokens[1:]
    if program == "eval":
        return " ".join(rest)
    if program in SHELLS:
        for index, token in enumerate(rest[:-1]):
            if re.fullmatch(r"-[a-zA-Z]*c", token):
                return rest[index + 1]
    return None


def subcommand(tokens, value_flags):
    """Return (index of the first word that is not a flag or a flag's value, that word); (len, None) when none."""
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token in value_flags:
            index += 2
        elif token.startswith("-"):
            index += 1
        else:
            return index, token
    return len(tokens), None


def git_folder(cwd, tokens):
    """Return the folder a git command acts on: every -C in turn, then --work-tree or the folder of --git-dir."""
    folder, work_tree, git_dir, index = cwd, None, None, 0
    while index < len(tokens):
        token, value = tokens[index], tokens[index + 1] if index + 1 < len(tokens) else None
        for flag in ("--work-tree", "--git-dir"):
            if token.startswith(flag + "="):
                token, value = flag, token.split("=", 1)[1]
        if token == "-C" and value:
            folder = os.path.join(folder, value)
        elif token == "--work-tree" and value:
            work_tree = value
        elif token == "--git-dir" and value:
            git_dir = value.rstrip("/")
        index += 1
    if work_tree:
        return os.path.join(folder, work_tree)
    if git_dir:
        path = os.path.join(folder, git_dir)
        return os.path.dirname(path) if os.path.basename(path) == ".git" else path
    return folder


def moved_to(cwd, target):
    """Return the folder a cd or pushd leads to; the same folder when the target holds a variable that is not set."""
    path = os.path.expanduser(os.path.expandvars(target))
    return cwd if "$" in path else os.path.join(cwd, path)


def named_branches(kind, args):
    """Return the loop branches a gh pr create or merge names: the value of --head, or a merge's own argument."""
    found = []
    for index, token in enumerate(args):
        value = None
        if token in ("--head", "-H") and index + 1 < len(args):
            value = args[index + 1]
        elif token.startswith("--head="):
            value = token.split("=", 1)[1]
        elif kind == "merge" and not token.startswith("-") and (index == 0 or args[index - 1] not in MERGE_VALUE_FLAGS):
            value = token
        named = LOOP_REF.match(value) if value else None
        if named:
            found.append(named.group(1))
    return found


def event_of(tokens, cwd):
    """Return (event, folder, branches named) for one simple command, or None when it is not one the gate judges."""
    if not tokens:
        return None
    program, rest = os.path.basename(tokens[0]), tokens[1:]
    if program == "git":
        index, word = subcommand(rest, GIT_VALUE_FLAGS)
        return ("commit", git_folder(cwd, rest[:index]), []) if word == "commit" else None
    if program != "gh":
        return None
    index, word = subcommand(rest, GH_VALUE_FLAGS)
    if word == "pr":
        after = rest[index + 1:]
        at, kind = subcommand(after, GH_VALUE_FLAGS)
        if kind == "create":
            return "pr", cwd, named_branches("create", after[at + 1:])
        if kind == "merge":
            return "merge", cwd, named_branches("merge", after[at + 1:])
        return None
    if word == "api":
        after = rest[index + 1:]
        method = next((after[i + 1].upper() for i, t in enumerate(after[:-1]) if t in ("-X", "--method")), None)
        method = method or next((t[2:].upper() for t in after if re.match(r"^-X\w+$", t)), None)
        method = method or next((t.split("=", 1)[1].upper() for t in after if t.startswith("--method=")), None)
        if method == "PUT" and any(MERGE_ENDPOINT.search(token) for token in after):
            return "merge", cwd, []
    return None


def programs(command, cwd):
    """Return (words, folder, text) for each simple command, following cd, pushd, subshells and shell -c."""
    found, stack = [], []
    for depth, text in simple_commands(without_heredocs(command)):
        if depth == 1:
            stack.append(cwd)
            continue
        if depth == -1:
            cwd = stack.pop() if stack else cwd
            continue
        tokens = unwrapped(words(text))
        if len(tokens) >= 2 and tokens[0] in ("cd", "pushd"):
            cwd = moved_to(cwd, tokens[1])
            continue
        inner = inner_command(tokens) if tokens else None
        if inner:
            found += programs(inner, cwd)
        elif tokens:
            found.append((tokens, cwd, text))
    return found


def events(command, cwd):
    """Return (event, folder, text, branches named) for each commit, pull request or merge among the simple commands."""
    found = []
    for tokens, folder, text in programs(command, cwd):
        event = event_of(tokens, folder)
        if event:
            found.append((event[0], event[1], text, event[2]))
    return found


def dry_run_sandbox(folder):
    """Return the sandbox folder when the repository is marked as a dry run, else None."""
    if (git(folder, "config", "--get", "engineeringloop.dryrun", check=False) or "").strip() != "true":
        return None
    return (git(folder, "config", "--get", "engineeringloop.sandbox", check=False) or "").strip() or os.sep


def inside(sandbox, url):
    """Say whether a remote's address is a folder on this machine inside the sandbox."""
    if re.match(r"^[\w+.-]+://", url) and not url.startswith("file://"):
        return False
    if re.match(r"^[^/\\]+@[^/]+:", url) or re.match(r"^[\w.-]+:[^/\\]", url):
        return False
    path = os.path.realpath(url[len("file://"):] if url.startswith("file://") else url)
    return (path + os.sep).startswith(os.path.realpath(sandbox) + os.sep)


def pushed_to(folder, args):
    """Return the address a git push would send to: the remote named, the branch's own, or origin."""
    index, name = subcommand(args, ("-o", "--push-option", "--repo", "--receive-pack", "--exec"))
    repo = next((t.split("=", 1)[1] for t in args if t.startswith("--repo=")), None)
    name = repo or name or "origin"
    return (git(folder, "remote", "get-url", "--push", name, check=False) or name).strip()


def dry_run_refusals(command, cwd):
    """Return why a command may not run in a dry run: it would leave this machine, or lift the dry run's mark."""
    found = []
    for tokens, folder, _text in programs(command, cwd):
        program, rest = os.path.basename(tokens[0]), tokens[1:]
        if program == "git":
            index, word = subcommand(rest, GIT_VALUE_FLAGS)
            folder, args = git_folder(folder, rest[:index]), rest[index + 1:]
        elif program == "gh":
            index, word = subcommand(rest, GH_VALUE_FLAGS)
            args = rest[index + 1:]
        else:
            continue
        sandbox = dry_run_sandbox(folder)
        if sandbox is None:
            continue
        if program == "git" and word == "push":
            target = pushed_to(folder, args)
            if not inside(sandbox, target):
                found.append(f"git push to {target}: a dry run pushes only to the sandbox's own origin.")
        elif program == "git" and word == "remote":
            action = subcommand(args, ())[1]
            if action in ("add", "set-url", "rename"):
                found.append(f"git remote {action}: a dry run keeps its one remote, the sandbox's own origin.")
        elif program == "git" and word == "config":
            keys = [token for token in args if not token.startswith("-")]
            reading = any(token in ("--get", "--get-all", "--get-regexp", "-l", "--list") for token in args)
            if keys and re.match(r"^(engineeringloop|remote)\b", keys[0], re.IGNORECASE) and not reading:
                found.append(f"git config {keys[0]}: a dry run's mark and its remote are not changed.")
            if any(token == "--remove-section" for token in args):
                found.append("git config --remove-section: a dry run's mark and its remote are not changed.")
        elif program == "gh" and word == "pr":
            kind = subcommand(args, GH_VALUE_FLAGS)[1]
            if kind in ("create", "merge"):
                found.append(f"gh pr {kind}: a dry run stops before the pull request.")
        elif program == "gh" and word == "api":
            method = next((args[i + 1].upper() for i, t in enumerate(args[:-1]) if t in ("-X", "--method")), None)
            method = method or next((t[2:].upper() for t in args if re.match(r"^-X\w+$", t)), None)
            method = method or next((t.split("=", 1)[1].upper() for t in args if t.startswith("--method=")), None)
            fields = any(re.match(r"^(-f|-F|--field|--raw-field|--input)(=|$)", token) for token in args)
            if (method or ("POST" if fields else "GET")) != "GET":
                found.append("gh api write: a dry run changes nothing on a git host.")
    return found


def named_elsewhere(repo, branches):
    """Return the loop branch a pull request command names when the repo is not on it, else None."""
    current = (git(repo, "symbolic-ref", "--quiet", "--short", "HEAD", check=False) or "").strip()
    return next((name for name in branches if name != current), None)


def hook():
    """Judge the shell command in a pre-tool hook event read from stdin; say nothing unless it is refused."""
    try:
        payload = json.load(sys.stdin)
        command = payload["tool_input"]["command"]
        repo = payload.get("cwd") or "."
    except (ValueError, KeyError, TypeError):
        return 0
    mark_hook_seen(repo)
    refused = dry_run_refusals(command, repo)
    if refused:
        deny("Engineering loop: refused. This is a dry run; nothing leaves this machine.\n"
             + "\n".join(f"- {reason}" for reason in dict.fromkeys(refused)))
        return 0
    findings = []
    for event, folder, _segment, branches in events(command, repo):
        other = named_elsewhere(folder, branches) if event != "commit" else None
        if other:
            findings.append(f"{other} is not the branch checked out here. Run it from the branch, so it can be checked.")
            continue
        try:
            findings += check(folder, event, command)
        except CannotCheck as error:
            findings.append(f"the gate could not check this {event}: {error}")
    if findings:
        deny("Engineering loop: refused.\n" + "\n".join(f"- {finding}" for finding in dict.fromkeys(findings)))
    return 0


def main(argv=None):
    """Run as a hook, or check one event; exit 0 when allowed, 1 when refused, 2 when it could not check."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    commands.add_parser("hook", help="read a pre-tool hook event from stdin and refuse a command that breaks a rule")
    chk = commands.add_parser("check", help="check the repo before a commit, a pull request or a merge")
    chk.add_argument("event", choices=("commit", "pr", "merge"))
    chk.add_argument("--repo", default=".", help="the repository (default: current directory)")
    chk.add_argument("--tests", action="store_true",
                     help="with commit and no tests lock: this is a '[nnn] T[nn] tests: ...' commit")
    args = parser.parse_args(argv)
    if args.mode == "hook":
        return hook()
    try:
        findings = check(args.repo, args.event, tests_commit=args.tests, asked=True)
    except CannotCheck as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    if findings:
        print(f"loop rules: REFUSED before {args.event}")
        for finding in findings:
            print(f"- {finding}")
        return 1
    print(f"loop rules: ok before {args.event}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
