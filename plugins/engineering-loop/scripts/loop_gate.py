"""Refuse a commit, pull request or merge on a loop/ branch of a production repo that breaks one of the loop's rules."""
import argparse
import datetime
import fnmatch
import functools
import glob
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse

import check_backlog
import check_tests_locked
import gate_address
import gate_commands
import gate_config
import gate_folders
import gate_gitargs
import gate_layout2
import gate_lines
import gate_options
import gate_project_names
import gate_project_wire
import gate_readings
import gate_records
import gate_seen
import gate_session
import gate_step_env
import gate_push
import gate_trust
import gate_unread
import gate_wrappers
import loop_paths
import person_step
import project_unpark
import project_verify
import verify_record
from loop_md import console_replace, stdin_text

TESTS_COMMIT = re.compile(r"^\[\d+\] T\d+ tests:")
LOOP_FILE = gate_folders.LOOP_FILE
HEADS = re.compile(r"^(?:refs/heads/|heads/)")  # git reads a partial ref heads/x as refs/heads/x


class RefMatcher:
    """A loop branch ref: an optional prefix, then loop/ and a name.

    A name the one grammar (loop_paths.FEATURE_BRANCH) takes gives that grammar's name. Any other name under loop/ is
    still a loop branch, read as the text after loop/: it is judged as strictly as one, never skipped as a non-loop
    branch (loop/X, loop/003-Foo_bar, loop/-x, loop/ alone).
    """

    def __init__(self, prefix, whole=False):
        self.prefix, self.whole = prefix, whole

    def match(self, text):
        """Return a match whose group(1) is the name after loop/ (the whole loop/[name] ref when whole), else None."""
        found = self.prefix.match(text)
        rest = text[found.end():] if found else ""
        named = loop_paths.FEATURE_BRANCH.match(rest)
        if not named and not rest.startswith("loop/"):
            return None
        return Named(rest if self.whole else named.group(1) if named else rest[len("loop/"):])


class Named:
    """What RefMatcher.match returns: group(1) is the name, or the whole ref."""

    def __init__(self, text):
        self.text = text

    def group(self, number=0):
        """Return the name or ref."""
        return self.text


BRANCH = RefMatcher(re.compile(r"^"))  # loop/[feature], legacy loop/[nnn]-[slug], and any other name under loop/
LOOP_PREFIX = RefMatcher(re.compile(r"^(?:refs/heads/|heads/)?"), whole=True)
UNREAD_REF = re.compile(r"[*?\[]|\{[^}]*(?:,|\.\.)[^}]*\}")  # a glob or a brace list bash expands in a ref word
DEFAULT_REF = re.compile(r"^(?:refs/)?(?:heads/|remotes/[^/]+/)?(?:origin/)?")  # a ref name as git expands it
REVIEW_ENDPOINT = re.compile(r"pulls/[^/\s]+/reviews\b")
GRAPHQL_REVIEW = re.compile(r"\b(?:addPullRequestReview|submitPullRequestReview)\b")
BUILT = "<built-script>"
ENV_SET = "<git-env>"
COMMAND_ENV = "<command-env>"  # a variable that names a command git or a program runs (gate_commands)
UNPARSED = "<unparsed>"
STDIN_PUSH = "<stdin-push>"
STDIN_CONFIG = "<stdin-config>"
STDIN_GIT = "<stdin-git>"
POSITIONAL = "<positional>"
CARRIED = "<carried>"  # a program xargs or parallel runs on words from its input
XARGS_SHELL = "<xargs-shell>"  # xargs runs a shell or eval on words from its input, which the gate does not read
HOOK_CALL_REFUSAL = ("loop_gate.py hook is run by the app before a tool call, with the call as its input: a command "
                     "that runs it could record a call that was never made (hook-seen.json). To judge a command, "
                     "use loop_gate.py check.")
LINK_REFUSAL = ("loop settings: loop_paths.py set changes which specs folder, or which folder name in it, this repo's "
                "project is read from, and this repo has a project (its project/approval.json or status.json in the "
                "specs folder, or the driver's record in the loop's home). While a repo has a project its link is "
                "not changed by an agent's command: a person runs loop_paths.py set.")
HOME_GIT_REFUSAL = ("loop settings: git {word} in the loop's home ({place}) is refused: the home holds the driver's "
                    "records and the person's links, it is not a repository, and a git command run in it or on a "
                    "path in it (init, clean, checkout, reset, stash) can remove them. A specs repo kept in the "
                    "home (its specs folder, or one loop_paths.py set saved) is a repository, and git there passes.")
LINK_TO_REFUSAL = ("loop settings: ln {name} makes a second name for {what}. The gate judges a path by the file it "
                   "names when the command is read, so a removal or a write through a link made in the same line "
                   "would not be seen: a link to the loop's home, a driver's record, a project's folder in the specs "
                   "repo or the files git keeps its refs in is refused.")
STEP_ENV = "<step-env>"  # a step script run with another loop home or specs repo than the session's (gate_step_env)
SCRIPT = "<script>"  # the text a shell -c or an eval runs, read again for what the gate does not read
LOOP_REF = RefMatcher(re.compile(r"^(?:[\w.-]+:)?"), whole=True)
PROJECT_REF = re.compile(r"^(?:[\w.-]+:)?(project/[\w.-]+)$")
MERGE_ENDPOINT = re.compile(r"pulls/[^/\s]+/merge\b")
PULL_ENDPOINT = re.compile(r"repos/([^/\s]+/[^/\s]+)/pulls/(\d+)/merge\b")
PULL_CREATE = re.compile(r"repos/[^/\s]+/[^/\s]+/pulls/?(?:\?\S*)?$")
PULL_EDIT = re.compile(r"repos/([^/\s]+/[^/\s]+)/pulls/(\d+)(?:\?\S*)?$")
GRAPHQL_UPDATE = re.compile(r"updatePullRequest\b")
PULL_URL = re.compile(r"^https?://[^/]+/[^/]+/[^/]+/pull/\d+")
EXPANSION = re.compile(r"\$|`")
GITWORD = re.compile(r"(?<![\w-])(?:git|gh)(?![\w-])", re.IGNORECASE)
ASSIGN = re.compile(r"^([A-Za-z_]\w*)=(.*)$", re.DOTALL)
VARIABLE = re.compile(r"\$(?:(\w+)|\{(\w+)\})")
SHELL_SHEBANG = re.compile(rb"\b(?:ba|z|da|k)?sh\b")
WRAPPERS = tuple(gate_wrappers.SPECS)
WRAPPED = "<wrapper>"
WRAPPER_REFUSAL = ("a wrapper word the gate cannot read ({word} after {wrapper}): not an option, duration, mask or "
                   "priority it knows, so the command after it is not read. Write the wrapper's words out plainly, "
                   "or none.")
HIDDEN_PUSH = ("{program} runs a git push through a word the gate cannot read (a substitution or a variable): run "
               "the git push itself, written out.")
SUBSTITUTION = re.compile(r"[$`]")
BRACES = re.compile(r"\{[^{}\s]*(?:,|\.\.)[^{}\s]*\}")
MODE_WORD = re.compile(r"[0-7]{3,4}|[ugoa]*[-+=][rwxXst]*(?:,[ugoa]*[-+=][rwxXst]*)*")
EXEC_OFF = re.compile(r"^[ugoa]*-[rwXst]*x|^[ugoa]*=[rwXst]*(?:,|$)")
GRAPHQL_MERGE = re.compile(r"mergePullRequest|enablePullRequestAutoMerge|enqueuePullRequest")
GRAPHQL_REF = re.compile(r"\b(?:updateRef|createRef|mergeBranch|createCommitOnBranch)\b")
GRAPHQL_REF_ANY = re.compile(r"\b(?:updateRefs?|deleteRef)\b")
CONTENTS_ENDPOINT = re.compile(r"repos/[^/\s]+/[^/\s]+/contents/[^\s?]+(?:\?(\S*))?$")
REF_ENDPOINT = re.compile(r"repos/[^/\s]+/[^/\s]+/git/refs(?:/heads/([^\s?]+))?(?:\?\S*)?$")
MERGES_ENDPOINT = re.compile(r"repos/[^/\s]+/[^/\s]+/merges(?:\?\S*)?$")
CHECKS_ENDPOINT = re.compile(r"repos/[^/\s]+/[^/\s]+/(?:statuses/|check-runs(?:[/?]|$)|check-suites(?:[/?]|$))")
GRAPHQL_CHECKS = re.compile(r"\b(?:(?:un)?resolveReviewThread|resolvePullRequestReviewThread|createCheckRun|"
                            r"updateCheckRun|createCheckSuite|updateCheckSuitePreferences|rerequestCheckSuite)\b")
GRAPHQL_PATH = re.compile(r"(?:^|/)graphql(?:\?|$)")
CURRENT = r"git (?:branch --show-current|rev-parse --abbrev-ref HEAD|symbolic-ref --short HEAD)"
CURRENT_BRANCH = re.compile(rf"\$\(\s*{CURRENT}\s*\)|`\s*{CURRENT}\s*`")
PUSH_LIKE = ("push", "send-pack", "http-push")
REF_WRITERS = ("push", "send-pack", "http-push", "fetch", "pull", "branch", "checkout", "switch", "symbolic-ref",
               "update-ref", "worktree", "config", "tag")
AFTER_SWITCH = ("merge", "commit", "cherry-pick", "pull", "rebase", "am")
FILTERS = ("env-filter", "tree-filter", "index-filter", "parent-filter", "msg-filter", "commit-filter",
           "tag-name-filter")
PUSH_CONFIG = re.compile(r"^(?:remote\..+\.(?:push|mirror)|push\.default)$", re.IGNORECASE)
PUSH_CONFIG_REFUSAL = ("git config of remote.<name>.push, remote.<name>.mirror or push.default: what a push with no "
                       "refspec sends may only be changed by a person.")
SLUG = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*/(?!\.+$)[A-Za-z0-9_.-]+$")
PR_LINK = re.compile(r"^https?://([^/?#\s]+)/([^/?#\s]+)/([^/?#\s]+)/pull/([0-9]+)/?$")
HOOKS_REFUSAL = "the loop's git hooks may only be changed by a person (core.hooksPath or a file in the hooks folder)"
CONFIG_ENV = ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM", "HOME", "XDG_CONFIG_HOME", "GIT_DIR")
GIT_ENV = (("GIT_WORK_TREE", "--work-tree"), ("GIT_DIR", "--git-dir"))
ZEROS = re.compile(r"^0+$")
XARGS_VALUES = ("-I", "-n", "-P", "-L", "-d", "-E", "-s", "-a", "-J", "--max-args", "--max-procs", "--delimiter",
                "--arg-file", "--max-lines", "--replace", "--eof", "--max-chars")
PARALLEL_VALUES = ("-j", "-n", "-N", "-S", "-a", "-I", "--jobs", "--max-args", "--sshlogin", "--arg-file", "--colsep")
FIND_RUNS = ("-exec", "-execdir", "-ok", "-okdir")
COMMIT_VALUES = "mFcCt"
SCRIPT_LIMIT = 256 * 1024
SCRIPT_DEPTH = 3
ALIAS_DEPTH = 5
HOOK_MARK = "# engineering-loop git hook: written by loop_gate.py git-hooks install"
HOOK_VERSION = 2  # 2: any name under loop/ is a loop branch; 1 (no line) knew loop/NNN-* only
HOOK_VERSION_LINE = re.compile(r"^# engineering-loop git hook version: (\S+)$", re.MULTILINE)
UNREADABLE = "the gate cannot read this command; write git and gh out in full"
KEYWORDS = ("if", "then", "else", "elif", "do", "while", "until", "!", "{", "}")
SHELLS = ("bash", "sh", "zsh", "dash", "ksh")
REDIRECT = re.compile(r"&?(?:<<<|<<-?|>>|>\||<>|>|<)(?:&(\d+-?|-)?)?")
HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_]\w*)\1")
GIT_VALUE_FLAGS = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env",
                   "--attr-source")
WINDOWS = os.name == "nt"
PROGRAM_SUFFIX = re.compile(r"\.(?:exe|cmd|bat)$", re.IGNORECASE)
WINDOWS_PATH_CHAR = re.compile(r"[\w.@%+=:,-]")
REDIRECTED = "<redirect>"
PROCESS_FILE = "/dev/fd/63"  # the file bash gives a <(...) or >(...) word
WRITERS = ("cp", "ln", "install", "tee", "truncate", "touch", "mkdir", "mkfifo", "mknod")
EDITORS = ("sed", "perl", "ruby", "dd", "rsync")
READ_BY_WORDS = ("rm", "unlink", "rmdir", "mv", "chmod", *WRITERS, *EDITORS)  # judged by their own words (hook_files)
BOUNDARY_KEY = re.compile(r"^(?:url\..*|remote\..*|include\..*|includeif\..*|branch\..*\.(?:push)?remote"
                          r"|core\.sshcommand|credential\..*|http\..*proxy)$", re.IGNORECASE)
INCLUDE_KEY = re.compile(r"^include(?:if\..+)?\.path$", re.IGNORECASE)
UNRESOLVED_REFUSAL = ("{word} is written by {how}, and the gate cannot tell where it points (a variable, a "
                      "substitution "
                      "or a built word); this line is in, or names, a specs repo, the loop's home or the grants "
                      "folder, so it is refused. Write the path out plainly.")
OUTPUT_REFUSAL = "git diff, log or show with --output writes a file; a look at the changes writes none."
EXTERNAL_REFUSAL = "git diff, log or show with --ext-diff or --no-index runs a configured program or leaves the repo."
CONFIG_OPTION_REFUSAL = ("git -C with -c, --config-env or --exec-path can make git run a command (core.fsmonitor, "
                         "diff.external) under a rule that allows git -C: no agent passes them together.")
BARE_KEY = re.compile(r"core\.bare\Z", re.IGNORECASE)
BARE_REFUSAL = ("setting core.bare makes git judge a loop repo's folder as a bare repo, which the gate then treats as "
                "no repo of the loop: only a person sets it.")
INCLUDE_REFUSAL = ("git -c include.path (or includeIf) reads settings from a file the gate does not read, which can "
                   "set core.bare: in a loop repo only a person includes a file.")
CONFIG_UNREAD_REFUSAL = ("git config: the word {word} of its options or key is built at run time (a variable, a "
                         "substitution, a glob or a brace), so the gate cannot tell which setting it writes, core.bare "
                         "among them. Write the option and the key out; a variable in the value is fine.")
CONFIG_ENV_REFUSAL = ("git config {scope} core.bare with {name} set in the same command writes a file the gate does "
                      "not read, and may set core.bare in a loop repo: only a person sets it.")
CONFIG_SCOPE_ENV = {"global": "GIT_CONFIG_GLOBAL", "system": "GIT_CONFIG_SYSTEM"}
UNREAD_WORD = re.compile(r"[$`{*?\[\\]")  # a run-time part or a glob in an option or a key
CONFIG_IFS_REFUSAL = ("git config could not be read: the command line changes IFS and expands a word without quotes, "
                      "so bash may split that word anywhere (core.bare among the keys it can name). Quote the "
                      "expansion or leave IFS alone; a plain read is not refused.")
SUBCOMMAND_REFUSAL = ("git {word} could not be read: its subcommand is built at run time and IFS is changed, or its "
                      "words name core.bare, so it may be a config write the gate guards. Write the subcommand out.")
IFS_WORD = re.compile(r"(?<![A-Za-z0-9_])IFS(?![A-Za-z0-9_])")
PROTECTED_TEXT = re.compile(
    r"core\.(?:bare|worktree|hookspath|sshcommand|fsmonitor)|include(?:if\.[^\s]*)?\.path|extensions\.refstorage|"
    r"remote\.[^\s.]*\.(?:push)?url|url\.[^\s]*\.insteadof", re.IGNORECASE)  # keys the gate guards
KEY_UNRESOLVED_REFUSAL = ("git config {word}: the key of this write is built from a variable the line assigns, and it "
                          "cannot be settled to something other than core.bare (or it settles to core.bare). Write the "
                          "key out.")
BACKSTOP_REFUSAL = ("the line names a git setting the gate guards ({key}) and runs git with a subcommand that is not "
                    "written out ({word}): the gate cannot tell whether it is config. Write the subcommand out.")
EVAL_WORD = re.compile(r"(?<![A-Za-z0-9_])eval(?![A-Za-z0-9_])")
STDIN_GIT_REFUSAL = ("git run by xargs with its subcommand taken from stdin or from a -I placeholder, or with none "
                     "written out, could be git config, which the gate cannot read: write the subcommand out.")
NOT_RESOLVED_REFUSAL = ("git {word} could not be read: its subcommand is built from a variable this command line "
                        "assigns (an operator, an array, $@ or a glob the gate does not resolve), so it may be config. "
                        "Write the subcommand out.")
STDIN_CONFIG_REFUSAL = ("git config run by xargs or parallel takes its key and value from stdin, where the gate cannot "
                        "read them (core.bare is one a loop repo's agent does not set): write the command out.")
OUTPUT_WORDS = ("diff", "log", "show")
NETWORK_WORDS = ("fetch", "pull", "push", "ls-remote")
PACK_REFUSAL = "git network commands with --upload-pack, --receive-pack or --exec runs the program it names."
REMOTE_REFUSAL = ("git fetch, pull, push or ls-remote of a URL or a path: name a remote the repo has (origin), "
                  "never an address.")
FILE_REFUSAL = "git commit -F, --file or --template of a file outside the repo reads a file git does not track."
ENV_REFUSAL = ("a git command with a VAR=value assignment before it (GIT_SSH_COMMAND, GIT_DIR, HOME, GIT_CONFIG_* and "
               "the like can run a program or move the repo); only GIT_TERMINAL_PROMPT is let through.")
PLAIN_ENV = ("GIT_TERMINAL_PROMPT",)
UNREADABLE_INPUT = ("Engineering loop: refused.\n- the gate could not read the hook input, "
                    "so it cannot check this command.")
GIT_DIR_REFUSAL = "git -C of a .git folder or a path inside one acts on no work tree: use git -C of the repo."
REPO_OPTION_REFUSAL = ("git --git-dir, --work-tree or --namespace (or GIT_DIR, GIT_WORK_TREE, GIT_NAMESPACE) "
                       "moves the repo the command acts on: use git -C.")
BUILT_REFUSAL = "git -C with a $, a backtick or a {a,b} outside the -C folder: the command is built at run time."
OUTSIDE_REFUSAL = ("git diff, log or show of a path outside the repo reads a file git does not track "
                   "(an absolute, ~ or .. path, or two paths in a folder that is no repo).")
SETTINGS_REFUSAL = ("git config --global, --system or an include path: the loop's git settings may only be changed "
                    "by a person")
WRITE_VALUES = {"cp": ("tS", ("--target-directory", "--suffix")), "ln": ("tS", ("--target-directory", "--suffix")),
                "install": ("tSmog", ("--target-directory", "--suffix", "--mode", "--owner", "--group")),
                "truncate": ("sr", ("--size", "--reference")), "tee": ("", ())}
COMMIT_LONG_VALUES = ("--message", "--file", "--author", "--date", "--template", "--reuse-message", "--reedit-message",
                      "--fixup", "--squash", "--cleanup", "--trailer")
EXCLUDING = re.compile(r"^:(?:[!^]|\(exclude\))")
SPECS_FILES = ("engineering-loop.md", ".production-key")
STATE_FILES = ("status.json", "status.md", "approval.json", "tests-lock.json")
SPEC_STATE_FILES = ("item.json", "tests-lock.json")  # a spec folder's own state: reserve and the lock script write it
STATE_REFUSAL = ("specs repo: {name} is the loop's own state: the driver and the loop's scripts write it, an agent "
                 "never does ({how}).")
PYTHON_WRITE = re.compile(r"""open\s*\([^)]*,\s*(?:mode\s*=\s*)?['"][rbt]*[wax+][^'"]*['"]"""
                          r"""|\bwrite_(?:text|bytes)\s*\("""
                          r"""|\.write\s*\(|\bjson\.dump\s*\(|\b(?:unlink|remove|rename|replace|truncate|rmtree|"""
                          r"""copyfile|copy|move)\s*\(""")
PYTHON_STRING = re.compile(r"""['"]([^'"\n]*[/\\][^'"\n]*)['"]""")
HOOK_SECONDS = 60
HOOK_BUDGET = HOOK_SECONDS - 20
PREFLIGHT_REPO_REFUSAL = ("preflight.py repo runs the commands a preflight.md names with no approval: it is for "
                          "intake, in the person's own session, never in an item session.")
RUN_PROCESS = subprocess.run
FIXED = "item.json may not change after reserve"
SECRET_FILES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "secret_files.json")
GH_VALUE_FLAGS = ("-R", "--repo")
EDIT_VALUE_FLAGS = ("-B", "--base", "-b", "--body", "-F", "--body-file", "-t", "--title", "-a", "--add-assignee",
                    "--remove-assignee", "-l", "--add-label", "--remove-label", "-m", "--milestone", "-p",
                    "--add-project", "--remove-project", "-r", "--add-reviewer", "--remove-reviewer", *GH_VALUE_FLAGS)
MERGE_VALUE_FLAGS = ("-b", "--body", "-F", "--body-file", "-t", "--subject", "-A", "--author-email",
                     "--match-head-commit", *GH_VALUE_FLAGS)


class CannotCheck(Exception):
    """The gate could not read what it needs, so it has no verdict."""


class OutOfTime(Exception):
    """The hook used the time it was given; it refuses what it could not finish checking."""


class DryRun(str):
    """A refusal that comes from a dry run's containment, so the hook can say the dry run refused it."""


CLOCK = {"deadline": None, "expired": False}


def run_in_time(*args, **kwargs):
    """Run a process as subprocess.run does, but never past the hook's deadline; a spent clock stops the call."""
    deadline = CLOCK["deadline"]
    if deadline is not None:
        left = deadline - time.monotonic()
        if left <= 0:
            CLOCK["expired"] = True
            raise OutOfTime("the hook's time is used up")
        kwargs["timeout"] = min(kwargs.get("timeout") or left, left)
    command = args[0] if args else kwargs.get("args")

    def end(ok=True):
        """Nothing to end: no snapshot was made."""
    if isinstance(command, (list, tuple)) and command:  # git, or a program run in a specs repo, only as loop_paths says
        made = set(loop_paths.SNAPSHOTS)
        try:  # the wait for the lock and the snapshot count against the time this call has
            with loop_paths.within_deadline(kwargs.get("timeout") or 3600):
                argv, env = loop_paths.harden(command, kwargs.get("cwd"), kwargs.get("env"), snapshot=True)
        except subprocess.TimeoutExpired:
            CLOCK["expired"] = True
            raise
        end = loop_paths.ender(made)
        args, kwargs = (argv, *args[1:]) if args else args, {**kwargs, "env": env, **({} if args else {"args": argv})}
    try:
        done = RUN_PROCESS(*args, **kwargs)
    except BaseException as error:
        end(False)
        if isinstance(error, subprocess.TimeoutExpired):
            CLOCK["expired"] = True
        raise
    end(True)
    return done


class within:
    """For the length of a with block, every process any script of the gate starts is held to a deadline."""

    def __init__(self, seconds):
        """Keep how long the block may take."""
        self.seconds = seconds

    def __enter__(self):
        """Start the clock and put the bounded runner in place of subprocess.run."""
        self.before = subprocess.run
        CLOCK.update(deadline=time.monotonic() + self.seconds, expired=False)
        loop_paths.DEADLINE.append(CLOCK["deadline"])  # the lock waits and snapshots of the questions count too
        loop_paths.ON_EXPIRY.append(self.mark)
        subprocess.run = run_in_time
        return CLOCK

    @staticmethod
    def mark(until):
        """Note that the hook's own time is spent when the deadline that ran out is the hook's (a question that swallows
        the TimeoutExpired as "no answer" must not read as an answer)."""
        if CLOCK["deadline"] is not None and until >= CLOCK["deadline"]:
            CLOCK["expired"] = True

    def __exit__(self, *_):
        """Put subprocess.run back and stop the clock."""
        subprocess.run = self.before
        loop_paths.ON_EXPIRY.remove(self.mark)
        loop_paths.DEADLINE.pop()
        CLOCK.update(deadline=None, expired=False)


def git(repo, *args, check=True):
    """Return a git command's output, or None when it fails and check is off."""
    result = loop_paths.asked_git(repo, *args)
    if result.returncode != 0:
        if check:
            raise CannotCheck(f"git {' '.join(args)}: {result.stderr.strip()}")
        return None
    return result.stdout


def head_branch(repo):
    """Return the branch HEAD names ("" when detached): the full ref, so a tag of the same name cannot rename it.

    git symbolic-ref --short prints heads/loop/x when a tag loop/x exists, which no loop/ test would match.
    """
    ref = (git(repo, "symbolic-ref", "--quiet", "HEAD", check=False) or "").strip()
    return ref[len("refs/heads/"):] if ref.startswith("refs/heads/") else ref


def names(output):
    """Return the paths in NUL-separated git output."""
    return [name for name in (output or "").split("\0") if name]


def loop_branch(repo):
    """Return the name after loop/ when the repo is on a loop/[feature] or loop/[nnn]-[slug] branch, else None."""
    found = BRANCH.match(head_branch(repo))
    return found.group(1) if found else None


def item_number(name):
    """Return the spec number of a legacy loop/[nnn]-[slug] item run; a named feature has none, so is not judged."""
    found = loop_paths.SPEC_FOLDER.match(name)
    if not found:
        raise CannotCheck(f"loop/{name} is an item run on a named branch: its project tests lock is not judged yet")
    return int(found.group(1))


def spec_folder(paths, name):
    """Return the spec folder of the run on loop/[name]: a layout-2 feature by name, a layout-1 spec by number."""
    try:
        layout = loop_paths.layout_of(paths["folder"])
        if layout == 2:
            return loop_paths.feature_dir(paths, name)
    except loop_paths.NotSet as error:
        raise CannotCheck(str(error)) from error
    number = loop_paths.SPEC_FOLDER.match(name)
    return loop_paths.spec_dir(paths, number.group(1)) if number else None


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


def committed_file(folder, name):
    """Return the bytes of a file of the specs repo as committed at HEAD (name is relative to folder), else None."""
    try:
        done = loop_paths.run_in(folder, ["show", f"HEAD:./{name}"], capture_output=True, check=False, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def working_file(path):
    """Return the bytes of a file, or None when it is not there."""
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError:
        return None


def rule_item_approval(paths, item):
    """The approval item.json holds is the sha256 of the project's approval.json as committed, when there is one."""
    path = os.path.join(paths["folder"], "project", "approval.json")
    committed, working = committed_file(paths["folder"], "project/approval.json"), working_file(path)
    if committed is None and working is None:
        return []
    if committed is None:
        return [f"item approval: {path} is not committed in the specs repo; a person approves and commits it."]
    found = []
    if working != committed:
        found.append(f"item approval: {path} has uncommitted changes. Restore it from the specs repo.")
    if hashlib.sha256(committed).hexdigest() != item["approval"]:
        found.append("item approval: item.json's approval is not the sha256 of the committed project/approval.json. "
                     "The project was approved again, or item.json was changed; park the item.")
    return found


def rule_project_approved(paths):
    """Rule 5: project/approval.json is there and every project file is as it hashed."""
    try:
        found = check_backlog.approval_findings(os.path.join(paths["folder"], "project"))
    except ValueError as error:
        return [f"project approval: {error}."]
    except SystemExit:
        return ["project approval: the project folder or its approval.json cannot be read. Park the item."]
    return [f"project approval: project/{line}. A person approves and commits the folder; park the item."
            for line in found]


def approval_of(folder, label):
    """Return (the committed approval.json's bytes, its approved content, findings) for a layout-2 split or feature."""
    path = os.path.join(folder, "approval.json")
    committed, working = committed_file(folder, "approval.json"), working_file(path)
    if committed is None:
        return None, None, [f"item approval: {label}'s approval.json is not committed in the specs repo; a person "
                            "approves and commits it."]
    found = [f"item approval: {path} has uncommitted changes. Restore it from the specs repo."] \
        if working != committed else []
    return committed, gate_layout2.content_of(committed), found


def rule_item_approval2(folder, item):
    """Rule 5 for layout 2: item.json's split_content and feature_content are the approved content of the committed
    split and feature approval.json (what was approved, not who or when)."""
    found = []
    for scope, where, key in (("the split", os.path.dirname(folder), "split_content"), ("the feature", folder,
                                                                                         "feature_content")):
        _, content, more = approval_of(where, scope)
        found += more
        if content is not None and content != item[key]:
            found.append(f"item approval: item.json's {key} is not the approved content of {scope}'s committed "
                         "approval.json. It was approved again with other content, or item.json was changed; "
                         "park the feature.")
        elif content is None and not more:
            found.append(f"item approval: {scope}'s committed approval.json holds no files map. Park the feature.")
    return found


def rule_project_approved2(folder):
    """Rule 5 for layout 2: the split's documents and the feature's files are as they were approved."""
    found = []
    try:
        found += [f"split approval: {os.path.basename(os.path.dirname(folder))}/{line}. A person approves and commits "
                  "the split; park the feature." for line in check_backlog.approval_findings(os.path.dirname(folder))]
        found += [f"feature approval: {os.path.basename(folder)}/{line}. A person approves and commits the feature; "
                  "park it." for line in check_backlog.feature_approval_findings(folder)]
    except ValueError as error:
        return [f"project approval: {error}."]
    except SystemExit:
        return ["project approval: the split or feature folder or its approval.json cannot be read. Park the feature."]
    return found


def rule_project_lock2(repo, paths, folder, name, changed, head=None, unparked=False):
    """The project tests lock of a layout-2 split: a split that never had a lock and has no feature merged has nothing
    to judge; any other is judged as layout 1 judges its project lock (rule_project_lock), with the split as the
    project folder and the feature's name as `before`. A lock or a status that cannot be read refuses (CannotCheck)."""
    split = os.path.dirname(folder)
    try:
        untouched = gate_layout2.lock_untouched(split, paths["specs"])
    except (OSError, subprocess.SubprocessError) as error:
        raise CannotCheck("the split's tests lock could not be looked up") from error
    if untouched:
        return []
    try:  # a status that cannot be read could hide a merged feature: not judged, so refused
        with open(os.path.join(split, "status.json"), encoding="utf-8") as handle:
            if not isinstance(json.load(handle), dict):
                raise ValueError("not an object")
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as error:
        raise CannotCheck(f"the status.json of the split {os.path.basename(split)} cannot be read: {error}") from error
    return rule_project_lock(repo, folder, name, changed, head, unparked)


def read_item2(folder):
    """Return a feature folder's item.json as a dict, None when it has none; a malformed one raises NotSet."""
    path = os.path.join(folder, loop_paths.ITEM)
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as handle:
            return gate_layout2.parse_item(handle.read(), path, folder)
    except (OSError, ValueError) as error:
        raise loop_paths.NotSet(f"cannot read {path}: {error}") from error


def project_split(folder):
    """Say whether the split a feature folder sits in is a project split: it holds an approval.json, as committed or
    in the working tree (a single split never has one)."""
    split = os.path.dirname(folder)
    return os.path.exists(os.path.join(split, "approval.json")) or committed_file(split, "approval.json") is not None


def item_of(folder, paths, history=None):
    """Return (item, findings): item mode is decided by the specs repo's history, never by the working file.

    A spec folder is an item when any commit ever added its item.json; the item is the first committed version, and a
    missing file, an edit, a second version or an approval that is not the committed approval.json is a finding.
    """
    if folder is None:
        return None, []
    layout2 = paths.get("layout") == 2
    try:
        if layout2:
            working = read_item2(folder)
        else:
            working = loop_paths.read_item(folder)
        versions = history.items_of(folder) if history is not None else []
        if not versions:
            if layout2 and project_split(folder):
                return None, [f"{FIXED}: {os.path.basename(folder)} has no committed {loop_paths.ITEM}, and its split "
                              "is a project split: the driver writes and commits it before the session starts."]
            if working is None:
                return None, []
            return None, [f"{FIXED}: {os.path.join(folder, loop_paths.ITEM)} was never committed by reserve."]
        text = versions[0].decode("utf-8", "replace")
        first = gate_layout2.parse_item(text, f"the first committed {loop_paths.ITEM}", folder) if layout2 \
            else loop_paths.parse_item(text, f"the first committed {loop_paths.ITEM}")
    except loop_paths.NotSet as error:
        raise CannotCheck(str(error)) from error
    path, found = os.path.join(folder, loop_paths.ITEM), []
    now = working_file(path)
    if len(versions) > 1:
        found.append(f"{FIXED}: the specs repo holds {len(versions)} versions of it; the first committed one counts.")
    if now is None:
        found.append(f"{FIXED}: {path} is gone. Restore it from the specs repo.")
    elif now != versions[0]:
        found.append(f"{FIXED}: {path} differs from the first committed version. Restore it from the specs repo.")
    return first, found + (rule_item_approval2(folder, first) if layout2 else rule_item_approval(paths, first))


def base_commit(repo, paths, head="HEAD", item=None):
    """Return the commit where the branch (at head) left its base: the item's project branch, else the default."""
    if item:
        for ref in (f"origin/{item['base']}", item["base"]):
            base = git(repo, "merge-base", head, ref, check=False)
            if base:
                return base.strip()
        raise CannotCheck(f"cannot find the project branch {item['base']} to compare with; fetch it")
    candidates = []
    found = re.search(r"Default branch:\s*\[?([\w./-]+)", read(paths["settings"]) or "")
    if found:
        candidates += [f"origin/{found.group(1)}", found.group(1)]
    remote_head = git(repo, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD", check=False)
    if remote_head:
        candidates.append(remote_head.strip())
    for ref in [*candidates, "origin/main", "main", "origin/master", "master"]:
        base = git(repo, "merge-base", head, ref, check=False)
        if base:
            return base.strip()
    raise CannotCheck(f"cannot find the default branch to compare with (set 'Default branch' in {paths['settings']})")


def tests_locks(repo, base, head="HEAD"):
    """Return {file: the last '[nnn] T[nn] tests:' commit on the branch that changed it}."""
    locks = {}
    log = git(repo, "log", "--reverse", "--format=%H%x09%s", f"{base}..{head}")
    for line in log.splitlines():
        commit, _, subject = line.partition("\t")
        if TESTS_COMMIT.match(subject):
            changed = git(repo, "diff-tree", "--no-commit-id", "--name-only", "--no-renames", "-r", "-z", commit)
            locks.update({name: commit for name in names(changed)})
    return locks


def rule_lock_file(repo, folder, against_head, head="HEAD"):
    """Tests stay as they were locked: every file in the spec folder's tests lock still has its recorded content."""
    try:
        _, changed = check_tests_locked.lock_problems(repo, folder, head if against_head else None)
    except SystemExit as error:
        raise CannotCheck(f"{check_tests_locked.lock_path(folder)} is not a tests lock written by 'lock'") from error
    return [
        f"tests locked: {name} {why}. Restore it; a locked test changes only through "
        "check_tests_locked.py lock with --reason and --approved-by (reviewer-agent, security-reviewer-agent, "
        "verifier-agent or person:[name]), and then verification is run again."
        for name, why in sorted(changed.items())
    ]


def has_lock(folder):
    """Say whether the spec folder keeps a tests lock."""
    return folder is not None and os.path.exists(check_tests_locked.lock_path(folder))


def rule_tests_locked(repo, base, against_head, head="HEAD"):
    """Without a tests lock: a file from a tests commit must still match that commit."""
    findings = []
    for name, commit in sorted(tests_locks(repo, base, head).items()):
        revisions = [commit, head] if against_head else [commit]
        if names(git(repo, "diff", "--name-only", "--no-renames", "-z", *revisions, "--", f":(literal){name}")):
            findings.append(
                f"tests locked: {name} differs from the tests commit {commit[:7]} that locked it. "
                "Restore it; a test changes only in a new '[nnn] T[nn] tests: ...' commit."
            )
    return findings


def secret_names():
    """Return (names, exceptions, regexes) from secret_files.json, or stop the check when it cannot be read."""
    try:
        with open(SECRET_FILES, encoding="utf-8") as handle:
            data = json.load(handle)
        listed, excepted, expressions = data["names"], data["except"], data.get("regex", [])
        if not all(isinstance(item, str) for item in listed + excepted + expressions):
            raise TypeError("patterns must be strings")
        for expression in expressions:
            re.compile(expression)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, re.error) as error:
        raise CannotCheck(f"{SECRET_FILES} cannot be read as the list of secret file names: {error}") from error
    return listed, excepted, expressions


def secret_paths(paths):
    """Return the paths whose base name looks like a secret (any case), the example and template names excepted."""
    patterns, excepted, expressions = secret_names()
    found = []
    for path in dict.fromkeys(paths):
        name = path.rsplit("/", 1)[-1].lower()
        if (any(fnmatch.fnmatchcase(name, pattern.lower()) for pattern in patterns)
                or any(re.search(expression, name) for expression in expressions)) and not any(
                fnmatch.fnmatchcase(name, pattern.lower()) for pattern in excepted):
            found.append(path)
    return found


def secret_refusal(found, when):
    """Return the refusal for secret-looking files, as a list: when says how the files would get in."""
    if not found:
        return []
    return [f"secret files: {', '.join(sorted(found))} {when} and look like secrets (keys, credentials, .env files). "
            "Unstage or remove them; a person can commit one deliberately outside the loop."]


def rule_no_secret_files(repo, base=None, head="HEAD"):
    """Refuse a secret-named file this commit adds or renames to, or, given a base, that a commit in base..head did."""
    if base is not None:
        log = git(repo, "log", "--format=", "--name-only", "--diff-filter=AR", "-M", "-z", f"{base}..{head}")
        return secret_refusal(secret_paths(names(log)), f"were added by the commits in {base[:7]}..{head[:7]}")
    tip = "HEAD" if git(repo, "rev-parse", "--verify", "--quiet", "HEAD", check=False) else \
        (git(repo, "hash-object", "-t", "tree", "/dev/null") or "").strip()
    flags = ("--name-only", "--diff-filter=AR", "-M", "-z")
    added = set(names(git(repo, "diff", "--cached", *flags))) | set(names(git(repo, "diff", tip, *flags)))
    return secret_refusal(secret_paths(sorted(added)), "would be added by this commit")


def rule_no_loop_files(changed, paths=None):
    """Loop files never enter the production repo: specs, plans, settings and working files live in the specs repo.

    In layout 2 a path is also a loop file when it is a file of a split or a feature of this project, named as the
    project's own split and feature folders are (gate_folders.loop_file with names)."""
    names = gate_layout2.loop_names(paths) if paths and paths.get("layout") == 2 else ((), (), ())
    found = sorted(name for name in changed if gate_folders.loop_file(name, *names))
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
        where = folder or (f"a {number}-[slug] folder in the specs repo" if number.isdigit()
                           else f"the folder of {number} in the specs repo")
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


def default_remote_ref(repo, paths, item=None):
    """Return the base branch's remote-tracking ref (the item's project branch, else the default), or None."""
    if item:
        ref = f"origin/{item['base']}"
        return ref if git(repo, "rev-parse", "--verify", "--quiet", f"refs/remotes/{ref}", check=False) else None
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


def rule_base(repo, paths, changed, item=None):
    """The branch holds its base branch as last fetched, so what was verified is what the merge produces."""
    if not changed:
        return []
    ref = default_remote_ref(repo, paths, item)
    if ref is None:
        what = f"the project branch {item['base']}" if item else "the default branch"
        return [f"base: {what} has no remote-tracking ref here. Fetch it, then check again."]
    if git(repo, "merge-base", "--is-ancestor", ref, "HEAD", check=False) is None:
        return [
            f"base: {ref} has moved past this branch. Bring the branch up to date with it (a merge commit), "
            "verify again, push, then check again."
        ]
    return []


def named_bases(target):
    """Return the base branches a pull request command names, as a list: one name, several, or none."""
    return [] if target is None else [target] if isinstance(target, str) else list(target)


def rule_item_base(item, target, event):
    """Rule 6: an item's pull request, and its merge, go only into the project branch item.json names."""
    where = f"the project branch {item['base']} (gh pr create --base {item['base']})"
    bases = named_bases(target)
    if not bases:
        return [f"item base: this {event} does not say its base branch; an item's pull request goes into {where}."]
    if len(set(bases)) > 1:
        return [f"item base: the command names its base branch more than once ({', '.join(dict.fromkeys(bases))}). "
                f"Name it once: an item's pull request goes into {where}."]
    if bases[-1] != item["base"]:
        return [f"item base: the pull request's base is {bases[-1]}. An item merges only into {where}, "
                "never into the default branch."]
    return []


def rule_default_merge(repo, target):
    """Rule default-merge: only a person merges into the default branch; a base that is unknown is refused too."""
    bases = named_bases(target)
    if bases and all(base not in default_names(repo) for base in bases):
        return []
    if not bases:
        return ["default-merge: base unknown; only a person merges into the default branch."]
    return [f"default-merge: {', '.join(dict.fromkeys(bases))} is the default branch. Only a person "
            "merges into it; the loop opens the pull request and stops."]


def rule_base_change(item, target, default):
    """Rule 6 for an edit: a loop branch's pull request keeps its item base, or the default branch without one."""
    bases = named_bases(target)
    if not bases:
        return []
    if not item and default is None:
        return ["base: this changes the pull request's base, and the default branch has no remote-tracking ref here. "
                "Fetch it, then try again."]
    kept = item["base"] if item else default
    tag = "item base" if item else "base"
    stays = (f"the project branch {kept}" if item else f"the default branch {kept}")
    if len(set(bases)) > 1:
        return [f"{tag}: the command names its base branch more than once ({', '.join(dict.fromkeys(bases))}). "
                f"A loop branch's pull request stays on {stays}."]
    if bases[-1] != kept:
        return [f"{tag}: this changes the pull request's base to {bases[-1]}. A loop branch's pull request stays "
                f"on {stays}."]
    return []


def rule_specs_recorded(paths, folder):
    """The record is complete before merge: the spec folder, but for .run/ and result.json, is committed."""
    if folder is None:
        return []
    working = os.path.join(folder, ".run")
    result = os.path.join(folder, "result.json")
    pending = git(paths["specs"], "status", "--porcelain", "--", folder, f":(exclude){working}",
                  f":(exclude){result}")
    if pending:
        return [f"specs repo: {folder} has changes that are not committed. Commit them in the specs repo."]
    return []


def write_json_atomically(path, data):
    """Write a JSON file through a temporary file in its own folder and os.replace, so no reader sees half of it."""
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=folder, prefix=os.path.basename(path) + ".", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(temporary, path)
    except BaseException:
        try:
            os.remove(temporary)
        except OSError:
            pass
        raise


def mark_hook_seen(repo, session=None):
    """Note in the person's own folder that the gate ran as a hook for this production repo, and how often its
    environment had the item-session mark and the specs repo (hook_environment); never under .run/.

    hook_event_judged calls it once for every tool call the hook matcher sends whose input it can read, before the
    call is judged. Each count is read and rewritten under hook-seen.json.lock, so calls made at the same time each
    count once. A call waits while the lock changes hands, however long the queue of calls before it: a queue is not a
    stuck lock. A lock older than 30 seconds is taken over; a call is not counted, and says so on stderr, when one
    holder keeps the lock 10 seconds, or once it has used a quarter of the hook's time (10 of 40 seconds), which is
    kept to judge the call. The same counts are kept for the hook input's session_id (gate_seen), beside the totals.
    """
    try:
        root = loop_paths.production_root(repo)
        if root is None or loop_branch(repo) is None:
            return
        seen_now = hook_environment(root)
        path = os.path.join(loop_paths.home(), "hook-seen.json")
        lock, owner = path + ".lock", os.urandom(16).hex()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        last_holder, changed = None, time.monotonic()
        while True:
            try:
                handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                break
            except OSError as error:
                if not loop_paths.lock_busy(error):
                    return
            holder = lock_holder(lock)
            now = time.monotonic()
            if holder != last_holder:
                last_holder, changed = holder, now
            if now - changed > 10 or now > (CLOCK["deadline"] or float("inf")) - HOOK_BUDGET * 3 / 4:
                print("engineering loop: hook call not counted in hook-seen.json: "
                      + ("the hook's time is needed to judge the call" if now - changed <= 10 else
                         "one holder has kept its lock 10 seconds"), file=sys.stderr)
                return
            try:
                if time.time() - os.path.getmtime(lock) > 30:
                    os.remove(lock)
            except OSError:
                pass
            time.sleep(0.02)
        try:
            os.write(handle, owner.encode("ascii"))
        finally:
            os.close(handle)
        try:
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
            entry = {"seen": now, "calls": calls + 1}
            for name, value in seen_now.items():
                try:
                    counts = {answer: int(repos[root][name][answer]) for answer in ("yes", "no")}
                except (KeyError, ValueError, TypeError):
                    counts = {"yes": 0, "no": 0}
                counts[value] += 1
                entry[name] = counts
            sessions = gate_seen.by_session(repos.get(root), session, seen_now)
            if sessions:
                entry["sessions"] = sessions
            repos[root] = entry
            write_json_atomically(path, {"repos": repos})
        finally:
            try:
                with open(lock, encoding="ascii") as held:
                    mine = held.read() == owner
                if mine:
                    os.remove(lock)
            except (OSError, ValueError):
                pass
    except OSError:
        return


def lock_holder(lock):
    """Return the owner a lock file names, '' while its taker has not written it yet, or None when there is none."""
    try:
        with open(lock, encoding="ascii", errors="replace") as handle:
            return handle.read()
    except OSError:
        return None


def hook_environment(root):
    """Return, as yes or no and never a path, whether this hook call has the driver's item-session mark, and whether
    ENGINEERING_LOOP_SPECS names a specs repo whose folder for this production root exists and is this root's."""
    try:
        specs = os.environ.get(loop_paths.ENV_SPECS)
        found = os.path.isdir(loop_paths.locate(root, specs=specs, owners=True)["folder"]) if specs else False
    except (loop_paths.NotSet, OSError, ValueError, KeyError, TypeError, AttributeError):
        found = False
    return {"item_session": "yes" if gate_unread.item_session() else "no", "specs": "yes" if found else "no"}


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


def rule_project_lock(repo, folder, number, changed, head=None, unparked=False):
    """Rule 1 over the project lock: earlier items' locked tests are as locked, and this change does not edit one.

    A correction recorded in a spec folder's lock is never accepted here, whoever it names as approver: the driver
    parks any change to a project-locked test, so the gate agrees and a person corrects it outside an item run. The one
    exception, with unparked (a merge, push or pull request check, never a commit): a person ran
    `project_run.py unpark` for this item's head commit and its tests lock as committed now.
    """
    project_dir = check_tests_locked.project_dir_of(folder)
    try:
        data, bad = check_tests_locked.project_lock(project_dir)
        if bad:
            return [f"tests locked: {bad}."]
        found = check_tests_locked.project_lock_problems(repo, project_dir, head, number)
    except (OSError, subprocess.SubprocessError, SystemExit) as error:
        raise CannotCheck("the project tests lock could not be checked") from error
    held = check_tests_locked.locked_files(data)
    edits = [name for name in sorted(changed) if name in held]
    commit = (git(repo, "rev-parse", head or "HEAD", check=False) or "").strip() if edits and unparked else ""
    if commit and project_unpark.accepted(folder, commit):
        edits = project_unpark.uncovered(folder, commit, edits, repo)  # only what the accepted lock approves
    return [f"tests locked: {line}." for line in found] + [
        f"tests locked: {name} is a test an earlier item locked in the project lock, and this change edits it. "
        "Restore it; a person corrects it outside an item run, and the item is parked."
        for name in edits]


def project_branch(repo, branch=None):
    """Return the project/ branch the repo is on (or the one named), else None."""
    current = branch or head_branch(repo)
    return current if loop_paths.PROJECT_BRANCH.match(current or "") else None


def rule_final_pr2(repo, paths, branch):
    """Rule 7 for layout 2: a pull request from project/[split] needs a current [split]/project-verify.md, judged by
    project_verify on the split's folder, and about this branch."""
    split = os.path.join(paths["folder"], branch.split("/", 1)[1])
    if not os.path.isfile(os.path.join(split, loop_paths.SPLIT_FILE)):
        return [f"final pull request: {branch} is the branch of no split of this project ({split} has no split.md)."]
    try:
        found = project_verify.findings(split, repo)
        wrong = project_verify.read_status(split)["branch"] != branch
    except project_verify.CannotCheck as error:
        raise CannotCheck(str(error)) from error
    found = [f"the record is about another branch than {branch}."] * wrong + found
    return [f"final pull request: {line}" for line in found]


def rule_final_pr(repo, branch, target):
    """Rule 7: a pull request from a project/ branch into the default branch needs a current project-verify.md."""
    bases = named_bases(target)
    if bases and all(base not in default_names(repo) for base in bases):
        return []
    if specs_paths(repo).get("layout") == 2:
        return rule_final_pr2(repo, specs_paths(repo), branch)
    try:
        found = project_verify.findings(specs_paths(repo)["folder"], repo)
        wrong = project_verify.read_status(specs_paths(repo)["folder"])["branch"] != branch
    except project_verify.CannotCheck as error:
        raise CannotCheck(str(error)) from error
    found = [f"the record is about another branch than {branch}."] * wrong + found
    return [f"final pull request: {line}" for line in found]


def check(repo, event, command="", tests_commit=False, asked=False, message_known=True, head="HEAD", branch=None,
          target=None, agent=False):
    """Return the findings for an event; off a loop branch none, unless a pull request or merge check was asked for.

    A push check may judge any commit (head) as the named branch, so what is pushed is judged, not what is checked out.
    In project mode (an item.json in the spec folder) the base is the project branch and a pull request or merge is
    judged by its base branch, target: the name, a function that returns it when asked, or None when it is unknown.
    With agent (a command the hook judges), an item opens no pull request (rule 6): the step merges it.
    """
    named = BRANCH.match(branch or "")
    name = loop_branch(repo) if branch is None else named.group(1) if named else None
    legacy = loop_paths.SPEC_FOLDER.match(name or "")
    number = legacy.group(1) if legacy else name
    if name is None:
        final = project_branch(repo, branch) if event == "pr" and known(repo) else None
        if final:
            return rule_final_pr(repo, final, target() if callable(target) else target)
        if asked and event in ("pr", "merge"):
            raise CannotCheck("not on a loop branch: nothing was checked")
        return []
    paths = specs_paths(repo)
    folder = spec_folder(paths, name)
    try:
        history = check_tests_locked.history_of(folder) if folder else None
    except check_tests_locked.HistoryUnreadable as error:
        raise CannotCheck(str(error)) from error
    item, fixed = item_of(folder, paths, history)
    layout2 = paths.get("layout") == 2
    if item:
        fixed += rule_project_approved2(folder) if layout2 else rule_project_approved(paths)
    if event == "base":
        ref = default_remote_ref(repo, paths)
        return fixed + rule_base_change(item, target, ref.split("/", 1)[1] if ref else None)
    base = base_commit(repo, paths, head, item)
    if event == "commit":
        pending = names(git(repo, "diff", "--name-only", "--no-renames", "-z", "HEAD"))
        pending += names(git(repo, "ls-files", "--others", "--exclude-standard", "-z"))
        findings = fixed + rule_no_loop_files(pending, paths) + rule_spec_first(folder, number, pending)
        findings += rule_no_secret_files(repo)
        findings += rule_lock_kept(folder, history, repo=repo)
        if item:
            findings += rule_project_lock2(repo, paths, folder, name, pending) if layout2 \
                else rule_project_lock(repo, folder, item_number(name), pending)
        if has_lock(folder):
            findings += rule_lock_file(repo, folder, against_head=False)
        elif message_known and not (tests_commit or re.search(r"\[\d+\] T\d+ tests:", command)):
            findings += rule_tests_locked(repo, base, against_head=False)
        return findings
    changed = names(git(repo, "diff", "--name-only", "--no-renames", "-z", base, head))
    findings = fixed + rule_lock_kept(folder, history, repo=repo)
    findings += (rule_lock_file(repo, folder, True, head) if has_lock(folder)
                 else rule_tests_locked(repo, base, True, head))
    findings += rule_no_loop_files(changed, paths)
    findings += rule_no_secret_files(repo, base, head)
    findings += rule_spec_first(folder, number, changed)
    if item:
        findings += rule_project_lock2(repo, paths, folder, name, changed, head, True) if layout2 \
            else rule_project_lock(repo, folder, item_number(name), changed, head, unparked=True)
    if event == "push":
        return findings
    if event == "merge" and not item:
        findings += rule_default_merge(repo, target() if callable(target) else target)
    if item:
        findings += rule_item_base(item, target() if callable(target) else target, event)
        findings += [gate_project_wire.ITEM_PR.format(base=item["base"])] if agent and event == "pr" else []
    findings += rule_verified(repo, folder, changed, merge=event == "merge")
    findings += rule_pushed(repo, changed)
    if event == "merge":
        findings += rule_base(repo, paths, changed, item) + rule_specs_recorded(paths, folder)
    return findings


def deny(reason):
    """Print the refusal in the form Claude Code and Copilot read from a pre-tool hook."""
    decision = {"permissionDecision": "deny", "permissionDecisionReason": reason}
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", **decision}, **decision}))


def program_name(token):
    """Return the program a word names: no folders (/ or \\), no .exe, .cmd or .bat; lower case when it had one."""
    name = re.split(r"[/\\]", token)[-1]
    bare = PROGRAM_SUFFIX.sub("", name)
    return bare.lower() if bare != name or WINDOWS else bare


def windows_word(text, index):
    """Say whether the unquoted word around a backslash looks like a Windows path (bash drops it elsewhere)."""
    start, end = index, index
    while start > 0 and not (text[start - 1].isspace() or text[start - 1] in ";&|()<>"):
        start -= 1
    while end < len(text) and not (text[end].isspace() or text[end] in ";&|()<>"):
        end += 1
    word = text[start:end]
    if re.search(r"(?:^|=)(?:[A-Za-z]:\\|\\\\|\.\.?\\)", word):
        return True
    parts = [part for part in word.split("\\") if part]
    return len(parts) >= 2 and ("/" in word or any("." in part for part in parts))


def keep_backslashes(text):
    """Double each unquoted backslash that is part of a Windows path, so the shell reading drops none of them.

    A backslash before a quote, a backslash, a semicolon, a space or another shell character keeps its shell meaning.
    """
    out, quote, index = [], None, 0
    while index < len(text):
        char = text[index]
        if quote:
            if char == "\\" and quote == '"':
                out.append(text[index:index + 2])
                index += 2
                continue
            quote = None if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char == "\\":
            following = text[index + 1:index + 2]
            starts = index == 0 or text[index - 1].isspace() or text[index - 1] in ";&|()<>"
            if starts and following == "\\" and WINDOWS_PATH_CHAR.match(text[index + 2:index + 3] or " "):
                out.append("\\" * 4)
                index += 2
                continue
            if WINDOWS_PATH_CHAR.match(following or " ") and windows_word(text, index):
                out.append("\\")
        out.append(char)
        index += 1
    return "".join(out)


def split_words(text, windows=None):
    """Return a shell fragment split into words; raise ValueError when its quoting cannot be read.

    On Windows (or with windows set) a backslash that is part of a path stays in the word.
    """
    windows = gate_readings.keeps_backslashes(WINDOWS) if windows is None else windows
    return shlex.split(keep_backslashes(text) if windows else text)


def words(text, windows=None):
    """Return a shell fragment split into words; whitespace-split when its quoting cannot be read."""
    try:
        return split_words(text, windows)
    except ValueError:
        return text.split()


def comment_at(text, index):
    """Say whether the # at index starts a shell comment: it begins a word (after a space, ; & | or a parenthesis)."""
    if text[index] != "#":
        return False
    if index == 0:
        return True
    slashes = len(text[:index - 1]) - len(text[:index - 1].rstrip("\\"))
    return text[index - 1] in " \t\n;&|()" and slashes % 2 == 0


def uncommented(line):
    """Return a line without its trailing shell comment; a # inside quotes or in the middle of a word is no comment."""
    quote, index = None, 0
    while index < len(line):
        char = line[index]
        if char == "\\" and quote != "'":
            index += 1
        elif quote:
            quote = None if char == quote else quote
        elif char in "'\"":
            quote = char
        elif comment_at(line, index):
            return line[:index]
        index += 1
    return line


def ansi_quotes(text):
    """Return (start, end, kind) of each unquoted $'...' (ANSI-C) or $"..." (locale) word part in a command fragment."""
    found, quote, index = [], None, 0
    while index < len(text):
        char = text[index]
        if char == "\\" and quote != "'":
            index += 2
            continue
        if quote:
            quote = None if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char == "$" and text[index + 1:index + 2] in ("'", '"'):
            kind, end = text[index + 1], index + 2
            while end < len(text) and text[end] != kind:
                end += 2 if text[end] == "\\" else 1
            found.append((index, end, kind))
            index = end
        index += 1
    return found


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
    """Return (depth change, text, redirection targets) pieces: the command cut at unquoted ; && || | & newlines, ().

    Redirections (>file, 2>&1, &>file, |&) are left out of the text: they are not the command's arguments. The files
    an output redirection writes are kept, as the third item, for the check on the loop's git hooks.
    """
    pieces, text, quote, index, targets = [], "", None, 0, []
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
        elif comment_at(command, index):
            end = command.find("\n", index)
            index = len(command) if end < 0 else end
            continue
        elif char in "<>" and command[index + 1:index + 2] == "(" and command[index - 1:index] != char:
            end = closing(command, index + 2)  # <(...) and >(...): commands of their own, one word of this command
            pieces += [(1, "", []), *simple_commands(command[index + 2:end]), (-1, "", [])]
            text += "" if command[:index].rstrip()[-1:] in ("<", ">") else PROCESS_FILE  # `< <(..)` is no word
            index = end + 1
            continue
        elif char in "<>" or char == "&" and command[index + 1:index + 2] == ">" and command[index - 1:index] != "&":
            text = re.sub(r"(?<!\S)\d+$", "", text)
            found, end = REDIRECT.match(command, index), redirect_end(command, index)
            written = command[found.end():end].strip() if ">" in found.group(0) and not found.group(1) else ""
            if written and not written.startswith("("):
                targets += words(written)[:1]
            index = end
            continue
        elif char == "&" and command[index - 1:index] == "|":
            pass
        elif char in ";|&\n()":
            pieces.append((0, text, targets))
            targets = []
            if char in "()":
                pieces.append((1 if char == "(" else -1, "", []))
            text = ""
        else:
            text += char
        index += 1
    pieces.append((0, text, targets))
    return pieces


def split_heredocs(command):
    """Return (the command with every heredoc body removed, those bodies): the lines are data, not commands.

    In a body whose delimiter is not quoted bash runs each $(...) and backtick, so those are kept as a line of
    their own after the command, where they are read like any other substitution.
    """
    kept, bodies, waiting, runs = [], [], [], []
    for line in command.split("\n"):
        if waiting:
            if line.strip() == waiting[0][0]:
                waiting.pop(0)
            else:
                bodies.append(line)
                runs += heredoc_substitutions(line) if not waiting[0][1] else []
            continue
        kept.append(line)
        waiting = [(found.group(2), found.group(1)) for found in
                   HEREDOC.finditer(uncommented(line).replace("<<<", "   "))]
    kept += [": " + " ".join(f"$({text})" for text in runs)] if runs else []
    return "\n".join(kept), bodies


def heredoc_substitutions(line):
    """Return the $(...) and backtick commands bash runs in a line of an unquoted heredoc, where quotes are text."""
    masked = line.replace("'", "\x01").replace('"', "\x02")
    return [text.replace("\x01", "'").replace("\x02", '"') for text in substitutions(masked)]


def without_heredocs(command):
    """Return the command with every heredoc body removed."""
    return split_heredocs(command)[0]


def expand(word, variables, home=False):
    """Return the word with $NAME and ${NAME} filled from the command's own assignments and the environment."""
    def fill(found):
        value = variables.get(found.group(1) or found.group(2), os.environ.get(found.group(1) or found.group(2)))
        return found.group(0) if value is None else value
    word = VARIABLE.sub(fill, word)
    return os.path.expanduser(word) if home else word


def assigned(tokens):
    """Return {name: value} when the words only set variables (after an optional export), else None."""
    found = {}
    declared = tokens[:1] and tokens[0] in ("export", "declare", "typeset", "readonly")  # all set a variable
    for token in [word for word in tokens[1:] if not word.startswith("-")] if declared else tokens:
        match = ASSIGN.match(token)
        if not match:
            return None
        found[match.group(1)] = match.group(2)
    return found or None


def unwrapped(tokens, env=None):
    """Return a simple command's words without leading shell keywords, wrappers, their flags and assignments.

    The NAME=value words it drops are noted in env when one is given.
    """
    while tokens:
        name = program_name(tokens[0])
        if tokens[0] in KEYWORDS or re.match(r"^\w+=", tokens[0]):
            match = ASSIGN.match(tokens[0])
            if match and env is not None:
                env[match.group(1)] = match.group(2)
            tokens = tokens[1:]
        elif tokens[0] == "function" and len(tokens) > 1:
            tokens = tokens[2:]
        elif name in WRAPPERS:
            rest = gate_wrappers.unwrap(name, tokens[1:], words)
            if rest is None:
                return [WRAPPED, name, *tokens[1:]]
            tokens = rest
        else:
            break
    return tokens


def settled(tokens, variables, env=None):
    """Return a command's words unwrapped, with its program word and every $NAME that is known filled in."""
    for _ in range(4):
        tokens = unwrapped(tokens, env)
        if not tokens or "$" not in tokens[0] or "$(" in tokens[0]:
            break
        value = expand(tokens[0], variables)
        if "$" in value:
            break
        tokens = words(value) + tokens[1:]
    return [expand(token, variables) for token in tokens]


def carried(tokens):
    """Return the commands a launcher runs: what follows xargs or parallel, and each find -exec."""
    program, rest, found = program_name(tokens[0]), tokens[1:], []
    if program in ("xargs", "parallel"):
        values, index = XARGS_VALUES if program == "xargs" else PARALLEL_VALUES, 0
        while index < len(rest) and rest[index].startswith("-"):
            index += 2 if rest[index] in values else 1
        stop = next((at for at, token in enumerate(rest) if token in (":::", "::::") and at >= index), len(rest))
        found = [rest[index:stop]] if rest[index:stop] else []
        if program == "parallel" and len(found) == 1 and len(found[0]) == 1 and " " in found[0][0]:
            found = [words(found[0][0])]
    elif program == "find":
        index = 0
        while index < len(rest):
            if rest[index] in FIND_RUNS:
                end = next((at for at in range(index + 1, len(rest)) if rest[at] in (";", "+")), len(rest))
                found.append(rest[index + 1:end])
                index = end
            index += 1
    return found


def shell_arguments(rest):
    """Return (index of the first word after a shell's options, whether -c was given, whether -s was given)."""
    index, command, stdin = 0, False, False
    while index < len(rest):
        token = rest[index]
        if token == "--":
            index += 1
            break
        if len(token) < 2 or token[0] not in "-+":
            break
        index += 1
        if token.startswith("--"):
            index += 1 if token in ("--rcfile", "--init-file") else 0
            continue
        for letter in token[1:]:
            index += 1 if letter in "oO" else 0
            command = command or letter == "c" and token[0] == "-"
            stdin = stdin or letter == "s" and token[0] == "-"
    return index, command, stdin


def inner_command(tokens):
    """Return the command text a shell -c or an eval runs, or None when the words are neither."""
    program, rest = program_name(tokens[0]), tokens[1:]
    if program == "eval":
        return " ".join(rest)
    if program in SHELLS:
        index, command, _ = shell_arguments(rest)
        if command and index < len(rest):
            return rest[index]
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


def option_pairs(options):
    """Return (flag, value) for each option of git itself that takes a value: -C and -c attached or apart, --x=y."""
    pairs, index = [], 0
    while index < len(options):
        token = options[index]
        index += 1
        flag, value = token, None
        if token.startswith("--"):
            flag, _, value = token.partition("=") if "=" in token else (token, "", None)
        elif token[:2] in ("-C", "-c") and len(token) > 2:
            flag, value = token[:2], token[2:]
        if flag in GIT_VALUE_FLAGS:
            if value is None and index < len(options):
                value, index = options[index], index + 1
            if value is not None:
                pairs.append((flag, value))
    return pairs


def drive_path(value):
    """Return a Git Bash drive path /c/x as C:/x on Windows; any other value, and any value elsewhere, unchanged."""
    found = re.match(r"/([A-Za-z])(?:/(.*))?$", value, re.DOTALL) if os.name == "nt" else None
    return f"{found.group(1).upper()}:/{found.group(2) or ''}" if found else value


def git_folder(cwd, tokens):
    """Return (the folder a git command acts on, whether it was readable): each -C, then --work-tree or --git-dir."""
    folder, work_tree, git_dir, resolved = cwd, None, None, True
    for token, value in option_pairs(tokens):
        if token in ("-C", "--work-tree", "--git-dir") and value:
            value = drive_path(os.path.expanduser(value))
            if EXPANSION.search(value):
                resolved = False
            elif token == "-C":
                folder = os.path.join(folder, value)
            elif token == "--work-tree":
                work_tree = value
            else:
                git_dir = value.rstrip("/\\")
    if work_tree:
        return os.path.realpath(os.path.join(folder, work_tree)), resolved
    if git_dir:
        path = os.path.realpath(os.path.join(folder, git_dir))
        return (os.path.dirname(path) if os.path.basename(path) == ".git" else path), resolved
    return folder, resolved


def cd_target(tokens):
    """Return the folder a cd or pushd names, past its options and a --; None when it names none."""
    rest = tokens[1:]
    for index, token in enumerate(rest):
        if token == "--":
            return rest[index + 1] if index + 1 < len(rest) else None
        if not token.startswith("-") or token == "-":
            return token
    return None


def closing(text, start):
    """Return where the parenthesis opened just before start closes, quotes respected; the end when it never does."""
    depth, quote, index = 1, None, start
    while index < len(text):
        char = text[index]
        if char == "\\" and quote != "'":
            index += 1
        elif quote:
            quote = None if char == quote else quote
        elif char in "'\"":
            quote = char
        elif comment_at(text, index):
            end = text.find("\n", index)
            index = len(text) if end < 0 else end
            continue
        elif char in "()":
            depth += 1 if char == "(" else -1
            if depth == 0:
                return index
        index += 1
    return len(text)


def substitutions(text):
    """Return the command texts inside $( ) and backticks of a command fragment, except within single quotes."""
    found, index, single, double = [], 0, False, False
    while index < len(text):
        char = text[index]
        if char == "\\" and not single:
            index += 1
        elif single:
            single = char != "'"
        elif char == "'" and not double:
            single = True
        elif char == "#" and not double and comment_at(text, index):
            end = text.find("\n", index)
            index = len(text) if end < 0 else end
            continue
        elif char == '"':
            double = not double
        elif char == "$" and text[index + 1:index + 2] == "(" and text[index + 2:index + 3] != "(":
            end = closing(text, index + 2)
            found.append(text[index + 2:end])
            index = end
        elif char == "`":
            end = text.find("`", index + 1)
            end = len(text) if end < 0 else end
            found.append(text[index + 1:end])
            index = end
        index += 1
    return found


def config_options(source, variables):
    """Return the -c options the environment sets: GIT_CONFIG_PARAMETERS, and GIT_CONFIG_COUNT with KEY_n, VALUE_n."""
    given = []
    if source.get("GIT_CONFIG_PARAMETERS"):
        text = expand(source["GIT_CONFIG_PARAMETERS"], variables)
        try:
            given += shlex.split(text)
        except ValueError:
            given += text.split()
    try:
        count = min(int(expand(source.get("GIT_CONFIG_COUNT") or "0", variables)), 64)
    except ValueError:
        count = 0
    for number in range(count):
        key = source.get(f"GIT_CONFIG_KEY_{number}")
        if key:
            given.append(f"{expand(key, variables)}={expand(source.get(f'GIT_CONFIG_VALUE_{number}', ''), variables)}")
    return [word for item in given if item for word in ("-c", item)]


def with_git_env(tokens, env, variables):
    """Return a git command's words with its GIT_WORK_TREE, GIT_DIR and git config variables as the options they are."""
    given = [f"{flag}={expand(env.get(name) or variables.get(name), variables)}"
             for name, flag in GIT_ENV if env.get(name) or variables.get(name)]
    sets = [word for name in CONFIG_ENV if env.get(name) or variables.get(name)
            for word in ("-c", f"engineeringloop.envset={name}")]
    values = [word for name in gate_layout2.GLOBAL_NAMES if env.get(name)
              for word in ("-c", f"engineeringloop.envvalue={name}={env[name]}")]  # read by account_git_config
    return [tokens[0], *given, *config_options({**variables, **env}, variables), *sets, *values, *tokens[1:]]


def moved_to(cwd, target):
    """Return the folder a cd or pushd leads to; the same folder when the target holds a variable that is not set.

    A target with a glob goes where the glob leads when it matches one folder (bash hands cd the matches: two or more
    are an error and it stays where it is)."""
    path = drive_path(os.path.expanduser(os.path.expandvars(target)))
    if "$" in path:
        return cwd
    where = os.path.join(cwd, path)
    if gate_layout2.GLOB.search(path):
        matches = glob.glob(where)
        return matches[0] if len(matches) == 1 else cwd
    return where


def named_branches(kind, args):
    """Return the loop branches a gh pr create or merge names: the value of --head, or a merge's own argument."""
    found = []
    for index, token in enumerate(args):
        value = None
        if token in ("--head", "-H") and index + 1 < len(args):
            value = args[index + 1]
        elif token.startswith("--head="):
            value = token.split("=", 1)[1]
        elif kind in ("merge", "edit") and not token.startswith("-") and (
                index == 0 or args[index - 1] not in (MERGE_VALUE_FLAGS if kind == "merge" else EDIT_VALUE_FLAGS)):
            value = token
        named = (LOOP_REF.match(value) or (PROJECT_REF.match(value) if kind == "create" else None)) if value else None
        if named:
            found.append(named.group(1))
    return found


def stdin_push(run):
    """Say whether a command that xargs or parallel runs is a git push, or git with no subcommand written out."""
    program = program_name(run[0])
    if program in ("git-push", "git-send-pack", "git-http-push"):
        return True
    return program == "git" and subcommand(run[1:], GIT_VALUE_FLAGS)[1] in (None, "push", "send-pack", "http-push")


PREVIOUS_FOLDER = re.compile(r"\$\{OLDPWD(?::?[-=+?][^}]*)?\}|\$OLDPWD\b|(?<![^\s=:'\"(])~-(?=[/\s'\")]|$)")
CD_SEARCH = re.compile(r"""\bCDPATH=(?:"([^"]*)"|'([^']*)'|([^\s;&|)]*))""")


def cd_search_path(command, variables):
    """Return the CDPATH a cd may search: the line's own assignments, the environment's, as one list of folders."""
    found = [value for value in (variables.get("CDPATH"), os.environ.get("CDPATH")) if value]
    found += [next(part for part in match.groups() if part is not None) for match in CD_SEARCH.finditer(command)]
    return [entry for value in found for entry in value.split(os.pathsep)] if found else []


def cd_destinations(cwd, target, cdpath):
    """Return the folders a cd to target may reach: where it points from cwd, and, when CDPATH is set and the target is
    a plain relative name (not /x, ./x, ../x or ~), the same name under every CDPATH entry (an empty one is cwd)."""
    first = moved_to(cwd, target)
    if not cdpath or target.startswith(("/", "~", "./", "../")) or target in (".", ".."):
        return [first]
    places = [first]
    for entry in cdpath:
        base = os.path.join(cwd, os.path.expanduser(entry)) if entry else cwd
        places.append(moved_to(base, target))
    return list(dict.fromkeys(places))


def programs(command, cwd, variables=None, moves=None):
    """Return (words, folder, text) for each simple command, following cd, pushd, subshells, shell -c and launchers.

    The files an output redirection writes come as a command of their own: REDIRECTED followed by the files.
    A cd whose folder a command substitution builds is returned too, with its words, so the caller can say it lost the
    folder. A command substitution inside a piece is read as a command of its own, in the folder the piece runs in.
    `moves`, when a list is given, gets (["cd", target], folder it runs in, text) of every cd and pushd (nested ones
    too), so their words are judged where they are written, not from the folder the line began in.
    """
    found, stack = [], []
    variables = {} if variables is None else variables
    command = gate_lines.joined(command)

    def add(tokens, folder, text):
        """Record a command, or the commands it runs: a shell -c, an eval, a trap, xargs, parallel, find -exec."""
        if program_name(tokens[0]) == "trap" and tokens[1:2] and not tokens[1].startswith("-"):
            found.append(([SCRIPT, tokens[1]], folder, text))  # a trap's string is a script, run later
            if only_expansions(tokens[1]):
                found.append(([BUILT, tokens[1]], folder, text))
            found.extend(programs(tokens[1], folder, variables, moves))
        inner = inner_command(tokens)
        if inner:
            if gate_unread.positional(tokens, program_name):
                found.append(([POSITIONAL, program_name(tokens[0])], folder, text))
            found.append(([SCRIPT, inner], folder, text))
            if only_expansions(inner):
                found.append(([BUILT, inner], folder, text))
            found.extend(programs(inner, folder, variables, moves))
        elif program_name(tokens[0]) == "parallel" and ":::" in tokens:
            for line in gate_wrappers.parallel_commands(tokens[1:], PARALLEL_VALUES):
                found.extend(programs(line, folder, variables, moves))
        elif carried(tokens):
            if program_name(tokens[0]) == "find":
                found.append((tokens, folder, text))  # its own words still name what -exec or -delete acts on
            for run in carried(tokens):
                run = settled(run, variables)
                if run and program_name(tokens[0]) in ("xargs", "parallel"):
                    found.append(([CARRIED, *run], folder, text))
                if run and program_name(tokens[0]) in ("xargs", "parallel") and stdin_push(run):
                    found.append(([STDIN_PUSH], folder, text))
                if run and program_name(tokens[0]) in ("xargs", "parallel") and stdin_config(run):
                    found.append(([STDIN_CONFIG], folder, text))
                if run and program_name(tokens[0]) == "xargs" and xargs_git_unreadable(tokens[1:], run):
                    found.append(([STDIN_GIT], folder, text))
                if run and program_name(tokens[0]) == "xargs" and gate_unread.runs_shell(run, program_name):
                    found.append(([XARGS_SHELL], folder, text))
                if run:
                    add(run, folder, text)
        else:
            found.append((tokens, folder, text))

    held_text = run_time_bindings(command)  # the here-string of a read is cut from a simple command's text
    states, seen = {cwd: None}, [cwd]  # folder -> the folder before it (OLDPWD) or None; every folder visited
    cdpath = cd_search_path(command, variables)

    def previous(old):
        """Return the folders OLDPWD may be: the one tracked, else every folder the line has been in and the
        environment's own OLDPWD."""
        listed = [os.environ["OLDPWD"]] if os.environ.get("OLDPWD") else []
        return [old] if old else list(dict.fromkeys([*seen, *listed]))

    def step(cwd, old, text, written):
        """Judge one simple command run in one folder; return the (folder, previous folder) pairs it leaves behind."""
        if PREVIOUS_FOLDER.search(text) or any(PREVIOUS_FOLDER.search(name) for name in written):
            left = []  # ~-, $OLDPWD, ${OLDPWD} and ${OLDPWD:?}: the folder before (in a redirect's target too)
            for place in previous(old):
                left += step(cwd, old, PREVIOUS_FOLDER.sub(lambda _: place, text),
                             [PREVIOUS_FOLDER.sub(lambda _: place, name) for name in written])
            return left
        variables["PWD"] = cwd  # $PWD and ${PWD} are the command's own folder, never the hook process's
        if written:
            found.append(([REDIRECTED, *(expand(name, variables, home=True) for name in written)], cwd, text))
        for inside in substitutions(text):
            found.extend(programs(inside, cwd, dict(variables), moves))
        try:
            raw = split_words(text)
        except ValueError:
            raw = text.split()
            found.append(([UNPARSED, text], cwd, text))
        setting = assigned(raw)
        if setting:
            found.extend([([COMMAND_ENV, name, value], cwd, text) for name, value in setting.items()
                          if gate_commands.env_refusal(name, value)])
            variables.update({name: value for name, value in setting.items() if not EXPANSION.search(value)})
            gate_step_env.noted(variables, setting)
            return [(cwd, old)]
        if program_name(raw[0] if raw else "") in ("read", "printf"):  # printf -v NAME 'lit', read NAME <<< lit
            variables.update({name: value for name, value in held_text.items() if re.search(rf"\b{name}\b", text)})
        env = {}
        tokens = settled(raw, variables, env)
        if tokens[:1] == ["unset"]:
            gate_step_env.noted(variables, unset=tokens[1:])
        stepped = gate_step_env.changed(raw, tokens, env, variables)
        if stepped:
            found.append(([STEP_ENV, *stepped], cwd, text))
        found.extend([([COMMAND_ENV, name, value], cwd, text) for name, value in env.items()
                      if gate_commands.env_refusal(name, value)])
        target = cd_target(tokens) if tokens[:1] in (["cd"], ["pushd"]) else None
        if tokens[:1] == ["popd"] or (tokens[:1] == ["pushd"] and target is None):
            return [(place, None) for place in seen]  # the directory stack is not tracked: any folder visited
        if target is None and tokens[:1] == ["cd"]:
            found.append((tokens, cwd, text))  # a bare cd goes to the home folder; it still counts as a cd
            return [(moved_to(cwd, "~"), cwd)]
        if target is not None:
            built = "$(" in target or "`" in target
            if built:
                found.append((tokens, cwd, text))
                return [(cwd, old)]
            if moves is not None:
                moves.append((["cd", target], cwd, text))
            if target == "-":
                return [(place, cwd) for place in previous(old)]
            return [(place, cwd) for place in cd_destinations(cwd, target, cdpath)]
        if tokens:
            if program_name(tokens[0]) == "git":
                moves_global = bool(env) and set(env) <= set(gate_layout2.GLOBAL_NAMES) and "--global" in tokens[1:] \
                    and "config" in tokens[1:]  # HOME= or GIT_CONFIG_GLOBAL= on `git config --global`: judged by file
                if (not moves_global and any(name not in PLAIN_ENV and not gate_commands.quiet(name, value)
                                             for name, value in env.items())) \
                        or any(name.startswith("GIT_") and name not in PLAIN_ENV
                               and not gate_commands.quiet(name, value) for name, value in variables.items()):
                    found.append(([ENV_SET], cwd, text))
                tokens = with_git_env(tokens, env, variables)
            elif program_name(tokens[0]) == "gh" and gh_repo(tokens) is None:
                named = env.get("GH_REPO") or variables.get("GH_REPO") or os.environ.get("GH_REPO")
                tokens = [tokens[0], "-R", named, *tokens[1:]] if named else tokens
            add(tokens, cwd, text)
        return [(cwd, old)]

    for depth, text, written in simple_commands(without_heredocs(command)):
        if depth == 1:
            stack.append(dict(states))
            continue
        if depth == -1:
            states = stack.pop() if stack else states
            continue
        moved = {}
        for here, before in list(states.items()):
            for place, last in step(here, before, text, written):
                moved[place] = last if moved.get(place, last) == last else None
                if place not in seen:
                    seen.append(place)
        states = moved
    return found


def gh_repo(tokens):
    """Return the repository a gh command names with -R or --repo, else None."""
    for index, token in enumerate(tokens):
        if token in GH_VALUE_FLAGS and index + 1 < len(tokens):
            return tokens[index + 1]
        if token.startswith("--repo="):
            return token.split("=", 1)[1]
    return None


def api_path(token):
    """Return a gh api path argument tidied for matching: percent-decoding undone, no host, no doubled slashes."""
    head, mark, tail = token.partition("?")
    if token.startswith("-") or "=" in head:
        return token
    for _ in range(3):
        decoded = urllib.parse.unquote(head)
        if decoded == head:
            break
        head = decoded
    head = re.sub(r"^https?://[^/]+/(?:api/v3/)?", "", head)
    return re.sub(r"/{2,}", "/", head).strip("/") + mark + tail


def api_method(args):
    """Return the method gh api uses, upper case: the last of -X, -XM, --method M and --method=M; None when none."""
    method = None
    for index, token in enumerate(args):
        if token in ("-X", "--method") and index + 1 < len(args):
            method = args[index + 1].upper()
        elif token.startswith("--method="):
            method = token.split("=", 1)[1].upper()
        elif re.match(r"^-X\w+$", token):
            method = token[2:].upper()
    return method


def is_graphql(args):
    """Say whether a gh api command calls the GraphQL endpoint: graphql, /graphql or a URL ending in it."""
    return any(GRAPHQL_PATH.search(api_path(token).lower()) for token in args)


def gh_slug(tokens):
    """Return the repository a gh command names: -R or --repo, a pull request URL, or a repos/OWNER/NAME api path."""
    named = gh_repo(tokens)
    if named:
        return named
    for token in tokens:
        link = PR_LINK.match(token)
        if link:
            return "/".join(link.groups()[:3])
    for token in tokens:
        found = re.match(r"^repos/([^/]+)/([^/?]+)", api_path(token))
        if found:
            return "/".join(found.groups())
    return None


def allowed_ansi(text, spot):
    """Say whether a $'...' is only a commit message: the value of -m or --message, which says nothing to judge."""
    start, end, kind = spot
    return kind == "'" and bool(re.search(r"(?:^|\s)(?:-m|--message)\s+$", text[:start])) and (
        text[end + 1:end + 2] in ("", " ", "\t", "\n"))


def merge_target(args):
    """Return the pull request a gh pr merge names by number or URL, or None when it names a branch or nothing."""
    for index, token in enumerate(args):
        if not token.startswith("-") and (index == 0 or args[index - 1] not in MERGE_VALUE_FLAGS):
            return token if re.fullmatch(r"\d+", token) or PULL_URL.match(token) else None
    return None


def merge_operand(args):
    """Return what a gh pr merge names (a number, a URL or a branch), or None when it names nothing."""
    for index, token in enumerate(args):
        if not token.startswith("-") and (index == 0 or args[index - 1] not in MERGE_VALUE_FLAGS):
            return token
    return None


def pr_base(args):
    """Return every base branch a gh pr create or edit names with --base or -B, in the order named."""
    found = []
    for index, token in enumerate(args):
        if token in ("--base", "-B") and index + 1 < len(args):
            found.append(args[index + 1])
        elif token.startswith("--base="):
            found.append(token.split("=", 1)[1])
        elif re.match(r"^-B[^-]", token):
            found.append(token[2:].lstrip("="))
    return found


def edit_target(args):
    """Return the pull request a gh pr edit names (a number, a URL or a branch), or None when it names none."""
    for index, token in enumerate(args):
        if not token.startswith("-") and (index == 0 or args[index - 1] not in EDIT_VALUE_FLAGS):
            return token
    return None


def api_values(args, files, key):
    """Return the values a gh api command sets for a key: -f/-F/--field/--raw-field key=..., or one in a JSON body."""
    found = []
    for index, token in enumerate(args):
        field = None
        if token in ("-f", "-F", "--field", "--raw-field") and index + 1 < len(args):
            field = args[index + 1]
        elif re.match(r"^--(?:raw-)?field=", token):
            field = token.split("=", 1)[1]
        elif re.match(r"^-[fF][^-]", token):
            field = token[2:]
        if field and field.startswith(key + "="):
            found.append(field[len(key) + 1:])
    for text in files:
        try:
            body = json.loads(text)
        except ValueError:
            continue
        if isinstance(body, dict) and isinstance(body.get(key), str):
            found.append(body[key])
    return found


CHECKS_REFUSAL = ("gh api writes a commit status, a check run or a check suite, or resolves a review thread: no agent "
                "does that. Only a person does.")
REVIEW_REFUSAL = ("gh api writes a pull request review: no agent posts a review. Reply to a review comment or an "
                  "issue comment instead.")
APPROVE_REFUSAL = "gh pr review --approve and an API review with event=APPROVE: no agent approves a pull request."


def approves(args):
    """Say whether gh pr review arguments approve: --approve, or -a alone or bundled before a value flag."""
    skip = False
    for token in args:
        if skip:
            skip = False
        elif token == "--approve" or token == "--approve=true":
            return True
        elif token.startswith("-") and not token.startswith("--"):
            for position, letter in enumerate(token[1:], 1):
                if letter == "a":
                    return True
                if letter in "bFR":
                    skip = position == len(token) - 1
                    break
        elif token in ("--body", "--body-file", "--repo"):
            skip = True
    return False


def api_bases(args, files):
    """Return the base values a gh api command sets: -f/-F/--field/--raw-field base=..., or a base in a JSON body."""
    return api_values(args, files, "base")


def only_expansions(text):
    """Say whether a command text is nothing but $(...), backticks, $VAR or ${VAR}: a script built at run time."""
    rest = re.sub(r"`[^`]*`", "", text)
    previous = None
    while previous != rest:
        previous = rest
        rest = re.sub(r"\$\([^()]*\)|\$\{[^{}]*\}|\$\w+|\$[@*#?!-]", "", rest)
    return bool(text.strip()) and not rest.strip(" \t\n\"'")


def loop_refs(repo):
    """Return the local loop/NNN- branches of a repo."""
    listed = git(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads/loop/", check=False) or ""
    return [name for name in listed.split() if BRANCH.match(name)]


def letters(args, values=""):
    """Return the short-option letters in the arguments, each bundle read up to a letter that takes a value."""
    found = set()
    for token in args:
        if token == "--":
            break
        if token.startswith("-") and not token.startswith("--"):
            for letter in token[1:]:
                found.add(letter)
                if letter in values:
                    break
    return found


def flag_values(args, short, long):
    """Return the values given to a short flag (-B x, -Bx) or a long flag (--force-create x, --force-create=x)."""
    found = []
    for at, token in enumerate(args):
        if token == f"-{short}" or token == f"--{long}":
            found += args[at + 1:at + 2]
        elif token.startswith(f"-{short}") and not token.startswith("--"):
            found.append(token[2:])
        elif token.startswith(f"--{long}="):
            found.append(token.partition("=")[2])
    return found


def rewritten_ref(word, args, repo):
    """Return the loop branch a git command rewrites, moves or deletes (branch -f, checkout -B, ...), else None."""
    given = letters(args)
    if word == "branch":
        if gate_gitargs.given(word, args, "delete-merged"):  # git 2.56: deletes the branches a pattern matches
            return "the branches --delete-merged matches"
        named = gate_gitargs.operands(word, args)
        moving, copying = gate_gitargs.given(word, args, "move", "M"), gate_gitargs.given(word, args, "copy", "C")
        picked = named if moving or gate_gitargs.given(word, args, "delete", "D") else []
        if moving and len(named) == 1:  # git branch -m <new> renames the branch checked out
            picked = [head_branch(repo), *named]
        onto = named[-1:] if moving or copying else named[:1] if gate_gitargs.given(word, args, "force") else []
        defaults = default_names(repo) if picked or onto else ()
        return next((name for name in picked + onto if LOOP_PREFIX.match(name)), None) or next(
            (name for name in onto + picked if HEADS.sub("", name) in defaults), None)
    if word in ("checkout", "switch"):
        names = gate_gitargs.values(word, args, "B", "force-create")
        existing, defaults = loop_refs(repo), default_names(repo) if names else ()
        return next((name for name in names if LOOP_PREFIX.match(name) and HEADS.sub("", name) in existing
                     or HEADS.sub("", name) in defaults), None)
    if word == "symbolic-ref":
        named = operands(args, "m", ("-m",))
        deleting = bool(given & set("d") or "--delete" in args)
        default = bool(named) and named[0].startswith("refs/heads/") and HEADS.sub("", named[0]) in default_names(
            repo)
        if named and (named[0] == "HEAD" or LOOP_PREFIX.match(named[0]) or default) and (len(named) > 1 or deleting):
            return named[0]
    if word == "update-ref":
        named = operands(args, "m", ("-m",))
        if "--stdin" in args:
            return "--stdin"
        if not named:
            return None
        ref = named[0] if named[0] != "HEAD" else "refs/heads/" + head_branch(repo)
        branch = ref[len("refs/heads/"):] if ref.startswith("refs/heads/") else None
        return named[0] if branch and (LOOP_PREFIX.match(branch) or branch in default_names(repo)) else None
    if word == "worktree" and args[:1] == ["add"]:
        reset = gate_gitargs.values(word, args, "B")
        defaults = default_names(repo) if reset else ()
        return next((name for name in gate_gitargs.values(word, args, "b") + reset if LOOP_PREFIX.match(name)), None) \
            or next((name for name in reset if HEADS.sub("", name) in defaults), None)
    if word == "push":
        deleting = any(name == "delete" for name, _ in gate_options.read("push", args)[0])
        for spec in push_operands(args):
            source, colon, destination = spec.lstrip("+").partition(":")
            target = (destination if colon else source) if deleting or colon and not source else None
            if target and HEADS.sub("", target).startswith("loop/"):  # any name under loop/, not only a valid one
                return target
    if word in ("fetch", "pull"):
        for spec in operands(args, "", ("--depth", "--upload-pack", "--receive-pack", "--jobs", "-j")):
            destination = spec.lstrip("+").partition(":")[2]
            if destination and LOOP_PREFIX.match(destination):
                return destination
    return None


def branch_switch(word, args, repo):
    """Return the branch a checkout or switch moves to ("" when it names none), None when it switches nothing.

    A path restore is no switch: checkout -- <paths>, <tree> -- <paths>, <tree> <paths>, a path no commit is named.
    """
    if word == "switch":
        made = gate_gitargs.values(word, args, "create", "force-create", "orphan")
        given = gate_gitargs.operands(word, args)
        return made[0] if made else local_branch(repo, given[0] if given else "")
    if word != "checkout" or gate_gitargs.given(word, args, "patch") or {"-h", "--help"} & set(args):
        return None
    made = gate_gitargs.values(word, args, "b", "B", "orphan")
    if made:
        return made[0]
    if gate_gitargs.given(word, args, "detach"):
        return ""
    if gate_gitargs.read(word, args).paths:
        return None
    given = gate_gitargs.operands(word, args)
    if not given or given[0] in ("HEAD", "@"):
        return None
    if len(given) > 1 and "--" not in args:
        return None
    if not subprocess_ok(repo, "rev-parse", "--verify", "--quiet", f"{given[0]}^{{commit}}") and os.path.exists(
            os.path.join(repo, given[0])):
        return None
    if gate_gitargs.given(word, args, "track") and "/" in given[0]:
        return given[0].partition("/")[2]
    return local_branch(repo, given[0])


def creates_from(word, args):
    """Say whether a checkout or switch creates a branch from a start point or with --track: it gets an upstream."""
    if word not in ("switch", "checkout"):
        return False
    made = gate_gitargs.values(word, args, "create", "force-create", "b", "B", "orphan")
    given = gate_gitargs.operands(word, args)
    return bool(made and (given or gate_gitargs.given(word, args, "track")))


def local_branch(repo, name):
    """Return the name when it is a local branch, else "": a tag, a commit or a remote branch detaches HEAD."""
    return name if name and subprocess_ok(repo, "show-ref", "--verify", "--quiet", f"refs/heads/{name}") else ""


def reads_head(args):
    """Say whether a git push sends the checked-out branch: no refspec, or HEAD or @ as a source."""
    if {"--all", "--mirror", "--tags", "--delete", "-d"} & set(args):
        return False
    refspecs = push_operands(args)
    return not named_specs(args) or any(spec.lstrip("+").partition(":")[0] in ("HEAD", "@") for spec in refspecs)


def foreign_tree(word, args, repo):
    """Return the rev a reset, restore or checkout takes its tree from when it is not HEAD or behind it, else None."""
    revs = []
    if word == "reset":
        before = args[:args.index("--")] if "--" in args else args
        given = operands(before)
        if given:
            path = not subprocess_ok(repo, "rev-parse", "--verify", "--quiet", f"{given[0]}^{{commit}}")
            if not (path and "--" not in args and os.path.exists(os.path.join(repo, given[0]))):
                revs.append(given[0])
    elif word == "restore":
        revs += gate_gitargs.values(word, args, "source")
    elif word == "checkout":
        given = gate_gitargs.operands(word, args)
        if "--" in args:
            revs += given[:1]
        elif not gate_gitargs.given(word, args, "b", "B", "orphan"):
            if len(given) >= 2 or given and gate_gitargs.given(word, args, "patch"):
                revs.append(given[0])
    for rev in revs:
        if not subprocess_ok(repo, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}"):
            return f"{rev} (it names no commit)"
        if not subprocess_ok(repo, "merge-base", "--is-ancestor", rev, "HEAD"):
            return rev
    return None


def subprocess_ok(repo, *args):
    """Say whether a git command in the repo exits 0."""
    return git(repo, *args, check=False) is not None


def commit_event(word, args):
    """Say whether a git subcommand makes a commit or moves HEAD or a loop branch to one: judged like git commit."""
    flags = {token for token in args if token.startswith("--")}
    if word in ("commit", "commit-tree"):
        return True
    if word in ("merge", "cherry-pick", "revert", "am", "pull"):
        return not flags & {"--abort", "--quit"}
    if word in ("filter-branch", "replay"):
        return True
    if word == "rebase":  # --skip goes on replaying commits, so it is judged like --continue
        return not flags & {"--abort", "--quit", "--edit-todo", "--show-current-patch", "--help"}
    if word == "update-ref":
        named = [token for at, token in enumerate(args) if not token.startswith("-") and args[at - 1:at] != ["-m"]]
        ref = named[0] if named else ""
        return "--stdin" in flags or "-d" not in args and (ref == "HEAD" or ref.startswith("refs/heads/loop/"))
    return False


def config_pairs(args):
    """Return the key and values a git config command names, its subcommand and options left out (gate_config)."""
    return gate_config.parse(args).names


def config_alias(args):
    """Return (name, expansion) when a git config command defines an alias, else None."""
    parsed = gate_config.parse(args)
    given = parsed.names if parsed.action in (None, "set") else []
    found = re.fullmatch(r"alias\.(.+)", given[0], re.IGNORECASE) if len(given) >= 2 else None
    return (found.group(1).lower(), given[1]) if found else None


def sets_hooks_path(args):
    """Say whether a git config command writes core.hooksPath: sets, adds, replaces or unsets it."""
    parsed = gate_config.parse(args)
    return gate_config.key(parsed).lower() == "core.hookspath" and gate_config.writes(parsed)


def writes_config(args):
    """Say whether a git config command writes: a key and a value, or an unset, add, replace, edit or section change."""
    return gate_config.writes(gate_config.parse(args))


# The principle of every rule below that reads a git config command: any expansion the reader cannot resolve with
# certainty is treated as a run-time part, which can be anything, core.bare included. A value known from an assignment
# in the same line is resolved (and split as bash splits it) only while IFS is untouched; an unknown one, a quoted one
# in the key place, or any one with IFS changed, is a wildcard (a key) or a refusal (an option or a subcommand).
RUNTIME_PART = re.compile(r"\\.*|\$\{[^}]*\}?|\$\([^)]*\)?|\$\w+|\$[@*#?!$-]|`[^`]*`?|\[[^\]]*\]?|\{[^}]*\}?|[*?$`{\[]")
EXPANDED = re.compile(r"\$\{?(\w+)")
SUBSTITUTED = re.compile(r"\$(?!\w|\{)|`")  # what is left of a $(...) or a backtick once the gate has read the line


def unquoted_expansions(text):
    """Return the names of the variables a command's text expands outside quotes, and "(" for an unquoted $(...) or
    backtick: the words bash splits at blanks. A $'...' word is quoted (its escapes are not expansions)."""
    found, at, quote, ansi = set(), 0, "", False
    while at < len(text):
        char = text[at]
        if quote == "'":
            at += 1 if char == "\\" and ansi else 0
            quote = "" if char == "'" and not (at and text[at - 1] == "\\" and ansi) else quote
        elif char == "\\":
            at += 1
        elif quote == '"':
            quote = "" if char == '"' else quote
        elif char in "'\"":
            quote, ansi = char, False
        elif char == "$" and text[at + 1:at + 2] == "'":
            quote, ansi, at = "'", True, at + 1
        elif char == "`":
            found.add("(")
        elif char == "$":
            named = re.match(r"\$\{?(\w+)", text[at:])
            found.add(named.group(1) if named else "(")
        at += 1
    return found


def resplit(args, text):
    """Return a git config command's words as bash splits them. A word of the options, an option's value or the key that
    holds blanks and is not written out in quotes in the text came from an unquoted expansion: it is several words.
    The values after the key stay as they are."""
    if not unquoted_expansions(text):
        return args
    for _ in range(3):
        values = list(gate_config.parse(args).names[1:])
        words, changed = [], False
        for token in args:
            if token in values:
                values.remove(token)
                words.append(token)
            elif re.search(r"\s", token) and not re.search(rf"(?<![=\w])([\"']){re.escape(token)}\1", text):
                words += token.split()
                changed = True
            else:
                words.append(token)
        args = words
        if not changed:
            break
    return args


def could_name(word, whole, expanded=frozenset()):
    """Say whether a config key or section word names `whole` (core.bare or core), case folded as git does. A word with
    run-time parts (a variable, a substitution, a glob, a brace, an escape of $'...') is a pattern, each part any text,
    and an escape ends it (a NUL does): `core.$X`, `$K` and `c${O}re.bare` can name core.bare; `user.${K}` and
    `submodule.$name.url` cannot. With an unquoted expansion in it (`expanded`: the names unquoted_expansions found)
    bash may split it, so only the text before its first run-time part must begin `whole`."""
    word = word.strip()
    if not UNREAD_WORD.search(word):
        return re.fullmatch(re.escape(whole), word, re.IGNORECASE) is not None
    if any(name in expanded for name in EXPANDED.findall(word)) or "(" in expanded and SUBSTITUTED.search(word):
        first = UNREAD_WORD.search(word)
        return whole.startswith(word[:first.start()].lower())
    pattern = ".*".join(re.escape(part) for part in RUNTIME_PART.split(word))
    return re.fullmatch(pattern, whole, re.IGNORECASE) is not None


def standalone(token, text):
    """Say whether a word is written in a command's text as a word of its own (not in an assignment or in quotes)."""
    return re.search(rf"(?:^|(?<=[\s;|&(])){re.escape(token)}(?=$|[\s;|&)])", text) is not None


def resolved_word(token, text, strict=False):
    """Say whether a word is in no way written in a command's text (not as a word, not in quotes, no $ left in it): it
    is what an assignment or an eval's text resolved it to."""
    if "$" in token or standalone(token, text):
        return False
    return strict or not re.search(rf"([\"']){re.escape(token)}\1", text)  # under an eval a quoted value splits too


def plain_config_read(args, text=None):
    """Say whether a git config command only reads: --get*, --list, or one literal key with no value. With the text,
    every word must be written out in it (a word that came out of an expansion may be several)."""
    parsed = gate_config.parse(args)
    return parsed.action in ("get", "list") or (
        parsed.action is None and len(parsed.names) == 1 and not UNREAD_WORD.search(parsed.names[0])
        and (text is None or all(standalone(token, text) for token in args)))


def config_unread_word(args, expanded=frozenset(), hypothetical=False):
    """Return the first word of a git config command that is built at run time and can mean what the gate guards, else
    ''. An option word (--fil$(echo e), $A) is one whatever it holds, and so is the value of an option when it holds an
    unquoted expansion (bash splits it). A key or a section word is one when, as a pattern, it can name core.bare (or
    core); a plain read (--get*, --list) is none.

    The value of the key is free: `git config user.name "$NAME"` passes. A quoted option value is free (--file "$F").
    """
    parsed = gate_config.parse(args)
    if parsed.action in ("get", "list"):
        return ""
    for token in args:
        if token == "--":
            break
        if token.startswith("-") and UNREAD_WORD.search(token.partition("=")[0]):
            return token
    odd = "" if hypothetical else next(iter(parsed.unreadable), "")  # judged as config's words, not as config's
    if parsed.action in ("rename-section", "remove-section"):
        keys, whole = (parsed.names[:2] if parsed.action == "rename-section" else parsed.names[:1]), "core"
    else:
        keys, whole = parsed.names[:1], "core.bare"
    word = next((name for name in keys if UNREAD_WORD.search(name) and could_name(name, whole, expanded)), "")
    spare = list(parsed.names)
    for token in args:  # an option's value (--file F, --type T, --file=F) is split by bash when it is unquoted
        value = token.partition("=")[2] if token.startswith("--") else token
        if token in spare:
            spare.remove(token)
        elif UNREAD_WORD.search(value) and not word and not odd and (
                any(name in expanded for name in EXPANDED.findall(value))
                or "(" in expanded and SUBSTITUTED.search(value)):
            word = token
    return odd or word


def bare_write(args, expanded=frozenset()):
    """Return (named, filed) for a git config command that writes what can be core.bare: the key, or a section renamed
    into or out of core (or removed, with --file), each read as could_name reads it, run-time parts included.
    filed: --file, -f or --file= is given, so the write may land in any repo's config (a link made by the same command,
    a glob, a variable, stdin): named and filed together refuse it in any folder."""
    parsed = gate_config.parse(args)
    filed = bool(parsed.files)
    if not gate_config.writes(parsed):
        return False, filed
    names = [name.strip() for name in parsed.names]
    if filed and (parsed.action == "edit" or names and INCLUDE_KEY.match(names[0])):
        return True, filed  # --edit with a file opens an editor of the agent's choosing; an include may name core.bare
    if parsed.action == "rename-section":
        keys, whole = names[:2], "core"
    elif parsed.action == "remove-section" and filed:
        keys, whole = names[:1], "core"
    else:
        keys, whole = names[:1], "core.bare"
    return any(could_name(name, whole, expanded) for name in keys), filed


def plain_text(source):
    """Return a command text as bash reads its words: quotes, backslashes and the $ of $'...' dropped, so that a
    backslash-split, quote-split or ANSI-C-split spelling of IFS all read IFS."""
    return re.sub(r"\$(?=['\"])|[\\'\"]", "", source)


def ifs_touched(source):
    """Say whether a command line may change IFS, in any spelling, or runs an eval beside a git config (whose
    expansions are then read at run time): every unquoted expansion in it is a run-time part."""
    text = plain_text(source)
    return bool(IFS_WORD.search(text)) or bool(EVAL_WORD.search(text) and re.search(r"config", text))


def assigned_names(source):
    """Return the variable names a command line assigns (NAME=, NAME+=, an array, a declaration, a for or read), and
    the marks @ and * when it sets the positional words (set -- ...)."""
    text = plain_text(source)
    names = set(re.findall(r"(?<![\w$])([A-Za-z_]\w*)\+?=", text))
    names |= set(re.findall(r"\b(?:declare|local|export|readonly|typeset|for|read)\s+(?:-\w+\s+)*([A-Za-z_]\w*)", text))
    names |= set(re.findall(r"printf\s+-v\s+([A-Za-z_]\w*)", text))
    for chunk in re.findall(r"\b(?:read|mapfile|readarray)\b([^;|&\n]*)", text):
        names |= {word for word in re.findall(r"[A-Za-z_]\w*", chunk) if len(word) > 1 or word.isupper()}
    return names | ({"@", "*"} if re.search(r"(?<![\w-])set\s+(?:--|[^;|&\n]+)|(?<![\w-])shift\b", text) else set())


def placeholders(options):
    """Return what xargs replaces in its command: -I X, -IX, -i (the {} default), -iX, --replace[=X]."""
    found, at = set(), 0
    while at < len(options):
        token = options[at]
        if token == "-I" and at + 1 < len(options):
            found.add(options[at + 1])
            at += 1
        elif token.startswith("-I") and len(token) > 2:
            found.add(token[2:])
        elif token == "-i" or token == "--replace":
            found.add("{}")
        elif token.startswith(("-i", "--replace=")) and len(token) > 2:
            found.add(token.partition("=")[2] if token.startswith("--") else token[2:])
        at += 1
    return found


def xargs_git_unreadable(options, run):
    """Say whether a git that xargs runs has no subcommand written out, or a -I placeholder in (or as) its subcommand
    word, or sits in a shell -c string whose git subcommand holds the placeholder."""
    marks = placeholders(options)
    if program_name(run[0]) in ("sh", "bash", "dash", "zsh", "ksh") and "-c" in run:
        text = " ".join(run[run.index("-c") + 1:])
        return any(re.search(rf"\bgit\s+(?:-\S+\s+)*\S*{re.escape(mark)}", text) for mark in marks) or bool(
            re.search(r"\bgit\s*(?:$|[;|&])", text))
    if program_name(run[0]) != "git":
        return False
    word = subcommand(run[1:], GIT_VALUE_FLAGS)[1]
    return word is None or any(mark in word for mark in marks)


LITERAL_WORD = re.compile(r"[^\s$`*?\[\]{}()<>|&;\\]*\Z")


def literal(word):
    """Say whether a word holds no expansion, glob or brace: it is what it says."""
    return LITERAL_WORD.match(word) is not None


def known_values(name, source):
    """Return the literal values a variable can have in a command line (a scalar, an array, a for list, `set --`), as
    a list of its words, or None when any binding of it is not literal (read, printf -v, mapfile, a substitution)."""
    positional = name in ("@", "*") or name.isdigit()
    if positional:
        found = re.findall(r"(?<![\w-])set\s+--\s*([^;|&\n]*)", source)
        if not found or any(not literal("".join(re.findall(r"[^\s'\"]+", chunk))) for chunk in found):
            return None
        return [part for chunk in found for part in shell_words("x " + chunk, 1)] or None
    if re.search(rf"(?:read|printf\s+-v|mapfile|readarray)\b[^;|&\n]*(?<![\w$]){re.escape(name)}\b", source):
        return None
    values = None
    for match in re.finditer(rf"(?<![\w$]){re.escape(name)}(\+?)=(\([^)]*\)|(?:\"[^\"]*\"|'[^']*'|[^\s;|&\"'])*)|"
                             rf"\bfor\s+{re.escape(name)}\s+in\s+([^;\n]*)", source):
        plus, value, loop = match.group(1), match.group(2), match.group(3)
        if loop is not None:
            words_ = shell_words("x " + loop, 1)
            values = words_
        elif value.startswith("("):
            words_ = shell_words("x " + value[1:-1], 1)
            values = [*(values or []), *words_] if plus else words_
        else:
            text_ = re.sub(rf"\$\{{{re.escape(name)}\}}|\${re.escape(name)}\b", "\x00", re.sub(r"[\"']", "", value))
            if "\x00" in text_:  # the variable's own earlier value inside its new one: k="${k}re"
                words_ = [text_.replace("\x00", old) for old in (values or [""])]
                values = words_
            else:
                words_ = [text_]
                values = [(old + words_[0]) for old in (values or [""])] if plus else words_
        if any(not literal(word) for word in words_):
            return None
    return values


def not_resolved(word, source):
    """Say whether a subcommand word cannot be settled: it names a variable the line assigns and its literal values
    are unknown, an operator other than the default (${X:-}, ${X-}) or the element forms is applied, or one of the
    literal values is or begins with config; or it is a glob that can match config. Plain literal values (a for list,
    a literal array, X=status, X+=, set -- words) are resolved, and refused only if one of them is config."""
    if re.search(r"[?*\[]", word) and not re.search(r"\$", word):
        return fnmatch.fnmatchcase("config", word)
    referenced = re.findall(r"\$\{?!?([A-Za-z_]\w*|[@*]|\d)", word)
    if not referenced:
        return False
    assigned = assigned_names(source)
    if re.search(r"\$\{!", word):
        return bool(assigned)
    for name in referenced:
        if name not in assigned and not (name.isdigit() or name in ("@", "*")):
            continue
        values = known_values(name, source)
        plain = re.fullmatch(rf"\$\{{?{re.escape(name)}(?:\[[@*0]\])?(?::?-[^}}]*)?\}}?", word.strip("\"'"))
        if values is None or not plain:
            return name in assigned or (name in ("@", "*") and "set" in source)
        if any((value.split() or [""])[0] == "config" for value in values[:1] if True) or any(
                (value.split() or [""])[0] == "config" for value in values):
            return True
    return False


def config_key_problem(source, judged):
    """Return a refusal text for a `git config` write in a command line whose key word is built from a variable the
    line assigns and cannot be settled, or settles to core.bare; '' when every such key is plain or resolves to
    something else. A read (no value, --get*, --list) is never refused here."""
    assigned = assigned_names(source)
    for match in re.finditer(r"(?<![\w./$-])git(?=\s)", source):
        rest = shell_words(source, match.end())
        at = 0
        while at < len(rest) and rest[at].startswith("-"):
            at += 2 if rest[at] in ("-c", "-C", "--git-dir", "--work-tree", "--namespace", "--config-env") else 1
        if rest[at:at + 1] != ["config"]:
            continue
        parsed = gate_config.parse(rest[at + 1:])
        if not gate_config.writes(parsed) or not parsed.names or "$" not in parsed.names[0]:
            continue
        key = parsed.names[0]
        named = [name for name in EXPANDED.findall(key) if name in assigned]
        if not named:
            continue  # an unassigned name: the pattern test of could_name judges it
        candidates = [key]
        for name in named:
            values = known_values(name, source)
            if values is None:
                return KEY_UNRESOLVED_REFUSAL.format(word=key)
            candidates = [re.sub(rf"\$\{{{re.escape(name)}\}}|\${re.escape(name)}\b", value, word)
                          for word in candidates for value in values]
        if any("$" in word for word in candidates):
            return KEY_UNRESOLVED_REFUSAL.format(word=key)
        if any(could_name(word, "core.bare") for word in candidates) and (bool(parsed.files) or judged):
            return KEY_UNRESOLVED_REFUSAL.format(word=key)
    return ""


def command_end(source, at):
    """Return the index where the simple command that holds `at` ends: its ; | & or newline, outside quotes and
    outside a $(...) or ( ... ) span."""
    depth, quote = 0, ""
    while at < len(source):
        char = source[at]
        if char == "\\":
            at += 1
        elif quote:
            quote = "" if char == quote else quote
        elif char in "\"'":
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")" and depth:
            depth -= 1
        elif not depth and char in ";|&\n":
            break
        at += 1
    return min(at, len(source))


def eval_texts(source):
    """Return the text of each `eval` / `bash -c` / `sh -c` simple command in a command text, from its word to its
    ; | & or newline (a $(...) or a quoted span holds those without ending it)."""
    return [source[match.end():command_end(source, match.end())] for match in re.finditer(
        r"(?<![\w./$-])(?:eval|(?:ba|da|z|k)?sh\s+-[a-z]*c)(?![\w])", source)]


def binding_texts(name, source):
    """Return the text of each simple command of a line that sets a variable: NAME=, NAME+=, printf -v NAME, read or
    mapfile into NAME, a for list."""
    n = re.escape(name)
    found = []
    for pattern in (rf"(?<![\w$]){n}\+?=", rf"(?<![\w$])(?:printf\s+-v|(?:read|mapfile|readarray)\b[^;|&\n]*?)\s+{n}\b",
                    rf"\bfor\s+{n}\s+in\b"):
        for match in re.finditer(pattern, source):
            found.append(source[match.start():command_end(source, match.end())])
    return found


def effective_text(text, source):
    """Return a text and, for each variable it expands (and each variable those expand), the commands of the line that
    set it: what the text can come to say at run time."""
    parts, pending, seen = [text], [text], set()
    while pending and len(seen) < 24:
        for name in re.findall(r"\$\{?!?([A-Za-z_]\w*)", pending.pop()):
            if name not in seen:
                seen.add(name)
                for chunk in binding_texts(name, source):
                    parts.append(chunk)
                    pending.append(chunk)
    return "\n".join(parts)


def risky_text(text):
    """Return what a text runs that a run-time command must not: a protected key named anywhere but in a read of a
    `git config` (a key in a comment counts), or a `git config` that is more than a read. '' when it is neither."""
    code = re.sub(r"(?m)(?:^|(?<=\s))#.*$", "", text)
    comments = " ".join(re.findall(r"(?m)(?:^|(?<=\s))#.*$", text))
    plain, rest, last = plain_text(code), [], 0
    for match in re.finditer(r"\bgit\b[^;|&\n]*?\bconfig\b([^;|&\n)`]*)", plain):  # up to the end of a $(...)
        parsed = gate_config.parse(shell_words("x " + match.group(1), 1))
        if parsed.action in ("get", "list") or parsed.action is None and not gate_config.writes(parsed):
            rest.append(plain[last:match.start()])
            last = match.end()  # a read of a key: it names the key without writing it
        elif gate_config.writes(parsed) or len(parsed.names) > 1:
            return "git config"
    named = PROTECTED_TEXT.search(" ".join([*rest, plain[last:], plain_text(comments)]))
    return named.group(0) if named else ""


def run_time_bindings(source):
    """Return {name: text} for the variables a command line sets to a literal text with `printf -v NAME 'text'` (a
    format with no % or backslash) or `read [-r] NAME <<< text`; other forms (stdin, a substitution) are not here."""
    found = {}
    word = r"((?:\"[^\"]*\"|'[^']*'|[^\s;|&\"'])+)"
    for match in re.finditer(rf"(?<![\w./$-])printf\s+-v\s+([A-Za-z_]\w*)\s+{word}\s*(?=[;|&\n]|$)", source):
        if not re.search(r"[%\\$`]", match.group(2)):
            found[match.group(1)] = re.sub(r"[\"']", "", match.group(2))
    for match in re.finditer(rf"(?<![\w./$-])read\s+(?:-[a-zA-Z]+\s+)*([A-Za-z_]\w*)\s*<<<\s*{word}", source):
        if not re.search(r"[$`\\]", match.group(2)):
            found[match.group(1)] = re.sub(r"[\"']", "", match.group(2))
    return found


def only_held_literals(line):
    """Say whether every eval or shell -c of a line runs one quoted variable that the line sets to a literal text, and
    the line never names IFS: the text is parsed as a command line, which splitting by IFS does not change."""
    texts = eval_texts(line)
    if not texts or IFS_WORD.search(plain_text(line)):
        return False
    bound = run_time_bindings(line)
    for text in texts:
        held = re.fullmatch(r"\s*\"\$\{?([A-Za-z_]\w*)\}?\"\s*", text)
        if not held or held.group(1) not in bound and known_values(held.group(1), line) is None:
            return False
    return True


def backstop(source):
    """Say whether a line names a protected git setting (core.bare, include.path, ...) and runs git with a subcommand
    that is not a plain literal word (a variable, a substitution, a glob, an xargs placeholder, a function argument):
    the gate cannot tell whether that is config. Ordinary lines never name these keys. An eval or a shell -c whose
    text names a key inside a substitution, or whose text is a variable the line cannot settle, is refused too."""
    text = plain_text(source)
    key = PROTECTED_TEXT.search(text)
    bound = run_time_bindings(source)
    for inner in eval_texts(source):
        held = re.fullmatch(r"\s*[\"']?\$\{?([A-Za-z_]\w*)\}?[\"']?\s*(?:#.*)?", inner)
        unsettled = held and held.group(1) in assigned_names(source) and held.group(1) not in bound \
            and known_values(held.group(1), source) is None
        if re.search(r"\$\(|`", inner) or unsettled:  # what an eval runs is built at run time: say what it can say
            named = risky_text(effective_text(inner, source))
            if named:
                return BACKSTOP_REFUSAL.format(key=named, word="eval of a substitution" if not unsettled
                                               else f"${held.group(1)} run as a command")
    if not key:
        return ""
    for match in re.finditer(r"(?<![\w./$-])git(?=\s|$)", source):
        words = shell_words(source, match.end())
        if {"--get", "--get-all", "--get-regexp", "--list", "-l", "get"} & set(words):
            continue  # a read is never refused here
        at = 0
        while at < len(words) and words[at].startswith("-"):
            at += 2 if words[at] in ("-c", "-C", "--git-dir", "--work-tree", "--namespace", "--config-env") else 1
        subcommand_word = words[at] if at < len(words) else None
        if subcommand_word is None or not re.fullmatch(r"[a-z][a-z0-9-]*", subcommand_word):
            return BACKSTOP_REFUSAL.format(key=key.group(0), word=subcommand_word or "none")
    return ""


def shell_words(source, at):
    """Return the words of the simple command that starts at `at` in a command text, up to its ; | & or newline: a
    $(...) or a backtick span is one `$`, quotes are dropped, a ${...} stays. The words the gate's own reading drops
    after a substitution are all here."""
    words, word, started, quote = [], [], False, ""
    while at < len(source):
        char = source[at]
        if quote == "'":
            quote, word = ("", word) if char == "'" else (quote, [*word, char])
        elif char == "\\" and at + 1 < len(source):
            word, started, at = [*word, source[at + 1]], True, at + 1
        elif char == "$" and source[at + 1:at + 2] == "(" or char == "`":
            depth, close, end = 0, ")" if char == "$" else "`", len(source) - 1
            for end in range(at + (2 if char == "$" else 1), len(source)):
                depth += (source[end] == "(") - (source[end] == ")" and depth > 0)
                if source[end] == close and (close == "`" or depth == 0 and source[end] == ")"):
                    break
            word, started, at = [*word, "$"], True, end
        elif char == '"':
            quote, started = ("" if quote == '"' else '"'), True
        elif char == "'" and quote != '"':
            quote, started = "'", True
        elif quote != '"' and char in ";|&\n)":
            break
        elif quote != '"' and char.isspace():
            if started:
                words.append("".join(word))
            word, started = [], False
        else:
            word, started = [*word, char], True
        at += 1
    return [*words, "".join(word)] if started else words


def words_after_a_built_subcommand(source):
    """Return, for each `git` of a command text whose subcommand word is built at run time (a substitution, a variable,
    a brace), the words that follow that word: the gate reads them as if the subcommand were config."""
    found = []
    for match in re.finditer(r"(?<![\w./$-])git(?=\s)", source):
        words, at = shell_words(source, match.end()), 0
        while at < len(words) and words[at].startswith("-"):
            at += 2 if words[at] in ("-c", "-C", "--git-dir", "--work-tree", "--namespace", "--config-env") else 1
        if at < len(words) and UNREAD_WORD.search(words[at]):
            found.append(words[at + 1:])
    return found


def bare_option(options):
    """Return the refusal for a -c of git's own options (or GIT_CONFIG_*, which become one) that names core.bare or
    includes a file, which can set it; [] when there is none."""
    for flag, setting in option_pairs(options):
        key = setting.partition("=")[0].strip()
        if flag == "-c" and BARE_KEY.match(key):
            return [BARE_REFUSAL]
        if flag == "-c" and INCLUDE_KEY.match(key):
            return [INCLUDE_REFUSAL]
    return []


def stdin_config(run):
    """Say whether a command that xargs or parallel runs is a git config that may write, its words from stdin."""
    if program_name(run[0]) != "git":
        return False
    index, word = subcommand(run[1:], GIT_VALUE_FLAGS)
    return word == "config" and gate_config.parse(run[2 + index:]).action not in ("get", "list")


def widens_config(args):
    """Say whether a git config command writes the person's global or system settings, or an include path."""
    parsed = gate_config.parse(args)
    if not gate_config.writes(parsed):
        return False
    return bool({"global", "system"} & set(parsed.scopes)) or bool(INCLUDE_KEY.match(gate_config.key(parsed)))


def edits_in_place(program, args):
    """Say whether a sed or perl command edits its files in place: -i alone or in a bundle, --in-place."""
    values = "efl" if program == "sed" else "eErICFx" if program == "ruby" else "eEMmIFxCdD"
    for token in args:
        if token == "--":
            break
        if token.startswith("--in-place") and program == "sed":
            return True
        if token.startswith("-") and not token.startswith("--"):
            for letter in token[1:]:
                if letter == "i":
                    return True
                if letter in values:
                    break
    return False


def removes_exec(args):
    """Say whether a chmod command takes the execute bit away: -x, a=rw, or an octal mode without it."""
    for token in args:
        if EXEC_OFF.search(token):
            return True
        if re.fullmatch(r"[0-7]{3,4}", token) and all(int(digit) % 2 == 0 for digit in token[-3:]):
            return True
    return False


def skips_hooks(word, args):
    """Say whether a git commit or push is told to skip git hooks: --no-verify, or -n on a commit; the last wins."""
    index, skips = 0, False
    while index < len(args):
        token = args[index]
        index += 1
        if token == "--":
            break
        if len(token) > 4 and token.startswith("--no-v") and "--no-verify".startswith(token):
            skips = True
        elif token == "--verify":
            skips = False
        if word == "commit" and token.startswith("-") and not token.startswith("--"):
            for position, letter in enumerate(token[1:], 1):
                if letter == "n":
                    skips = True
                if letter in COMMIT_VALUES:
                    index += 1 if position == len(token) - 1 else 0
                    break
        elif token in ("-m", "-F", "--message", "--file", "--author", "--date", "-t", "--template"):
            index += 1
    return skips


@functools.lru_cache(maxsize=None)
def builtins():
    """Return the names of git's own commands, which no alias can replace."""
    result = subprocess.run(["git", "--list-cmds=builtins"], capture_output=True, text=True,
                            encoding="utf-8", errors="replace", check=False, timeout=30)
    listed = result.stdout.split() if result.returncode == 0 else []
    return frozenset(listed) | {"commit", "push", "status", "add", "diff", "log", "checkout", "branch", "merge", "pull"}


def long_flags(args):
    """Return each long option of a git command's arguments before any --, without its =value."""
    found = []
    for token in args:
        if token == "--":
            break
        if token.startswith("--"):
            found.append(token.split("=", 1)[0])
    return found


def abbreviates(flag, name, least):
    """Say whether a flag is the long option name or an abbreviation of it at least `least` characters long."""
    return len(flag) >= least and name.startswith(flag)


def injects_config(options):
    """Say whether git's own options carry -c (apart or attached), --config-env or --exec-path beside a -C."""
    return any(token.startswith("-C") for token in options) and any(
        token.startswith("-c") or token.startswith(("--config-env", "--exec-path")) for token in options)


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
    line = (error.splitlines() or ["git failed"])[0]
    pointed = None
    if os.path.isfile(dot_git):
        with open(dot_git, encoding="utf-8", errors="replace") as handle:
            pointed = handle.read(4096).strip().partition("gitdir:")[2].strip() or None
    if "dubious ownership" in error:
        why = (f"git refuses {top}, which another user owns (dubious ownership); a person has to mark it with "
               f"safe.directory ({line})")
    elif pointed and not os.path.exists(os.path.join(top, pointed)):
        why = f"{dot_git} points to {os.path.join(top, pointed)}, which does not exist; a person has to repair it"
    elif os.environ.get("GIT_DIR"):
        why = (f"the GIT_DIR variable names {dot_git}, which git cannot read ({line}); a person has to unset or "
               "repair it")
    elif re.search(r"config", line):
        file = re.search(r"in file (\S+)|access '([^']+)'", error)
        why = (f"git cannot read the config file {os.path.join(top, ''.join(file.groups(''))) if file else dot_git}"
               f" ({line}); a person has to repair it")
    else:
        why = f"git cannot read the repo at {dot_git} ({line}); a person has to repair it"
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


def push_config(where, options, key, boolean=False):
    """Return the values of a git setting as the command sees it: its own -c options first, then the repo's config.

    With boolean, git reads each value as true or false, so a key set with no value reads as true.
    """
    given = [word for flag, value in option_pairs(options) if flag == "-c" for word in ("-c", value)]
    listed = git(where, *given, "config", *(["--type=bool"] if boolean else []), "--get-all", key, check=False) or ""
    return [line.strip() for line in listed.splitlines() if line.strip()]


def push_remote(args, options, where, current):
    """Return the remote a git push sends to: the one it names, else the branch's push remote, else origin."""
    named = gate_options.push_repository(args)
    if named:
        return named
    for key in ([f"branch.{current}.pushRemote"] if current else []) + ["remote.pushDefault"] + (
            [f"branch.{current}.remote"] if current else []):
        found = push_config(where, options, key)
        if found:
            return found[-1]
    return "origin"


def bare_specs(args, options, where, current):
    """Return the refspecs a push that names none sends by configuration: remote.<name>.push, a mirror, matching."""
    if named_specs(args):
        return []
    remote = push_remote(args, options, where, current)
    if (push_config(where, options, f"remote.{remote}.mirror", boolean=True) or [""])[-1] == "true":
        return ["--mirror"]
    configured = push_config(where, options, f"remote.{remote}.push")
    if configured:
        return configured
    return [":"] if (push_config(where, options, "push.default") or [""])[-1].lower() == "matching" else []


def pushed_refs(args, current, configured=()):
    """Return (source, destination branch) for each refspec a git push names; HEAD and @ are the current branch.

    A push that names none sends what remote.<name>.push says (configured), else the current branch to itself.
    """
    if {"delete", "all", "branches", "mirror", "tags"} & push_flags(args):
        return []
    refspecs = push_operands(args) + ([] if named_specs(args) else list(configured))
    found = [(current, current)] if not named_specs(args) and not configured else []
    for spec in refspecs:
        source, colon, destination = spec.lstrip("+").partition(":")
        if not source:
            continue
        branch = current if source in ("HEAD", "@") else HEADS.sub("", source)
        found.append((branch, HEADS.sub("", destination) if destination else branch))
    return found


def push_flags(args):
    """Return the long names of the options a git push gives, as git reads bundles and abbreviations (--al is --all).

    git reads them in order, so --no-x after --x leaves x off.
    """
    found = set()
    for name, _ in gate_options.read("push", args)[0]:
        if name.startswith("no-") and name != "no-verify":
            found.discard(name[3:])
        else:
            found.add(name)
    return found


def fetched_onto(word, args, where):
    """Return the refusal for a git fetch or pull whose refspec writes the default branch, or a loop branch, here.

    Fetching a remote's own default branch onto it (origin main:main) only fast-forwards it and passes; from this
    repo itself (.), from another branch or with a leading + the default branch moves to what the agent chose.
    """
    found = []
    operands = gate_options.read(word, args)[1]
    for spec in operands[1:]:
        source, _, destination = spec.lstrip("+").partition(":")
        source, destination = (HEADS.sub("", name) for name in (source, destination))
        moved = destination in default_names(where) and (
            operands[0] == "." or spec.startswith("+") or source != destination)
        if destination and (moved or LOOP_PREFIX.match(destination)):
            found.append(f"git {word} {spec} writes the branch {destination} here: the default branch and a loop "
                         "branch move only by commits the gate judges, and a person merges into the default branch.")
    return found


def push_operands(args):
    """Return the words of a git push the gate judges as refspecs: its operands after the repository, and the
    first one too beside a --repo (git takes that one as the repository; a push is bare by named_specs alone)."""
    return gate_options.push_beside_repo(args) + gate_options.push_refspecs(args)


def named_specs(args):
    """Return the refspecs a git push names as git reads them: none means the push settings say what is sent."""
    return gate_options.push_refspecs(args)


def reaches_default(args, current, where, options=()):
    """Return the default-branch name a git push would move by --all, --mirror, matching, a delete, a glob, its
    configured refspecs (remote.<name>.push, push.default) or its upstream."""
    names = default_names(where)
    flags = push_flags(args)
    if {"all", "branches", "mirror"} & flags:
        return "every branch"
    operands = push_operands(args)
    for spec in operands + bare_specs(args, options, where, current):
        raw = spec.lstrip("+")
        if raw == "--mirror":
            return "every branch"
        if raw == ":":
            return "every matching branch"
        destination = HEADS.sub("", raw.partition(":")[2] or raw)
        hits = [name for name in names if fnmatch.fnmatchcase(name, destination)]
        if (":" in raw or "*" in raw or "delete" in flags) and hits:
            return hits[0]
    if not named_specs(args) and current:
        merge = (push_config(where, options, f"branch.{current}.merge") or [""])[-1]
        upstream = re.sub(r"^refs/heads/", "", merge)
        if upstream in names:
            return upstream
    return None


def current_branch_pushes(command):
    """Return the command with the current-branch substitutions of its push lines read as HEAD, the branch pushed."""
    def read(line):
        """Replace the current-branch substitutions of one line that pushes."""
        return CURRENT_BRANCH.sub("HEAD", line) if re.search(r"\bpush\b", line) else line
    return "\n".join(read(line) for line in command.split("\n"))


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


class Judge:
    """Judge one shell command text: every commit, pull request and merge in it, and every part it cannot read."""

    def __init__(self):
        """Keep what gh already said about each pull request, the aliases a command defines, and a lost folder."""
        self.heads = {}
        self.git_aliases, self.gh_aliases = {}, {}
        self.lost = False
        self.start = None
        self.roots, self.swept = {}, {}
        self.switched, self.worktree, self.started = {}, None, set()
        self.addressed = False
        self.source, self.unseen_files, self.feeds = None, [], False
        self.shadowed = False  # the outer command shadows a name: no substitution in a script it runs is read
        self.modes = {}  # whether a folder's repo has a project (project_mode)
        self.project = {}  # the project branch rule's State of each folder, read once (gate_project_wire)
        self.steps = []  # (script, words, folder) of each person's step the command runs (person_step)
        self.session = None  # the checkout of a layout-2 feature session ("" when this is none), read once
        self.visited = set()  # every folder the line's commands run in (the start, each cd's folder)

    def run(self, command, cwd, depth=0, hops=0):
        """Return the findings for every simple command in a command text."""
        found = []
        command = current_branch_pushes(gate_lines.joined(command))
        first = self.source is None
        self.start = self.start or cwd
        if first and backstop(command):
            found.append(backstop(command))
        if self.source is None and any(mark in command for mark in ("$(", "`", "<(", ">(")):
            self.shadowed = gate_unread.shadowed(command)
        self.source = self.source or command
        self.feeds = self.feeds or feeds_writer(command)
        moves = []
        listing = programs(command, cwd, moves=moves)
        if first:
            self.visited = {cwd, *(folder for _, folder, _ in [*listing, *moves])}
        reading = any(program_name(tokens[0]) == "read" for tokens, _, _ in listing)  # a loop that feeds on its input
        for tokens, folder, text in moves:  # the words of a cd, judged from the folder it runs in
            found += self.layout2_words(tokens, folder, text)
        for tokens, folder, text in listing:
            found += self.layout2_words(tokens, folder, text)
            if reading and tokens[0] not in (CARRIED, REDIRECTED) and not tokens[0].startswith("<") \
                    and program_name(tokens[0]) not in ("read", "while", "do", "done"):
                found += gate_layout2.carried_findings(tokens, folder, command, gate_folders.known_specs())
            if tokens[0] == CARRIED:
                found += gate_layout2.carried_findings(tokens[1:], folder, command, gate_folders.known_specs())
            elif tokens[0] in ("cd", "pushd"):
                self.lost = True
            elif tokens[0] == UNPARSED:
                found += self.unreadable(folder, "its quoting cannot be read") if GITWORD.search(tokens[1]) else []
            elif tokens[0] == BUILT:
                found += [f"{UNREADABLE} (eval, a trap or a shell -c runs a script built at run time)."] if judges(
                    folder) else []
            elif tokens[0] == REDIRECTED:
                found += self.hook_files("redirect", tokens[1:], folder)
            elif tokens[0] == STDIN_PUSH:
                found += [gate_push.STDIN] if known(folder) else []
            elif tokens[0] == STDIN_GIT:
                found += [STDIN_GIT_REFUSAL]
            elif tokens[0] == STDIN_CONFIG:
                found += [STDIN_CONFIG_REFUSAL]
            elif tokens[0] == XARGS_SHELL:
                found += [f"{UNREADABLE} (xargs runs a shell or eval on input the gate does not read)."] if judges(
                    folder) else []
            elif tokens[0] == SCRIPT:
                found += self.script_text(tokens[1], folder)
            elif tokens[0] == POSITIONAL:
                found += [gate_unread.POSITIONAL_REFUSAL.format(shell=tokens[1])] if judges(folder) else []
            elif tokens[0] == ENV_SET:
                found.append(ENV_REFUSAL)
            elif tokens[0] == STEP_ENV:
                found.append(gate_step_env.REFUSAL.format(script=tokens[1], name=tokens[2]))
            elif tokens[0] == COMMAND_ENV:
                found += [gate_commands.env_refusal(tokens[1], tokens[2])] \
                    if judges_config(folder, item_branch_known) else []
            elif tokens[0] == WRAPPED:
                word = tokens[2] if len(tokens) > 2 else ""
                found += [WRAPPER_REFUSAL.format(word=word, wrapper=tokens[1])] if self.watched(tokens, folder) else []
            else:
                hidden = gate_wrappers.hidden(tokens, program_name, command)
                found += self.hidden_run(tokens, folder, text, depth, hops, command) if hidden else []
                found += self.quoting(tokens, folder, text) + self.simple(tokens, folder, text, depth, hops, command,
                                                                          outer=bool(hidden))
        if not first:
            return found
        covered = {word for tokens, _, _ in [*moves, *listing] for word in tokens}  # judged where they are written
        found += gate_layout2.grant_words([], command, cwd, "a command", covered)  # a < file, a word no command holds
        found += gate_layout2.home_override(command)
        own = self.feature_session()
        found += gate_layout2.reach_findings([], command, cwd, own, "a command", covered) if own else []
        if gate_records.CODED_WORD.search(command):
            plain = gate_records.literal(command)
            found += self.literal_files(command, cwd) + (self.named_records(plain, cwd) if plain != command else [])
        return list(dict.fromkeys(found + self.named_records(command, cwd)))

    def feature_session(self):
        """Return the checkout of a layout-2 feature session, else None: the app's CLAUDE_PROJECT_DIR repo when it is
        a work checkout of a feature (work/<project>/<feature>) of a layout-2 project, on whatever branch. Read once
        for each hook call."""
        if self.session is None:
            self.session = ""
            root = gate_layout2.own_root(self.start)
            try:
                if root and gate_layout2.checkout_feature(root) and known(root) \
                        and loop_paths.locate(root, owners=False)["layout"] == 2:
                    self.session = root
            except (loop_paths.NotSet, OSError, ValueError, KeyError, TypeError, AttributeError, CannotCheck):
                self.session = ""
        return self.session or None

    def layout2_words(self, tokens, folder, text):
        """Return the refusals of the words of one simple command (or a redirect's files) for the folder of per-line
        grants, which no session reads, and for another feature's work checkout, which a feature session never
        reaches."""
        if tokens[0].startswith("<") and tokens[0] != REDIRECTED:
            return []
        words = tokens[1:] if tokens[0] == REDIRECTED else tokens
        found = gate_layout2.grant_words(words, text, folder, "a command")
        assigned = {}
        real = unwrapped(words, assigned) or words if words else []
        found += gate_layout2.recursion_words(real, folder, "a command") if words else []
        found += gate_layout2.home_named(real, folder, "a command") if words else []
        specs = gate_folders.known_specs()
        found += gate_layout2.specs_git_named(real, text, folder, specs, "a command") if words else []
        found += gate_layout2.account_named(real, text, folder, "a command") if words else []
        found += gate_layout2.verify_refusal(real, folder, specs, "a command") if words else []
        found += gate_layout2.account_git_config(real, folder, "a command", assigned) if words else []
        if real and program_name(real[0]) == "find" and any(token in gate_layout2.FIND_ACTS for token in real[1:]):
            for root in gate_layout2.find_roots(real):  # a find that deletes or runs a command acts on what it searches
                place = os.path.realpath(os.path.join(folder, os.path.expanduser(root)))
                if gate_records.holds_records(place, loop_paths.home()):
                    refusal = STATE_REFUSAL.format(name=root, how="find")
                    found.append(refusal.replace("specs repo: ", "driver record: ", 1))
                found += gate_layout2.specs_git_refusal(place, specs, "find")
                found += gate_layout2.account_refusal(place, "find")
            root = gate_layout2.find_reaches_git(real, folder, specs)
            found += [gate_layout2.SPECS_GIT_NAMED.format(word=root, program="find", how="a command")] if root else []
        own = self.feature_session()
        return found + (gate_layout2.reach_findings(words, text, folder, own, "a command") if own else [])

    def literal_files(self, command, cwd, depth=0):
        """Return the file rules' refusals for a command line read with its $'...', $"..." and ${name:-word} words
        as the text they may name (gate_records.literal): what rm, mv, ln, a writer or a redirect names, and git in
        the loop's home, behind the wrappers and shells the gate reads."""
        found, command = [], gate_records.literal(command)
        for tokens, folder, text in programs(command, cwd):
            found += self.layout2_words(tokens, folder, text)  # the protected-path rules, with the defaults filled in
            if tokens[0] == REDIRECTED:
                found += self.hook_files("redirect", tokens[1:], folder)
            if tokens[0] == SCRIPT:  # the shell -c or eval itself, as the shell hands its text on
                tokens = words(text) or tokens
            hidden = None
            for _ in range(SCRIPT_DEPTH):
                hidden = None if tokens[0].startswith("<") else gate_wrappers.hidden(tokens, program_name, command)
                if not hidden or hidden[0] != "wrapper":
                    break
                tokens = tokens[hidden[1]:]
            program = program_name(tokens[0])
            program = "rm" if program in ("unlink", "rmdir") else program
            inner = None if tokens[0].startswith("<") else inner_command(
                tokens[hidden[1]:] if hidden and hidden[0] == "shell" else tokens)
            if inner is not None and depth < SCRIPT_DEPTH:  # with \$ as the $ a double-quoted script gives the shell
                for script in dict.fromkeys((inner, inner.replace("\\$", "$"))):
                    found += self.literal_files(script, folder, depth + 1)
            elif program in READ_BY_WORDS:
                found += self.hook_files(program, tokens[1:], folder)
            elif program == "git":
                index, word = subcommand(tokens[1:], GIT_VALUE_FLAGS)
                target, resolved = git_folder(folder, tokens[1:][:index])
                found += self.home_git(tokens[1:], index, folder, target if resolved else folder, word)
        return found

    def named_records(self, command, cwd):
        """Return the refusal for a command line that names a protected file in any word and holds a remover or a
        writer anywhere (gate_records): the driver's records, the session markers and hook-seen.json in the loop's
        home, a project's approval.json and status.json, and the files git keeps its refs in where a project is.

        Each word is resolved from the folder the line starts in and from every folder a cd in it leads to.
        """
        words, built = gate_records.pieces(command)
        how = gate_records.changes(words, built)
        home = loop_paths.home()
        if not how or not any(gate_records.shaped(word, home) for word in gate_records.spread(words)):
            return []
        listed = programs(command, cwd)
        read = [token for tokens, _, _ in listed for token in tokens[1:]
                if tokens[0] == REDIRECTED or program_name(tokens[0]) in READ_BY_WORDS]
        spare = [word for word in gate_records.spread(gate_records.left(words, read))
                 if gate_records.shaped(word, home)]
        loose, own = gate_records.aim(command)
        if not loose:  # every remover and writer is given plain words: only those can be the file it gets
            spare = [word for word in spare if word in gate_records.spread(own)]
        removes = any(program_name(word) in gate_records.REMOVERS for word in words)
        found = []
        for folder in dict.fromkeys([cwd, *(folder for _, folder, _ in listed)]):
            for word in spare:
                for path in gate_folders.named(word, folder):
                    path = os.path.abspath(path)
                    ref = gate_records.ref_file(path, above=True)
                    if not gate_records.named(path, home) or ref and "/" not in ref[1]:
                        continue  # a glob's other matches, and the git folder itself, which a reader may name
                    real = os.path.realpath(path)
                    if removes and gate_records.record_folder(real, home) \
                            or self.specs_files([path], folder, "named", above=removes):
                        found.append(gate_records.NAMED_REFUSAL.format(name=word, how=how))
        return list(dict.fromkeys(found))

    def script_text(self, script, folder):
        """Return the refusal for a construct the gate does not read in a script a shell -c, an eval or a trap runs."""
        if not any(mark in script for mark in ("$(", "`", "<(", ">(")) or not judges(folder):
            return []
        return gate_unread.refusals(gate_unread.judged(script, folder, self.shadowed)[0])

    @staticmethod
    def watched(tokens, folder):
        """Say whether the loop judges the folder a command runs in or any folder its words name for it to run in."""
        places = [folder] + [os.path.join(folder, drive_path(os.path.expanduser(place)))
                             for place in gate_wrappers.named_folders(tokens) if not EXPANSION.search(place)]
        return any(known(place) or dry_run_sandbox(place) is not None for place in places)

    def hidden_run(self, tokens, folder, text, depth, hops, command):
        """Return the findings for what a program the gate does not read runs: a git command, a shell, or unread.

        A git command or a shell is judged wherever it runs, as if typed alone, so the folder its own git -C or cd
        names is the one judged; a word the gate cannot read is refused where the loop judges a folder it names.
        """
        kind, at = gate_wrappers.hidden(tokens, program_name, command)
        rest = tokens[at:]
        name = program_name(tokens[0])
        if name in gate_wrappers.FOLDER_PROGRAMS:
            moved = gate_wrappers.working_folder(name, tokens[1:at])
            if moved is None or moved and EXPANSION.search(moved):
                return [f"{UNREADABLE} ({name} runs the command in a folder the gate cannot tell)."] \
                    if self.guarded(folder) else []
            folder = os.path.join(folder, drive_path(os.path.expanduser(moved))) if moved else folder
        if kind == "wrapper":
            return self.run(shlex.join(rest), folder, depth + 1, hops) if depth < SCRIPT_DEPTH else self.unreadable(
                folder, "wrappers nest too deep")
        if kind == "git":
            return self.quoting(rest, folder, text) + self.simple(rest, folder, text, depth, hops, command)
        inner = inner_command(rest) if kind == "shell" else None
        shell = gate_unread.positional(rest, program_name) if inner is not None and judges(folder) else None
        if shell:
            return [gate_unread.POSITIONAL_REFUSAL.format(shell=shell)]
        if inner is not None and depth < SCRIPT_DEPTH:
            return self.script_text(inner, folder) + self.run(inner, folder, depth + 1, hops)
        if kind == "shell":
            return self.simple(rest, folder, text, depth, hops, command)
        return [HIDDEN_PUSH.format(program=program_name(tokens[0]))] if self.watched(tokens, folder) else []

    def quoting(self, tokens, folder, text):
        """Return the refusal for $'...' or $"..." in a git or gh command: the gate cannot read what the word says."""
        program = program_name(tokens[0])
        if program not in ("git", "gh") and not program.startswith("git-"):
            return []
        if not [spot for spot in ansi_quotes(text) if not allowed_ansi(text, spot)]:
            return []
        word = subcommand(tokens[1:], GIT_VALUE_FLAGS)[1] if program == "git" else program[4:]
        watched = self.guarded(folder) if program == "gh" else refusable(folder) or (
            known(folder) and word in REF_WRITERS)
        if watched or dry_run_sandbox(folder) is not None:
            return [f"{UNREADABLE} (ANSI-C $'...' and locale $\"...\" quoting is not read)."]
        return []

    def known_roots(self, folder):
        """Return the production repos the loop knows that a command here might name: this one, the session's, saved."""
        if folder not in self.roots:
            try:
                saved = [entry.get("root") for entry in loop_paths.load()["projects"].values()
                         if isinstance(entry, dict)]
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                saved = []
            found = []
            for place in (folder, self.start, os.environ.get("CLAUDE_PROJECT_DIR"), *saved):
                root = loop_paths.production_root(place) if place and os.path.isdir(place) else None
                if root and root not in found and known(root):
                    found.append(root)
            self.roots[folder] = found
        return self.roots[folder]

    def guarded(self, folder):
        """Say whether the loop knows this folder, or any production repo a command here might name."""
        return known(folder) or bool(self.known_roots(folder))

    def repo_home(self, slug, folder):
        """Return the known production repo that a gh repository name (OWNER/NAME or HOST/OWNER/NAME) is, else None."""
        wanted = re.sub(r"\.git$", "", slug.lower())
        for root in self.known_roots(folder):
            key = loop_paths.project_key(root)
            if key == wanted or key.endswith("/" + wanted):
                return root
        return None

    def lost_folder(self, folder, word):
        """Return the refusal for a commit, push or pull request after a cd the gate could not follow."""
        if self.lost:
            return self.unreadable(folder, f"{word} runs after a cd to a folder that a command substitution builds")
        return []

    def unreadable(self, folder, why):
        """Return the refusal for a command the gate cannot read, in a folder the loop judges or a dry run holds."""
        return [f"{UNREADABLE} ({why})."] if known(folder) or dry_run_sandbox(folder) is not None else []

    def verdict(self, event, folder, text, target=None):
        """Return what the loop's rules say about an event in a folder; target is the pull request's base branch."""
        try:
            return check(folder, event, text, target=target, agent=True)
        except CannotCheck as error:
            return [f"the gate could not check this {event}: {error}"]

    def simple(self, tokens, folder, text, depth, hops, source, outer=False):
        """Return the findings for one simple command: whether its words reach the plugin root, then its rules.

        A program the gate does not read (outer) is judged by what it runs, not by its own words.
        """
        program = program_name(tokens[0])
        git_word = subcommand(tokens[1:], GIT_VALUE_FLAGS)[1] if program == "git" else None
        reach = [] if outer or not self.feeds and gate_trust.reads_only(program, tokens[1:], git_word) else \
            gate_trust.plugin_words(program, tokens[1:], folder)
        return list(dict.fromkeys(reach + self.simple_rules(tokens, folder, text, depth, hops, source)))

    def simple_rules(self, tokens, folder, text, depth, hops, source):
        """Return the findings of the loop's rules for one simple command."""
        step = person_step.step_of(tokens)
        if step:
            self.steps.append((*step, folder))
        preflight = person_step.script_call(tokens, ("preflight.py",))
        if preflight and "repo" in preflight[1] and gate_unread.item_session():
            return [PREFLIGHT_REPO_REFUSAL]
        gate_call = person_step.script_call(tokens, ("loop_gate.py",))
        if gate_call and "hook" in gate_call[1]:
            return [HOOK_CALL_REFUSAL]
        link = person_step.script_call(tokens, ("loop_paths.py",))
        if link and "set" in link[1] and self.linked_project(link[1], folder):
            return [LINK_REFUSAL]
        program = program_name(tokens[0])
        program = "rm" if program in ("unlink", "rmdir") else program  # each removes what it names, as rm does
        if program.startswith("git-") and len(program) > 4:
            return self.git([program[4:], *tokens[1:]], folder, text, depth, hops, ())
        if program == "git":
            return self.git(tokens[1:], folder, text, depth, hops, ())
        if program == "gh":
            return self.gh(tokens[1:], folder, text, depth, hops)
        kind = gate_trust.language(program)
        if kind:
            found = self.inline_writes(source, folder)
            if program in EDITORS or kind == "ruby":
                return list(dict.fromkeys(found + self.hook_files("ruby" if kind == "ruby" else program,
                                                                  tokens[1:], folder)))
            if found or (kind == "python" and any(re.fullmatch(r"-[A-Za-z]*c.*", token) for token in tokens[1:])):
                return found
        if program in ("rm", "mv", "chmod", *WRITERS, *EDITORS):
            return self.hook_files(program, tokens[1:], folder)
        if program in ("trap", "coproc") and any(GITWORD.search(token) for token in tokens[1:]):
            return self.unreadable(folder, f"{program} runs a command later")
        if BRACES.search(tokens[0]) and GITWORD.search(tokens[0]):
            return self.unreadable(folder, "a brace list builds the program")
        if EXPANSION.search(tokens[0]) and "\n" not in tokens[0]:
            args = [token for token in tokens[1:] if not token.startswith("-")]
            shaped = args[:1] == ["commit"] or args[:1] == ["pr"] and args[1:2] in (["create"], ["merge"])
            shaped = shaped or args[:1] == ["push"] and dry_run_sandbox(folder) is not None
            cut = (tokens[0].endswith("$") or tokens[0].startswith("`")) and GITWORD.search(source)
            if shaped or cut or GITWORD.search(tokens[0]) or GITWORD.search(text.strip().split("\n")[0]):
                return self.unreadable(folder, "the program is named by a variable or a substitution")
            return []
        script = script_of(tokens)
        return self.script(script, text, folder, depth, hops, source) if script else []

    def git(self, rest, folder, text, depth, hops, trail):
        """Return the findings for a git command: a dry run's containment, then the loop's rules."""
        index, word = subcommand(rest, GIT_VALUE_FLAGS)
        target, resolved = git_folder(folder, rest[:index])
        risky = any(flag == "--config-env" or flag == "-c" and gate_push.RISKY_KEY.match(setting.partition("=")[0])
                    for flag, setting in option_pairs(rest[:index]))
        hidden = [gate_push.UNREADABLE_OPTIONS] if not trail and (risky or word in gate_push.PUSHES
                                                                    or word not in builtins()) \
            and judges_config(target if resolved else folder) \
            and gate_push.options_unreadable(text, rest[:index], word) else []
        where = target if resolved else folder
        if stuck_repo(where) and "." not in (subcommand(rest, GIT_VALUE_FLAGS)[1] or ""):  # git-x.sh is no command
            return [stuck_refusal(stuck_repo(where))]
        strange = gate_options.global_unknown(rest[:index])
        if strange and (known(where) or dry_run_sandbox(where) is not None):
            hidden.append(gate_options.GLOBAL_REFUSAL.format(flags=" ".join(strange)))
        transport = [setting.partition("=")[0] for flag, setting in option_pairs(rest[:index])
                     if flag == "-c" and gate_trust.TRANSPORT_KEY.match(setting.partition("=")[0])]
        if transport and word in NETWORK_WORDS and (judges_config(where) or dry_run_sandbox(where) is not None):
            hidden.append(gate_trust.TRANSPORT_REFUSAL.format(word=word, key=transport[0]))
        unread = gate_options.read(word, rest[index + 1:])[2] if word in NETWORK_WORDS else []
        if unread and (known(where) or dry_run_sandbox(where) is not None):
            hidden.append(gate_options.NETWORK_REFUSAL.format(flags=" ".join(unread)))
        hidden += gate_commands.setting_refusals(option_pairs(rest[:index])) \
            if judges_config(where, item_branch_known) else []
        hidden += bare_option(rest[:index]) if judges_config(where) else []
        unread = gate_gitargs.unreadable(word, rest[index + 1:])
        if unread and (known(where) or dry_run_sandbox(where) is not None):
            hidden.append(gate_gitargs.UNREAD_REFUSAL.format(word=word, flags=" ".join(unread)))
        hidden += gate_trust.plugin_tree(word, rest[index + 1:], target, folder) if resolved else []
        hidden += self.home_git(rest, index, folder, where, word)
        return (hidden + self.contain_git(rest, folder) + self.git_rules(rest, folder, text, depth, hops, trail)
                + git_attacks(word, rest[:index], rest[index + 1:], git_folder(folder, rest[:index])[0]))

    def git_rules(self, rest, folder, text, depth, hops, trail):
        """Return the findings for a git command: its alias, its commit, a push, and a bypass of git hooks."""
        index, word = subcommand(rest, GIT_VALUE_FLAGS)
        options, args = rest[:index], rest[index + 1:]
        target, resolved = git_folder(folder, options)
        if word is None:
            return []
        expanded = unquoted_expansions(text)
        loose = [token for token in (*options, word) if re.search(r"\s", token)
                 and (token == word or re.match(r"--?[a-z][\w-]*\s", token) and not token.startswith(("-c", "-C")))
                 and not re.search(rf"(?<![=\w])([\"']){re.escape(token)}\1", text)]
        if loose:  # a variable of several words among git's options or in the subcommand place
            if ifs_touched(self.source or text):
                return [SUBCOMMAND_REFUSAL.format(word=loose[0].split()[0])]
            pieces = [part for token in (*options, word) for part in (token.split() if token in loose else [token])]
            return self.git(pieces + args, folder, text, depth, hops, trail)
        if expanded and ifs_touched(self.source or text) and not standalone(word, text):
            return [SUBCOMMAND_REFUSAL.format(word=word)]  # an expansion in the subcommand place, with IFS changed
        if (EXPANSION.search(word) or BRACES.search(word) or re.search(r"[?*\[]", word)) and not_resolved(
                word, self.source or text):
            return [NOT_RESOLVED_REFUSAL.format(word=word)]
        if EXPANSION.search(word) or BRACES.search(word):
            for rest_words in [*words_after_a_built_subcommand(self.source or text), args] if could_name(
                    word, "config", expanded) else ():  # a subcommand that may be config: judge the words as config's
                found_bare, filed_bare = bare_write(rest_words, expanded)
                if config_unread_word(rest_words, expanded, hypothetical=True) or found_bare and (
                        filed_bare or judges_config(target if resolved else folder)) or (
                        expanded and ifs_touched(self.source or text) and not plain_config_read(rest_words)):
                    return [SUBCOMMAND_REFUSAL.format(word=word)]
            return self.unreadable(target if resolved else folder, "git's subcommand is built at run time")
        sent = word if word in ("send-pack", "http-push") else None
        word = "push" if sent else word
        args = resplit(args, text) if word == "config" else args
        line = self.source or text
        if word == "config":
            key_problem = config_key_problem(line, judges_config(target if resolved else folder))
            if key_problem:
                return [key_problem]
        under_eval = bool(EVAL_WORD.search(plain_text(line)))  # a variable inside an eval is split, quoted or not
        if word == "config" and ifs_touched(line) and not plain_config_read(args, line) and (
                expanded or any(resolved_word(token, line, under_eval) for token in args)) \
                and not only_held_literals(line):
            return [CONFIG_IFS_REFUSAL]
        if word in ("config", "remote") and (word == "remote" or writes_config(args)):
            self.addressed = self.addressed or gate_address.sets_address(word, args, config_pairs(args))
        if word in ("config", "remote") and judges_config(target if resolved else folder, item_branch_known):
            found = gate_trust.config_refusal(args, target if resolved else folder) if word == "config" \
                else gate_trust.remote_refusal(args)
            if found:
                return found
        bare = []
        if word == "config":
            unread_word = config_unread_word(args, expanded)
            if unread_word:
                return [CONFIG_UNREAD_REFUSAL.format(word=unread_word)]
            keys = config_pairs(args)
            if writes_config(args) and keys and PUSH_CONFIG.match(keys[0]) \
                    and judges_config(target if resolved else folder):
                return [PUSH_CONFIG_REFUSAL]
            found_bare, filed_bare = bare_write(args, expanded)
            if found_bare and (judges_config(target if resolved else folder) or filed_bare):
                bare = [BARE_REFUSAL]  # added to what the other rules find, so the project rule still answers too
            set_here = {setting.partition("=")[2] for flag, setting in option_pairs(options)
                        if flag == "-c" and setting.startswith("engineeringloop.envset=")}
            for scope in gate_config.parse(args).scopes:  # GIT_CONFIG_GLOBAL=f git config --global core.bare true
                if found_bare and CONFIG_SCOPE_ENV.get(scope) in set_here:
                    return [CONFIG_ENV_REFUSAL.format(scope=f"--{scope}", name=CONFIG_SCOPE_ENV[scope])]
            defined = config_alias(args)
            if defined:
                self.git_aliases[defined[0]] = defined[1]
            if sets_hooks_path(args) and judges_config(target if resolved else folder, refusable):
                return [HOOKS_REFUSAL + "."]
            if widens_config(args) and judges_config(target if resolved else folder, refusable):
                return [SETTINGS_REFUSAL + "."]
            if judges_config(target if resolved else folder, item_branch_known):  # as the settings list
                parsed = gate_config.parse(args)
                if parsed.action in (None, "set") and len(parsed.names) >= 2 \
                        and not gate_trust.other_file(parsed, target if resolved else folder):
                    refused = gate_commands.key_refusal(parsed.names[0], parsed.names[1])
                    if refused:
                        return [refused]
        alias = alias_of(target, options, word, self.git_aliases) if resolved and word not in trail else None
        if alias is not None:
            if hops >= ALIAS_DEPTH:
                return self.unreadable(target, "git aliases nest too deep")
            if alias.startswith("!"):
                return self.run(" ".join([alias[1:], *(shlex.quote(token) for token in args)]), target, depth, hops + 1)
            return self.git(options + words(alias) + args, folder, text, depth, hops + 1, (*trail, word))
        found = list(bare)
        event = commit_event(word, args)
        where = target if resolved else folder
        if resolved and self.project_mode(where):
            found += gate_project_wire.git_found(sent or word, args, options, where, self.project, self.switched,
                                                 builtins, lambda parsed: gate_trust.other_file(parsed, where))
        if known(where):
            named = [token for token in args if not token.startswith("-")][:1]
            found += [gate_address.SENT.format(word=sent)] if sent and not set(named) <= remote_names(where) else []
            moved = rewritten_ref(word, args, where)
            if moved:
                found.append(f"git {word} rewrites {moved}: a loop branch and the default branch move only by "
                             "commits the gate judges. Only a person rewrites or deletes them.")
            if word in ("fetch", "pull") and any(name == "refmap" for name, _ in gate_options.read(word, args)[0]):
                found.append(f"git {word} --refmap names where fetched branches are written, which the gate does "
                             "not read. Fetch without it, or name each refspec.")
            foreign = foreign_tree(word, args, where) if loop_branch(where) is not None else None
            if foreign:
                found.append(f"git {word} takes the tree of {foreign} onto a loop branch, which is neither HEAD nor "
                             "behind it: the gate judges only commits made on the branch itself.")
            found += fetched_onto(word, args, where) if word in ("fetch", "pull") else []
            found += self.git_runs(options, word, args, where, depth, hops)
            found += self.after_switch(word, args, where, folder)
        elif judges_config(where):  # an item session: the commands git -c runs are judged in every repo
            found += self.git_runs(options, word, args, where, depth, hops)
        if (event or word == "push") and (refusable(target if resolved else folder) or gate_unread.item_session()):
            hooks_path = any(flag == "-c" and value.partition("=")[0].lower() == "core.hookspath"
                             for flag, value in option_pairs(options))
            if word in ("commit", "push", "merge", "am") and skips_hooks(word, args) or hooks_path:
                found.append(f"git {word} skips git hooks (--no-verify, -n or core.hooksPath). Run it without.")
            found += self.lost_folder(folder, f"git {word}")
        if word == "push" and self.worktree and reads_head(args) and known(self.worktree[0]) and os.path.realpath(
                target if resolved else folder) != self.worktree[1]:
            found.append(f"{UNREADABLE} (a push of HEAD, or with no refspec, follows git worktree add and a cd in the "
                         "same command: the gate cannot tell which branch is sent. Push in its own command and name "
                         "the branch).")
        if word == "push" and resolved:
            found += self.push_rules(args, target, options, text)
        if resolved:
            found += gate_layout2.specs_command_refusal(word, args, target, gate_folders.known_specs())
        if resolved and (word in ("add", "commit", "rm", "mv", "stash", "reset")
                         or gate_layout2.is_specs_repo(target, gate_folders.known_specs())):
            found += self.specs_rules(word, args, target)
        if resolved:
            found += self.checkout_rules(word, args, target)
        if word == "add" and resolved and (refusable(target) or gate_unread.item_session()):
            self.swept[target] = sweep(args, target)
        if event and not resolved:
            return found + self.unreadable(folder, "git -C, --git-dir or --work-tree names a folder built at run time")
        if event and (refusable(target) or gate_unread.item_session()):
            found += secret_refusal(self.swept.get(target, []), "would be staged by the git add in this command")
        found += self.item_rules(word, args, event, where, self.start) if gate_unread.item_session() and resolved \
            else []
        return found + (self.verdict("commit", target, text) if event else [])

    @staticmethod
    def item_rules(word, args, event, where, start=None):
        """Return what an item session may not do in any repo: switch onto the default branch, or commit on it (except
        in its own specs repo, which the skills commit on its default branch: gate_session).

        Off a known repo's loop branch a commit is not judged by the loop's rules, so its secret files are. difftool,
        mergetool and filter-branch run commands from options and settings the gate does not read, so none runs.
        """
        if gate_gitargs.item_refusal(word):
            return [gate_gitargs.item_refusal(word)]
        guarded = word in ("commit", "reset", "rebase") and (loop_branch(where) is not None
                                                             or gate_session.is_own_specs(where, start))
        if guarded and word == "commit" and amends(args):
            return ["git commit --amend in an item session replaces a commit in the specs repo or on a loop branch, "
                    "which could drop a locked test or a record the driver reads. Make a new commit instead."]
        if guarded and (word == "rebase" and event or word == "reset" and moves_head(args, where)):
            return [f"git {word} in an item session moves HEAD off the commits already made in the specs repo or on "
                    "a loop branch, which could drop a locked test or a record the driver reads. Make a new commit "
                    "instead; `git reset -- <path>` and `git restore --staged <path>` unstage a file."]
        if not event and word not in ("checkout", "switch", "branch", "update-ref", "push", "worktree"):
            return []
        words = args[:args.index("--")] if "--" in args and word == "checkout" else args
        moving = word != "branch" or gate_gitargs.given(word, args, "force", "move", "M", "copy", "C")
        if moving and any(EXPANSION.search(token) or UNREAD_REF.search(token) for token in words):
            return [f"{UNREADABLE} (in an item session git {word} names a ref the gate cannot read)."]
        if word == "push":
            return []
        found, defaults = [], default_names(where)
        made = gate_gitargs.values(word, args, "b", "B") + gate_gitargs.operands(word, args)[1:2] \
            if word == "worktree" else []
        found += [f"default-merge: an item session does not make a worktree on the default branch ({name}): only a "
                  "person commits there." for name in made if DEFAULT_REF.sub("", name) in defaults][:1]
        rewritten = rewritten_ref(word, args, where) if word in ("branch", "update-ref") and not known(where) else None
        found += [f"default-merge: git {word} moves {rewritten}: in an item session the default branch moves only by "
                  "a person's merge."] if rewritten else []
        moved = branch_switch(word, args, where) if word in ("checkout", "switch") else None
        named = [DEFAULT_REF.sub("", value) for value in gate_gitargs.operands(word, args)[:1]] if moved == "" else []
        if moved is not None and (DEFAULT_REF.sub("", moved) in defaults or set(named) & defaults):
            found.append(f"default-merge: an item session does not switch or check out onto the default branch "
                         f"({moved or named[0]}): only a person commits there. Stay on the item's loop branch.")
        current = head_branch(where)
        if event and current in defaults and not gate_session.is_own_specs(where, start):
            found.append(f"default-merge: an item session does not commit on the default branch {current}. Only a "
                         "person commits there.")
        if event and not refusable(where):
            try:
                found += rule_no_secret_files(where)
            except CannotCheck as error:
                found.append(f"the gate could not check this commit: {error}")
        return found

    def after_switch(self, word, args, where, folder):
        """Return the refusal for a commit, merge or the like after a switch to a default-named branch in one command.

        Notes a switch, or a worktree add, for the push that may follow.
        """
        key, found = os.path.realpath(where), []
        held = self.switched.get(key)
        if word in AFTER_SWITCH and held and re.sub(r"^(?:refs/heads/|refs/remotes/)?(?:origin/)?", "", held) in (
                default_names(where)):
            found.append(f"default-merge: git {word} runs after a switch to the default branch {held} in the same "
                         "command. Only a person commits or merges into it.")
        if word == "worktree" and args[:1] == ["add"]:
            self.worktree = (where, os.path.realpath(folder))
        elif branch_switch(word, args, where) is not None:
            self.switched[key] = branch_switch(word, args, where)
            self.started.discard(key)
            if creates_from(word, args):
                self.started.add(key)
        return found

    def git_runs(self, options, word, args, where, depth, hops):
        """Return the findings for the commands a git command runs: bisect run, submodule foreach, difftool -x, -c."""
        commands = []
        for flag, setting in option_pairs(options):
            key, _, value = setting.partition("=")
            plain = value.lower() in ("", "true", "false", "0", "1")
            if flag == "-c" and (key.lower() == "core.fsmonitor" and not plain or value.lstrip().startswith("!")):
                commands.append(value.lstrip().lstrip("!"))
        if word == "bisect" and args[:1] == ["run"] and len(args) > 1:
            commands.append(" ".join(shlex.quote(token) if not EXPANSION.search(token) else token
                                     for token in args[1:]))
        if word == "submodule":
            at, kind = subcommand(args, ())
            if kind == "foreach":
                rest = [token for token in args[at + 1:] if token not in ("--recursive", "-q", "--quiet")]
                commands.append(" ".join(rest))
        if word in ("difftool", "mergetool"):  # mergetool has no -x; read as difftool's, so none slips past
            commands += gate_gitargs.values("difftool", args, "extcmd")
        if word == "rebase":
            commands += gate_gitargs.values(word, args, "exec")
        if word == "filter-branch":
            commands += [value for name in FILTERS for value in flag_values(args, "\0", name)]
        found = gate_push.program_settings(setting for flag, setting in option_pairs(options) if flag == "-c")
        found += [gate_push.CONFIG_ENV] if any(flag == "--config-env" for flag, _ in option_pairs(options)) else []
        for command in commands:
            if only_expansions(command):
                found += self.unreadable(where, f"git {word} runs a command built at run time")
            elif hops >= ALIAS_DEPTH:
                found += self.unreadable(where, f"git {word} runs commands nested too deep")
            else:
                found += self.run(command, where, depth, hops + 1)
        hooks_path = any(flag == "-c" and value.partition("=")[0].lower() == "core.hookspath"
                         for flag, value in option_pairs(options))
        if hooks_path and word not in ("commit", "push", "merge", "am") and judges_config(where, refusable):
            found.append(HOOKS_REFUSAL + ".")
        return found

    def linked_project(self, words, folder):
        """Say whether a loop_paths.py set would change the link of a repo that has a project: the repo the command
        runs in, or one a word of it names, looked at before the change, under every name its link is saved by."""
        if self.same_link(words, folder):
            return False
        places = [folder] + [os.path.join(folder, os.path.expanduser(value)) for word in words
                             for value in (word, word.partition("=")[2]) if value and not EXPANSION.search(value)]
        for place in dict.fromkeys(place for place in places if os.path.isdir(place)):
            root = loop_paths.production_root(place)
            if root and (self.project_mode(root) or gate_project_wire.linked(root)):
                return True
        return False

    @staticmethod
    def same_link(words, folder):
        """Say whether a loop_paths.py set leaves a repo's link as it is: the specs folder its words give is the one
        every source names now (the session's variable, the saved entry, the saved default), the folder name is the
        one the repo is read by, and no saved default changes. A word the gate cannot read, or a repo with no link
        yet, is not the same."""
        given, index = {}, 0
        while index < len(words):
            name, joined, value = words[index].partition("=")
            index += 1
            if name in ("--specs", "--name", "--repo") and not joined and index < len(words):
                value, index = words[index], index + 1
            if name in ("--init", "set") and not joined:
                continue
            if name not in ("--specs", "--name", "--repo") or name in given or not value or EXPANSION.search(value):
                return False  # --default, a word said twice, or one the gate does not read
            given[name] = value
        try:
            now = loop_paths.locate(os.path.join(folder, os.path.expanduser(given.get("--repo", "."))), owners=False)
            specs = os.path.realpath(os.path.join(folder, os.path.expanduser(given["--specs"])))
            saved = loop_paths.load()
            entry = saved["projects"].get(now["key"]) or loop_paths.saved_by_folder(saved, now["production"])
            named = [os.environ.get(loop_paths.ENV_SPECS), entry.get("specs"), saved.get("default")]
            named = [os.path.realpath(os.path.expanduser(str(value))) for value in named if value]
        except (loop_paths.NotSet, OSError, ValueError, KeyError, TypeError, AttributeError):
            return False
        return all(path == specs for path in named) and given.get("--name", now["project"]) == now["project"]

    def home_git(self, rest, index, folder, where, word):
        """Return the refusal for a git command run in the loop's home, or on a path in it: -C, --git-dir,
        --work-tree, the folder the command runs in, or any word of it."""
        home = loop_paths.home()
        values = [value for token in rest for value in (token, token.partition("=")[2])
                  if value and not value.startswith("-") and not EXPANSION.search(value) and "\0" not in value]
        places = [where, folder] + [os.path.join(folder, drive_path(os.path.expanduser(value))) for value in values]
        own = self.feature_session()  # a feature session's own work checkout is a repository in the home's work folder
        place = next((place for place in dict.fromkeys(places) if gate_records.inside(place, home)
                      and not gate_records.in_specs(place, home, gate_folders.known_specs())
                      and not (own and gate_layout2.inside(os.path.realpath(place), os.path.realpath(own)))), None)
        return [HOME_GIT_REFUSAL.format(word=word or "", place=place)] if place else []

    def link_targets(self, args, folder):
        """Return the refusal for an ln whose target is the loop's home or a folder of the driver's records, a
        protected record, a project's folder in a specs repo (or a folder above it in that repo), or a file or
        folder git keeps its refs in: a link made and used in one line is not there when the line is judged.

        A target is read from the folder the command runs in and from the folder the link goes in, as a symbolic
        link's own text is."""
        given = [made for token in operands(args, *WRITE_VALUES["ln"]) for made in gate_folders.braces(token)]
        aimed = any(token.startswith(("-t", "--target-directory")) for token in args)
        targets = given if aimed or len(given) < 2 else given[:-1]
        last = os.path.join(folder, os.path.expanduser(given[-1])) if given else folder
        beside = last if os.path.isdir(last) else os.path.dirname(last)
        bases = [folder] if aimed or len(given) < 2 else [folder, beside]
        home, found = loop_paths.home(), []
        for token in targets:
            if EXPANSION.search(token):
                continue
            for path in dict.fromkeys(os.path.abspath(match) for base in bases
                                      for match in gate_folders.named(os.path.expanduser(token), base)):
                real = os.path.realpath(path)
                what = "the loop's home or a folder of the driver's records" \
                    if gate_records.record_folder(real, home) else "a project's folder in the specs repo" \
                    if gate_records.project_folder(real, gate_folders.known_specs()) else "a file the loop protects" \
                    if self.specs_files([path], folder, "ln", above=True) else None
                found += [LINK_TO_REFUSAL.format(name=token, what=what)] if what else []
        return list(dict.fromkeys(found))

    def protected_line(self, folder):
        """Say whether the line being judged is in, or names, a specs repo, the loop's home or the grant folder: its
        start, a folder any of its commands runs in, or any of its words (a feature session's own checkout in the home
        is no such place)."""
        places = [*gate_folders.known_specs(), *gate_layout2.homes(), gate_layout2.grant_folder()]
        work = gate_layout2.work_folder()

        def wanted(path):
            """Say whether a resolved path is in a protected place and not in a feature checkout."""
            return not gate_layout2.inside(path, work) and any(gate_layout2.inside(path, place) for place in places)
        folders = {os.path.realpath(place) for place in (folder, self.start or folder, *self.visited)}
        if any(wanted(place) for place in folders):
            return True
        try:
            words = split_words(self.source or "")
        except ValueError:
            words = (self.source or "").split()
        return bool(gate_layout2.words_reaching(words, self.source or "", folder, wanted, contains=places))

    def hook_files(self, program, args, folder):
        """Return the refusal for a change to a file in the hooks folder of a repo the loop judges.

        Removing, moving or chmod -x, a copy, link, install, tee, truncate, dd of=, rsync or an in-place sed or perl
        onto it, a directory copy into the git folder that brings its own hooks folder, or a redirection into it. A
        run's engineering-loop.md and .production-key in the specs repo are not written either, nor the project's
        status.json, status.md, approval.json and tests-lock.json, a spec folder's item.json, tests-lock.json and
        .run/run-log.jsonl.
        """
        if program == "chmod" and not removes_exec(args):
            return []
        paths = [os.path.expanduser(made) for token in written_paths(program, args)
                 for made in gate_folders.braces(token)]  # as bash expands a brace word, before the paths are judged
        unresolved = [token for token in paths if EXPANSION.search(token) and not token.startswith("/dev/")]
        paths = [token for token in paths if not EXPANSION.search(token) and not token.startswith("/dev/")]
        paths += [match for token in paths if gate_folders.GLOB.search(token)
                  for match in gate_folders.named(token, folder)[1:]]  # what a glob among them names on disk now
        how = "a redirect" if program == "redirect" else program
        pending = [UNRESOLVED_REFUSAL.format(word=token, how=how) for token in unresolved[:1]
                   if program != "chmod" and self.protected_line(folder)]
        found = pending + self.specs_files(paths, folder, how) \
            + gate_trust.protected(paths, folder, how, known, hooks_folders) if program != "chmod" else []
        if program in ("cp", "mv", "ln", "install", "rsync", "rm"):
            found = list(dict.fromkeys(found + self.words_reach(program, args, folder)))
        found += self.link_targets(args, folder) if program == "ln" else []
        if program in ("rm", "mv"):
            found += [STATE_REFUSAL.format(name=token, how=how).replace("specs repo: ", "driver record: ", 1)
                      for token in paths
                      if gate_records.holds_records(os.path.realpath(os.path.join(folder, token)), loop_paths.home())]
        in_git = ".git" in os.path.realpath(folder).split(os.sep)
        near = [nearest_folder(folder, token) for token in paths if in_git or re.search(r"hooks|\.git", token)]
        repos = {folder, *near}
        copied = directory_sources(program, args, folder)
        for repo in sorted(repos):
            if not refusable(repo):
                continue
            for hooks in hooks_folders(repo):
                for token in paths:
                    path = os.path.realpath(os.path.join(folder, token))
                    below = path == hooks or path.startswith(hooks + os.sep)
                    above = program in ("rm", "mv", "chmod") and hooks.startswith(path.rstrip(os.sep) + os.sep)
                    into = path == os.path.dirname(hooks) and any(
                        os.path.basename(source) == os.path.basename(hooks)
                        or os.path.isdir(os.path.join(source, os.path.basename(hooks))) for source in copied)
                    if below or above or into:
                        return found + [HOOKS_REFUSAL + f" ({program} {token})."]
        return found

    def contain_git(self, rest, folder):
        """Return what a dry run refuses in a git command: a push or remote that leaves the machine, a lifted mark."""
        index, word = subcommand(rest, GIT_VALUE_FLAGS)
        options, args = rest[:index], rest[index + 1:]
        keys = [value.partition("=")[0] for flag, value in option_pairs(options) if flag in ("-c", "--config-env")]
        keys = [key for key in keys if BOUNDARY_KEY.match(key)]
        word = "push" if word in ("send-pack", "http-push") else word
        if word not in ("push", "remote", "config") and not keys:
            return []
        target, resolved = git_folder(folder, options)
        sandbox = dry_run_sandbox(target if resolved else folder)
        if sandbox is None:
            return []
        if not resolved:
            return [DryRun(f"git {word}: -C, --git-dir or --work-tree names a folder built at run time.")]
        found = [f"git -c {key}: a dry run's remotes, includes and network settings are not set by a command."
                 for key in keys]
        if word == "push":
            for address in pushed_to(target, args, options):
                if not inside(sandbox, address):
                    found.append(f"git push to {address}: a dry run pushes only to the sandbox's own origin.")
        elif word == "remote":
            action = subcommand(args, ())[1]
            if action in ("add", "set-url", "rename"):
                found.append(f"git remote {action}: a dry run keeps its one remote, the sandbox's own origin.")
        else:
            parsed = gate_config.parse(args)
            key = gate_config.key(parsed)
            if key and (re.match(r"^engineeringloop\b", key, re.IGNORECASE) or BOUNDARY_KEY.match(key)) \
                    and parsed.action not in ("get", "list"):
                found.append(f"git config {key}: a dry run's mark, remotes and network settings are not changed.")
            if gate_config.writes(parsed) and {"global", "system"} & set(parsed.scopes):
                found.append("git config --global or --system: a dry run does not write the person's own settings.")
            if parsed.action in ("remove-section", "rename-section", "edit"):
                found.append(f"git config {parsed.action}: a dry run's mark and its remote are not changed.")
        return [DryRun(item) for item in found]

    def contain_gh(self, rest, folder):
        """Return what a dry run refuses in a gh command: a pull request, or an api call that writes."""
        index, word = subcommand(rest, GH_VALUE_FLAGS)
        if word not in ("pr", "api") or dry_run_sandbox(folder) is None:
            return []
        args = rest[index + 1:]
        if word == "pr":
            kind = subcommand(args, GH_VALUE_FLAGS)[1]
            return [DryRun(f"gh pr {kind}: a dry run stops before the pull request.")] if kind in (
                "create", "merge") else []
        method = api_method(args)
        fields = any(re.match(r"^(-f|-F|--field|--raw-field|--input)(=|$)", token) for token in args)
        if (method or ("POST" if fields else "GET")) != "GET":
            return [DryRun("gh api write: a dry run changes nothing on a git host.")]
        return []

    def push_rules(self, args, where, options=(), text=""):
        """Return the findings for a push: a loop branch judged where sent; any branch refused onto the default.

        In an item session a push from a repo the loop does not know is still refused if it forces, mirrors or deletes.
        """
        if not known(where):
            if not gate_unread.item_session():
                return []
            current = head_branch(where) or None
            configured = [] if named_specs(args) else bare_specs(args, options, where, current)
            onto = [target for _, target in pushed_refs(args, current, configured) if target in default_names(where)
                    and not gate_session.is_own_specs(where, self.start)]
            return gate_push.refusal(args, configured) + [
                f"default-merge: git push sends onto the default branch {onto[0]}: in an item session only a "
                "person's merge moves it, in any repo."] if onto else gate_push.refusal(args, configured)
        current = head_branch(where) or None
        found = []
        switched = self.switched.get(os.path.realpath(where))
        if switched is not None:
            current = switched or None
            follows = os.path.realpath(where) in self.started and reads_head(args) and not named_specs(args)
            if (not switched and reads_head(args)) or follows:
                return [f"{UNREADABLE} (a push of HEAD, or with no refspec, follows a git checkout or switch in the "
                        "same command that names no branch, or makes one from a start point and names no refspec: the "
                        "gate cannot tell which branch is sent. Push in its own command and name the branch)."]
        if any(flag == "--config-env" and PUSH_CONFIG.match(value.partition("=")[0]) for flag, value in
               option_pairs(options)):
            found.append(f"{UNREADABLE} (git --config-env sets a push setting from the environment).")
        if not named_specs(args) and any(flag == "-c" and value.startswith("engineeringloop.envset=")
                                           for flag, value in option_pairs(options)):
            found.append(f"{UNREADABLE} (a push with no refspec runs where the command sets the config files git "
                         "reads: GIT_CONFIG_GLOBAL, GIT_CONFIG_SYSTEM, HOME, XDG_CONFIG_HOME or GIT_DIR).")
        if any(re.search(r"\$\(|`", spec) or spec.endswith("$") for spec in push_operands(args)):
            found.append(f"{UNREADABLE} (a push names a refspec that a command substitution builds).")
        moved = reaches_default(args, current, where, options)
        if moved:
            found.append(f"default-merge: this git push moves the default branch ({moved}). Only a person pushes or "
                         "merges into it.")
        configured = [] if named_specs(args) else bare_specs(args, options, where, current)
        found += [gate_address.SET_EARLIER] if self.addressed else []
        found += gate_address.moved(git, where, gate_options.repositories("push", args), option_pairs(options), current)
        found += gate_push.refusal(args, configured)
        if gate_push.unreadable(args, text):
            found.append(gate_push.UNREADABLE)
        for source, destination in pushed_refs(args, current, configured):
            if source and LOOP_PREFIX.match(destination) and source != destination:
                found.append(f"git push sends {source} onto {destination}: a loop branch is pushed only from its own "
                             "branch, so the gate judges what is sent.")
                continue
            if source and destination in default_names(where) and not BRANCH.match(source):
                found.append(f"default-merge: git push sends {source} onto the default branch {destination}. Only a "
                             "person pushes or merges into it.")
                continue
            if not source or not BRANCH.match(source):
                continue
            if destination in default_names(where):
                found.append(f"git push sends {source} onto the default branch {destination}. A loop branch reaches "
                             "the default branch only through a pull request that is merged.")
                continue
            commit = (git(where, "rev-parse", "--verify", "--quiet", f"refs/heads/{source}^{{commit}}",
                          check=False) or "").strip()
            try:
                judged = check(where, "push", head=commit, branch=source) if commit else []
            except CannotCheck as error:
                judged = [f"the gate could not check this push: {error}"]
            found += [f"{source}: {item}" for item in judged]
        return found

    def specs_runs(self, where, any_branch=False):
        """Return (specs repo, project folder, run folder) for each loop run whose specs repo is the one at where.

        With any_branch, a known repo off a loop branch (a project branch, the default one, a detached HEAD) counts
        too, with no run folder, and a project folder the loop cannot read or that names another repo still counts.
        """
        top = loop_paths.production_root(where)
        if top is None:
            return []
        try:
            saved = loop_paths.load()["projects"].values()
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            saved = []
        roots = {entry.get("root") for entry in saved if isinstance(entry, dict) and entry.get("specs")
                 and os.path.realpath(str(entry["specs"])) == top}
        roots.add(loop_paths.production_root(self.start or where))
        roots.add(loop_paths.production_root(os.environ.get("CLAUDE_PROJECT_DIR") or self.start or where))
        session = loop_paths.production_root(os.environ["CLAUDE_PROJECT_DIR"]) \
            if os.path.isdir(os.environ.get("CLAUDE_PROJECT_DIR") or "") else None
        runs = []
        for root in sorted(root for root in roots if root and root != top):
            branch = BRANCH.match(head_branch(root))
            paths = None
            checkout = gate_layout2.checkout_feature(root)  # a feature's work checkout is that feature's, on any branch
            for read in ((loop_paths.resolve,) if branch else ()) + ((loop_paths.locate,) if any_branch or checkout
                                                                      else ()):
                try:
                    paths = (read(root) if read is loop_paths.resolve else read(root, owners=False)) \
                        if known(root) else None
                    break
                except (loop_paths.NotSet, OSError, ValueError, KeyError, TypeError):
                    paths = None
            if paths and os.path.realpath(paths["specs"]) == top:
                folder = os.path.realpath(paths["folder"])
                if paths.get("layout") == 2 and checkout:
                    if session and root != session:
                        if not any_branch:
                            continue  # another feature's checkout: the call is judged by the session's own checkout
                        branch = None
                    else:
                        branch = Named(checkout)
                elif paths.get("layout") == 2 and branch and session and root != session:
                    if not any_branch:
                        continue
                    branch = None
                if not branch and not any_branch:
                    continue
                runs.append((top, folder, self.run_folder(paths, branch.group(1)) if branch else None))
        return runs

    @staticmethod
    def run_folder(paths, name):
        """Return the folder the run on loop/[name] writes in; one not there yet is still its path, so it refuses."""
        try:
            return spec_folder(paths, name) or os.path.join(paths["folder"], name)
        except (CannotCheck, loop_paths.NotSet):
            return os.path.join(paths["folder"], name)

    def specs_rules(self, word, args, where):
        """Return the findings for staging or committing in the specs repo of a loop run: only the run's own folder."""
        runs = self.specs_runs(where)
        if not runs:
            return []
        top = loop_paths.production_root(where)
        owned = [run for _, project, run in runs if run and gate_layout2.is_layout2(project)]
        found = self.shared_index(word, args, where, owned) + self.specs_allowed(word, args, where, owned)
        if word not in ("add", "commit", "rm", "mv"):
            return found
        if any(token.startswith("--pathspec-from-file") for token in args):
            return found + [f"{UNREADABLE} (a specs repo command takes its paths from a file during a run)."]
        if word == "commit":
            paths = operands(args, COMMIT_VALUES, COMMIT_LONG_VALUES)
            staged = not paths or "--include" in args or "i" in short_flags(args)
            listed = []
            if staged:
                listed = names(git(top, "diff", "--cached", "--name-only", "--no-renames", "-z", check=False))
            if "--all" in args or "a" in short_flags(args):
                listed += names(git(top, "diff", "--name-only", "--no-renames", "-z", check=False))
            chosen = [os.path.join(top, name) for name in listed]
        else:
            paths = operands(args, "", ("--pathspec-from-file", "--chmod"))
            if word == "add" and not paths and gate_gitargs.given(word, args, "all", "update"):
                paths = [top]
            chosen = []
        for token in paths:
            if EXCLUDING.match(token):
                continue
            base = top if token.startswith(":/") else where
            chosen.append(os.path.join(base, re.sub(r"^:(?:/|\(top\))", "", os.path.expanduser(token))))
        for specs, project, run in runs:
            hidden = os.path.join(run, ".run")
            relative = gate_trust.relative(hidden, specs).replace(os.sep, "/")
            for path in dict.fromkeys(os.path.realpath(path) for path in chosen):
                found += outside_run(path, specs, project, run)
                if word == "add" and path == run and os.path.isdir(hidden) and git(
                        top, "check-ignore", "-q", "--", relative + "/x", check=False) is None:
                    found.append(f"specs repo: {relative}/ holds working files, which are never committed. Name the "
                                 "files to stage: spec.md, plan.md, tests-lock.json, verify.md, run-summary.md.")
        return found

    @staticmethod
    def specs_allowed(word, args, where, owned):
        """Return the refusal for a git command in the specs repo that a feature session (layout 2) may not run.

        An allow-list: the reads, fetch and push, add, commit, rm and mv (their paths are judged by specs_rules), a
        branch listing, and an unstage of its own files. Anything else writes the tree, the index or a ref the
        sessions share (checkout, restore of files, apply, cherry-pick, merge, pull, rebase, clean, update-index,
        read-tree, revert, am, update-ref, symbolic-ref, worktree, a branch made or deleted) and is refused.
        """
        if not owned:
            return []
        if word in ("fetch", "push", "grep"):
            return gate_layout2.network_or_pager(word, args)
        if word in gate_layout2.SPECS_READS or word in gate_layout2.SPECS_WRITES:
            return []
        plain = [token for token in args if not token.startswith("-")]
        if word == "branch" and not plain and all(token in gate_layout2.BRANCH_LISTING for token in args):
            return []
        if word == "remote" and (args in ([], ["-v"]) or args[:1] in (["show"], ["get-url"])):
            return []
        if word == "config" and args[:1] in (["--get"], ["--get-all"], ["--list"], ["-l"]):
            return []
        if word == "restore" and "--staged" in args and "--" in args and not {"--worktree", "-W"} & set(args) \
                and not any(token.startswith("--source") for token in args) and all(
                    any(gate_layout2.inside(os.path.realpath(os.path.join(where, token)), run) for run in owned)
                    for token in args[args.index("--") + 1:]) and args[args.index("--") + 1:]:
            return []
        if word in ("stash", "reset"):
            return []  # shared_index judges them
        return [f"specs repo: git {word} writes the work tree, the index or a ref that every session shares; a "
                "feature session reads, stages and commits its own files by name, and pushes."]

    def checkout_rules(self, word, args, target):
        """Return the refusal for a git command in a feature session's own checkout that moves it off its branch or
        writes a ref: a feature's checkout stays that feature's, whatever it is told (checkout or switch of a branch,
        -b, -c, --detach, update-ref, symbolic-ref with a value, branch -m/-M/-c/-C)."""
        own = self.feature_session()
        if not own or not gate_layout2.inside(os.path.realpath(target), os.path.realpath(own)):
            return []
        moves = word in ("update-ref",) or word == "symbolic-ref" and len(
            [token for token in args if not token.startswith("-")]) > 1 or word == "symbolic-ref" and "-d" in args \
            or word == "branch" and gate_gitargs.given(word, args, "move", "M", "copy", "C", "set-upstream-to", "u") \
            or word in ("checkout", "switch") and branch_switch(word, args, target) is not None
        if not moves:
            return []
        return [f"feature checkout: git {word} here changes the branch or a ref of this feature's checkout; a feature "
                "session stays on its own branch (restore files with git restore, or checkout -- <paths>)."]

    @staticmethod
    def shared_index(word, args, where, owned):
        """Return the refusals for a feature session's git command on the specs index, which every session shares.

        A commit without a pathspec would carry what another session staged, so a commit names its files (git then
        commits only those and leaves the rest staged); commit -a and -i, a commit --amend, a stash, and a reset that is
        not `reset -- <paths of the session's own folder>` are refused. Layout 2 only (owned: the run folders).
        """
        if not owned:
            return []
        if word == "stash":
            return ["specs repo: git stash sets aside what every session staged in the one index; a feature session "
                    "stages and commits its own files by name."]
        if word == "reset":
            before = args[:args.index("--")] if "--" in args else args
            after = args[args.index("--") + 1:] if "--" in args else []
            inside_run = bool(after) and all(any(gate_layout2.inside(
                os.path.realpath(os.path.join(where, token)), run) for run in owned) for token in after)
            if before and any(not token.startswith("-q") and token not in ("--quiet",) for token in before) \
                    or not inside_run:
                return ["specs repo: git reset changes the index every session shares; a feature session unstages "
                        "only its own files: git reset -- <files in your feature folder>."]
            return []
        if word != "commit":
            return []
        paths = operands(args, COMMIT_VALUES, COMMIT_LONG_VALUES)
        if "--all" in args or "--include" in args or {"a", "i"} & set(short_flags(args)):
            return ["specs repo: git commit -a or -i takes in what another session staged or changed; name the "
                    "files: git commit -m <message> -- <files in your feature folder>."]
        if amends(args):
            return ["specs repo: git commit --amend replaces a commit that may not be this run's; make a new commit."]
        if not paths:
            return ["specs repo: git commit with no files named commits what every session staged in the one index; "
                    "name the files: git commit -m <message> -- <files in your feature folder>."]
        return []

    def protected_ids(self, where):
        """Return the (device, inode) of each existing state file of the runs at where, to catch a hard link."""
        found = set()
        runs = list(self.specs_runs(where, any_branch=True))
        try:
            root = loop_paths.production_root(self.start or where)
            if root and known(root):
                runs += self.specs_runs(loop_paths.locate(root, owners=False)["specs"], any_branch=True)
        except (loop_paths.NotSet, OSError, ValueError, KeyError, TypeError):
            pass
        for specs, project, _ in runs:
            names = [os.path.join(project, "project", name) for name in STATE_FILES] + gate_layout2.state_names(project)
            names += [os.path.join(specs, os.path.basename(project), name) for name in SPECS_FILES]
            try:
                for entry in os.listdir(project):
                    names += [os.path.join(project, entry, name) for name in SPEC_STATE_FILES]
                    names.append(os.path.join(project, entry, ".run", "run-log.jsonl"))
            except OSError:
                pass
            for name in names:
                try:
                    stat = os.stat(name)
                except OSError:
                    continue
                found.add((stat.st_dev, stat.st_ino))
        found |= gate_records.record_ids(loop_paths.home()) | gate_layout2.grant_ids()
        for name in ("repos.json", gate_records.SANDBOXES, loop_paths.LOCAL_REMOTES, loop_paths.CHECKOUT_RECORD,
                     gate_records.SEEN, *person_step.GRANT_NAMES):
            try:
                stat = os.stat(os.path.join(loop_paths.home(), name))
                found.add((stat.st_dev, stat.st_ino))
            except OSError:
                pass
        return found

    def specs_files(self, paths, folder, how="a shell write", above=None):
        """Return the refusal for a write to a run's engineering-loop.md or .production-key, or to its state files.

        A path counts under its own name and under the name of the file it resolves to (a symbolic link), by case,
        and with trailing dots and spaces dropped; an existing file that is a hard link to a state file counts too.
        """
        found = []
        for token in paths:
            token = plain_name(token)
            path = os.path.realpath(os.path.join(folder, token))
            where = nearest_folder(folder, token)
            for place in dict.fromkeys((os.path.abspath(os.path.join(folder, token)), path)):
                ref = gate_records.ref_file(place, above=how in ("rm", "mv") if above is None else above)
                if ref and self.project_mode(ref[0]):
                    found += gate_project_names.refusal(f"{how} on {ref[1]}, where git keeps its refs")
                    break
            runs = self.specs_runs(where, any_branch=True)
            for place in dict.fromkeys((os.path.abspath(os.path.join(folder, token)), path)):
                found += gate_layout2.grant_refusal(place, how)
                found += gate_layout2.specs_git_refusal(place, gate_folders.known_specs(), how)
                found += gate_layout2.account_refusal(place, how)
            found += name_in_use(path, [project for _, project, _ in runs] + specs_projects(path))
            for name in dict.fromkeys((os.path.basename(token).casefold(), os.path.basename(path).casefold())):
                if name in SPECS_FILES:
                    if any(os.path.dirname(os.path.dirname(path)) == specs or gate_layout2.split_settings(path, project)
                           for specs, project, run in runs if run):
                        found.append(f"specs repo: {name} of a project is not changed during a run.")
                elif name == "repos.json" and os.path.dirname(path) == os.path.realpath(loop_paths.home()):
                    found.append(f"loop settings: repos.json holds the person's links from production repos to specs "
                                 f"repos; loop_paths.py set writes it, an agent never does ({how}).")
                elif name == loop_paths.LOCAL_REMOTES and os.path.dirname(path) == os.path.realpath(loop_paths.home()):
                    found.append(f"loop settings: {name} lists the local paths git may use as a remote (its hooks run "
                                 f"on this machine); the driver writes it, an agent never does ({how}).")
                elif name == loop_paths.CHECKOUT_RECORD \
                        and os.path.dirname(path) == os.path.realpath(loop_paths.home()):
                    found.append(f"loop settings: {name} lists the verify checkouts the driver made (git runs in them "
                                 f"as the person); verify_checkout.py writes it, an agent never does ({how}).")
                elif name == gate_records.SANDBOXES and os.path.dirname(path) == os.path.realpath(loop_paths.home()):
                    found.append(f"loop settings: {name} is the record of the sandboxes the person's own dry-run "
                                 f"command made; dry_run.py writes it, an agent never does ({how}).")
                elif name.removesuffix(".lock") == gate_records.SEEN \
                        and os.path.dirname(path) == os.path.realpath(loop_paths.home()):
                    found.append(f"loop settings: {name} holds the hook's own counts of the calls it saw: the plugin's "
                                 f"hook writes it, and a write by a command or a file tool is refused ({how}).")
                elif name in person_step.GRANT_NAMES \
                        and os.path.dirname(path) == os.path.realpath(loop_paths.home()):
                    found.append(f"loop settings: {name} is the grant a person gives at the app's permission prompt "
                                 f"for their own step; only the plugin's hook writes it, no session does ({how}).")
                elif name.endswith((*gate_records.RECORDS, gate_records.MARK)):
                    if gate_records.home_record(path, loop_paths.home()):
                        refusal = STATE_REFUSAL.format(name=name, how=how)
                        found.append(refusal.replace("specs repo: ", "driver record: ", 1))
                elif name in (*STATE_FILES, "item.json", "run-log.jsonl"):
                    if any(state_file(path, project, name) for _, project, _ in runs):
                        found.append(STATE_REFUSAL.format(name=name, how=how))
            found += [line for _, project, run in runs for place in dict.fromkeys((os.path.abspath(
                os.path.join(folder, token)), path)) for line in gate_layout2.own_folder(place, project, run, how)]
            if not found:
                try:
                    stat = os.stat(path)
                    linked = stat.st_nlink > 1 and (stat.st_dev, stat.st_ino) in self.protected_ids(where)
                except OSError:
                    linked = False
                if linked:
                    found.append(STATE_REFUSAL.format(name=os.path.basename(token), how=how))
        state = (*STATE_FILES, *SPECS_FILES, "item.json", "run-log.jsonl")
        found += gate_trust.unreadable_links(paths, how, state)
        return list(dict.fromkeys(found))

    def inline_writes(self, text, folder):
        """Return the refusal for an interpreter command (its words, heredocs and what is piped in) writing a guarded
        file."""
        literals = gate_trust.written_words(text)
        how = "an interpreter's code writes it"
        reached = [path for path in (os.path.realpath(os.path.join(folder, literal)) for literal in literals)
                   if path != os.sep and gate_trust.in_plugin(path, above=True)]
        return list(dict.fromkeys(self.specs_files(literals, folder, how)
                                  + gate_trust.protected(literals, folder, how, known, hooks_folders)
                                  + gate_trust.plugin_refusal(reached, folder, how)))

    def words_reach(self, program, args, folder):
        """Return the refusal for a cp, mv, ln, install, rsync or rm whose words reach a run's own files.

        No option grammar: every word, option value and glob match (gate_folders.words_of, named) that is a folder
        above a run's file, or the file itself, counts as writing it; so does a glob whose literal start can reach one,
        and any file name among the words put in any folder among them; brace words are expanded first, and a word a
        substitution builds counts from its literal start, as a glob does. A copy (cp, ln, install, rsync without a
        --remove or --del option) only reads a file its plain operands name before the last one that holds no $ or
        backtick. A glob or built word is matched against every run the settings know, not only its nearest folder.
        A run's files are looked up where the loop keeps them, never by walking a folder.
        """
        expanded = [word for arg in args for word in gate_folders.braces(arg)]
        built = {word: gate_folders.glob_start(word, folder, gate_folders.BUILT)
                 for word in gate_folders.words_of(expanded) if EXPANSION.search(word)}
        words = [word for word in gate_folders.words_of(expanded) if not EXPANSION.search(word)]
        places = [nearest_folder(folder, os.path.expanduser(word)) for word in words]
        places += [nearest_folder(folder, start) for start in built.values() if start]
        if built or any(gate_folders.GLOB.search(word) for word in words):
            places += gate_folders.known_specs()
        files = list(dict.fromkeys(path for where in dict.fromkeys(places)
                                   for _, project, run in self.specs_runs(where, any_branch=True)
                                   for path in gate_folders.run_files(project, run)))
        plain = [word for word in expanded if word[:1] != "-"]
        plain = plain[:max((index for index, word in enumerate(plain) if not EXPANSION.search(word)), default=0) + 1]
        copies = program in ("cp", "ln", "install") or program == "rsync" and not any(
            word.startswith(("--remove", "--del")) for word in args)
        hits = []
        for word in words + list(built):
            read_only = copies and word in plain[:-1]
            for path in gate_folders.named(word, folder) if word not in built else []:
                real = os.path.normcase(os.path.realpath(path))
                hits += [file for file in gate_folders.reaches(path, files) if not (read_only and file == real)]
            start = built[word] if word in built else gate_folders.glob_start(word, folder)
            hits += gate_folders.starts(start or "\0", files) if not read_only else []
        found = self.specs_files(list(dict.fromkeys(hits)), folder, program) if hits else []
        folders = [path for word in words for path in gate_folders.named(word, folder) if os.path.isdir(path)]
        names = {os.path.basename(word.rstrip("/\\")) for word in words}
        landed = [os.path.join(place, name) for place in folders for name in names
                  if name.rstrip(" .").casefold() in (*STATE_FILES, *SPECS_FILES, "item.json", "run-log.jsonl")]
        return list(dict.fromkeys(found + (self.specs_files(landed, folder, program) if landed else [])))

    def python_state(self, code, folder):
        """Return the refusal for python -c code that writes a state file by a path with a folder (best effort)."""
        if not PYTHON_WRITE.search(code):
            return []
        literals = [text for text in PYTHON_STRING.findall(code)
                    if re.split(r"[/\\]", text)[-1].rstrip(" .").casefold()
                    in (*STATE_FILES, "item.json", "run-log.jsonl", gate_records.SANDBOXES, loop_paths.LOCAL_REMOTES,
                           loop_paths.CHECKOUT_RECORD, gate_records.SEEN)
                    or text.rstrip(" .").casefold().endswith((*gate_records.RECORDS, gate_records.MARK))
                    or person_step.GRANT_DIR in text]
        return self.specs_files(literals, folder, "python -c opens it for writing")

    @staticmethod
    def lookup(folder, reference, repo):
        """Return what gh may be asked about a pull request, or None when the command's own text may not be sent.

        Only a bare number, or a URL of the folder's own origin (its host, owner and name), is asked about, and -R may
        name only OWNER/NAME: the hook runs before any permission decision, so other text never reaches gh.
        """
        if repo is not None and not SLUG.fullmatch(repo):
            return None
        if reference is None or re.fullmatch(r"[0-9]+", reference):
            return reference or ""
        link = PR_LINK.match(reference)
        root = loop_paths.production_root(folder)
        if link and root and "/".join(link.groups()[:3]).lower() == loop_paths.project_key(root):
            return reference
        return None

    def head_of(self, folder, reference, repo):
        """Return the branch a pull request comes from, asked of gh in the folder; None when gh cannot say."""
        key = (folder, reference, repo)
        if key not in self.heads:
            asked = self.lookup(folder, reference, repo)
            program = shutil.which("gh")
            command = [program, "pr", "view", asked, "--json", "headRefName", "--jq", ".headRefName"]
            try:
                if asked is None or program is None:
                    self.heads[key] = None
                    return None
                result = subprocess.run(command + (["-R", repo] if repo else []), cwd=folder, capture_output=True,
                                        text=True, encoding="utf-8", errors="replace", check=False, timeout=10)
                self.heads[key] = result.stdout.strip() or None if result.returncode == 0 else None
            except (OSError, subprocess.SubprocessError):
                self.heads[key] = None
        return self.heads[key]

    def base_of(self, folder, reference, repo):
        """Return the branch a pull request goes into, asked of gh in the folder; None when gh cannot say."""
        asked = self.lookup(folder, reference, repo)
        program = shutil.which("gh")
        if asked is None or program is None:
            return None
        command = [program, "pr", "view"] + ([asked] if asked else []) + ["--json", "baseRefName", "--jq",
                                                                        ".baseRefName"]
        try:
            result = subprocess.run(command + (["-R", repo] if repo else []), cwd=folder, capture_output=True,
                                    text=True, encoding="utf-8", errors="replace", check=False, timeout=10)
        except (OSError, subprocess.SubprocessError):
            return None
        return result.stdout.strip() or None if result.returncode == 0 else None

    def pull_request(self, event, folder, text, branches, reference, repo, base=None):
        """Return the findings for a pull request, or a merge, judged against the branch it is about.

        base is every base branch a pull request create or edit names; a merge's base is asked of gh when needed.
        """
        other = named_elsewhere(folder, branches)
        if other:
            return [f"{other} is not the branch checked out here. Run it from the branch, so it can be checked."]
        found, head = [], None
        if reference and known(folder):
            local = LOOP_REF.match(reference)
            head = local.group(1) if local else None if reference == "?" else self.head_of(folder, reference, repo)
            current = head_branch(folder)
            if head is None:
                found.append("the gate could not find which branch this pull request is. Run gh pr merge from its "
                             "branch, name it by its number, or check that gh can reach it. A URL or branch name from "
                             "the command is not looked up unless it is the origin's own.")
            elif BRANCH.match(head) and head != current:
                return [f"{head} is not the branch checked out here. Run it from the branch, so it can be checked."]
            elif event == "base" and not BRANCH.match(head):
                return []
        if event == "merge" and known(folder):
            if not reference:
                head = head_branch(folder) or None
            if head and not BRANCH.match(head):
                found += rule_default_merge(folder, None if reference == "?" else self.base_of(folder, reference, repo))
        if event in ("pr", "base"):
            target = base
        else:
            def target():
                """Ask gh which branch the pull request being merged goes into."""
                return None if reference == "?" else self.base_of(folder, reference, repo)
        return found + self.verdict(event, folder, text, target)

    def gh(self, rest, folder, text, depth=0, hops=0):
        """Return the findings for a gh command: a dry run's containment, then the loop's rules.

        A gh api call's words are read once as gh reads them, and every rule reads that one form.
        """
        if stuck_repo(folder):
            return [stuck_refusal(stuck_repo(folder))]
        index, word = subcommand(rest, GH_VALUE_FLAGS)
        moved = self.project_gh(rest, folder, text)
        if word == "api":
            after, self.unseen_files = self.api_words(rest[index + 1:], folder, text)
            rest = [*rest[:index + 1], *after]
        return moved + self.contain_gh(rest, folder) + self.gh_rules(rest, folder, text, depth, hops)

    def project_mode(self, where):
        """Say whether the project branch rule holds in a folder: a repo the loop knows or a dry run holds, with a
        project in it (gate_project_wire.project_mode); read once for each hook call."""
        key = os.path.realpath(where)
        if key not in self.modes:
            self.modes[key] = os.path.isdir(where) and (known(where) or dry_run_sandbox(where) is not None) \
                and gate_project_wire.project_mode(where, git)
        return self.modes[key]

    def project_gh(self, rest, folder, text):
        """Return the project branch rule's refusals for a gh command, by its words as typed (gate_project_gh): in
        the known repo its -R names, else the folder it runs in, else the session's own known repo."""
        index, word = subcommand(rest, GH_VALUE_FLAGS)
        if word is None or word in self.gh_aliases or EXPANSION.search(word) or BRACES.search(word):
            return []
        slug = gh_slug(rest)
        home = self.repo_home(slug, folder) if slug else None
        roots = [] if home or known(folder) or dry_run_sandbox(folder) is not None else self.known_roots(folder)
        where = home or (roots[0] if roots else folder)
        if not self.project_mode(where):
            return []
        source = self.source or text
        before = source[:source.find(text)] if text and text in source else source
        return gate_project_wire.gh_found(word, rest[index + 1:], where, self.project, self.switched,
                                          gate_project_wire.reader(folder, before, read))

    def api_words(self, args, folder, text):
        """Return (gh api's words in one spelling, the files it reads that the gate cannot read now).

        Each flag comes back as --name value (--method, --field, --raw-field, --input), the operands after them;
        a --field key=@file takes the file's text as gh does. A file that is stdin, missing, or named earlier in the
        same command (so it may be written before gh reads it) cannot be read now.
        """
        options, operands = gate_options.gh_api(args)
        source = self.source or text
        before = source[:source.find(text)] if text and text in source else source
        out, unseen = [], []
        for name, value in options:
            key, _, raw = (value or "").partition("=")
            named = value if name == "input" else raw[1:] if name == "field" and raw.startswith("@") else None
            if named is not None:
                try:
                    content = None if named in ("", "-") or named in before else read(
                        os.path.join(folder, os.path.expanduser(named)))
                except ValueError:
                    content = None
                if content is None:
                    unseen.append(named)
                elif name == "field":
                    value = f"{key}={content.strip()}"
            out += [f"--{name}"] + ([] if value is None else [value])
        out, operands = self.placeholders(out, operands, folder, unseen)
        return out + ["--"] + operands if any(word.startswith("-") for word in operands) else out + operands, unseen

    @staticmethod
    def placeholders(out, operands, folder, unseen):
        """Return (flags, operands) with {owner}, {repo} and {branch} filled as gh fills them, in the endpoint and in
        a --field value: from GH_REPO or origin, and the branch checked out. One the gate cannot fill is unseen."""
        if not any(re.search(r"\{(?:owner|repo|branch)\}", word) for word in out + operands):
            return out, operands
        named = os.environ.get("GH_REPO") or (git(folder, "remote", "get-url", "origin", check=False) or "").strip()
        found = re.search(r"([^/:]+)/([^/:]+?)(?:\.git)?/?$", named)
        branch = head_branch(folder)
        values = {"owner": found.group(1) if found else None, "repo": found.group(2) if found else None,
                  "branch": branch or None}

        def fill(word):
            for key, value in values.items():
                if "{" + key + "}" in word:
                    if value is None:
                        unseen.append("{" + key + "}")
                    else:
                        word = word.replace("{" + key + "}", value)
            return word
        fields = [fill(word) if at and out[at - 1] == "--field" else word for at, word in enumerate(out)]
        return fields, [fill(word) for word in operands]

    def gh_rules(self, rest, folder, text, depth=0, hops=0):
        """Return the findings for a gh command that opens or merges a pull request."""
        index, word = subcommand(rest, GH_VALUE_FLAGS)
        after, repo = rest[index + 1:], gh_repo(rest)
        if word is None:
            return []
        if EXPANSION.search(word) or BRACES.search(word):
            return self.unreadable(folder, "gh's subcommand is built at run time")
        if word == "alias":
            at, kind = subcommand(after, GH_VALUE_FLAGS)
            named = [token for token in after[at + 1:] if not token.startswith("-")]
            if kind == "set" and len(named) >= 2:
                self.gh_aliases[named[0]] = (named[1], any(token in ("-s", "--shell") for token in after))
            if kind in ("set", "import", "delete") and known(folder):
                return [f"gh alias {kind} changes what later gh commands mean, where the gate cannot follow. Only a "
                        "person sets gh aliases."]
            return []
        if word == "config":
            kind = subcommand(after, GH_VALUE_FLAGS)[1]
            if kind == "set" and known(folder):
                return ["gh config set changes how later gh commands run, where the gate cannot follow. Only a person "
                        "changes gh's settings."]
            return []
        if word in self.gh_aliases:
            expansion, shell = self.gh_aliases[word]
            if hops >= ALIAS_DEPTH:
                return self.unreadable(folder, "gh aliases nest too deep")
            if shell:
                return self.run(expansion, folder, depth, hops + 1)
            return self.gh(words(expansion) + after, folder, text, depth, hops + 1)
        cwd, slug = folder, gh_slug(rest)
        home = self.repo_home(slug, folder) if slug else None
        if home and loop_paths.production_root(folder) != home:
            folder = home
        if word == "pr":
            at, kind = subcommand(after, GH_VALUE_FLAGS)
            if kind is not None and (EXPANSION.search(kind) or BRACES.search(kind)):
                return self.unreadable(folder, "gh's subcommand is built at run time")
            if kind == "review" and approves(after[at + 1:]):
                return [APPROVE_REFUSAL]
            if kind == "edit" and pr_base(after[at + 1:]):
                args = after[at + 1:]
                reference = edit_target(args)
                return self.lost_folder(folder, "gh pr edit") + self.pull_request(
                    "base", folder, text, named_branches("edit", args), reference, repo, pr_base(args))
            if kind in ("create", "merge"):
                lost = self.lost_folder(folder, f"gh pr {kind}")
                args = after[at + 1:]
                if kind == "create":
                    named = [name for name in named_branches("create", args)
                             if not name.startswith("project/") or known(folder)]
                    return lost + self.pull_request("pr", folder, text, named, None, repo, pr_base(args))
                operand = merge_operand(args)
                named = merge_target(args) or (None if not operand or LOOP_REF.match(operand) else operand)
                return lost + self.pull_request("merge", folder, text, named_branches("merge", args), named, repo)
        if word == "api":
            blob = " ".join(after) + " " + " ".join(self.query_files(after, cwd))
            graph = is_graphql(after)
            if graph and self.guarded(folder) and self.unseen_query(after):
                return [f"{UNREADABLE} (a GraphQL call takes its query from stdin or a command substitution)."]
            if self.approves_by_api(after, blob, cwd):
                return [APPROVE_REFUSAL]
            if self.reviews_by_api(after, blob):
                return [REVIEW_REFUSAL]
            if graph and GRAPHQL_MERGE.search(blob):
                return self.graphql_merge(folder)
            if graph and GRAPHQL_REF_ANY.search(blob):
                return ["default-merge: GraphQL updateRef, updateRefs and deleteRef take an opaque ref id, so the gate "
                        "cannot tell which branch they move. Only a person moves branches that way."]
            if graph and GRAPHQL_REF.search(blob) and self.guarded(folder) and self.names_default(blob, folder):
                return ["default-merge: this GraphQL call writes a ref of the default branch. Only a person changes "
                        "or merges into it."]
            if graph and GRAPHQL_CHECKS.search(blob) and self.guarded(folder):
                return [CHECKS_REFUSAL]
            if graph and GRAPHQL_UPDATE.search(blob) and "baseRefName" in blob:
                return self.unreadable(folder, "a GraphQL update changes a pull request's base branch")
            method = api_method(after)
            fields = any(re.match(r"^(-f|-F|--field|--raw-field|--input)(=|$)", token) for token in after)
            written = (method or ("POST" if fields else "GET")) != "GET"
            if written and known(folder):
                found = self.default_api_write(after, folder, method, cwd)
                if found:
                    return found
            if written and known(folder) and any(CHECKS_ENDPOINT.search(api_path(token)) for token in after):
                return [CHECKS_REFUSAL]
            moved = self.remote_branch_write(after, folder, method or "POST", cwd) if written and known(folder) else ""
            if moved:
                return [f"default-merge: gh api {moved}, which rewrites branches on the remote. Only a person does "
                        "that."]
            endpoints = (MERGE_ENDPOINT, REF_ENDPOINT, MERGES_ENDPOINT, CONTENTS_ENDPOINT, PULL_CREATE, PULL_EDIT,
                         REVIEW_ENDPOINT)
            judged = graph or written and any(pattern.search(api_path(token)) for pattern in endpoints
                                              for token in after)
            if self.unseen_files and judged and self.guarded(folder):
                return [f"{UNREADABLE} (gh api reads {self.unseen_files[0]}, which the gate cannot read now: stdin, "
                        "a file that is missing, or one the same command may write first)."]
            if (method or ("POST" if fields else "GET")) == "POST" and any(
                    PULL_CREATE.search(api_path(t)) for t in after):
                files, heads = self.query_files(after, cwd), []
                for value in api_values(after, files, "head"):
                    heads += named_branches("create", ["--head", value.rpartition(":")[2]])
                heads = [name for name in heads if not name.startswith("project/") or known(folder)]
                return self.lost_folder(folder, "gh api") + self.pull_request(
                    "pr", folder, text, heads, None, repo, api_bases(after, files))
            if method == "PUT" and any(MERGE_ENDPOINT.search(api_path(token)) for token in after):
                found = next((PULL_ENDPOINT.search(api_path(t)) for t in after if PULL_ENDPOINT.search(api_path(t))),
                             None)
                reference, where = (found.group(2), found.group(1)) if found else ("?", repo)
                lost = self.lost_folder(folder, "gh api")
                return lost + self.pull_request("merge", folder, text, [], reference, where)
            edited = next((PULL_EDIT.search(api_path(t)) for t in after if PULL_EDIT.search(api_path(t))), None)
            bases = api_bases(after, self.query_files(after, cwd)) if edited and method != "GET" else []
            if bases:
                return self.lost_folder(folder, "gh api") + self.pull_request(
                    "base", folder, text, [], edited.group(2), edited.group(1), bases)
        return []

    def approves_by_api(self, args, blob, folder):
        """Say whether a gh api call writes a pull request review that approves, or whose body cannot be read."""
        if is_graphql(args):
            return bool(GRAPHQL_REVIEW.search(blob) and re.search(r"\bAPPROVE\b", blob))
        if not any(REVIEW_ENDPOINT.search(api_path(token)) for token in args):
            return False
        files = self.query_files(args, folder)
        if any(value.upper() == "APPROVE" for value in api_values(args, files, "event")):
            return True
        return any(token == "--input" and args[at + 1:at + 2] == ["-"] for at, token in enumerate(args))

    @staticmethod
    def reviews_by_api(args, blob):
        """Say whether a gh api call writes a pull request review (an endpoint write, or a GraphQL review mutation)."""
        if is_graphql(args):
            return bool(GRAPHQL_REVIEW.search(blob))
        if not any(REVIEW_ENDPOINT.search(api_path(token)) for token in args):
            return False
        method = api_method(args)
        fields = any(re.match(r"^(-f|-F|--field|--raw-field|--input)(=|$)", token) for token in args)
        body = any(re.match(r"^--input(=|$)", token) for token in args)
        return body or method not in (None, "GET") or method is None and fields

    @staticmethod
    def names_default(text, folder):
        """Say whether a text names the default branch as a whole word, with or without refs/heads/."""
        bare = text.replace("refs/heads/", "")
        return any(re.search(rf"(?<![\w./-]){re.escape(name)}(?![\w./-])", bare) for name in default_names(folder))

    def default_api_write(self, args, folder, method=None, cwd=None):
        """Return the refusal for a gh api write that moves a ref of, or merges into, the default branch."""
        files = self.query_files(args, cwd or folder)
        names = default_names(folder)
        for token in (api_path(token) for token in args):
            contents = CONTENTS_ENDPOINT.search(token) if method in ("PUT", "DELETE") else None
            if contents:
                queried = re.findall(r"(?:^|&)branch=([^&]*)", contents.group(1) or "")
                named = api_values(args, files, "branch") + queried
                if not named or any(name in names for name in named):
                    return ["default-merge: this gh api contents write commits to the default branch (or names no "
                            "branch, which GitHub reads as the default). Only a person changes it."]
                continue
            ref, merges = REF_ENDPOINT.search(token), MERGES_ENDPOINT.search(token)
            if ref and ref.group(1):
                targets = [ref.group(1)]
            elif ref:
                targets = [re.sub(r"^refs/heads/", "", value) for value in api_values(args, files, "ref")]
            elif merges:
                targets = api_values(args, files, "base")
            else:
                continue
            if any(name in names for name in targets):
                return ["default-merge: this gh api call writes the default branch. Only a person changes or merges "
                        "into it."]
        return []

    def remote_branch_write(self, args, folder, method, cwd):
        """Return what a gh api write does to the remote's branches when it rewrites them, else "": a forced ref
        update (any branch), a branch rename, a removed branch protection, a new default branch, or a merge-upstream
        into the default branch."""
        files = self.query_files(args, cwd)
        bodies = []
        for text in files:
            try:
                body = json.loads(text)
            except ValueError:
                continue
            bodies += [body] if isinstance(body, dict) else []
        for path in (api_path(token) for token in args):
            if REF_ENDPOINT.search(path) and method == "PATCH" and (
                    any(value.lower() == "true" for value in api_values(args, files, "force"))
                    or any(body.get("force") is True for body in bodies)):
                return "forces a ref update"
            if re.search(r"^repos/[^/]+/[^/]+/branches/[^/?]+/rename(?:\?|$)", path) and method == "POST":
                return "renames a branch"
            if re.search(r"^repos/[^/]+/[^/]+/branches/[^/?]+/protection(?:[/?]|$)", path) and method == "DELETE":
                return "removes a branch protection"
            if re.search(r"^repos/[^/]+/[^/?]+(?:\?|$)", path) and method == "PATCH" and (
                    api_values(args, files, "default_branch") or any("default_branch" in body for body in bodies)):
                return "sets the default branch"
            if re.search(r"^repos/[^/]+/[^/]+/merge-upstream(?:\?|$)", path) and method == "POST":
                named = api_values(args, files, "branch")
                if not named or any(name in default_names(folder) for name in named):
                    return "merges upstream into the default branch"
        return ""

    @staticmethod
    def unseen_query(args):
        """Say whether a gh api call takes its body from stdin (--input -, name=@-) or from $(...) or backticks."""
        stdin = any(token in ("--input=-", "--input") and (token.endswith("-") or args[at + 1:at + 2] == ["-"])
                    for at, token in enumerate(args)) or any(re.match(r"^\w+=@-$", token) for token in args)
        return stdin or any(re.search(r"\$\(|`", token) or token.endswith("$") for token in args)

    @staticmethod
    def query_files(args, folder):
        """Return the text of each file a gh api command reads its fields or body from (name=@file, --input file)."""
        names = [token.split("=@", 1)[1] for token in args if re.match(r"^\w+=@.", token)]
        names += [args[i + 1] for i, token in enumerate(args[:-1]) if token == "--input"]
        texts = [read(os.path.join(folder, os.path.expanduser(name))) or "" for name in names]
        decoded = []
        for text in texts:
            try:
                decoded.append(json.dumps(json.loads(text), ensure_ascii=False))
            except ValueError:
                pass
        return texts + decoded

    def graphql_merge(self, folder):
        """Return the refusal for a GraphQL merge where the loop judges: it names its pull request by an opaque id."""
        if self.guarded(folder):
            return [f"{UNREADABLE} (a GraphQL merge names its pull request by an id the gate cannot tie to a branch)."]
        return []

    def stdin_shell(self, folder, text, source, depth=0, hops=0):
        """Return the findings for a shell fed from stdin: a file named as its input is read, else git or gh refuses.

        Where the loop judges, a shell fed anything else than one file it reads (< f, or cat f straight into it) or a
        heredoc is refused: another program's output, a here-string, a file the same command writes.
        """
        line = next((line for line in source.splitlines() if text.strip() and text.strip() in line), source)
        named = re.findall(r"(?<![<\d(])<\s*([^\s;|&<>()]+)", line) or re.findall(
            r"\bcat\s+([^\s;|&<>()]+)\s*\|\s*(?:\S*/)?(?:ba|da|z|k)?sh\b", line)
        single = len(named) == 1 and not EXPANSION.search(named[0])
        if judges(folder) and not re.search(r"(?<!<)<<-?(?!<)", line) and (
                not single or self.written(os.path.basename(named[0]), source, always=True)):
            return [f"{UNREADABLE} (a shell reads its commands from a pipe, a here-string or a file it writes)."]
        if single:
            path = os.path.join(folder, os.path.expanduser(named[0]))
            if os.path.isfile(path):
                return self.script(("shell", named[0]), text, folder, depth, hops, source)
        if GITWORD.search(line) or GITWORD.search("\n".join(split_heredocs(source)[1])):
            return self.unreadable(folder, "a shell reads its commands from a pipe or a heredoc")
        return []

    @staticmethod
    def literal_written(name, source):
        """Return the text a command writes to a file with one printf or echo of literal words only, else None."""
        target = re.escape(name)
        writers = re.findall(rf"(?:>>?|\btee\b|\b(?:cp|mv|ln|dd|install|rsync)\b)[^;&|\n]*{target}", source)
        found = re.findall(rf"(?:^|[;&|(\n]\s*)(printf|echo)((?:\s+(?:'[^']*'|\"[^\"$`\\]*\"|[\w./:@%+,=-]+))+)"
                           rf"\s*>\s*['\"]?(?:\S*/)?{target}['\"]?(?=[\s;&|)]|$)", source)
        if len(writers) != 1 or len(found) != 1:
            return None
        program, words = found[0][0], shlex.split(found[0][1])
        if program == "echo":
            return None if words[:1] and words[0].startswith("-") else " ".join(words)
        if not words or "%" in words[0] or len(words) > 1:
            return None
        return words[0].replace("\\n", "\n").replace("\\t", "\t")

    @staticmethod
    def written(name, source, always=False):
        """Say whether a command text writes a file of that name (and, unless always, says git or gh): not read yet."""
        target = re.escape(name)
        writes = rf"(?:>>?|\btee\b(?:\s+-\w+)*|\b(?:cp|mv)\b\s+\S+|\bln\b(?:\s+-\w+)*\s+\S+)\s*['\"]?\S*{target}"
        return bool((always or GITWORD.search(source)) and re.search(writes, source))

    def script(self, script, text, folder, depth, hops, source):
        """Return the findings for a shell script a command runs: judge its text, or refuse what cannot be read."""
        kind, word = script
        if kind == "stdin":
            return self.stdin_shell(folder, text, source, depth, hops)
        if EXPANSION.search(word):
            named = GITWORD.search(source if depth == 0 else word)
            return self.unreadable(folder, f"{word} is a script named by a variable") if named else []
        path = os.path.join(folder, os.path.expanduser(word))
        name = os.path.basename(path)
        if not name:
            return []
        state, body, mentions = read_script(path, kind)
        if state == "none":
            return []
        if self.written(name, source, always=judges(folder)):
            literal = self.literal_written(name, source)
            refusal = [f"{UNREADABLE} ({name} is written and run by one command)."] if judges(folder) else []
            if literal is None or depth >= SCRIPT_DEPTH:
                return refusal
            named = refusal if GITWORD.search(source) else []
            return list(dict.fromkeys(named + self.run(literal, folder, depth + 1, hops)))
        mentions = mentions or bool(GITWORD.search(name))
        if state == "missing" or (state == "unread" and not mentions):
            return []
        if state == "unread":
            return self.unreadable(folder, f"{name} is too big, outside its folder or not readable, and names git")
        if depth >= SCRIPT_DEPTH:
            deep = f"{name} is nested more than {SCRIPT_DEPTH} scripts deep"
            return self.unreadable(folder, deep) if mentions else []
        lines = [line for line in body.splitlines() if not line.lstrip().startswith("#")]
        return self.run("\n".join(lines), folder, depth + 1, hops)


def judge(command, cwd):
    """Return the loop's findings for a shell command: refusals for what breaks a rule or cannot be read.

    A command with a backslash-newline is read twice, joined and with the line broken after a comment, and refused if
    either reading is: the joiner does not know every place the shell ends a comment. On Windows every reading is
    made again as Git Bash runs the command (a backslash escapes, ~ is $HOME), and a refusal in either stands.
    """
    found = Judge().run(command, cwd)
    if any(mark in command for mark in ("$(", "`", "<(", ">(")) and (judges(cwd) or watching_command(command, cwd)):
        unread, written, inners = gate_unread.judged(command, cwd)  # a value is judged as if written literally
        found = gate_unread.refusals(unread) + found
        found += Judge().run(written, cwd) if written != command and not unread else []
        for inner in inners:  # what a reader runs is judged as if typed on its own
            found += Judge().run(inner, cwd)
    broken = gate_lines.joined(command, broken=True)
    if "\\\n" in command and broken != gate_lines.joined(command):
        found += Judge().run(broken, cwd)
    if WINDOWS and not gate_readings.READING["git_bash"]:  # Git Bash drops a backslash the first reading keeps
        with gate_readings.as_git_bash():
            found += judge(command, cwd)
    return list(dict.fromkeys(found))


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
    """Say whether any folder a command acts in is one the loop judges or a dry run holds; true when time runs out."""
    try:
        return any(watching(folder) for _, folder, _ in programs(command, repo))
    except OutOfTime:
        return True
    except Exception:  # noqa: BLE001 - a command the gate cannot split is not a reason to refuse it
        return False


def command_folders(command, repo):
    """Return the folder a command starts in and each folder it acts in."""
    try:
        return [repo, *(folder for _, folder, _ in programs(command, repo))]
    except Exception:  # noqa: BLE001 - a command the gate cannot split acts in the folder it starts in
        return [repo]


def judged(command, repo):
    """Return the hook's findings for a command: dry-run refusals first, then the loop's own."""
    findings = list(dict.fromkeys(judge(command, repo)))
    if CLOCK["expired"]:
        raise OutOfTime("the hook's time is used up")
    dry = [item for item in findings if isinstance(item, DryRun)]
    rest = [item for item in findings if not isinstance(item, DryRun)]
    head = "Engineering loop: refused. This is a dry run; nothing leaves this machine.\n" if dry else (
        "Engineering loop: refused.\n" if rest else "")
    return head + "\n".join(f"- {item}" for item in [*dry, *rest]) if findings else ""


FILE_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")


def path_key(key):
    """Return how a file-tool input key names paths: "many" for one ending in paths, "one" for one ending in path or
    file, or target (any case), else ""."""
    name = key.lower() if isinstance(key, str) else ""
    return "many" if name.endswith("paths") else "one" if name.endswith(("path", "file")) or name == "target" else ""


def path_values(found, kind=""):
    """Return the value of every path key a file-tool input carries (path, file_path, paths, target, ...), nested
    ones too, and each item of a paths list; a value that is not text (a list under a one-path key) comes back as it
    is, so the caller refuses it."""
    if kind == "many" and isinstance(found, list):
        return [value for item in found for value in path_values(item, "one")]
    if kind:
        return [found]
    if isinstance(found, list):
        return [value for item in found for value in path_values(item)]
    if isinstance(found, dict):
        return [value for key, item in found.items() if item is not None for value in path_values(item, path_key(key))]
    return []


def file_judged(tool, path, repo):
    """Return the hook's refusal for a file-tool call on one of the loop's own state files, else nothing.

    The hook matcher sends Write, Edit, MultiEdit and NotebookEdit calls here; a tool it does not name is not seen.
    """
    if not path:
        return ""
    judge_ = Judge()
    judge_.start = repo
    target, how = os.path.expanduser(path), f"the {tool} tool"
    found = judge_.specs_files([target], repo, how) + gate_trust.protected([target], repo, how, known, hooks_folders)
    own = judge_.feature_session()
    found += gate_layout2.reach_findings([target], "", repo, own, how) if own else []
    return "Engineering loop: refused.\n" + "\n".join(f"- {item}" for item in found) if found else ""


POWERSHELL_REFUSAL = ("Engineering loop: refused. The loop's gate reads only Bash commands, not PowerShell, so it "
                      "cannot judge this one. Run it with the Bash tool.")


def hook():
    """Judge a pre-tool hook event read from stdin (hook_judged)."""
    return hook_judged()


def hook_judged():
    """Judge a pre-tool hook event read from stdin, with git's answers kept for this one call only: the caches are
    set and cleared here, so none outlives the call, however it ends."""
    gate_trust.CACHE, loop_paths.GIT_CACHE = {}, {}
    try:
        return hook_event_judged()
    finally:
        gate_trust.CACHE = loop_paths.GIT_CACHE = None


def hook_event_judged():
    """Judge the shell command in a pre-tool hook event read from stdin; say nothing unless it is refused.

    Input the gate cannot read (empty, malformed, no command for a Bash or PowerShell call) is refused, not allowed.

    A failure while judging refuses the command where the loop judges commits or a dry run holds the folder. A
    PowerShell tool call is refused there, unread, because the gate reads only POSIX shell; elsewhere it passes.
    """
    try:
        payload = json.loads(stdin_text())
        tool = payload.get("tool_name")
        repo = payload.get("cwd") or "."
        command = payload["tool_input"]["command"] if tool in (None, "Bash", "PowerShell") else ""
        if tool in FILE_TOOLS and not isinstance(payload["tool_input"], dict):
            raise TypeError("the tool input is not an object")
        targets = path_values(payload["tool_input"]) if tool in FILE_TOOLS else []
        if not isinstance(command, str) or not isinstance(repo, str) \
                or not all(isinstance(item, str) and "\0" not in item for item in targets):
            raise TypeError("the command or folder is not text")
    except (ValueError, KeyError, TypeError, AttributeError, OSError):
        deny(UNREADABLE_INPUT)
        return 0
    reason = ""
    try:
        with within(HOOK_BUDGET):
            mark_hook_seen(repo, payload.get("session_id"))
            moved = gate_trust.moved_top(repo, known)
            if moved:
                deny(moved)
                return 0
            guarded = watching(repo)
            if tool == "PowerShell":
                if guarded:
                    deny(POWERSHELL_REFUSAL)
                return 0
            try:
                reason = "\n".join(dict.fromkeys(file_judged(tool, item, repo) for item in targets)).strip() \
                    if tool in FILE_TOOLS else judged(command, repo)
            except Exception as error:  # noqa: BLE001 - whatever went wrong, the hook still answers
                if tool not in FILE_TOOLS and not (guarded or watching_command(command, repo)):
                    return 0
                reason = ("Engineering loop: refused. The gate could not finish checking this command "
                          f"({type(error).__name__}: {error}). Where the loop judges commits, what it cannot check "
                          "it refuses; run it again, or ask a person.")
            if reason:
                reason += stuck_note([os.path.dirname(os.path.abspath(os.path.join(repo, item))) for item in targets]
                                     if tool in FILE_TOOLS else command_folders(command, repo), reason)
            if not reason and tool in (None, "Bash"):
                reason = person_step_answer(payload, command, repo)
            if not reason and CLOCK["expired"]:  # a question that ran out of time is no answer to allow on
                reason = ("Engineering loop: refused. The gate ran out of time while it checked this command. Where "
                          "the loop judges commits, what it cannot check it refuses; run it again, or ask a person.")
    except Exception as error:  # noqa: BLE001 - the clock or the first look failed
        reason = f"Engineering loop: refused. The gate failed before it could look ({type(error).__name__}: {error})."
    if reason:
        deny(reason)
    return 0


def person_steps(command, repo):
    """Return (script, words, folder) for each person's step a command runs, read as the gate reads it, wrappers and
    the scripts it runs included."""
    judge_ = Judge()
    judge_.run(command, repo)
    return list(dict.fromkeys((script, tuple(words), folder) for script, words, folder in judge_.steps))


def person_step_answer(payload, command, repo):
    """Send a person's step to the person's permission prompt with a one-use grant; return a refusal, or "" when it
    is no step or the prompt was asked for (the hook never answers allow)."""
    try:
        steps = person_steps(command, repo)
    except Exception as error:  # noqa: BLE001 - a step the gate cannot read is not sent to the prompt
        return ("Engineering loop: refused. The gate could not read whether this command runs a person's step "
                f"({type(error).__name__}: {error}).") if re.search(r"check_backlog|project_run", command) else ""
    if not steps:
        return ""
    if len(steps) > 1:
        return "Engineering loop: refused. Run one person's step per command, so the prompt names what you allow."
    script, words, folder = steps[0]
    refused = person_step.mode_refusal(payload.get("permission_mode"))
    if refused:
        return refused
    if person_step.LIVE.search(command) or any(person_step.LIVE.search(word) for word in words):
        return ("Engineering loop: refused. A person's step is allowed at the prompt only when its words are "
                "written out, with no $ or ` the shell would still change: the prompt must show what runs.")
    words = [os.path.expanduser(word) if word == "~" or word.startswith("~/") else word for word in words]
    try:
        person_step.write_grant(script, words, folder, command, payload.get("tool_use_id"), payload.get("session_id"))
    except OSError as error:
        return f"Engineering loop: refused. The grant for this person's step could not be written ({error})."
    decision = {"permissionDecision": "ask", "permissionDecisionReason": person_step.ask_reason(script, words)}
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", **decision}, **decision}))
    return ""


HOOK_SCRIPT = """#!/bin/sh
__MARK__
# engineering-loop git hook version: __VERSION__
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_PREFIX GIT_COMMON_DIR
GATE=__GATE__
on_loop_branch() {
  case "$(git symbolic-ref --quiet HEAD 2>&1)" in refs/heads/loop/*) return 0;; esac
  return 1
}
if [ ! -f "$GATE" ]; then
  echo "engineering-loop: $GATE is missing; run loop_gate.py git-hooks install again" >&2
  exit 0
fi
for PY in python3 python; do
  if command -v "$PY" >/dev/null 2>&1 && "$PY" -c "" >/dev/null 2>&1; then
    OUT=$("$PY" "$GATE" __ARGS__ 2>&1)
    CODE=$?
    [ "$CODE" -eq 0 ] || printf '%s\\n' "$OUT" >&2
    exit "$CODE"
  fi
done
echo "engineering-loop: no python on PATH; the loop's git hook did not run" >&2
if on_loop_branch; then exit 1; fi
exit 0
"""
HOOK_CHECKS = {"pre-commit": "check commit --before-message --git-hook",
               "commit-msg": 'check commit --message-file "$1" --git-hook',
               "pre-push": "check push --git-hook", "pre-merge-commit": "check commit --git-hook"}
HOOKS_LIMIT = ("These hooks are defence in depth, not a guarantee: git commit --no-verify skips them, and anyone "
               "who can write files can delete or edit them, or set another hooks path.")


def hooks_folder(repo):
    """Return this clone's own hooks folder; stop when core.hooksPath points somewhere else."""
    configured = (git(repo, "config", "--get", "core.hooksPath", check=False) or "").strip()
    if configured:
        raise CannotCheck(f"core.hooksPath is set to {configured}; add 'check commit', 'check commit --message-file' "
                          "and 'check push' of this script to the hooks there yourself")
    path = git(repo, "rev-parse", "--git-path", "hooks").strip()
    return os.path.normpath(path if os.path.isabs(path) else os.path.join(repo, path))


def hook_state(path):
    """Return 'ours' for a hook this script wrote, 'foreign' for any other hook, 'absent' for none."""
    text = read(path)
    if text is None:
        return "absent"
    return "ours" if HOOK_MARK in text else "foreign"


def hook_text(name):
    """Return the exact text git-hooks install writes for a hook: the same script, pointing at this plugin's gate."""
    text = HOOK_SCRIPT.replace("__MARK__", HOOK_MARK).replace("__VERSION__", str(HOOK_VERSION))
    text = text.replace("__GATE__", shlex.quote(os.path.abspath(__file__)))
    return text.replace("__ARGS__", HOOK_CHECKS[name])


def raw_text(path):
    """Return a file's text with its line endings as written, or None when it cannot be read."""
    try:
        with open(path, encoding="utf-8", newline="") as handle:
            return handle.read()
    except (OSError, ValueError):
        return None


def hook_version(text):
    """Return the version an installed hook's text states, or None when it states none (a hook of version 1)."""
    found = HOOK_VERSION_LINE.search(text or "")
    return found.group(1) if found else None


def hooks_installed(repo):
    """Say whether each of the loop's git hooks in this clone is byte for byte what git-hooks install writes here."""
    try:
        folder = hooks_folder(repo)
    except CannotCheck:
        return False
    for name in HOOK_CHECKS:
        try:
            with open(os.path.join(folder, name), encoding="utf-8", newline="") as handle:
                if handle.read() != hook_text(name):
                    return False
        except (OSError, ValueError):
            return False
    return True


def git_hooks(args):
    """Install the optional git hooks in this clone, or say which are there; the person runs this, never an agent."""
    try:
        folder = hooks_folder(args.repo)
    except CannotCheck as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    states = {name: hook_state(os.path.join(folder, name)) for name in HOOK_CHECKS}
    gate = os.path.abspath(__file__)
    if args.action == "status":
        for name, state in states.items():
            shown = {"ours": "installed", "absent": "not installed", "foreign": "foreign hook present"}[state]
            stale = "; but loop_gate.py is not at its path any more: install again" if (
                state == "ours" and f"GATE={shlex.quote(gate)}\n" not in (read(os.path.join(folder, name)) or "")
            ) else ""
            text = raw_text(os.path.join(folder, name)) if state == "ours" else None
            if state == "ours" and not stale and text != hook_text(name):  # the version line alone is not trusted
                old = hook_version(text)
                stale = (f"; stale: version {old or 'none'}"
                         f"{', the version line is current but the text is not' if old == str(HOOK_VERSION) else ''}, "
                         f"this plugin writes {HOOK_VERSION}: run python3 {shlex.quote(gate)} git-hooks install --repo "
                         f"{shlex.quote(os.path.abspath(args.repo))}")
            print(f"{name}: {shown}{stale}")
        print(HOOKS_LIMIT)
        return 0
    foreign = [name for name, state in states.items() if state == "foreign"]
    if foreign:
        for name in foreign:
            print(f"refused: {os.path.join(folder, name)} is a hook this script did not write; nothing was installed. "
                  f"Chain it yourself: add 'python3 {gate} {HOOK_CHECKS[name]}' to it.", file=sys.stderr)
        return 1
    os.makedirs(folder, exist_ok=True)
    for name in HOOK_CHECKS:
        path = os.path.join(folder, name)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(hook_text(name))
        os.chmod(path, 0o755)
        print(f"installed {path}")
    print(HOOKS_LIMIT)
    return 0


def pushed_branches(repo, text):
    """Return (loop branch or None, commit, local branch, remote branch) for each line of a pre-push hook's input.

    HEAD and @ as a local ref are the branch checked out; deletions are left out.
    """
    found, current = [], None
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 4 or ZEROS.match(parts[1]):
            continue
        if parts[0] in ("HEAD", "@") and current is None:
            current = head_branch(repo) or ""
        local = current if parts[0] in ("HEAD", "@") else re.sub(r"^refs/heads/", "", parts[0])
        remote = re.sub(r"^refs/heads/", "", parts[2])
        branch = next((name for name in (remote, local) if BRANCH.match(name or "")), None)
        found.append((branch, parts[1], local, remote))
    return found


def pushed_loop_branches(text, repo="."):
    """Return (branch, commit) for each line of a pre-push hook's input that pushes a loop branch; deletions skip."""
    return [(branch, commit) for branch, commit, _, _ in pushed_branches(repo, text) if branch]


def check_push(repo, lines):
    """Return the findings for every loop branch a push sends, each judged at the commit it sends."""
    findings = []
    for branch, commit, local, remote in pushed_branches(repo, lines):
        if BRANCH.match(local or "") and remote in default_names(repo):
            findings.append(f"{local}: a loop branch is pushed onto the default branch {remote}. It reaches the "
                            "default branch only through a pull request that is merged.")
        elif branch and git(repo, "rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}", check=False):
            findings += [f"{branch}: {finding}" for finding in check(repo, "push", head=commit, branch=branch)]
    return findings


def main(argv=None):
    """Run as a hook, or check one event; exit 0 when allowed, 1 when refused, 2 when it could not check."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    commands.add_parser("hook", help="read a pre-tool hook event from stdin and refuse a command that breaks a rule")
    chk = commands.add_parser("check", help="check the repo before a commit, a pull request or a merge")
    chk.add_argument("event", choices=("commit", "pr", "merge", "push"))
    chk.add_argument("--repo", default=".", help="the repository (default: current directory)")
    chk.add_argument("--base", help="with pr or merge in project mode: the branch the pull request goes into")
    chk.add_argument("--tests", action="store_true",
                     help="with commit and no tests lock: this is a '[nnn] T[nn] tests: ...' commit")
    chk.add_argument("--message-file", help="with commit: the file holding the commit message (a commit-msg hook)")
    chk.add_argument("--before-message", action="store_true",
                     help="with commit: the message is not known yet (a pre-commit hook)")
    chk.add_argument("--git-hook", action="store_true",
                     help="run from a git hook: say nothing where the loop does not know this repo; a push reads stdin")
    hooks = commands.add_parser("git-hooks", help="install or show the optional git hooks that run these checks")
    hooks.add_argument("action", choices=("install", "status"))
    hooks.add_argument("--repo", default=".", help="the production clone (default: current directory)")
    args = parser.parse_args(argv)
    if args.mode == "hook":
        return hook()
    if args.mode == "git-hooks":
        return git_hooks(args)
    if args.git_hook and not known(args.repo):
        return 0
    try:
        if args.git_hook and args.event == "push":
            findings = check_push(args.repo, stdin_text())
        else:
            message = read(args.message_file) if args.message_file else ""
            findings = check(args.repo, args.event, message or "", tests_commit=args.tests, asked=True,
                             message_known=not args.before_message, target=args.base)
    except CannotCheck as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    except Exception as error:  # an unexpected failure is "could not check" (2), never "refused" (1)
        print(f"error: the check failed before it reached a verdict ({type(error).__name__}: {error})", file=sys.stderr)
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
