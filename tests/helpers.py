"""Shared helpers for the script tests: run a script, build a spec folder, build a git repo."""
import atexit
import errno
import hashlib
import json
import os
import pathlib
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

def hermetic_environment():
    """Give this process its own HOME, XDG_CONFIG_HOME, GIT_CONFIG_GLOBAL (an empty file) and GIT_CONFIG_NOSYSTEM, and
    drop every other git setting from its environment, so the person's own git config (signing, helpers, aliases) can
    never change a test's result. Every test imports this module, so every test process runs under it."""
    root = tempfile.mkdtemp(prefix="el-test-home-")
    atexit.register(shutil.rmtree, root, True)
    config = os.path.join(root, ".gitconfig")
    with open(config, "w", encoding="utf-8"):
        pass
    for name in [name for name in os.environ if name.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))]:
        del os.environ[name]
    for name in ("GIT_CONFIG", "GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_SYSTEM", "GIT_DIR",
                 "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_ALLOW_PROTOCOL"):
        os.environ.pop(name, None)
    os.environ.update({"HOME": root, "USERPROFILE": root, "XDG_CONFIG_HOME": os.path.join(root, ".config"),
                       "GIT_CONFIG_GLOBAL": config, "GIT_CONFIG_NOSYSTEM": "1"})
    child_text_is_utf8()
    return root


def child_text_is_utf8():
    """Make every Python child a test starts print UTF-8, as run_script and the other helpers decode it: a Windows
    runner's pipes are the ANSI code page (cp1252), where the stamp line's `·` arrives as byte B7 and reads back U+FFFD."""
    os.environ.pop("PYTHONIOENCODING", None)
    os.environ["PYTHONUTF8"] = "1"


TEST_HOME = hermetic_environment()


def disk_report(root):
    """Return the free space under root and the five folders, one level below its own, whose files are longest."""
    sizes = {}
    for folder, _, names in os.walk(root):
        key = os.sep.join(os.path.relpath(folder, root).split(os.sep)[:2])
        for name in names:
            try:
                sizes[key] = sizes.get(key, 0) + os.lstat(os.path.join(folder, name)).st_size
            except OSError:
                pass
    largest = sorted(sizes, key=sizes.get, reverse=True)[:5]
    return "\n".join([f"disk full: {shutil.disk_usage(root).free} bytes free; file lengths under {root}:"]
                     + [f"  {sizes[key]}  {key}" for key in largest])


def report_a_full_disk():
    """On a hosted runner, print the disk report when a test errors for lack of space. The folder above this process's
    temporary one is read: under the shard runner it holds every process's."""
    root, added = os.path.dirname(tempfile.gettempdir()), unittest.TextTestResult.addError

    def add_error(result, test, err):
        if getattr(err[1], "errno", None) == errno.ENOSPC:
            print(disk_report(root), file=sys.stderr, flush=True)
        added(result, test, err)

    unittest.TextTestResult.addError = add_error


if os.environ.get("RUNNER_TEMP"):
    report_a_full_disk()
SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "plugins", "engineering-loop", "scripts")
# The shells a test runs. A bare "bash" on Windows is found in System32 first (WSL's stub, which prints its own
# message), and "/bin/sh" is no path there: both name the shell on PATH, which is Git's.
BASH = shutil.which("bash") or "bash"
# This Python as a word of a command a shell runs (a suite command, a hook): forward slashes, as bash reads a path.
PY = shlex.quote(sys.executable.replace("\\", "/"))
SH = shutil.which("sh") or "/bin/sh"


PEAK_MB_SOURCE = """
def peak_mb(process=None):
    try:
        import resource
    except ImportError:
        import ctypes
        from ctypes import wintypes
        size = ctypes.c_size_t

        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD), ("peak", size), ("size", size),
                        ("paged_peak", size), ("paged", size), ("nonpaged_peak", size), ("nonpaged", size),
                        ("pagefile", size), ("pagefile_peak", size)]
        info = Counters()
        info.cb = ctypes.sizeof(info)
        call = ctypes.windll.psapi.GetProcessMemoryInfo
        call.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
        ctypes.windll.kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        handle = ctypes.windll.kernel32.GetCurrentProcess() if process is None else int(process._handle)
        call(handle, ctypes.byref(info), info.cb)  # a child's handle still answers once the child has exited
        return info.peak // 1048576
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
"""  # source for a child process: the peak size in MB of this process, or of a Popen's child on Windows (where `resource` is missing)


def mkfifo(path):
    """Make a named pipe; a system without them (Windows) skips the test."""
    if not hasattr(os, "mkfifo"):
        raise unittest.SkipTest("this system has no named pipes (os.mkfifo)")
    os.mkfifo(path)


def rmtree(path):
    """Remove a folder tree, git's read-only object files too (Windows refuses to remove those with a plain rmtree)."""
    if SCRIPTS not in sys.path:
        sys.path.insert(0, SCRIPTS)
    import loop_paths
    loop_paths.rmtree(path)


def remove(path):
    """Remove a file, clearing its read-only bit first (git writes its object and pack files read-only)."""
    try:
        os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
    except FileNotFoundError:
        pass
    os.remove(path)


def allow_remote(path, home=None):
    """List a local bare remote in the loop home's record of local remotes (the driver's own mechanism); return path.

    The loop's git allows no file transport except for a path in that record, so a test that builds a local bare
    origin for the driver, a script or the gate to fetch from or push to lists it here, once, in the loop home that
    code will see (home, or the process's own when none is given). Nothing in the scripts is relaxed for tests."""
    if SCRIPTS not in sys.path:
        sys.path.insert(0, SCRIPTS)
    import loop_paths
    with mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": home} if home else {}):
        loop_paths.allow_local_remote(path)
    return path


def bashed(path):
    """Return a path as a bash command line must spell it: forward slashes (an unquoted backslash is an escape)."""
    return path.replace("\\", "/")


def file_url(path):
    """Return the file: address of a path (file://C:\\x is no address on Windows)."""
    return pathlib.Path(os.path.abspath(path)).as_uri()


PERSON_ONLY_REASON = "person step: runs in CI or a person's terminal, not under an agent"
CI_VALUES = ("true", "1", "yes", "on")  # what CI is set to on the hosted runners and in other systems
PERSON_ONLY_SKIPPED = []  # the tests this process skipped as person-only (none in CI: there a skip is a failure)
_UNDER_AN_AGENT = []


def under_an_agent():
    """Return the product's own reading of this process's parent chain (process_ancestry.signal): a phrase when an agent
    is among them or a parent cannot be read, else None. Read once."""
    if not _UNDER_AN_AGENT:
        if SCRIPTS not in sys.path:
            sys.path.insert(0, SCRIPTS)
        import process_ancestry
        _UNDER_AN_AGENT.append(process_ancestry.signal())
    return _UNDER_AN_AGENT[0]


def person_only_verdict(agent=None, ci=None):
    """Return "run", "skip" or "fail" for a person-only test: it runs where no agent is a parent; under an agent it is
    skipped, and where CI is set (true, 1, yes, on, in any case) it fails, so CI can never skip one without anyone knowing."""
    agent = under_an_agent() if agent is None else agent
    ci = os.environ.get("CI") if ci is None else ci
    return "run" if not agent else "fail" if str(ci).strip().lower() in CI_VALUES else "skip"


def person_only(test):
    """Mark a test whose step is a person's: a person's terminal is not an agent's process tree, so under an agent the
    test cannot honestly run and is skipped with PERSON_ONLY_REASON. In CI an agent among the parents fails the test."""
    verdict = person_only_verdict()
    if verdict == "run":
        return test
    if verdict == "skip":
        PERSON_ONLY_SKIPPED.append(getattr(test, "__qualname__", str(test)))
        return unittest.skip(PERSON_ONLY_REASON)(test)

    def failing(self, *args, **kwargs):
        """Fail: CI must run person-only tests, not skip them."""
        self.fail(f"{PERSON_ONLY_REASON}; CI=true must never skip it (an agent is among the parents: "
                  f"{under_an_agent()})")
    failing.__name__, failing.__qualname__ = test.__name__, test.__qualname__
    return failing


def run_script(name, *args, cwd=None, env=None, stdin=None):
    """Run a script as the orchestrator agent would and return (exit code, stdout, stderr).

    A text stdin is sent as its UTF-8 bytes: text mode would turn each newline into CRLF on Windows."""
    result = subprocess.run(
        [sys.executable, os.path.join(SCRIPTS, name), *args], capture_output=True, cwd=cwd, check=False,
        env={**os.environ, **(env or {})}, input=None if stdin is None else stdin.encode("utf-8", errors="replace"),
    )
    return result.returncode, *(text.decode("utf-8", errors="replace").replace("\r\n", "\n")
                                for text in (result.stdout, result.stderr))


def review_plan(folder):
    """Do what the plan stage does after the plan reviewer agent returns: a review that lists plan.md's tasks, sealed."""
    with open(os.path.join(folder, "plan.md"), encoding="utf-8") as handle:
        tasks = re.findall(r"^### (T[0-9]+)", handle.read(), re.MULTILINE | re.IGNORECASE)
    write(folder, ".run/plan-review.json", json.dumps({"tasks": [{"id": task} for task in tasks], "findings": [],
                                                       "verdict": "ok"}))
    run_script("check_coverage.py", folder, "--seal")


def own_scripts(command):
    """Return a command with each step script that a command runs (first word, or after python or a list operator)
    given the plugin's own path, as an agent's call carries it (the gate refuses a file that only has a step's name):
    `python3 project_run.py x` and `../scripts/project_run.py x` become `python3 <plugin>/scripts/project_run.py x`."""
    names = "|".join(re.escape(name) for name in STEP_SCRIPTS)
    return re.sub(rf"""(^|[;&|]\s*|\bpython[\d.]*\s+|\bpy\s+-3\s+)(?:[^\s'";&|]*/)?({names})(?![\w-])""",
                  lambda found: f"{found.group(1)}{bashed(SCRIPTS)}/{found.group(2)}", command)


STEP_SCRIPTS = ("check_backlog.py", "project_run.py", "loop_features.py", "project_step.py", "loop_gate.py",
                "close_review.py", "preflight_accept.py", "dry_run.py", "onboard.py", "folder_backend.py", "specs_remote.py")


def accept_config(repo, env=None):
    """Record a repo's protected git settings as a person does (loop_gate.py accept-config in their own terminal), for a
    test that changes one of them between two calls of the gate, as a person would (W2-06c)."""
    person = {**(env or {}), "CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""}
    code, out, err = run_script("loop_gate.py", "accept-config", "--repo", repo, env=person)
    assert code == 0, (out, err)


FAKE_GH_VIEW = """#!{python}
import os, sys
with open(os.environ.get("FAKE_GH_LOG", os.devnull), "a", encoding="utf-8") as log:
    log.write(" ".join(sys.argv[1:]) + "\\n")
if "baseRefName" in sys.argv and "FAKE_GH_BASE" in os.environ:
    print(os.environ["FAKE_GH_BASE"])
    sys.exit(0)
if "FAKE_GH_HEAD" not in os.environ:
    sys.exit(1)
print(os.environ["FAKE_GH_HEAD"])
"""


GIT_IDENTITY = {f"GIT_{who}_{what}": value for who in ("AUTHOR", "COMMITTER")
                for what, value in (("NAME", "Test"), ("EMAIL", "test@example.com"))}  # a runner may have none set


def can_symlink():
    """Return whether this process can create a symbolic link (on Windows that needs a privilege)."""
    with tempfile.TemporaryDirectory() as folder:
        try:
            os.symlink("target", os.path.join(folder, "link"))
        except (OSError, NotImplementedError):
            return False
    return True


SYMLINKS = unittest.skipUnless(can_symlink(), "this process cannot create symbolic links")


def stand_in(folder, name, text):
    """Write an executable stand-in command in folder; on Windows also a name.cmd launcher; return its path.

    On Windows the path returned is the launcher, because CreateProcess only adds .exe to a bare name.
    """
    path = os.path.join(folder, name)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text.replace("{python}", sys.executable))
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
    if os.name == "nt":
        with open(path + ".cmd", "w", encoding="utf-8", newline="\r\n") as handle:
            handle.write(f'@"{sys.executable}" "%~dp0{name}" %*\n')
        return path + ".cmd"
    return path


# C#: run the Python file beside this .exe (its own name, no extension) with the command line as it came
EXE_LAUNCHER = r'''class Launcher {
  static int Main() {
    var line = System.Environment.CommandLine;
    var end = line.StartsWith("\"") ? line.IndexOf('"', 1) + 1 : line.IndexOf(' ');
    var self = System.Diagnostics.Process.GetCurrentProcess().MainModule.FileName;
    var script = "\"" + self.Substring(0, self.Length - 4) + "\"";
    var info = new System.Diagnostics.ProcessStartInfo(@"__PYTHON__", script + (end > 0 ? line.Substring(end) : ""));
    info.UseShellExecute = false;
    var child = System.Diagnostics.Process.Start(info);
    child.WaitForExit();
    return child.ExitCode;
  }
}'''
BUILT = []  # the compiled launcher this process uses


def compiled_launcher():
    """Return the launcher's .exe. On a hosted runner it is compiled once per job and kept in RUNNER_TEMP, which the
    job's end removes: the test processes share it, so they do not all start a compiler at once. Elsewhere it is once
    per process."""
    code = EXE_LAUNCHER.replace("__PYTHON__", sys.executable)
    shared = os.environ.get("RUNNER_TEMP")
    final = shared and os.path.join(shared, f"el-launcher-{hashlib.sha256(code.encode()).hexdigest()[:16]}.exe")
    if final and os.path.isfile(final):
        return final
    built = tempfile.mkdtemp(prefix="el-launcher-", dir=shared or None)
    atexit.register(shutil.rmtree, built, True)
    source, exe = os.path.join(built, "launcher.cs"), os.path.join(built, "launcher.exe")
    with open(source, "w", encoding="utf-8") as handle:
        handle.write(code)
    subprocess.run(["powershell", "-NoProfile", "-Command", f"Add-Type -Path '{source}' -OutputType "
                    f"ConsoleApplication -OutputAssembly '{exe}'"], check=True, timeout=120)
    if not final:
        return exe
    try:
        os.rename(exe, final)  # whole or not at all; on Windows it never replaces one another process put there
    except OSError:
        if not os.path.isfile(final):
            raise
    return final


def exe_stand_in(folder, name):
    """On Windows, put a name.exe beside the stand-in stand_in wrote, so the bare name reaches it (Windows starts only
    an .exe by a bare name). Elsewhere the stand-in itself already does."""
    if os.name != "nt":
        return
    if not BUILT:
        BUILT.append(compiled_launcher())
    shutil.copy(BUILT[0], os.path.join(folder, name + ".exe"))


def answering_gh(folder, rules):
    """Put a stand-in gh in folder that answers by the first rule whose prefix starts its arguments (joined by spaces):
    a rule is (prefix, text), text printed with exit 0, or None for exit 1; any other call exits 1. A Python script, so
    it runs the same through a name.cmd launcher on Windows. Return its path."""
    return stand_in(folder, "gh", "#!{python}\nimport sys\nargs = ' '.join(sys.argv[1:])\nfor prefix, text in "
                    + repr(list(rules)) + ":\n    if args.startswith(prefix):\n        if text is None:\n"
                    "            sys.exit(1)\n        print(text)\n        sys.exit(0)\nsys.exit(1)\n")


def script_command(path):
    """Return a shell command line that runs a stand-in's Python source with this interpreter: where stand_in returned
    its .cmd launcher (Windows), the file behind it. Forward slashes and quoted, as a person writes a path in a command."""
    source = path[:-len(".cmd")] if path.endswith(".cmd") else path
    return f"{PY} {shlex.quote(source.replace(chr(92), '/'))}"


def fake_gh(case, env):
    """Put a stand-in gh first on PATH in env: 'gh pr view' prints FAKE_GH_HEAD (FAKE_GH_BASE for a base query), or fails when unset."""
    folder = tempfile.TemporaryDirectory()
    case.addCleanup(folder.cleanup)
    stand_in(folder.name, "gh", FAKE_GH_VIEW)
    exe_stand_in(folder.name, "gh")  # the loop starts gh by its bare name; a later stand_in "gh" here replaces the script
    env["PATH"] = folder.name + os.pathsep + os.environ["PATH"]
    env["FAKE_GH_LOG"] = os.path.join(folder.name, "calls.log")
    return folder.name


def seal(spec_dir):
    """Seal a verify.md the way the loop does after the verifier wrote it; a seal that fails fails the test."""
    code, out, err = run_script("verify_record.py", "seal", spec_dir)
    if code != 0:
        raise AssertionError(f"seal exited {code}: {out}{err}")


MODELS = {"explore": "sonnet", "write": "sonnet", "review": "sonnet", "lead": "sonnet"}  # the same answer, as status.json records it
MODEL_FLAGS = ["--model-agents", "sonnet", "--model-lead", "sonnet"]  # the person's answer a test driver passes: no run starts without one


def skill_text(name):
    """Return a skill's SKILL.md with each references/ file of its own folder put after the line that first names it."""
    folder = os.path.join(os.path.dirname(SCRIPTS), "skills", name)
    lines, seen = [], set()
    with open(os.path.join(folder, "SKILL.md"), encoding="utf-8") as handle:
        for line in handle.read().splitlines():
            lines.append(line)
            for found in re.findall(r"`(references/[a-z-]+\.md)`", line):
                path = os.path.join(folder, *found.split("/"))
                if found not in seen and os.path.isfile(path):
                    seen.add(found)
                    with open(path, encoding="utf-8") as reference:
                        lines += reference.read().splitlines()
    return "\n".join(lines) + "\n"


def sparse_file(path, size):
    """Make a file of `size` zero bytes that takes next to no disk: one byte written at its end.

    truncate() does not do it on Windows: Python's writes every zero (1 GB took a slow hosted runner about 44 s, and the
    child timed beside it started while the disk was still busy). There the file is marked sparse first (FSCTL_SET_SPARSE
    through kernel32, so no program is started as fsutil would be); a refused mark raises, never a dense file."""
    with open(path, "wb") as handle:
        if os.name == "nt":
            import ctypes
            import msvcrt
            from ctypes import wintypes
            call = ctypes.WinDLL("kernel32", use_last_error=True).DeviceIoControl
            call.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.LPVOID,
                             wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID]
            if not call(msvcrt.get_osfhandle(handle.fileno()), 0x900C4, None, 0, None, 0,
                        ctypes.byref(wintypes.DWORD(0)), None):
                raise ctypes.WinError(ctypes.get_last_error())
        handle.seek(size - 1)
        handle.write(b"\0")


def write(root, name, text):
    """Write a file under root, creating its folders; a name Windows cannot hold skips the test there."""
    if os.name == "nt" and (any(ord(char) < 32 for char in f"{root}{name}") or any(char in '<>"|?*' for char in name)):
        raise unittest.SkipTest("Windows cannot name a file with a control character or one of < > \" | ? *")
    path = os.path.join(root, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    return path


def mark_reported(home, sandbox, result="pass"):
    """Record in a person's loop home that a dry run's report ran with a result (start records it as "running")."""
    path = os.path.join(home, "dry-run-sandboxes.json")
    with open(path, encoding="utf-8") as handle:
        found = json.load(handle)
    found[sandbox]["last_report"] = result
    write(home, "dry-run-sandboxes.json", json.dumps(found))


LINEAR_LIMIT = 8  # a 4-times input takes about 4 times as long if linear, 16 times if quadratic: 8 splits them


# CPU seconds: process_time, except where it only ticks every 15.6 ms (Windows), when a run of a few ms reads 0 or 15.6 ms
# and a ratio of two reads is grain, not growth; the wall clock (perf_counter) is then the finer measure. Windows reports
# a resolution of 1e-07 for process_time yet ticks at 15.625 ms (measured: ratios of 15.625, 23.4375 and 31.25 are
# whole ticks over the 2 ms floor), so the name is tested as well as the reported resolution.
def cpu_clock(system=os.name, resolution=time.get_clock_info("process_time").resolution):
    """Return the clock growth() reads by default: process_time where it is fine-grained, else perf_counter."""
    return time.perf_counter if system == "nt" or resolution > 0.001 else time.process_time


CPU = cpu_clock()


def growth(work, size, clock=None, runs=3):
    """Return how many times longer work(4 * size) takes than work(size), each the best of `runs`, the two sizes timed
    in turn so a slow patch of the machine lands on both (a floor of 2 ms on the small one keeps a timer's grain from
    making the ratio huge). CPU time by default, so a busy runner does not stretch it; pass time.perf_counter for work
    that runs in a child process."""
    clock = clock or CPU
    taken = {size: [], 4 * size: []}
    for _ in range(runs):
        for n in taken:
            started = clock()
            work(n)
            taken[n].append(clock() - started)
    return min(taken[4 * size]) / max(min(taken[size]), 0.002)


def assert_linear(case, work, size, label=None, **options):
    """Fail `case` when work(n) grows faster than linearly in n between `size` and 4 * size (never a wall-clock cap)."""
    ratio = growth(work, size, **options)
    case.assertLess(ratio, LINEAR_LIMIT, f"{label}: 4x input took {ratio:.1f}x as long (linear is about 4, "
                                         f"quadratic about 16)")


class GitFailed(subprocess.CalledProcessError):
    """A test's git that failed: its message ends with what git wrote on stderr."""

    def __str__(self):
        return f"{super().__str__()}\n{self.stderr}"


SEEDS = {}  # (name, git environment) -> (a repository built once in this process, what its build returned)


def seeded(target, name, build):
    """Fill the empty folder `target` with a copy of the repository build(folder) makes; return what build returned.

    Built once for the process and copied after that: each build is several git processes, and a process start is what
    a Windows runner spends its seconds on. A changed HOME or GIT_* variable builds afresh, so a copy is always what
    building here would give. A one-commit repository holds no path of its own, so the copy stands on its own."""
    key = (name, tuple(sorted((key, value) for key, value in os.environ.items()
                              if key.startswith("GIT_") or key in ("HOME", "USERPROFILE"))))
    if key not in SEEDS:
        folder = os.path.realpath(tempfile.mkdtemp(prefix="el-seed-"))
        atexit.register(rmtree, folder)
        SEEDS[key] = folder, build(folder)
    folder, built = SEEDS[key]
    shutil.copytree(folder, target, symlinks=True, dirs_exist_ok=True)
    return built


class RepoCase(unittest.TestCase):
    """A test case with a temporary git repository in self.repo."""

    def setUp(self):
        """Create the repository with one commit."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = os.path.realpath(folder.name)
        self.base = seeded(self.repo, "production", self.started)

    def started(self, repo):
        """Build the one-commit repository in `repo`; return its commit."""
        self.git("init", "-q", "-b", "main", repo=repo)
        write(repo, "README.md", "start\n")
        self.git("add", "-A", repo=repo)
        self.git("commit", "-q", "-m", "start", repo=repo)
        return self.git("rev-parse", "HEAD", repo=repo)

    def git(self, *args, repo=None, input_text=None):
        """Run git in the repository (or another one), optionally feeding it text, and return its output."""
        # No automatic background maintenance: its lock and pack files appear and vanish under a test that copies
        # or lists the git folder. Passed per command, so nothing is written to the repo's own config.
        identity = ["-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false",
                    "-c", "maintenance.auto=false", "-c", "gc.auto=0"]
        result = subprocess.run(
            ["git", "-C", repo or self.repo, *identity, *args], capture_output=True, text=True,
            encoding="utf-8", errors="replace", check=False, input=input_text,
        )
        if result.returncode != 0:
            raise GitFailed(result.returncode, result.args, result.stdout, result.stderr)
        return result.stdout.strip()

    def specs_repo(self):
        """Create a specs repo outside the production repo and return (its folder, this project's folder in it)."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        specs = os.path.realpath(folder.name)

        def build(repo):
            self.git("init", "-q", "-b", "main", repo=repo)
            write(repo, "README.md", "specs\n")
            self.git("add", "-A", repo=repo)
            self.git("commit", "-q", "-m", "start", repo=repo)

        seeded(specs, "specs", build)
        return specs, os.path.join(specs, os.path.basename(self.repo))

    def commit(self, message):
        """Commit everything and return the commit hash."""
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")


def bad_locks(path, sha):
    """Return {name: text} of tests lock files the strict schema refuses, each about one file and its sha256."""
    one = json.dumps(sha)
    files = f'{{"{path}": {one}}}'
    good = f'"T01": {{"files": {files}}}'
    texts = {
        "tasks as pairs": f'{{"changes": [], "tasks": [["T01", {{"files": {files}}}]]}}',
        "files as pairs": f'{{"changes": [], "tasks": {{"T01": {{"files": [["{path}", {one}]]}}}}}}',
        "duplicate task": f'{{"changes": [], "tasks": {{{good}, {good}}}}}',
        "duplicate file": f'{{"changes": [], "tasks": {{"T01": {{"files": {{"{path}": {one}, "{path}": {one}}}}}}}}}',
        "duplicate tasks key": f'{{"changes": [], "tasks": {{{good}}}, "tasks": {{{good}}}}}',
        "tasks is a list": '{"changes": [], "tasks": []}',
        "top level is a list": "[]",
        "short hash": f'{{"changes": [], "tasks": {{"T01": {{"files": {{"{path}": "abc"}}}}}}}}',
        "number hash": f'{{"changes": [], "tasks": {{"T01": {{"files": {{"{path}": 7}}}}}}}}',
        "task is a list": '{"changes": [], "tasks": {"T01": []}}',
        "task has another key": f'{{"changes": [], "tasks": {{"T01": {{"files": {files}, "x": 1}}}}}}',
        "changes is an object": f'{{"changes": {{}}, "tasks": {{{good}}}}}',
        "change is not an object": f'{{"changes": ["x"], "tasks": {{{good}}}}}',
        "unknown top-level key": f'{{"changes": [], "extra": 1, "tasks": {{{good}}}}}',
    }
    for name, bad in {"absolute": "/etc/x", "parent": "../x", "inner parent": "a/../b", "backslash": "a\\\\b",
                      "dot slash": "./tests/x", "control": "tests/a\\nb"}.items():
        texts[f"path {name}"] = f'{{"changes": [], "tasks": {{"T01": {{"files": {{"{bad}": {one}}}}}}}}}'
    return texts
