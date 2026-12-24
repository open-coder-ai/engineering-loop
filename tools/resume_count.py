"""Count what the driver's `resume` starts and waits for, in the test that publishes a refused first push.

python3 tools/resume_count.py [--profile] [--out FILE]
The plugin is copied to a temporary folder and a counting module named subprocess is put beside its scripts, so each
of its Python processes loads it (they run with -S -E, which leaves no other way in). Nothing in the checkout changes.
--profile also times what each process does itself (compiling, reading, waiting), and slows it.
"""
import collections
import glob
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEST = "test_project_driver_recover.Publication.test_a_refused_first_push_leaves_a_status_and_resume_publishes_the_branch"

HOOK = r'''"""The standard subprocess module, with every process it starts written down."""
import atexit, hashlib, importlib.util, os, sys, sysconfig, time
_BORN = time.time()
_OUT, _PROFILE = %(out)r, %(profile)r
_spec = importlib.util.spec_from_file_location("subprocess", os.path.join(sysconfig.get_paths()["stdlib"],
                                                                         "subprocess.py"))
exec(_spec.loader.get_code("subprocess"), globals())
_STARTED, _SLEPT = [], [0, 0.0]
_real_sleep = time.sleep


def _sleep(seconds):
    began = time.time()
    _real_sleep(seconds)
    _SLEPT[0] += 1
    _SLEPT[1] += time.time() - began


time.sleep = _sleep


class Popen(Popen):
    def __init__(self, args, *rest, **options):
        words = [str(args)] if isinstance(args, (str, bytes)) else [os.fsdecode(word) for word in args]
        self._row = {"argv": words, "cwd": str(options.get("cwd") or ""), "t0": time.time()}
        super().__init__(args, *rest, **options)
        self._row.update(spawn=time.time() - self._row["t0"], pid=self.pid)
        _STARTED.append(self._row)

    def _ended(self):
        if self.returncode is not None:
            self._row.setdefault("t1", time.time())
            self._row.setdefault("code", self.returncode)

    def wait(self, timeout=None):
        found = super().wait(timeout)
        self._ended()
        return found

    def poll(self):
        found = super().poll()
        self._ended()
        return found

    def communicate(self, input=None, timeout=None):
        out, err = super().communicate(input, timeout)
        self._ended()
        self._row["said"] = hashlib.sha256(repr((self.returncode, out, err)).encode()).hexdigest()[:16]
        return out, err


def _write():
    import json
    found = {"pid": os.getpid(), "ppid": os.getppid(), "argv": sys.argv, "born": _BORN, "died": time.time(),
             "started": _STARTED, "slept": _SLEPT, "spent": {}, "top": [], "cum": [], "cpu": time.process_time()}
    if _PROFILE:
        _profiler.disable()
        import pstats
        for (path, _, name), (_, calls, own, _, _) in pstats.Stats(_profiler).stats.items():
            what = name
            if "compile" in name:
                kind = "compiling"
            elif "sleep" in name:
                kind = "sleeping"
            elif any(part in what for part in ("waitpid", "WaitFor", "poll", "select", "acquire", "flock", "locking")):
                kind = "waiting"
            elif any(part in what for part in ("fork_exec", "CreateProcess", "posix_spawn")):
                kind = "starting"
            elif any(part in what for part in ("read", "open", "stat", "scandir", "listdir", "close")):
                kind = "files"
            else:
                kind = "python"
            row = found["spent"].setdefault(kind, [0, 0.0])
            row[0] += calls
            row[1] += own
            found["top"].append([os.path.basename(path) + ":" + name, calls, own])
        plugin = os.path.dirname(__file__)
        found["cum"] = sorted(([os.path.basename(path) + ":" + name, calls, total] for (path, _, name),
                               (_, calls, _, total, _) in pstats.Stats(_profiler).stats.items()
                               if path.startswith(plugin)), key=lambda item: -item[2])[:70]
        found["top"] = sorted(found["top"], key=lambda item: -item[2])[:60]
    with open(os.path.join(_OUT, "%%d-%%d.json" %% (os.getpid(), int(_BORN * 1000000))), "w") as handle:
        json.dump(found, handle)


atexit.register(_write)
if _PROFILE:
    import cProfile
    _profiler = cProfile.Profile()
    _profiler.enable()
'''


def git_words(argv):
    """Return a git command's subcommand and what follows it, without the options before it."""
    words = iter(argv[1:])
    for word in words:
        if word in ("-C", "-c"):
            next(words, None)
        elif not word.startswith("-"):
            return [word, *words]
    return ["(none)"]


def kind_of(argv):
    """Name what a command is: git and its subcommand, a plugin script, or the program."""
    name = os.path.basename(argv[0]).lower().removesuffix(".exe")
    if name == "git":
        return "git " + git_words(argv)[0]
    if name.startswith(("python", "py")):
        script = next((os.path.basename(word) for word in argv[1:] if word.endswith(".py")), "-c")
        return "python " + script
    return name


def began(row, record, ended):
    """Say whether a record is the process this row started: its id, and born while it ran (Windows reuses ids)."""
    return row.get("pid") == record["pid"] and row["t0"] - 0.05 <= record["born"] <= row.get("t1", ended) + 0.05


def tree(records, top):
    """Return the records of top and of every process it started, directly or not."""
    found, todo = [], [top]
    while todo:
        one = todo.pop()
        found.append(one)
        for row in one["started"]:
            todo += [child for child in records if child not in found and began(row, child, one["died"])]
    return found


def summary(records):
    """Return the figures of one command's process tree."""
    top = min(records, key=lambda one: one["born"])
    total = top["died"] - top["born"]
    kinds, asked, starts, boot = {}, collections.Counter(), 0.0, [0, 0.0]
    for one in records:
        for row in one["started"]:
            lasted = row.get("t1", one["died"]) - row["t0"]
            kind = kind_of(row["argv"])
            entry = kinds.setdefault(kind, [0, 0.0])
            entry[0] += 1
            entry[1] += lasted
            starts += row["spawn"]
            child = next((each for each in records if began(row, each, one["died"])), None)
            if child:
                boot = [boot[0] + 1, boot[1] + max(0.0, child["born"] - row["t0"])]
            if kind.startswith("git "):
                asked[(" ".join(git_words(row["argv"])), row["argv"][1:3] == ["-C", ""] or str(row["argv"][1:3]),
                       row["cwd"], row.get("said"))] += 1
    own = {}
    for one in records:
        children = sum(row.get("t1", one["died"]) - row["t0"] for row in one["started"])
        entry = own.setdefault(kind_of([sys.executable, *one["argv"]]), [0, 0.0])
        entry[0] += 1
        entry[1] += max(0.0, one["died"] - one["born"] - children)
    spent = {}
    for one in records:
        for kind, (calls, seconds) in one["spent"].items():
            row = spent.setdefault(kind, [0, 0.0])
            row[0] += calls
            row[1] += seconds
    drivers = [one for one in records if one["argv"][0].endswith("project_run.py") and one["cum"]]
    inner = max(drivers, key=lambda one: len(one["started"])) if drivers else None
    if inner:
        lasted = inner["died"] - inner["born"]
        children = sum(row.get("t1", inner["died"]) - row["t0"] for row in inner["started"])
        print(f"driver process: {lasted:.1f} s wall, {inner['cpu']:.1f} s CPU, {children:.1f} s in its "
              f"{len(inner['started'])} children, {lasted - children:.1f} s of its own")
        print("driver process, functions by own time:")
        for name, calls, seconds in inner["top"][:45]:
            print(f"     {seconds:8.2f} s {calls:7d}  {name}")
    inclusive = sorted(inner["cum"],
                       key=lambda item: -item[2]) if inner else []
    functions = {}
    for one in records:
        table = functions.setdefault(kind_of([sys.executable, *one["argv"]]), {})
        for name, calls, seconds in one["top"]:
            row = table.setdefault(name, [0, 0.0])
            row[0] += calls
            row[1] += seconds
    git = [sum(v[0] for k, v in kinds.items() if k.startswith("git ")),
           sum(v[1] for k, v in kinds.items() if k.startswith("git "))]
    again = sum(count - 1 for count in asked.values())
    return {"seconds": total, "git": git, "processes": sum(v[0] for v in kinds.values()), "kinds": kinds,
            "own": own, "python_boot": boot, "spawn_seconds": starts, "spent": spent,
            "slept": [sum(one["slept"][0] for one in records), sum(one["slept"][1] for one in records)],
            "git_asked_again_same_answer": again, "functions": functions, "inclusive": inclusive,
            "most_repeated": [[count, key[0][:150]] for key, count in asked.most_common(12) if count > 1]}


def show(name, found):
    """Print one command's figures."""
    print(f"== {name}: {found['seconds']:.1f} s, {found['processes']} processes started")
    print(f"   git: {found['git'][0]} calls, {found['git'][1]:.1f} s; "
          f"{found['git_asked_again_same_answer']} asked again with the same answer")
    print(f"   Python starts before its first import of subprocess: {found['python_boot'][0]}, "
          f"{found['python_boot'][1]:.1f} s; inside Popen: {found['spawn_seconds']:.1f} s; "
          f"sleeps: {found['slept'][0]}, {found['slept'][1]:.1f} s")
    for title, table in (("started (seconds include their children)", found["kinds"]),
                         ("Python processes, own seconds", found["own"]), ("profiled own time", found["spent"])):
        if table:
            print(f"   {title}:")
        for kind, (count, seconds) in sorted(table.items(), key=lambda item: -item[1][1])[:30]:
            print(f"     {seconds:8.2f} s {count:7d}  {kind}")
    for process, table in found["functions"].items():
        rows = sorted(table.items(), key=lambda item: -item[1][1])[:14]
        if rows and sum(row[1] for _, row in rows) > 0.5:
            print(f"   {process}, functions by own time:")
            for name, (count, seconds) in rows:
                print(f"     {seconds:8.2f} s {count:7d}  {name}")
    if found["inclusive"]:
        print("   driver, plugin functions by inclusive time:")
    for name, count, seconds in found["inclusive"][:70]:
        print(f"     {seconds:8.2f} s {count:7d}  {name}")
    for count, words in found["most_repeated"]:
        print(f"     {count:3d} x git {words}")


def bare_starts(scripts, times=5):
    """Print the median seconds of starting git, Python, and Python with the modules one guard scan loads."""
    flags = [sys.executable, "-S", "-B", "-X", "pycache_prefix=" + os.path.join(__file__, "none"), "-E", "-s", "-c"]
    scan = f"import sys; sys.path.insert(0, {scripts!r}); import guard_scan"
    for name, command in (("git --version", ["git", "--version"]), ("python, nothing", [*flags, "pass"]),
                          ("python, guard_scan imported", [*flags, scan])):
        took = []
        for _ in range(times):
            began = time.monotonic()
            subprocess.run(command, check=True, capture_output=True)
            took.append(time.monotonic() - began)
        print(f"bare start, median of {times}: {name}: {statistics.median(took):.3f} s")


def main(argv):
    """Run the test with the counter on and print the figures of each driver command; 0 if the test passed."""
    profile = "--profile" in argv
    with tempfile.TemporaryDirectory() as folder:
        out = os.path.join(folder, "out")
        plugin = os.path.join(folder, "plugin")
        os.makedirs(out)
        shutil.copytree(os.path.join(ROOT, "plugins", "engineering-loop"), plugin,
                        ignore=shutil.ignore_patterns("__pycache__"))
        scripts = os.path.join(plugin, "scripts")
        with open(os.path.join(scripts, "subprocess.py"), "w", encoding="utf-8") as handle:
            handle.write(HOOK % {"out": out, "profile": profile})
        bare_starts(scripts)
        sys.path.insert(0, os.path.join(ROOT, "tests"))
        import helpers
        helpers.SCRIPTS = scripts
        suite = unittest.TestLoader().loadTestsFromName(TEST)
        passed = unittest.TextTestRunner().run(suite).wasSuccessful()
        records = []
        for path in glob.glob(os.path.join(out, "*.json")):
            with open(path, encoding="utf-8") as handle:
                records.append(json.load(handle))
        everything = {}
        tops = sorted((one for one in records if one["argv"][0].endswith("project_run.py")
                       and not any(began(row, one, each["died"]) for each in records for row in each["started"])),
                      key=lambda one: one["born"])
        for number, top in enumerate(tops):
            name = f"{number + 1}-{top['argv'][1]}"
            everything[name] = summary(tree(records, top))
            show(name, everything[name])
    if "--out" in argv:
        with open(argv[argv.index("--out") + 1], "w", encoding="utf-8") as handle:
            json.dump(everything, handle)
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
