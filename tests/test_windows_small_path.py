"""The small path's Windows faults, each proven on Linux by what stands in for Windows: a cp1252 console, a removal
that is refused while another process reads the file, os.name read as `nt`, a path with a space. Only a native run can
settle how Windows itself answers."""
import contextlib
import io
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, write
from test_state_integrity import StateGateBase

sys.path.insert(0, SCRIPTS)
import close_review  # noqa: E402
import gate_base_git  # noqa: E402
import gate_hooks  # noqa: E402
import gate_hooks_lock  # noqa: E402
import interpreter  # noqa: E402
import loop_gate  # noqa: E402
import loop_gate_hookio  # noqa: E402
import loop_paths  # noqa: E402
import loop_paths_wincalls  # noqa: E402
import onboard_doctor  # noqa: E402
import onboard_project  # noqa: E402
import preflight_agent  # noqa: E402
import quick_record  # noqa: E402
import run_log_refusals  # noqa: E402

TEXT = 'findings: 0 blocking, 0 non-blocking\nHe said ”done” — ❌ not yet'
PY = ["py", "-3"]


def bytes_run(script, args, data, env):
    """Run a plugin script with these bytes on stdin; return (exit code, stdout bytes, stderr text)."""
    done = subprocess.run([sys.executable, os.path.join(SCRIPTS, script), *args], input=data, capture_output=True,
                          env={**os.environ, **env}, check=False)
    return done.returncode, done.stdout, done.stderr.decode("utf-8", "replace")

PYTHON3 = "python3.exe" if os.name == "nt" else "python3"  # Windows finds a program only with its suffix


class Console(unittest.TestCase):
    """F3: the console code page decides neither what is read nor whether a line can be printed."""

    def test_a_reply_with_a_curly_quote_and_a_cross_mark_is_saved_byte_for_byte_under_cp1252(self):
        with tempfile.TemporaryDirectory() as folder:
            spec = os.path.join(folder, "001-export")
            write(spec, "spec.md", "# Spec\n")
            write(folder, "engineering-loop.md", "- Budget per run: [none] agent runs · [none] tokens\n")
            write(os.path.dirname(quick_record.critic.review_path(spec)),
                  os.path.basename(quick_record.critic.review_path(spec)), "{}")
            line = f"RUN-LOG: spec={spec.replace(os.sep, '/')} stage=build agent=reviewer-agent task=T01"
            event = {"hook_event_name": "PostToolUse", "tool_name": "Agent", "tool_response": TEXT,
                     "tool_input": {"prompt": line, "model": "sonnet"}}
            data = json.dumps(event, ensure_ascii=False).encode("utf-8")
            code, _out, err = bytes_run("run_log_hook.py", ["post"], data, {"PYTHONIOENCODING": "cp1252"})
            self.assertEqual(code, 0, err)
            with open(os.path.join(spec, ".run", "reply-reviewer-agent.md"), "rb") as handle:
                self.assertEqual(handle.read().replace(b"\r\n", b"\n"), (TEXT + "\n").encode("utf-8"))

    def test_the_kept_log_line_prints_for_a_folder_the_code_page_cannot_write(self):
        with tempfile.TemporaryDirectory() as folder:
            spec = os.path.join(folder, "001-❌")
            write(spec, ".run/run-log.jsonl", '{"kind": "stage", "stage": "spec", "time": "2026-01-01T00:00:00Z"}\n')
            code, out, err = bytes_run("keep_run_log.py", [spec], b"", {"PYTHONIOENCODING": "cp1252"})
            self.assertEqual(code, 0, err)
            self.assertIn("001-❌", out.decode("utf-8"))

    def test_the_author_check_prints_a_refusal_the_code_page_cannot_write(self):
        code, out, err = bytes_run("check_author.py", ["o/r", "❌"], b"", {"PYTHONIOENCODING": "cp1252:strict"})
        self.assertEqual(code, 1, err)
        self.assertNotIn("Traceback", err)


class Lock(StateGateBase):
    """F4: a removal refused while a waiter reads the lock is tried again, and a holder that is gone is passed."""

    def lock(self):
        return os.path.join(self.env["ENGINEERING_LOOP_HOME"], "hook-seen.json.lock")

    def calls(self):
        with open(os.path.join(self.env["ENGINEERING_LOOP_HOME"], "hook-seen.json"), encoding="utf-8") as handle:
            return json.load(handle)["repos"][loop_paths.production_root(self.repo)]["calls"]

    def test_a_removal_refused_twice_still_leaves_no_lock_and_the_next_call_counts(self):
        real, refused = os.remove, []

        def remove(path, *args, **kwargs):
            if str(path).endswith("hook-seen.json.lock") and len(refused) < 2:
                refused.append(path)
                raise PermissionError(13, "in use by another process", path)
            return real(path, *args, **kwargs)

        with mock.patch.dict(os.environ, self.env), mock.patch.object(gate_hooks.os, "remove", remove):
            gate_hooks.mark_hook_seen(self.repo)
            self.assertFalse(os.path.exists(self.lock()))
            gate_hooks.mark_hook_seen(self.repo)
        self.assertEqual((len(refused), self.calls()), (2, 2))

    def test_on_windows_a_holder_that_is_gone_is_seen_as_gone_and_a_running_one_is_not(self):
        with mock.patch("loop_paths_wincalls.alive_windows", lambda pid: pid == 4321), \
                mock.patch.object(gate_hooks_lock.os, "name", "nt"):
            found = [gate_hooks_lock.holder_gone(holder) for holder in ("99999:a", "4321:a", "someone", "0:a",
                                                                          "99999999999999:a")]
        self.assertEqual(found, [True, False, False, False, False])

    def test_a_gone_holders_lock_that_cannot_be_moved_is_given_up_on_and_never_spun_on(self):
        write(self.env["ENGINEERING_LOOP_HOME"], "hook-seen.json.lock", "99999999:x")
        clock = [0.0]

        def tick():
            clock[0] += 1
            self.assertLess(clock[0], 100, "the wait loop spins without reading the clock")
            return clock[0]

        looks = [0]

        def gone(holder):
            looks[0] += 1
            self.assertLess(looks[0], 100, "the wait loop spins without reading the clock")
            return True

        with mock.patch.dict(os.environ, self.env), mock.patch.object(gate_hooks.time, "monotonic", tick), \
                mock.patch.object(gate_hooks, "holder_gone", gone), \
                mock.patch.object(gate_hooks_lock.os, "rename", side_effect=PermissionError(13, "in use")), \
                mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            gate_hooks.mark_hook_seen(self.repo)
        self.assertIn("hook call not counted", err.getvalue())


class Lookup(unittest.TestCase):
    """The python a message names is looked for in PATH's absolute folders only: Windows' own search, and
    shutil.which there, look into the current folder first, and the gate's hook runs in the person's project."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project, self.tools = (os.path.join(os.path.realpath(temp.name), name) for name in ("project", "tools"))
        for folder in (self.project, self.tools):
            os.makedirs(folder)
        previous = os.getcwd()
        os.chdir(self.project)
        self.addCleanup(os.chdir, previous)

    def plant(self, folder, *names):
        for name in names:
            write(folder, name, "#!/bin/sh\nexit 0\n")
            os.chmod(os.path.join(folder, name), 0o700)

    def started(self, path, windows=False):
        """Return the programs runs() started for python3 with this PATH."""
        env = {"PATH": path, "PATHEXT": ".exe;.bat;.cmd"}
        with mock.patch.dict(os.environ, env), mock.patch.object(interpreter.subprocess, "run") as run, \
                mock.patch.object(interpreter.os, "name", "nt" if windows else os.name):
            run.return_value.returncode = 0
            interpreter.runs(("python3",))
        return [call.args[0][0] for call in run.call_args_list]

    def paths(self):
        return ["", ".", "bin", self.project, os.pathsep.join(["", ".", "bin"])]

    def test_a_python_planted_in_the_working_folder_is_not_started(self):
        for folder in (self.project, os.path.join(self.project, "bin")):
            self.plant(folder, "python3")
        for path in self.paths():
            self.assertEqual(self.started(path), [], repr(path))

    def test_on_windows_no_planted_exe_bat_or_cmd_is_started(self):
        for name in ("python3.exe", "python3.bat", "python3.cmd"):
            for folder in (self.project, os.path.join(self.project, "bin")):
                self.plant(folder, name)
            for path in self.paths():
                self.assertEqual(self.started(path, windows=True), [], f"{name} {path!r}")
            self.plant(self.tools, name)
            found = self.started(os.pathsep.join([".", self.tools]), windows=True)
            self.assertEqual(found, [os.path.join(self.tools, name)])
            os.remove(os.path.join(self.tools, name))

    def test_the_one_found_is_started_by_its_full_path_and_named_by_its_word(self):
        self.plant(self.project, PYTHON3)
        self.plant(self.tools, PYTHON3)
        path = os.pathsep.join([".", self.tools])
        self.assertEqual(self.started(path), [os.path.join(self.tools, PYTHON3)])
        # Windows cannot execute the planted text file, so there the run of the one found is stood in for
        runs = mock.patch.object(interpreter.subprocess, "run", return_value=mock.Mock(returncode=0)) \
            if os.name == "nt" else contextlib.nullcontext()
        with mock.patch.dict(os.environ, {"PATH": path}), runs:
            self.assertEqual(interpreter.command(), "python3")

    def test_the_python_already_running_is_not_started_again(self):
        os.symlink(sys.executable, os.path.join(self.tools, PYTHON3))
        self.assertEqual(self.started(self.tools), [])
        with mock.patch.dict(os.environ, {"PATH": self.tools}), \
                mock.patch.object(interpreter.subprocess, "run", side_effect=AssertionError("started")):
            self.assertTrue(interpreter.runs(("python3",)))


class Holder(unittest.TestCase):
    """The process check behind the lock: kept in a default install, and gone only when Windows says so."""

    def asked(self, handle, error=0):
        """Return alive_windows' answer for a kernel that gives this handle and this last error."""
        kernel = mock.Mock()
        kernel.OpenProcess.return_value = handle
        kernel.GetExitCodeProcess.return_value = 0  # a handle whose exit code cannot be read
        with mock.patch("ctypes.WinDLL", create=True, return_value=kernel) as loaded, \
                mock.patch("ctypes.get_last_error", create=True, return_value=error):
            found = loop_paths_wincalls.alive_windows(4321)
        loaded.assert_called_once_with("kernel32", use_last_error=True)
        return found

    def test_only_an_invalid_parameter_says_there_is_no_such_process(self):
        self.assertEqual([self.asked(None, error) for error in (5, 87, 1008)], [True, False, True])
        self.assertTrue(self.asked(77))

    def test_the_lock_modules_import_no_file_a_default_install_may_leave_out(self):
        listed = os.path.join(os.path.dirname(os.path.abspath(__file__)), "project_addon_files.json")
        with open(listed, encoding="utf-8") as handle:
            left_out = json.load(handle)["files"]
        self.assertIn("scripts/project_run_job.py", left_out)
        stems = {os.path.splitext(os.path.basename(name))[0] for name in left_out if name.endswith(".py")}
        for module in ("loop_paths_lock", "gate_hooks_lock", "loop_paths_wincalls"):
            with open(os.path.join(SCRIPTS, module + ".py"), encoding="utf-8") as handle:
                lines = re.findall(r"^\s*(?:from\s+(\w+)\s+import|import\s+([\w ,]+))", handle.read(), re.MULTILINE)
            imported = {name.split()[0] for line in lines for part in line for name in part.split(",") if name.strip()}
            self.assertEqual(sorted(imported & stems), [], module)


class Printed(StateGateBase):
    """F8: a command printed for a person runs with the python that starts here, whatever the paths hold."""

    def setUp(self):
        super().setUp()
        found = mock.patch.object(interpreter, "words", lambda: list(PY))
        found.start()
        self.addCleanup(found.stop)
        self.spaced = tempfile.TemporaryDirectory(prefix="First Last ")
        self.addCleanup(self.spaced.cleanup)

    def split(self, text, start):
        """Return the words of the command in text that begins with `start`, up to the next backquote or line end."""
        self.assertIn(start, text)
        return shlex.split(text[text.index(start):].split("`")[0].split("\n")[0])

    def forward(self, path):
        """Return a path as a printed command writes it on this system."""
        return path.replace("\\", "/")

    def script(self, name):
        return os.path.join(SCRIPTS, name).replace("\\", "/")

    def test_the_link_command_of_a_repo_with_no_specs(self):
        root = os.path.join(self.spaced.name, "repo")
        with mock.patch.object(loop_paths, "resolve", side_effect=loop_paths.NoSpecs("no specs repo is set; run: x")), \
                mock.patch.object(loop_paths, "production_root", return_value=root):
            with self.assertRaises(gate_base_git.CannotCheck) as raised:
                gate_base_git.specs_paths(root)
        words = self.split(str(raised.exception), "py -3 ")
        self.assertEqual(words[:7], [*PY, self.script("loop_paths.py"), "set", "--repo", self.forward(root),
                                     "--specs"])

    def test_the_stale_hooks_command_of_git_hooks_status(self):
        repo = os.path.join(self.spaced.name, "repo")
        hooks = os.path.join(repo, ".git", "hooks")
        for name in loop_gate.HOOK_CHECKS:
            gate = shlex.quote(os.path.abspath(loop_gate.__file__))
            write(hooks, name, f"#!/bin/sh\n{loop_gate.HOOK_MARK}\n"
                  f"# engineering-loop git hook version: 0\nGATE={gate}\n")
            os.chmod(os.path.join(hooks, name), 0o700)
        subprocess.run(["git", "init", "-q", repo], check=True)
        with mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            loop_gate.git_hooks(mock.Mock(repo=repo, action="status"))
        words = self.split(out.getvalue(), "py -3 ")
        self.assertEqual(words[:6], [*PY, self.script("loop_gate.py"), "git-hooks", "install", "--repo"])
        self.assertEqual(words[6], repo.replace("\\", "/"))

    def test_the_git_commands_left_after_a_push_failed(self):
        root = os.path.join(self.spaced.name, "repo")
        plan = {"project_created": "o/demo", "root": root, "project_form": "https"}
        with mock.patch.object(onboard_project.loop_paths, "git", return_value="abc"), \
                mock.patch.object(onboard_project.loop_paths, "run_git", return_value=(1, "", "denied")):
            with self.assertRaises(onboard_project.remote.RemoteKept) as raised:
                onboard_project.push(plan)
        text = str(raised.exception)
        word = self.forward(root)
        self.assertEqual(self.split(text, "git -C ")[:4], ["git", "-C", word, "remote"])
        self.assertEqual(shlex.split(text.split("; then `")[1].split("`")[0]),
                         ["git", "-C", word, "push", "-u", "origin", "HEAD"])

    def test_the_first_commit_commands(self):
        root = os.path.join(self.spaced.name, "repo")
        plan = {"project_created": "o/demo", "root": root}
        with mock.patch.object(onboard_project.loop_paths, "git", return_value=""), \
                mock.patch.object(onboard_project.loop_paths, "run_git", return_value=(1, "", "denied")):
            with self.assertRaises(onboard_project.remote.RemoteKept) as raised:
                onboard_project.push(plan)
        found = [shlex.split(part) for part in str(raised.exception).split("`")[1::2]]
        self.assertEqual([words[:4] for words in found],
                         [["git", "-C", self.forward(root), verb] for verb in ("add", "commit", "push")])

    def test_the_accept_finding_and_repair_commands(self):
        spec = os.path.join(self.spaced.name, "001-x")
        with mock.patch.object(close_review, "open_rows", return_value=([("F1", "row")], "")), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            close_review.check(mock.Mock(spec_dir=spec, head="h"))
        words = self.split(out.getvalue(), "py -3 ")
        self.assertEqual(words[:4], [*PY, self.script("close_review.py"), "accept-finding"])
        with mock.patch.object(run_log_refusals, "quiet", return_value=(2, [])):
            said = run_log_refusals.log_refusal(mock.Mock(spec_dir=spec))
        self.assertEqual(self.split(said, "py -3 "),
                         [*PY, self.script("collect_run_summary.py"), "repair", spec.replace("\\", "/")])

    def test_a_refusal_nobody_prints_starts_no_interpreter_probe(self):
        plain = os.path.join(self.spaced.name, "plain")
        os.makedirs(plain)
        with mock.patch.dict(os.environ, self.env), \
                mock.patch.object(interpreter, "words", side_effect=AssertionError("probed")):
            with self.assertRaises(loop_paths.NotSet):
                loop_paths.locate(plain)

    def test_the_messages_that_name_a_loop_paths_step(self):
        real = os.path.realpath(os.path.join(self.spaced.name, "plain"))
        with mock.patch.dict(os.environ, self.env), self.assertRaises(loop_paths.CannotCheck) as raised:
            loop_paths.folder_state(real)
        self.assertEqual(self.split(str(raised.exception), "py -3 "),
                         [*PY, self.script("loop_paths.py"), "set", "--folder", real.replace("\\", "/")])

    def test_on_windows_a_path_is_written_so_that_cmd_powershell_and_git_bash_read_it(self):
        self.assertEqual(interpreter.path_word("C:\\Users\\First Last\\x.py", windows=True),
                         '"C:/Users/First Last/x.py"')
        self.assertEqual(interpreter.path_word("C:\\Users\\ann\\x.py", windows=True), "C:/Users/ann/x.py")
        self.assertEqual(interpreter.path_word("C:\\a$b\\x.py", windows=True), "'C:/a$b/x.py'")
        self.assertEqual(interpreter.path_word("/a b/x.py", windows=False), "'/a b/x.py'")


class Shell(unittest.TestCase):
    """F9: setup names a missing POSIX shell, and every text says which tool runs the commands."""

    def found(self, root, *names):
        for name in names:
            write(root, name, "")
        return lambda word: os.path.join(root, "cmd", "git.exe") if word == "git" else None

    def test_on_windows_with_no_shell_doctor_prints_one_fix_line_that_says_how_to_get_it(self):
        with mock.patch.object(onboard_doctor.shutil, "which", return_value=None), \
                mock.patch.dict(os.environ, {"CLAUDE_CODE_GIT_BASH_PATH": ""}):
            line = onboard_doctor.shell(windows=True)[0]
        self.assertEqual((line["name"], line["state"]), ("shell", "fix"))
        self.assertIn("Git for Windows", line["text"])
        self.assertNotIn("\n", line["text"])

    def test_the_shell_beside_git_and_a_named_one_pass(self):
        with tempfile.TemporaryDirectory() as root:
            which = self.found(root, "cmd/git.exe", "bin/bash.exe")
            with mock.patch.object(onboard_doctor.shutil, "which", which), \
                    mock.patch.dict(os.environ, {"CLAUDE_CODE_GIT_BASH_PATH": ""}):
                self.assertEqual(onboard_doctor.shell(windows=True)[0]["state"], "pass")
            with mock.patch.object(onboard_doctor.shutil, "which", return_value=None), \
                    mock.patch.dict(os.environ, {"CLAUDE_CODE_GIT_BASH_PATH": os.path.join(root, "bin", "bash.exe")}):
                self.assertEqual(onboard_doctor.shell(windows=True)[0]["state"], "pass")

    def test_elsewhere_doctor_adds_no_line_and_the_machine_checks_carry_it(self):
        self.assertEqual(onboard_doctor.shell(windows=False), [])
        with mock.patch.object(onboard_doctor, "shell", return_value=[onboard_doctor.line("shell", "pass", "x")]):
            self.assertIn("shell", [one["name"] for one in onboard_doctor.machine(None)])

    def test_the_refusal_and_the_quick_path_name_the_bash_tool_and_git_bash(self):
        with open(os.path.join(SCRIPTS, "..", "skills", "quick", "SKILL.md"), encoding="utf-8") as handle:
            text = handle.read()
        for said in (loop_gate_hookio.POWERSHELL_REFUSAL, text):
            self.assertIn("Bash tool", said)
            self.assertIn("Git Bash", said)
            self.assertIn("PowerShell", said)


class Marked(unittest.TestCase):
    """F5: a record under either name of the probe clone counts."""

    def test_a_record_under_either_name_of_a_linked_clone_is_found(self):
        with tempfile.TemporaryDirectory() as folder:
            clone, other = os.path.join(folder, "short~1"), os.path.join(folder, "long-name")
            record = {"sessions": {"s1": {"denies": {"gate-refusal": 1}}}}
            for root in (clone, other):  # the second name stands for a link's target, or a long path's
                write(folder, "hook-seen.json", json.dumps({"repos": {root: record}}))
                with mock.patch.object(preflight_agent.loop_paths, "home", return_value=folder), \
                        mock.patch.object(preflight_agent.os.path, "realpath", return_value=other):
                    self.assertTrue(preflight_agent.gate_marked(clone, "s1"), root)


if __name__ == "__main__":
    unittest.main()
