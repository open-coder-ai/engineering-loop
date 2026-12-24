"""Tests that verify's commands in the checkout are allowed in strict mode, and run only as the preflight allows."""
import contextlib
import io
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import test_headless_rules as headless
from helpers import MODELS, PY, RepoCase, SCRIPTS, run_script, skill_text, write

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402
import project_trust  # noqa: E402
import run_in_checkout  # noqa: E402
import verify_box

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "verify_box")
BOXED, WHY = verify_box.available()

EXE = sys.executable.replace("\\", "/")  # the form the allowed list holds (helpers.PY quotes the same string)
SHOW = ("import json, os, sys; json.dump({'cwd': os.getcwd(), 'vars': sorted(n for n in os.environ if n in "
        "('PYTHONPATH', 'PYTHONHOME', 'NODE_PATH') or n.startswith('GIT_'))}, open(sys.argv[1], 'w'))")


class StrictRules(unittest.TestCase):
    """The rules an item session gets allow the skill's form and nothing wider (Carbon 8)."""

    def setUp(self):
        """Build the rules the driver gives the built-in case's item sessions."""
        self.rules = headless.session_rules()
        self.script = f"{headless.ROOT}/skills/verify/../../scripts/run_in_checkout.py"

    def test_the_skills_command_in_the_checkout_is_allowed(self):
        commands = [command for _, command in headless.skill_commands() if "run_in_checkout.py" in command]
        self.assertTrue(commands, "the verify skill gives no run_in_checkout.py command")
        for command in commands:
            self.assertTrue(headless.allowed(command, self.rules), command)
        self.assertTrue(headless.allowed(f'python "{self.script}" /specs/.run/verify/x python -m unittest',
                                         self.rules))

    def test_cd_and_env_stay_refused_and_no_other_skill_folder_reaches_the_script(self):
        build = f"{headless.ROOT}/skills/build/../../scripts/run_in_checkout.py"
        plain = f"{headless.ROOT}/scripts/run_in_checkout.py"
        for command in (f'python "{plain}" x python -m unittest', f"python {plain} x python -m unittest"):
            self.assertTrue(headless.allowed(command, self.rules), command)  # dry run 8: the verifier's plain path
        for command in (f'python "{build}" x python -m unittest',
                        "cd /specs/.run/verify/x", "cd /specs/.run/verify/x && python -m unittest",
                        "env -u PYTHONPATH python -m unittest", "env python -m unittest"):
            self.assertFalse(headless.allowed(command, self.rules), command)

    def test_the_skill_and_the_verifier_say_to_use_it_and_not_cd_or_env(self):
        for parts in (("skills", "verify", "SKILL.md"), ("skills", "verify", "agents", "verifier-agent.md")):
            text = " ".join((skill_text("verify") if parts[-1] == "SKILL.md" else headless.read(*parts)).split())
            self.assertIn("run_in_checkout.py", text, parts)
            self.assertIn("never `cd` or `env`", text, parts)

    def test_the_driver_passes_the_allowed_commands_to_the_session(self):
        ctx = {"agent": "claude", "commands": ["python -m unittest"], "agent_command": None, "specs": headless.SPECS,
               "production": tempfile.gettempdir(), "cfg": {"session_limits": {"turns": None, "usd": None}},
               "sessions_dir": tempfile.mkdtemp()}
        self.addCleanup(shutil.rmtree, ctx["sessions_dir"], True)
        with mock.patch.object(project_run, "budget_stop"), mock.patch.object(project_run, "check_plugin"), \
                mock.patch.object(project_run, "session_argv", return_value=["x"]), \
                mock.patch.object(project_run.subprocess, "Popen", side_effect=OSError(2, "no")) as popen:
            with self.assertRaises(project_run.Refused):
                project_run.run_session(ctx, {"totals": {"sessions": 0}, "models": MODELS}, "p")
        env = popen.call_args[1]["env"]
        self.assertEqual(json.loads(env[run_in_checkout.ALLOWED]), ["python -m unittest"])


class Helper(RepoCase):
    """run_in_checkout.py on a real verify checkout."""

    def setUp(self):
        """Prepare a recorded checkout of a one-file repo, in a loop home of its own."""
        super().setUp()
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home, True)
        write(self.repo, "a.txt", "a\n")
        self.commit("one file")
        self.env = {"ENGINEERING_LOOP_HOME": self.home, "ENGINEERING_LOOP_SPECS": "",
                    run_in_checkout.ALLOWED: json.dumps([f"{PY} -c"])}
        code, out, err = run_script("verify_checkout.py", "prepare", "--repo", self.repo, "--into", self.home,
                                    env=self.env)
        self.assertEqual(code, 0, out + err)
        self.checkout = next(line[len("checkout: "):] for line in out.splitlines() if line.startswith("checkout: "))
        self.seen = os.path.join(self.checkout, "seen.json")  # the box allows writes in the checkout, not beside it

    def run_it(self, folder, *words, **env):
        """Run the helper; return (exit code, error text)."""
        code, _, err = run_script("run_in_checkout.py", folder, *words, env={**self.env, **env})
        return code, err

    def test_an_allowed_command_runs_in_the_checkout_with_a_clean_environment(self):
        dirty = {"PYTHONPATH": "/elsewhere", "NODE_PATH": "/n", "GIT_DIR": "/g", "GIT_WORK_TREE": "/w"}
        code, err = self.run_it(self.checkout, EXE, "-c", SHOW, self.seen, **dirty)
        self.assertEqual(code, 0, err)
        with open(self.seen, encoding="utf-8") as handle:
            found = json.load(handle)
        ours = ["GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0", "GIT_TERMINAL_PROMPT"]  # the reset
        self.assertEqual((os.path.realpath(found["cwd"]), found["vars"]), (os.path.realpath(self.checkout), ours))

    def run_logged(self, log, *words):
        """Run the helper with --log; return (exit code, output text, error text)."""
        return run_script("run_in_checkout.py", "--log", log, self.checkout, *words, env=self.env)

    def spec_log(self, name="T01/test.log"):
        """Return a log path under a .run/handoff folder of a spec folder of its own, outside the checkout."""
        spec = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, spec, True)
        with open(os.path.join(spec, "spec.md"), "w", encoding="utf-8") as out:
            out.write("# spec\n")
        return os.path.join(spec, ".run", "handoff", name)

    def test_log_keeps_the_whole_output_in_the_file_and_prints_only_its_end(self):
        log = self.spec_log()
        code, out, err = self.run_logged(log, EXE, "-c",
                                         "import sys\nfor n in range(200): print('line', n)\nprint('oops', file=sys.stderr)")
        self.assertEqual(code, 0, err)
        with open(log, encoding="utf-8") as handle:
            kept = handle.read()
        self.assertEqual(len(re.findall(r"^line \d+$", kept, re.MULTILINE)), 200)
        self.assertIn("oops", kept)
        self.assertIn("line 199", out)
        self.assertNotIn("line 100", out)
        self.assertIn(f"in {log}", out)

    def test_log_keeps_the_commands_exit_code_and_prints_the_end_of_a_failing_run(self):
        log = self.spec_log("T02/fail.log")
        code, out, _ = self.run_logged(log, EXE, "-c", "print('boom'); raise SystemExit(3)")
        self.assertEqual(code, 3)
        self.assertIn("boom", out)

    def test_log_refuses_a_run_handoff_folder_that_is_not_in_a_spec_folder(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        code, _, err = self.run_logged(os.path.join(folder, ".run", "handoff", "x.log"), EXE, "-c", "pass")
        self.assertEqual(code, 2)
        self.assertIn("not in a spec folder", err)

    def test_a_signal_death_exits_128_plus_the_signal_and_a_plain_exit_is_kept(self):
        log = self.spec_log("T03/kill.log")
        code, _, err = self.run_logged(log, EXE, "-c", "import os, signal; os.kill(os.getpid(), signal.SIGTERM)")
        # Windows has no signal death: os.kill ends the process with the signal's number as its code
        self.assertEqual(code, int(signal.SIGTERM) if os.name == "nt" else 143, err)
        code, _, err = self.run_logged(self.spec_log("T04/ok.log"), EXE, "-c", "raise SystemExit(5)")
        self.assertEqual(code, 5, err)

    def test_log_refuses_a_file_outside_run_handoff_or_inside_the_checkout_and_runs_nothing(self):
        spec = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, spec, True)
        for bad in (os.path.join(spec, "test.log"), os.path.join(spec, ".run", "other", "test.log"),
                    os.path.join(self.checkout, ".run", "handoff", "test.log")):
            code, _, err = self.run_logged(bad, EXE, "-c", f"open({self.seen!r}, 'w').close()")
            self.assertEqual(code, 2, bad)
            self.assertIn("--log", err)
            self.assertFalse(os.path.exists(self.seen), bad)

    def test_log_refuses_a_link_in_place_of_the_file(self):
        log = self.spec_log()
        os.makedirs(os.path.dirname(log))
        target = os.path.join(os.path.dirname(log), "elsewhere.txt")
        write(os.path.dirname(log), "elsewhere.txt", "keep\n")
        os.symlink(target, log)
        code, _, err = self.run_logged(log, EXE, "-c", "print('x')")
        self.assertEqual(code, 2)
        self.assertIn("a link", err)
        with open(target, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "keep\n")

    def test_the_exit_code_is_the_commands(self):
        self.assertEqual(self.run_it(self.checkout, EXE, "-c", "raise SystemExit(3)")[0], 3)

    def test_a_command_the_preflight_does_not_allow_is_refused_unrun(self):
        for words in (("sh", "-c", "true"), (sys.executable, "-m", "unittest"), (sys.executable + "x", "-c", "1")):
            code, err = self.run_it(self.checkout, *words)
            self.assertEqual(code, 2, words)
            self.assertIn("not a command the preflight allows", err)

    def test_a_folder_prepare_did_not_record_is_refused(self):
        code, err = self.run_it(self.repo, sys.executable, "-c", "1")
        self.assertEqual(code, 2)
        self.assertIn("not a verify checkout", err)
        os.remove(os.path.join(self.home, "verify-checkouts.json"))
        code, err = self.run_it(self.checkout, sys.executable, "-c", "1")
        self.assertEqual(code, 2)
        self.assertIn("prepare recorded", err)

    def test_a_checkout_whose_head_moved_from_the_recorded_commit_runs_nothing(self):
        """C8: the commit prepare recorded was read and dropped, so a moved HEAD was never noticed."""
        write(self.checkout, "b.txt", "b\n")
        for words in (("add", "b.txt"), ("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m",
                                         "moved")):
            subprocess.run(["git", "-C", self.checkout, *words], check=True, capture_output=True)
        code, err = self.run_it(self.checkout, sys.executable, "-c", "open('ran', 'w').close()")
        self.assertEqual(code, 2)
        self.assertIn("not at the commit prepare recorded", err)
        self.assertFalse(os.path.exists(os.path.join(self.checkout, "ran")))

    def alive(self, pid):
        """Say whether a process of this user still runs (a zombie or a dead one counts as gone)."""
        try:
            os.kill(pid, 0)
            with open(f"/proc/{pid}/stat", encoding="utf-8") as handle:
                return handle.read().rsplit(")", 1)[1].split()[0] not in ("Z", "X", "x")
        except FileNotFoundError:
            return os.path.isdir("/proc") is False  # no /proc: the signal found it
        except OSError:
            return False

    @unittest.skipIf(os.name == "nt", "a made /proc state line; Windows has none")
    def test_alive_counts_a_dead_or_zombie_state_as_gone(self):
        for state, running in (("Z", False), ("X", False), ("x", False), ("R", True), ("S", True)):
            line = f"4242 (a) name) {state} 1 1\n"
            made = mock.patch("builtins.open", lambda *a, line=line, **k: io.StringIO(line))
            with self.subTest(state=state), mock.patch("os.kill"), made:
                self.assertIs(self.alive(4242), running)

    def bounded(self, code, seconds=1):
        """Run python -c code through main with a lowered deadline; return (exit code, error text, seconds taken)."""
        err, started = io.StringIO(), time.monotonic()
        with mock.patch.object(project_run, "COMMAND_SECONDS", seconds), mock.patch.dict(os.environ, self.env), \
                contextlib.redirect_stderr(err):
            try:
                result = run_in_checkout.main([self.checkout, EXE, "-c", code])
            except SystemExit as stopped:
                result = stopped.code
        notice = "verify box: not available"  # the box's one line where it cannot run (Windows): tested on its own
        text = "".join(row for row in err.getvalue().splitlines(True) if not row.startswith(notice))
        return result, text, time.monotonic() - started

    @unittest.skipIf(os.name == "nt", "process groups are ended by a job object on Windows")
    def test_a_command_that_never_returns_is_ended_at_the_deadline_with_cannot_check(self):
        """W1-02: a command that never returned held the item session for ever."""
        code, err, taken = self.bounded("import os, time; open('pid', 'w').write(str(os.getpid())); time.sleep(60)")
        self.assertEqual(code, 2)
        self.assertIn("cannot check", err)
        self.assertIn("-c", err)
        self.assertIn("did not finish in 1 s", err)
        self.assertLess(taken, 2)
        with open(os.path.join(self.checkout, "pid"), encoding="utf-8") as handle:
            self.assertFalse(self.alive(int(handle.read())))

    @unittest.skipIf(os.name == "nt", "process groups are ended by a job object on Windows")
    def test_the_whole_group_is_ended_not_only_the_command(self):
        spawn = ("import subprocess, sys, time\n"
                 "child = subprocess.Popen([sys.executable, '-c', 'import os, time; open(\"kid\", \"w\")"
                 ".write(str(os.getpid())); time.sleep(60)'])\n"
                 "time.sleep(60)")
        code, _, taken = self.bounded(spawn)
        self.assertEqual(code, 2)
        self.assertLess(taken, 2)
        with open(os.path.join(self.checkout, "kid"), encoding="utf-8") as handle:
            self.assertFalse(self.alive(int(handle.read())))

    def test_a_command_that_waits_on_input_gets_end_of_file_and_is_not_held(self):
        code, err, taken = self.bounded("import sys; raise SystemExit(0 if sys.stdin.read() == '' else 9)")
        self.assertEqual((code, err), (0, ""))
        self.assertLess(taken, 2)

    @unittest.skipIf(os.name == "nt", "process groups are ended by a job object on Windows")
    def test_a_child_that_outlives_the_command_does_not_hold_the_callers_pipe(self):
        """W1-02: the command exited, its child kept stdout open, and the caller read until the child ended."""
        left = ("import subprocess, sys; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])")
        started = time.monotonic()
        result = subprocess.run([sys.executable, os.path.join(project_run.HERE, "run_in_checkout.py"), self.checkout,
                                 sys.executable, "-c", left], capture_output=True, text=True, timeout=15,
                                env={**os.environ, **self.env}, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertLess(time.monotonic() - started, 5)

    @unittest.skipIf(os.name == "nt", "signals reach a console process differently on Windows")
    def test_an_interrupt_terminate_or_hangup_of_the_helper_ends_the_command_too(self):
        """Review of W1-02: the command sat in its own session and outlived a signalled helper. R8: a HUP too."""
        for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            pidfile = os.path.join(self.checkout, f"pid{int(signum)}")
            code = f"import os, time; open({pidfile!r}, 'w').write(str(os.getpid())); time.sleep(60)"
            helper = subprocess.Popen([sys.executable, os.path.join(project_run.HERE, "run_in_checkout.py"),
                                       self.checkout, sys.executable, "-c", code], env={**os.environ, **self.env},
                                      stderr=subprocess.DEVNULL)
            self.addCleanup(helper.kill)
            for _ in range(200):
                if os.path.exists(pidfile) and os.path.getsize(pidfile):
                    break
                time.sleep(0.02)
            with open(pidfile, encoding="utf-8") as handle:
                child = int(handle.read())
            helper.send_signal(signum)
            helper.wait(timeout=10)
            for _ in range(100):
                if not self.alive(child):
                    break
                time.sleep(0.02)
            self.assertFalse(self.alive(child), signum)

    @unittest.skipIf(os.name == "nt", "the orphan sweep is Linux only")
    def test_a_sweep_that_cannot_settle_after_the_command_ended_stops_with_cannot_check(self):
        """Review of #235 round 3: dropping the sweep in the finally block passed, as end_group already sweeps."""
        words = [sys.executable, "-c", "raise SystemExit(0)"]
        stub = {"unsettled": "processes were still starting under the driver after 5 seconds"}
        with mock.patch.dict(os.environ, self.env), mock.patch.object(run_in_checkout, "boxed",
                                                                      return_value=list(words)), \
                mock.patch.object(project_trust, "adopt_orphans", return_value=True), \
                mock.patch.object(project_trust, "release_orphans") as release, \
                mock.patch.dict(project_trust.ADOPTED, stub), \
                mock.patch.object(project_trust, "sweep_orphans", return_value=False) as sweep, \
                contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as stopped:
            run_in_checkout.run_bounded(words, self.checkout, 30)
        self.assertEqual(stopped.exception.code, 2)
        self.assertIn("cannot check", err.getvalue())
        self.assertIn(stub["unsettled"], err.getvalue())
        release.assert_called_once()
        self.assertGreaterEqual(sweep.call_count, 2)  # end_group's own sweep, then the finally block's

    def test_a_command_inside_the_deadline_keeps_its_exit_code(self):
        code, err, _ = self.bounded("raise SystemExit(3)", seconds=30)
        self.assertEqual((code, err), (3, ""))

    def test_outside_an_item_session_nothing_runs(self):
        code, err = self.run_it(self.checkout, sys.executable, "-c", "1", **{run_in_checkout.ALLOWED: ""})
        self.assertEqual(code, 2)
        self.assertIn("outside an item session", err)


@unittest.skipUnless(BOXED, f"the verify box is not available here: {WHY}")
class Boxed(Helper):
    """W2-03: the command runs in the verify box, in a recorded verify checkout (the box itself is tested in
    test_verify_box.py)."""

    def setUp(self):
        """Give the helper a fake home folder and temp folder (never the real ones) and the probe to run."""
        super().setUp()
        base = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base, True)
        self.fake, self.tmp, self.outside = (os.path.join(base, name) for name in ("home", "tmp", "outside"))
        for folder in (self.fake, self.tmp, self.outside):
            os.mkdir(folder)
        shutil.copy(os.path.join(FIXTURES, "probe.py"), self.checkout)
        self.env["HOME"], self.env["TMPDIR"] = self.fake, self.tmp
        self.env[run_in_checkout.ALLOWED] = json.dumps([f"{PY} -c", f"{PY} probe.py"])
        with open(os.path.join(self.fake, "secret.txt"), "w", encoding="utf-8") as handle:
            handle.write("s")
        self.server = socket.socket()
        self.server.bind(("127.0.0.1", 0))
        self.server.listen()
        self.addCleanup(self.server.close)

    def probe(self, *actions, **env):
        """Run the probe through the helper; return what each action met."""
        code, out, err = run_script("run_in_checkout.py", self.checkout, sys.executable, "probe.py", *actions,
                                    env={**self.env, **env})
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def test_the_three_probes_are_stopped_through_the_helper(self):
        """W2-02's three probes: a connect outside, a read in the home folder, a write outside the checkout."""
        actions = (f"connect:{self.server.getsockname()[1]}", f"read:{os.path.join(self.fake, 'secret.txt')}",
                   f"write:{os.path.join(self.outside, 'x')}")
        for action, met in self.probe(*actions).items():
            self.assertNotEqual(met, "done", action)
        self.assertEqual(os.listdir(self.outside), [])

    def test_the_helper_prints_the_boxs_one_line_and_runs_the_command_in_the_checkout(self):
        code, out, err = run_script("run_in_checkout.py", self.checkout, sys.executable, "-c",
                                    "import os; print(os.getcwd())", env=self.env)
        self.assertEqual((code, os.path.realpath(out.strip())), (0, os.path.realpath(self.checkout)), err)
        self.assertEqual(len(err.splitlines()), 1, err)  # the box's one line, nothing else
        self.assertTrue(err.startswith("verify box: on ("), err)

    def test_new_unix_sockets_are_refused_and_the_helper_does_not_offer_the_way_out_yet(self):
        """Owner decision 21 and review of #235: a verifier must not grant itself the socket flag."""
        refused = self.probe("unix_pair:", "unix:/nonexistent.sock")
        self.assertTrue(refused["unix:/nonexistent.sock"].startswith("PermissionError"), refused)
        code, out, err = run_script("run_in_checkout.py", "--allow-unix-sockets", self.checkout, sys.executable,
                                    "probe.py", "unix_pair:", env=self.env)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("--allow-unix-sockets is refused here", err)

    def unboxed(self, *words):
        """Run the helper with the box stubbed absent; return (exit code, error text)."""
        wrapper = (f"import sys; sys.path.insert(0, {SCRIPTS!r}); import verify_box; "
                   "verify_box.available = lambda: (False, 'stubbed'); import run_in_checkout; "
                   "sys.exit(run_in_checkout.main(sys.argv[1:]))")
        result = subprocess.run([sys.executable, "-c", wrapper, self.checkout, *words], capture_output=True,
                                text=True, env={**os.environ, **self.env}, check=False)
        return result.returncode, "".join(line for line in result.stderr.splitlines(True)
                                          if not line.startswith("verify box: "))

    def test_a_command_that_cannot_start_stops_as_it_does_unboxed(self):
        """Review of #235: the launcher exits 127 on an exec failure; unboxed the helper exits 2 with the reason."""
        for name, text, mode in (("badshebang", "#!/no/such/interpreter\n", 0o700), ("noshebang", "echo hi\n", 0o700),
                                 ("plain", "x", 0o600), ("noexec", "#!/bin/sh\n", 0o600),
                                 ("shebang-not-executable", "#!/etc/hostname\n", 0o700)):
            with open(os.path.join(self.checkout, name), "w", encoding="utf-8") as handle:
                handle.write(text)
            os.chmod(os.path.join(self.checkout, name), mode)
        os.mkdir(os.path.join(self.checkout, "folder"))
        os.symlink("folder", os.path.join(self.checkout, "link"))
        names = ["no-such-command-here", "./missing", "./badshebang", "./noshebang", "./plain", "./noexec",
                 "./shebang-not-executable", "./folder", "./link", "folder"]
        self.env[run_in_checkout.ALLOWED] = json.dumps(names)
        for name in names:
            outside, inside = self.unboxed(name), self.run_it(self.checkout, name)
            self.assertEqual(outside[0], 2, name)
            self.assertEqual(inside[0], 2, name)
            self.assertEqual(inside[1], outside[1], name)
            self.assertNotIn("verify box", inside[1])

    def test_a_pipe_closed_early_gives_the_same_exit_code_in_the_box(self):
        """Review of #235: the launcher's SIGPIPE setting reached the command (boxed 1, unboxed 141)."""
        script = "set -o pipefail; yes | head -1 >/dev/null"
        self.env[run_in_checkout.ALLOWED] = json.dumps(["bash -c"])
        outside, inside = self.unboxed("bash", "-c", script), self.run_it(self.checkout, "bash", "-c", script)
        self.assertEqual((outside[0], inside[0]), (141, 141), inside[1])
        self.assertNotIn("Broken pipe", inside[1])

    def test_a_relative_path_folder_and_a_relative_interpreter_are_taken_from_the_checkout(self):
        """Review of #235 round 2: they were looked for from the helper's own folder and refused what main runs."""
        os.mkdir(os.path.join(self.checkout, "fx"))
        for name, text in (("fx/nm", "#!/bin/sh\necho ok\n"), ("fx/sh_ok", "#!/bin/sh\nexec /bin/sh \"$@\"\n"),
                           ("rel", "#!fx/sh_ok\necho ok\n")):
            with open(os.path.join(self.checkout, name), "w", encoding="utf-8") as handle:
                handle.write(text)
            os.chmod(os.path.join(self.checkout, name), 0o700)
        self.env[run_in_checkout.ALLOWED] = json.dumps(["nm", "./rel", "rel"])
        path = "fx:" + os.environ["PATH"]
        for words in (("nm",), ("./rel",)):
            code, out, err = run_script("run_in_checkout.py", self.checkout, *words, env={**self.env, "PATH": path})
            self.assertEqual((code, out), (0, "ok\n"), (words, err))

    def test_a_relative_path_folder_is_taken_from_the_checkout_when_the_helper_runs_elsewhere(self):
        """Review of #235 round 3: joining the checkout to a relative PATH folder was never needed by a test, as the
        helper ran in the checkout's own folder."""
        os.mkdir(os.path.join(self.checkout, "fx"))
        with open(os.path.join(self.checkout, "fx", "nm"), "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\necho ok\n")
        os.chmod(os.path.join(self.checkout, "fx", "nm"), 0o700)
        self.env[run_in_checkout.ALLOWED] = json.dumps(["nm"])
        self.assertNotEqual(os.path.realpath(self.outside), os.path.realpath(self.checkout))
        for folder in ("fx", "./fx"):
            code, out, err = run_script("run_in_checkout.py", self.checkout, "nm", cwd=self.outside,
                                        env={**self.env, "PATH": folder + os.pathsep + os.environ["PATH"]})
            self.assertEqual((code, out), (0, "ok\n"), (folder, err))
        self.assertEqual(run_in_checkout.resolve("nm", self.checkout, {"PATH": "fx"}),
                         os.path.join(self.checkout, "fx", "nm"))

    def test_nothing_the_command_started_outlives_the_box(self):
        """Review of #235 round 2: a boxed build tool's daemon (it leaves its group) stayed alive after the run."""
        marker = os.path.join(self.checkout, "sleeper.pid")
        code = ("import os, sys, time\n"
                "if os.fork() == 0:\n"
                "    os.setsid()\n"
                "    if os.fork() == 0:\n"
                "        open(sys.argv[1], 'w').write(str(os.getpid()))\n"
                "        time.sleep(60)\n"
                "    os._exit(0)\n"
                "while not os.path.exists(sys.argv[1]) or not os.path.getsize(sys.argv[1]):\n"
                "    time.sleep(0.01)\n")
        started = time.monotonic()
        result = run_script("run_in_checkout.py", self.checkout, sys.executable, "-c", code, marker, env=self.env)
        self.assertEqual(result[0], 0, result[2])
        with open(marker, encoding="utf-8") as handle:
            pid = int(handle.read())
        self.assertFalse(self.alive(pid))
        self.assertLess(time.monotonic() - started, 10)

    def test_the_deadline_ends_a_boxed_command_and_its_group(self):
        """W1-02 through the launcher: the group is the command's, so the end reaches it."""
        code, err, taken = self.bounded("import os, time; open('pid', 'w').write(str(os.getpid())); time.sleep(60)")
        self.assertEqual(code, 2)
        self.assertIn("did not finish in 1 s", err)
        self.assertLess(taken, 3)
        with open(os.path.join(self.checkout, "pid"), encoding="utf-8") as handle:
            self.assertFalse(self.alive(int(handle.read())))

    def test_where_the_box_is_not_available_the_output_differs_only_by_the_one_line(self):
        words = [sys.executable, "-c", "import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)"]
        with mock.patch.dict(os.environ, self.env), mock.patch.object(verify_box, "available",
                                                                      return_value=(False, "stubbed: no Landlock")):
            self.assertEqual(run_in_checkout.boxed(words, self.checkout, os.environ.copy()), words)

    def test_the_helper_with_the_box_stubbed_absent_prints_one_line_and_runs_unboxed(self):
        wrapper = (f"import sys; sys.path.insert(0, {SCRIPTS!r}); import verify_box; "
                   "verify_box.available = lambda: (False, 'stubbed: no Landlock'); import run_in_checkout; "
                   "sys.exit(run_in_checkout.main(sys.argv[1:]))")
        code_text = "import os, sys; print('out'); print('err', file=sys.stderr); print(os.environ['HOME']); sys.exit(3)"
        result = subprocess.run([sys.executable, "-c", wrapper, self.checkout, sys.executable, "-c", code_text],
                                capture_output=True, text=True, env={**os.environ, **self.env}, check=False)
        self.assertEqual((result.returncode, result.stdout), (3, f"out\n{self.fake}\n"), result.stderr)
        self.assertEqual(sorted(result.stderr.splitlines()),
                         sorted(["err", "verify box: not available (stubbed: no Landlock); the command ran without it"]))


if __name__ == "__main__":
    unittest.main()
