"""Where the specs go, for onboarding: a private GitHub repository `<owner>/<project>-specs` made with gh, an existing
clone's remote, or (a labelled last choice) a local repository with no remote."""
import os
import re
import subprocess

import interpreter
import loop_paths
import loop_paths_gh

FIX_PUSH = ("use an ssh remote (`git -C {specs} remote set-url origin git@github.com:<owner>/<name>.git`, with an ssh "
            "key added to GitHub), or give git gh's credential helper: `{doctor}` does it at one "
            "Allow prompt (a person's step, which runs `gh auth setup-git` for a signed-in gh)")
FILE_FIX = ("a path or file remote cannot be read by the loop's own git (its `file` transport is off): "
            "`--remote local` is the offline choice ({local}), or use an ssh remote")
PROJECT_FILE_FIX = ("the project's origin is a path, which the loop's own git never reads (its `file` transport is "
                    "off): point origin at an https or ssh remote (`git remote set-url origin <address>`), or, for a "
                    "lean run, take it off for a local run, which ends with the commits on your branch, without a "
                    "pull request; then run this again")
LOCAL_NOTE = ("local only: a single direct run works, a project run needs a specs repo with a remote it can push to")
STAYS = "the notes stay on this computer"
NAME = re.compile(r"^[A-Za-z0-9._-]+$")
SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")
SCP = re.compile(r"^[\w.-]+@[\w.-]+:")


def is_path(address):
    """Say whether a git remote address is a path or a `file://` address (the loop's own git never reads one)."""
    address = (address or "").strip()
    if address.lower().startswith("file://"):
        return True
    return bool(address) and not SCHEME.match(address) and not SCP.match(address)


def fix(specs, address="", pushed=False, project=False):
    """Return the one fix for a remote the loop's git cannot read: for a specs repo's path `--remote local`, for the
    project's own path another origin, else ssh or a person. After a push failed (pushed) the settings are committed
    and the caller names the push to finish, so the text never says to run this again."""
    if is_path(address):
        return PROJECT_FILE_FIX if project else FILE_FIX.format(local=LOCAL_NOTE)
    text = fix_push(specs)
    return text if pushed else text + "; then run this again"


def fix_push(specs):
    """Return the ssh-or-helper fix, its commands written for this machine; a `<placeholder>` stays as it is."""
    onboard = os.path.join(os.path.dirname(os.path.abspath(__file__)), "onboard.py")
    word = specs if specs.startswith("<") else interpreter.path_word(specs)
    return FIX_PUSH.format(specs=word, doctor=interpreter.script_command(onboard, "doctor --fix"))


class RemoteKept(Exception):
    """The specs are committed and a repository made on GitHub stays: the message says what to do next."""


def gh(*args):
    """Run gh with an explicit argument list and no folder (a GitHub question, never a git repository); return
    (exit code, stdout, stderr). A missing gh or no answer in 30 seconds is exit 127. The program is interpreter.tool's:
    the first on an absolute folder of PATH outside the project."""
    try:
        done = subprocess.run([interpreter.tool("gh"), *args], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=30, check=False)
    except (OSError, subprocess.SubprocessError):
        return 127, "", "gh did not answer"
    return done.returncode, done.stdout.strip(), done.stderr.strip()


def owner():
    """Return the login gh is signed in as (a real call, never `gh auth status`), or None."""
    code, out, _ = gh("api", "user", "--jq", ".login")
    login = out.splitlines()[0] if out else ""
    return login if code == 0 and login.replace("-", "").replace("_", "").isalnum() else None


def name_problem(name):
    """Return why GitHub would not take this as a repository name (it reads `?` as a query, escapes a space and keeps
    only letters, digits, `.`, `_` and `-`, at most 100, never `.` or `..`), or None when it takes it."""
    if not NAME.match(name) or name in (".", "..") or len(name) > 100 or name.lower().endswith(".git"):
        return (f"{name!r} is not a name GitHub takes for a repository (letters, digits, `.`, `_` and `-`, at most "
                "100 characters, not ending in `.git`)")
    return None


def names_problem(name, remote, project_remote):
    """Return the refusal for a folder name GitHub would not take, for the repositories a run is to make, or None."""
    for used, repo_name in ((remote == "github", f"{name}-specs"), (project_remote == "github", name)):
        if used and (problem := name_problem(repo_name)):
            return (f"{problem}: rename the folder, or pass --specs <a clone with an ssh remote> and leave out "
                    "--project-remote github")
    return None


def make_github(plan, name=None):
    """Create the private repository `<owner>/<name>` (default `<project>-specs`; or take an empty one that is there);
    return its clone address. Raises StepFailed's message as ValueError when it cannot."""
    login = plan["github_owner"]
    name = name or f"{plan['name']}-specs"
    if (problem := name_problem(name)):
        raise ValueError(f"{problem}: rename the folder, or pass --specs <a clone with an ssh remote> and leave out "
                         "--project-remote github")
    code, out, err = gh("api", f"repos/{login}/{name}", "--jq", ".size,.clone_url")
    if code == 0:
        size, _, url = out.partition("\n")
        if size.strip() != "0":
            raise ValueError(f"{login}/{name} already exists on GitHub and is not empty: pass its clone with --specs")
        return url.strip()
    code, out, err = gh("api", "-X", "POST", "user/repos", "-f", f"name={name}", "-F", "private=true", "--jq",
                        ".clone_url")
    if code != 0 or not out:
        raise ValueError(f"gh could not create {login}/{name}: {err or 'no answer'}")
    return out.splitlines()[0]


def readable(folder, address):
    """Say whether the loop's own git, run in the folder, can read the repository at the address (ssh never asks).

    It is read the way the driver reads it later: in a specs repo or a verify checkout through run_in, anywhere else
    with the same hardened git (no account config, only the credential helpers the loop passes on: a bare built-in or
    gh's own), never with the person's whole git config, which can name a helper the driver drops."""
    extra = {"GIT_SSH_COMMAND": "ssh -o BatchMode=yes -o ConnectTimeout=15", "GIT_TERMINAL_PROMPT": "0"}
    options = {"capture_output": True, "text": True, "encoding": "utf-8", "errors": "replace", "check": False,
               "timeout": 60}
    try:
        if loop_paths.specs_top(folder) or loop_paths.driver_checkout(folder):
            return loop_paths.run_in(folder, ["ls-remote", address], extra=extra, **options).returncode == 0
        account = loop_paths.account_args(folder)
        own = own_entries(folder)
        gh_login = [] if own is None else loop_paths.fallback(folder, account, [key for key, _ in own])
        lead = [*loop_paths.FSMONITOR_OFF, *loop_paths.UNSIGNED, *account, *gh_login]
        argv = ["git", *lead, "-C", folder, "ls-remote", address]
        env = {**loop_paths.specs_env(), "XDG_CONFIG_HOME": os.devnull, **extra,
               **loop_paths.git_transports(argv, folder)}
        env["PATH"] = interpreter.clean_path()  # the ssh and the helper git starts by name are not the project's
        return subprocess.run(argv, executable=interpreter.started(argv), env=env, **options).returncode == 0
    except (OSError, subprocess.SubprocessError, loop_paths.NotSet):
        return False


# the settings that name a program git starts to sign in or to connect
CONNECTS = re.compile(r"^(?:core\.(?:askpass|sshcommand|gitproxy)|credential\.(?:.+\.)?helper"
                      r"|remote\..+\.(?:uploadpack|vcs))$", re.IGNORECASE)


def own_entries(folder):
    """Return [(key, value)] of the repository's own config and its worktree's, with what they include, else None when
    they cannot be read. What the person's global and system config name is theirs, and is not listed."""
    found = own_read(folder, "rev-parse", "--absolute-git-dir")
    if found is None:
        return None
    worktree = os.path.join(found.strip(), "config.worktree")
    entries = []
    for place in [["--local"], *([["--file", worktree]] if os.path.isfile(worktree) else [])]:
        listed = own_read(folder, "config", *place, "--includes", "--list", "-z")
        if listed is None:
            return None
        entries += [(key, value) for key, _, value in (entry.partition("\n") for entry in listed.split("\0")) if key]
    return entries


def own_way(folder):
    """Return the first setting of the repository's own config that names a program for signing in or connecting,
    else None. Only the repository's files are read (a git of any age reads them this way). A config that cannot be
    read counts as one that names its own way."""
    entries = own_entries(folder)
    if entries is None:
        return "its config cannot be read"
    return next((key for key, value in entries if value and CONNECTS.match(key)), None)


def own_read(folder, *args):
    """Return what a git read in a folder prints, or None when it fails."""
    try:
        argv, env = loop_paths.harden(["git", "-C", folder, *args])
        done = subprocess.run(argv, executable=interpreter.started(argv), env=env, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", check=False, timeout=20)
    except (OSError, subprocess.SubprocessError, loop_paths.NotSet):
        return None
    return done.stdout if done.returncode == 0 else None


def gh_helper_missing():
    """Say whether the account's git config names no credential helper that is gh's for github.com (`gh auth
    setup-git` writes it): the loop's git passes on only that helper or a bare built-in one, so an https GitHub remote
    needs it. A helper scoped to another host does not count."""
    try:
        argv = ["git", "config", "--global", "--includes", "--get-regexp", r"^credential\..*helper$"]
        done = subprocess.run(argv, executable=interpreter.started(argv), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", check=False, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return False
    rows = (row.partition(" ") for row in done.stdout.splitlines())
    return not any(loop_paths_gh.is_github_helper_key(key) and loop_paths_gh.is_gh_helper(value)
                   for key, _, value in rows)


def form(folder, url):
    """Return (address, how) for a GitHub clone address: https when the loop's own git reads it, else the ssh form when
    that is read, else the https address with how None (the check after it says the one fix). A path is `as given`."""
    if not url.startswith("https://github.com/"):
        return url, "as given"
    if readable(folder, url):
        return url, "https"
    ssh = "git@github.com:" + url[len("https://github.com/"):]
    return (ssh, "ssh") if readable(folder, ssh) else (url, None)


def reachable(plan):
    """Raise ValueError with the one fix when the specs repo has a remote that git (the loop's own path) cannot read."""
    code, remote, _ = loop_paths.run_git(plan["specs"], "remote", "get-url", "origin")
    if code != 0 or not remote:
        return
    code, _, err = loop_paths.run_git(plan["specs"], "ls-remote", "origin")
    if code != 0:
        raise ValueError(f"the specs repo's remote {remote} cannot be read through the loop's own git ({err[:200]}): "
                         + fix(plan["specs"], remote))


def said(plan, pushed):
    """Return the words on where the notes went."""
    if pushed:
        return f"pushed to origin over {plan.get('specs_form') or 'the saved form'}"
    if loop_paths.run_git(plan["specs"], "remote", "get-url", "origin")[0] == 0:
        return "not pushed: " + STAYS
    return f"none ({LOCAL_NOTE}); {STAYS}"


def push(plan):
    """Push the specs repo's branch to its origin when this run asked for it (`--remote github`); raise RemoteKept
    when that fails."""
    if plan.get("remote") != "github":
        return False
    code, remote, _ = loop_paths.run_git(plan["specs"], "remote", "get-url", "origin")
    if code != 0 or not remote:
        return False
    code, _, err = loop_paths.run_git(plan["specs"], "push", "-q", "-u", "origin", "HEAD")
    if code != 0:
        raise RemoteKept(f"the settings are committed in {plan['specs']} but the push to {remote} failed "
                         f"({err[:200]}): " + fix(plan["specs"], remote, pushed=True)
                         + f"; then `git -C {interpreter.path_word(plan['specs'])} push -u origin HEAD`")
    return True
