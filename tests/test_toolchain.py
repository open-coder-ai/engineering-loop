"""EL-TOOLCHAIN: a loop-managed venv outside the repo, first on PATH for item sessions; other languages are said not
provisioned."""
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, write

sys.path.insert(0, SCRIPTS)
import preflight
import preflight_runner
import preflight_toolchain
import project_run
import toolchain
import toolchain_venv
from test_preflight import Case

VERSION = "3.12.0 (stub)"


class Stub:
    """Stands in for preflight_base.run: records each argv, makes a venv's python, and answers pip as told."""

    def __init__(self, pip_code=0, pip_out="", version=VERSION):
        self.calls, self.pip_code, self.pip_out, self.version = [], pip_code, pip_out, version

    def __call__(self, argv, cwd, timeout=120, env=None, shell=False):
        """Answer a version probe, a venv creation or a pip install."""
        self.calls.append((list(argv), cwd, env))
        if argv[1] == "-c":
            return 0, self.version
        if argv[2] == "venv":
            path = toolchain.python_in(argv[3])
            os.makedirs(os.path.dirname(path), exist_ok=True)
            write(os.path.dirname(path), os.path.basename(path), "")
            return 0, ""
        return self.pip_code, self.pip_out

    def pips(self):
        """Return the pip install argument lists seen."""
        return [argv[5:] for argv, _, _ in self.calls if argv[2:3] == ["pip"]]


def tree(root):
    """Return every file and folder under root, as relative paths."""
    return sorted(os.path.join(base, name) for base, folders, files in os.walk(root) for name in folders + files)


class Home(unittest.TestCase):
    """A loop home and a project folder of their own."""

    def setUp(self):
        home, repo = tempfile.TemporaryDirectory(), tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.addCleanup(repo.cleanup)
        self.home, self.repo = home.name, repo.name
        patched = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": self.home})
        patched.start()
        self.addCleanup(patched.stop)
        write(self.repo, "pyproject.toml", '[project]\nname = "demo"\ndependencies = ["requests>=2"]\n'
                                           '[project.optional-dependencies]\ntest = ["pytest", "coverage"]\n')


class Venv(Home):
    """The venv is created under the loop home, reused while current, and never writes into the repo."""

    def test_a_venv_is_created_outside_the_repo_then_reused_without_installing_again(self):
        stub = Stub()
        status, line = toolchain_venv.provision(self.repo, "python3", ["pytest"], stub)
        self.assertEqual(status, "pass")
        self.assertIn("created", line)
        venv = toolchain.venv_dir(self.repo)
        self.assertTrue(venv.startswith(os.path.join(self.home, "venvs") + os.sep))
        self.assertTrue(os.path.isfile(toolchain.python_in(venv)))
        installs = stub.pips()
        self.assertEqual(installs, [["requests>=2", "pytest", "coverage"]])
        status, line = toolchain_venv.provision(self.repo, "python3", ["pytest"], stub)
        self.assertEqual(status, "pass")
        self.assertIn("reused", line)
        self.assertEqual(stub.pips(), installs)

    def test_a_changed_dependency_list_installs_again_in_the_same_venv(self):
        stub = Stub()
        toolchain_venv.provision(self.repo, "python3", ["pytest"], stub)
        write(self.repo, "requirements.txt", "flask\n")
        status, line = toolchain_venv.provision(self.repo, "python3", ["pytest"], stub)
        self.assertEqual((status, "updated" in line), ("pass", True))
        self.assertEqual(len([call for call in stub.calls if call[0][2:3] == ["venv"]]), 1)
        self.assertEqual(stub.pips()[1][:1], ["-r"])

    def test_no_dependency_file_installs_the_named_runner_alone(self):
        os.remove(os.path.join(self.repo, "pyproject.toml"))
        write(self.repo, "setup.cfg", "")
        stub = Stub()
        toolchain_venv.provision(self.repo, "python3", ["pytest"], stub)
        self.assertEqual(stub.pips(), [["pytest"]])

    def test_nothing_is_written_into_the_repo_and_pip_never_runs_there(self):
        before = tree(self.repo)
        stub = Stub()
        toolchain_venv.provision(self.repo, "python3", ["pytest"], stub)
        toolchain_venv.provision(self.repo, "python3", ["pytest"], stub)
        self.assertEqual(tree(self.repo), before)
        self.assertTrue(all(cwd != self.repo for _, cwd, _ in stub.calls))

    def test_a_network_failure_is_one_clear_line_a_fail_and_is_tried_again_next_time(self):
        stub = Stub(1, "WARNING: Retrying\nNewConnectionError: Failed to establish a new connection\n")
        status, line = toolchain_venv.provision(self.repo, "python3", ["pytest"], stub)
        self.assertEqual(status, "fail")
        self.assertNotIn("\n", line)
        self.assertIn("network could not be reached", line)
        again = Stub()
        self.assertIn("updated", toolchain_venv.provision(self.repo, "python3", ["pytest"], again)[1])
        self.assertTrue(again.pips())

    def test_a_hashed_requirements_file_passes_and_installs(self):
        """C-O-1: pip-compile --generate-hashes puts --hash on backslash-continued lines."""
        text = ("flask==3.0 \\\n    --hash=sha256:abc \\\n    --hash=sha256:def\n"
                "requests==2.31 \\\n    --hash=sha256:aaa\n")
        status, line, stub = self.refused(text)
        self.assertEqual((status, stub.pips()[0][:1]), ("pass", ["-r"]), line)

    def test_a_hashed_file_still_refuses_an_option_after_it_and_one_hidden_on_a_continuation(self):
        """C-O-1 control: joining the lines must not let an option through, and the line number stays physical."""
        text = "flask==3.0 \\\n    --hash=sha256:abc\n-e .\n"
        status, line, stub = self.refused(text)
        self.assertEqual(status, "fail")
        self.assertIn("requirements.txt:3 uses pip option -e;", line)
        status, line, stub = self.refused("flask \\\n    -e .\n")
        self.assertEqual(status, "fail")
        self.assertIn("requirements.txt:1 uses pip option -e;", line)
        self.assertEqual(stub.pips(), [])

    def test_an_edit_to_a_nested_r_file_installs_again_and_no_edit_reuses(self):
        """C-O-2: the nested file is part of the stamp."""
        write(self.repo, "requirements.txt", "-r requirements/base.txt\n")
        write(self.repo, os.path.join("requirements", "base.txt"), "flask\n")
        stub = Stub()
        toolchain_venv.provision(self.repo, "python3", ["pytest"], stub)
        self.assertIn("reused", toolchain_venv.provision(self.repo, "python3", ["pytest"], stub)[1])
        before = len(stub.pips())
        write(self.repo, os.path.join("requirements", "base.txt"), "flask\nrequests\n")
        status, line = toolchain_venv.provision(self.repo, "python3", ["pytest"], stub)
        self.assertEqual((status, "updated" in line), ("pass", True), line)
        self.assertGreater(len(stub.pips()), before)

    def venv_creations(self, stub):
        """Return the venv-create calls a stub saw."""
        return [call for call in stub.calls if call[0][2:3] == ["venv"]]

    def test_an_interpreter_change_rebuilds_the_venv_and_says_so(self):
        """C-O-3: a new interpreter version, or a new interpreter, makes a new venv; the same one keeps it."""
        toolchain_venv.provision(self.repo, "python3", ["pytest"], Stub())
        same = Stub()
        self.assertIn("reused", toolchain_venv.provision(self.repo, "python3", ["pytest"], same)[1])
        self.assertEqual(self.venv_creations(same), [])
        for interpreter, version in (("python3", "3.13.0 (stub)"), ("python3.11", VERSION)):
            stub = Stub(version=version)
            status, line = toolchain_venv.provision(self.repo, interpreter, ["pytest"], stub)
            self.assertEqual(status, "pass", line)
            self.assertEqual(len(self.venv_creations(stub)), 1, (interpreter, version))
            self.assertIn("rebuilt", line)
            self.assertTrue(stub.pips())

    def test_a_venv_with_no_stamp_is_filled_not_rebuilt(self):
        """C-O-3 control: a venv whose first install failed has no stamp, and the next run only installs."""
        toolchain_venv.provision(self.repo, "python3", ["pytest"], Stub(1, "Failed to establish a new connection"))
        again = Stub()
        status, line = toolchain_venv.provision(self.repo, "python3", ["pytest"], again)
        self.assertEqual((status, self.venv_creations(again)), ("pass", []), line)

    def test_a_package_that_is_not_found_is_not_called_a_network_failure(self):
        """C-O-4: "no matching distribution" alone is a name or version problem."""
        stub = Stub(1, "ERROR: No matching distribution found for acme-internal[test]\n")
        status, line = toolchain_venv.provision(self.repo, "python3", ["pytest"], stub)
        self.assertEqual(status, "fail")
        self.assertNotIn("network", line)
        self.assertIn("not found", line)
        self.assertIn("acme-internal[test]", line)
        stub = Stub(1, "ERROR: Could not find a version that satisfies the requirement x==99 (from versions: 1.0)\n")
        self.assertNotIn("network", toolchain_venv.provision(self.repo, "python3", ["pytest"], stub)[1])

    def test_no_network_with_no_matching_distribution_is_still_a_network_failure(self):
        """C-O-4 control: pip ends a dead-network run with "No matching distribution" after its retries."""
        out = ("WARNING: Retrying (Retry(total=4)) after connection broken by NewConnectionError\n"
               "ERROR: Could not find a version that satisfies the requirement flask (from versions: none)\n"
               "ERROR: No matching distribution found for flask\n")
        line = toolchain_venv.provision(self.repo, "python3", ["pytest"], Stub(1, out))[1]
        self.assertIn("network could not be reached", line)

    def test_a_comment_that_names_the_runner_is_not_the_runner(self):
        """C-O-11: only a requirement line that names pytest keeps it from being installed; a nested file counts."""
        os.remove(os.path.join(self.repo, "pyproject.toml"))
        stub = Stub()
        write(self.repo, "requirements.txt", "flask  # run with pytest\n# pytest too\n")
        toolchain_venv.provision(self.repo, "python3", ["pytest"], stub)
        self.assertEqual(stub.pips()[-1], ["pytest"])
        stub = Stub()
        write(self.repo, "requirements.txt", "-r requirements/base.txt\n")
        write(self.repo, os.path.join("requirements", "base.txt"), "flask\npytest>=8\n")
        toolchain_venv.provision(self.repo, "python3", ["pytest"], stub)
        self.assertEqual([args for args in stub.pips() if args == ["pytest"]], [])

    def test_an_interpreter_that_does_not_run_is_a_fail_naming_it(self):
        def broken(argv, cwd, timeout=120, env=None):
            """Fail every call."""
            return 1, "no"
        status, line = toolchain_venv.provision(self.repo, "nopython", ["pytest"], broken)
        self.assertEqual(status, "fail")
        self.assertIn("`nopython`", line)

    def refused(self, text, name="requirements.txt"):
        """Provision with `text` as a requirements file; return (status, line, the stub)."""
        write(self.repo, name, text)
        stub = Stub()
        status, line = toolchain_venv.provision(self.repo, "python3", ["pytest"], stub)
        return status, line, stub

    def test_an_editable_line_is_refused_and_named_and_nothing_is_installed(self):
        status, line, stub = self.refused("flask\n-e .\n")
        self.assertEqual(status, "fail")
        self.assertIn("not provisioned: requirements.txt:2 uses pip option -e; install it yourself or remove it", line)
        self.assertEqual((stub.pips(), [c for c in stub.calls if c[0][2:3] == ["venv"]]), ([], []))

    def test_index_find_links_trusted_host_and_constraint_options_are_refused_too(self):
        for text, option in (("--index-url https://x/simple\n", "--index-url"), ("--extra-index-url=https://x\n",
                             "--extra-index-url"), ("-f ./wheels\n", "-f"), ("--find-links x\n", "--find-links"),
                             ("--trusted-host x\n", "--trusted-host"), ("-c cons.txt\n", "-c")):
            status, line, _ = self.refused("flask\n" + text)
            self.assertEqual(status, "fail", text)
            self.assertIn(f"requirements.txt:2 uses pip option {option};", line)

    def test_an_r_line_naming_a_file_in_the_repo_is_followed_and_one_outside_is_refused(self):
        write(self.repo, "base.txt", "flask\n-e .\n")
        _, line, _ = self.refused("-r base.txt\n")
        self.assertIn("base.txt:2 uses pip option -e", line)
        write(self.repo, "base.txt", "flask\n")
        self.assertEqual(self.refused("-r base.txt\n")[0], "pass")
        self.assertIn("-r", self.refused("-r ../outside.txt\n")[1])

    def test_plain_lines_comments_and_hashes_install_as_before(self):
        status, _, stub = self.refused("flask==3.0 --hash=sha256:abc  # pinned\n# -e . is a comment\n\nrequests\n")
        self.assertEqual(status, "pass")
        self.assertEqual(stub.pips()[0][:1], ["-r"])

    def test_a_pyproject_dependency_that_is_an_option_is_refused_not_dropped(self):
        write(self.repo, "pyproject.toml", '[project]\nname = "d"\ndependencies = ["-e ."]\n')
        status, line = toolchain_venv.provision(self.repo, "python3", ["pytest"], Stub())
        self.assertEqual(status, "fail")
        self.assertIn("pyproject.toml:dependencies uses pip option -e", line)

    def test_a_local_path_line_is_refused_and_named_a_remote_url_installs(self):
        for line in (".", "..", "./pkg", "../sibling", "/abs/pkg", "C:\\code\\pkg", "file:///x/pkg", "pkg @ file:///x/pkg",
                     "~/pkg"):
            status, message, stub = self.refused("flask\n" + line + "\n")
            self.assertEqual(status, "fail", line)
            self.assertIn("requirements.txt:2 uses a local path", message)
            self.assertIn("install it yourself or remove it", message)
            self.assertEqual(stub.pips(), [], line)
        status, _, stub = self.refused("flask\ngit+https://example.org/x/pkg.git\nhttps://example.org/pkg.whl\n")
        self.assertEqual(status, "pass")
        self.assertTrue(stub.pips())

    def test_a_pyproject_local_path_dependency_is_refused(self):
        for entry in ("pkg @ file:///x/pkg", "./pkg", "../pkg"):
            write(self.repo, "pyproject.toml", f'[project]\nname = "d"\ndependencies = ["{entry}"]\n')
            status, line = toolchain_venv.provision(self.repo, "python3", ["pytest"], Stub())
            self.assertEqual(status, "fail", entry)
            self.assertIn("pyproject.toml:dependencies uses a local path", line)


class Environment(Home):
    """The item session's environment has the venv's program folder first on PATH and VIRTUAL_ENV, never an activation."""

    def make(self, windows):
        """Put a venv's interpreter where the platform keeps it; return the venv folder."""
        venv = toolchain.venv_dir(self.repo)
        write(toolchain.bin_dir(venv, windows), "python.exe" if windows else "python", "")
        return venv

    def test_the_venv_is_first_on_path_on_posix_and_virtual_env_names_it(self):
        venv = self.make(False)
        env = toolchain.overlay({"PATH": "/usr/bin"}, self.repo, windows=False)
        self.assertEqual(env, {"PATH": os.path.join(venv, "bin") + ":/usr/bin", "VIRTUAL_ENV": venv})

    def test_windows_uses_scripts_and_a_semicolon_and_keeps_the_names_case(self):
        venv = self.make(True)
        env = toolchain.overlay({"Path": "C:\\Windows"}, self.repo, windows=True)
        self.assertEqual(env, {"Path": os.path.join(venv, "Scripts") + ";C:\\Windows", "VIRTUAL_ENV": venv})
        self.assertEqual(toolchain.python_in(venv, True), os.path.join(venv, "Scripts", "python.exe"))
        self.assertEqual(toolchain.python_in(venv, False), os.path.join(venv, "bin", "python"))

    def test_a_posix_venv_is_not_seen_by_a_windows_lookup_and_no_venv_adds_nothing(self):
        self.make(False)
        self.assertEqual(toolchain.overlay({"PATH": "x"}, self.repo, windows=True), {})
        self.assertEqual(toolchain.overlay({"PATH": "x"}, tempfile.gettempdir() + "-none"), {})
        self.assertEqual(toolchain.overlay({"PATH": "x"}, None), {})

    def test_the_item_session_launch_has_the_venv_first_and_drops_the_drivers_own_virtual_env(self):
        venv = self.make(os.name == "nt")
        ctx = {"cfg": {}, "agent": "claude", "agent_command": None, "specs": "s", "commands": [],
               "production": self.repo}
        with mock.patch.dict(os.environ, {"PATH": "/usr/bin", "VIRTUAL_ENV": "/driver/venv"}), \
                mock.patch.object(project_run, "session_names", return_value={}):
            env = project_run.launch_environment(ctx, None)
        self.assertEqual(env["VIRTUAL_ENV"], venv)
        self.assertEqual(env["PATH"].split(os.pathsep)[0], toolchain.bin_dir(venv))
        self.assertFalse([name for name in env if name.upper() == "PYTHONHOME"])

    def test_no_session_variable_needs_the_allow_list_changed_and_nothing_activates_a_script(self):
        names = project_run.read_json(project_run.SESSION_ENV)["names"]
        self.assertIn("PATH", names)
        with open(os.path.join(SCRIPTS, "toolchain.py"), encoding="utf-8") as handle:
            self.assertNotIn("Activate", handle.read())


class Others(Home):
    """A language the loop does not provision gets one line saying so, what is missing and the no-admin fix."""

    def project(self, name):
        """Return a project folder holding the one marker file `name`."""
        folder = tempfile.mkdtemp(dir=self.home)
        write(folder, name, "")
        return folder

    def test_each_language_is_detected_by_its_markers(self):
        for marker, language in (("pom.xml", "java"), ("gradlew", "java"), ("package.json", "node"),
                                 ("go.mod", "go"), ("app.csproj", "dotnet"), ("pyproject.toml", "python")):
            self.assertEqual(toolchain.detect(self.project(marker)), [language], marker)

    def test_a_java_project_gets_a_not_provisioned_line_and_no_venv(self):
        folder = self.project("pom.xml")
        with mock.patch.object(toolchain.shutil, "which", return_value=None), \
                mock.patch.dict(os.environ, {"JAVA_HOME": ""}):
            status, line = preflight_toolchain.prepare({"root": folder, "timeout": 30}, ["mvn test"])
        self.assertEqual(status, "skipped")
        self.assertNotIn("\n", line)
        for part in ("java: not provisioned", "`java` is not on PATH", "JAVA_HOME is not set", "mvnw or gradlew",
                     "no-admin fix: install a user-owned JDK"):
            self.assertIn(part, line)
        self.assertFalse(os.path.exists(os.path.join(self.home, "venvs")))

    def test_node_go_and_dotnet_say_not_provisioned_with_their_own_fix(self):
        for marker, fix in (("package.json", "npm ci"), ("go.mod", "module cache"), ("a.sln", "user-level script")):
            folder = self.project(marker)
            with mock.patch.object(toolchain.shutil, "which", return_value=None):
                line = preflight_toolchain.prepare({"root": folder}, [])[1]
            self.assertIn("not provisioned", line)
            self.assertIn(fix, line)

    def test_a_tool_that_is_present_is_still_not_provisioned_by_the_loop(self):
        folder = self.project("go.mod")
        with mock.patch.object(toolchain.shutil, "which", return_value="/u/go"):
            line = preflight_toolchain.prepare({"root": folder}, [])[1]
        self.assertIn("present, but the loop does not install or check it", line)


class Preflight(Case):
    """Check 6 makes the venv first and probes the runner inside it."""

    def test_the_runner_probe_runs_with_the_venv_first_on_path_and_the_line_says_the_venv(self):
        seen = []

        def fake(argv, cwd, timeout=120, env=None, shell=False):
            """Record the environment and report an import that works."""
            seen.append((argv, env))
            return 0, ""
        venv = toolchain.venv_dir(self.repo)
        write(toolchain.bin_dir(venv), "python.exe" if os.name == "nt" else "python", "")
        self.set_preflight(**{"Unit tests": "`python3 -m pytest -q` (after the skeleton item)"})
        with mock.patch.object(preflight_toolchain.toolchain_venv, "provision",
                               return_value=("pass", "python venv reused at V (still current)")), \
                mock.patch.object(preflight_runner, "run", fake):
            status, message = self.status(preflight.check_commands)
        self.assertEqual(status, "skipped")
        self.assertIn("python venv reused", message)
        self.assertEqual(seen[0][1]["PATH"].split(os.pathsep)[0], toolchain.bin_dir(venv))
        self.assertEqual(seen[0][1]["VIRTUAL_ENV"], venv)

    def test_a_venv_that_cannot_be_provisioned_fails_check_6_with_its_one_line(self):
        self.set_preflight(**{"Unit tests": "`python3 -m pytest -q` (after the skeleton item)"})
        line = "python venv not provisioned: pip install failed (the network could not be reached: x); retry"
        with mock.patch.object(preflight_toolchain.toolchain_venv, "provision", return_value=("fail", line)):
            status, message = self.status(preflight.check_commands)
        self.assertEqual((status, message), ("fail", line))


if __name__ == "__main__":
    unittest.main()
