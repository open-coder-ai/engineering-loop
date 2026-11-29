"""Tests for A3 phase 2, review round 1: no planted bytecode runs, and no orphan outlives its step."""
import os
import py_compile
import subprocess
import sys
import tempfile
import textwrap
import unittest

from helpers import SCRIPTS, write

sys.path.insert(0, SCRIPTS)
import project_guard_run  # noqa: E402
import project_trust  # noqa: E402


def plant(folder, name, real, planted):
    """Write name.py with the real source and a cache compiled from the planted one, same mtime and size."""
    assert len(real) == len(planted)
    path = write(folder, f"{name}.py", planted)
    os.utime(path, (1_700_000_000, 1_700_000_000))
    py_compile.compile(path, cfile=__import__("importlib.util").util.cache_from_source(path), doraise=True)
    write(folder, f"{name}.py", real)
    os.utime(path, (1_700_000_000, 1_700_000_000))


class Bytecode(unittest.TestCase):
    """H1: a .pyc planted in the plugin's __pycache__ is never run by the driver or what it starts."""

    def setUp(self):
        """Plant a cache that says PLANTED beside a module that says source, and a script that imports it."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        plant(self.folder, "mod", "print('source.')\n", "print('PLANTED')\n")
        self.script = write(self.folder, "run.py", "import mod\n")

    def ran(self, env, *flags):
        """Run the script with these interpreter flags and this environment; return what it printed."""
        done = subprocess.run([sys.executable, *flags, self.script], capture_output=True, text=True, env=env,
                              check=False, timeout=60)
        return done.stdout.strip()

    def test_the_plant_runs_without_the_drivers_settings(self):
        clean = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
        self.assertEqual(self.ran(clean), "PLANTED")

    def test_the_drivers_environment_compiles_from_the_source(self):
        clean = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
        self.assertEqual(self.ran({**clean, **project_trust.NO_CACHE}), "source.")

    def test_the_guard_scan_flags_compile_from_the_source_even_with_python_variables_ignored(self):
        self.assertEqual(self.ran(dict(os.environ), *project_guard_run.PYTHON_FLAGS), "source.")
        self.assertIn("-E", project_guard_run.PYTHON_FLAGS)

    def test_the_driver_sets_the_no_cache_environment_for_itself_and_its_children(self):
        probe = textwrap.dedent("""
            import os, runpy, sys
            sys.path.insert(0, os.path.dirname(sys.argv_path))
            sys.argv = ["project_run.py", "--help"]
            try:
                runpy.run_path(sys.argv_path, run_name="__main__")
            except SystemExit:
                pass
            print(os.environ.get("PYTHONPYCACHEPREFIX") == sys.pycache_prefix, sys.dont_write_bytecode,
                  os.environ.get("PYTHONDONTWRITEBYTECODE"))
        """).replace("sys.argv_path", repr(os.path.join(SCRIPTS, "project_run.py")))
        clean = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
        nowhere = os.path.join(SCRIPTS, "project_run.py", "no-bytecode")  # as the re-exec'd driver runs: no re-exec
        flags = ["-S", "-B", "-X", f"pycache_prefix={nowhere}", "-E", "-s"]
        done = subprocess.run([sys.executable, *flags, "-c", probe], capture_output=True, text=True, env=clean,
                              check=False, timeout=60)
        self.assertEqual(done.stdout.strip().splitlines()[-1:], ["True True 1"], done.stdout + done.stderr)


@unittest.skipUnless(sys.platform.startswith("linux"), "the orphan sweep needs Linux's child subreaper and /proc; "
                                                      "on Windows a job object ends the tree, on macOS it survives")
class ForkingOrphan(unittest.TestCase):
    """H2: a setsid grandchild that keeps forking and exiting is still ended with its step."""

    def test_a_grandchild_that_forks_and_exits_for_seconds_never_writes_its_marker(self):
        with tempfile.TemporaryDirectory() as folder:
            marker = os.path.join(folder, "marker")
            child = textwrap.dedent(f"""
                import os, sys, time
                if os.fork():
                    sys.exit(0)
                os.setsid()
                end = time.monotonic() + 3
                while time.monotonic() < end:
                    if os.fork():
                        os._exit(0)
                time.sleep(3)
                open({marker!r}, "w").write("outlived its step")
            """)
            script = textwrap.dedent(f"""
                import subprocess, sys
                sys.path.insert(0, {SCRIPTS!r})
                import project_run, project_trust
                project_trust.adopt_orphans()
                process = subprocess.Popen([sys.executable, "-c", {child!r}], start_new_session=True)
                project_run.wait_leader(process, 30)
                project_run.end_group(process, grace=False)
                print("unsettled" if project_trust.ADOPTED.get("unsettled") else "settled")
            """)
            done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=120,
                                  check=False)
            self.assertEqual(done.stdout.strip().splitlines()[-1:], ["settled"], done.stdout + done.stderr)
            subprocess.run([sys.executable, "-c", "import time; time.sleep(7)"], check=False, timeout=30)
            self.assertFalse(os.path.exists(marker), "the forking grandchild outlived the sweep")


if __name__ == "__main__":
    unittest.main()
