"""Shared constants, errors, the clock and the git and file readers of the loop gate."""
import fnmatch
import gate_folders
import io
import json
import loop_paths
import os
import re
import subprocess
import tempfile
import time



LOOP_FILE = gate_folders.LOOP_FILE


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


STEP_ENV = "<step-env>"  # a step script run with another loop home or specs repo than the session's (gate_step_env)


SCRIPT = "<script>"  # the text a shell -c or an eval runs, read again for what the gate does not read


LOOP_REF = RefMatcher(re.compile(r"^(?:[\w.-]+:)?"), whole=True)


EXPANSION = re.compile(r"\$|`")


GITWORD = re.compile(r"(?<![\w-])(?:git|gh)(?![\w-])", re.IGNORECASE)


WRAPPED = "<wrapper>"


BRACES = re.compile(r"\{[^{}\s]*(?:,|\.\.)[^{}\s]*\}")


CURRENT = r"git (?:branch --show-current|rev-parse --abbrev-ref HEAD|symbolic-ref --short HEAD)"


PUSH_LIKE = ("push", "send-pack", "http-push")


PR_LINK = re.compile(r"^https?://([^/?#\s]+)/([^/?#\s]+)/([^/?#\s]+)/pull/([0-9]+)/?$")


HOOKS_REFUSAL = "the loop's git hooks may only be changed by a person (core.hooksPath or a file in the hooks folder)"


ZEROS = re.compile(r"^0+$")


COMMIT_VALUES = "mFcCt"


SCRIPT_DEPTH = 3


ALIAS_DEPTH = 5


HOOK_VERSION = 2  # 2: any name under loop/ is a loop branch; 1 (no line) knew loop/NNN-* only


UNREADABLE = "the gate cannot read this command; write git and gh out in full"


SHELLS = ("bash", "sh", "zsh", "dash", "ksh")


GIT_VALUE_FLAGS = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env",
                   "--attr-source")


WINDOWS = os.name == "nt"


REDIRECTED = "<redirect>"


BARE_REFUSAL = ("setting core.bare makes git judge a loop repo's folder as a bare repo, which the gate then treats as "
                "no repo of the loop: only a person sets it.")


UNREAD_WORD = re.compile(r"[$`{*?\[\\]")  # a run-time part or a glob in an option or a key


EVAL_WORD = re.compile(r"(?<![A-Za-z0-9_])eval(?![A-Za-z0-9_])")


NETWORK_WORDS = ("fetch", "pull", "push", "ls-remote")


UNREADABLE_INPUT = ("Engineering loop: refused.\n- the gate could not read the hook input, "
                    "so it cannot check this command.")


WRITE_VALUES = {"cp": ("tS", ("--target-directory", "--suffix")), "ln": ("tS", ("--target-directory", "--suffix")),
                "install": ("tSmog", ("--target-directory", "--suffix", "--mode", "--owner", "--group")),
                "truncate": ("sr", ("--size", "--reference")), "tee": ("", ())}


COMMIT_LONG_VALUES = ("--message", "--file", "--author", "--date", "--template", "--reuse-message", "--reedit-message",
                      "--fixup", "--squash", "--cleanup", "--trailer")


SPECS_FILES = ("engineering-loop.md", ".production-key")


STATE_FILES = ("status.json", "status.md", "approval.json", "tests-lock.json")


SPEC_STATE_FILES = ("item.json", "tests-lock.json")  # a spec folder's own state: reserve and the lock script write it


STATE_REFUSAL = ("specs repo: {name} is the loop's own state: the driver and the loop's scripts write it, an agent "
                 "never does ({how}).")


HOOK_SECONDS = 60


RUN_PROCESS = subprocess.run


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


def check_clock():
    """Raise OutOfTime when the hook's deadline is spent: the splitter calls this as it works, so a command that takes
    too long to read is refused as one the gate cannot read, wherever the time ran out."""
    deadline = CLOCK["deadline"]
    if deadline is not None and time.monotonic() >= deadline:
        CLOCK["expired"] = True
        raise OutOfTime("the hook's time is used up while the command was being read")


CHECK_EVERY = 256  # units of work (a character, a piece of a command) between two looks at the hook's clock


WORK = [0]


def tick(weight=1):
    """Count units of reading work; every CHECK_EVERY of them look at the hook's clock, which raises OutOfTime when the
    time is spent (the command is then one the gate cannot read)."""
    WORK[0] += weight
    if WORK[0] >= CHECK_EVERY:
        WORK[0] = 0
        check_clock()


class TickingText(io.StringIO):
    """The text a shell lexer reads, one character at a time, counting each read against the hook's clock."""

    def read(self, size=-1):
        """Return the next characters, as StringIO does, after counting the read."""
        tick()
        return super().read(size)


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


def subprocess_ok(repo, *args):
    """Say whether a git command in the repo exits 0."""
    return git(repo, *args, check=False) is not None
