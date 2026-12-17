"""STEP-ANCESTRY: a person's step in an agent's process tree runs only with the hook's grant, whatever the environment says.

Review L1 measured that inline code can clear CLAUDECODE, AI_AGENT and CHOCK_AGENT_COMMIT without naming them, then run
a step that records "accept-config: recorded" with no person. The step also reads its parent chain now: a `claude`
process (or another listed agent) among its ancestors makes it an agent's shell. Four things are tested: a step with a
cleared environment under an agent ancestor is refused without a grant; the same step runs with one; a step in a plain
terminal runs; and the read of the chain fails safe, so a process it cannot read is never a pass.
"""
import errno
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase

sys.path.insert(0, SCRIPTS)
import check_backlog_scope  # noqa: E402
import gate_confread  # noqa: E402
import gate_agents  # noqa: E402
import person_step  # noqa: E402
import process_ancestry  # noqa: E402

SESSION = "s-ancestry"
POSIX = unittest.skipIf(os.name == "nt", "a stand-in agent process is a renamed copy of the interpreter; POSIX only")
SPAWN = """
import json, os, subprocess, sys
spec = json.loads(sys.argv[1])
done = subprocess.run(spec["command"], capture_output=True, text=True, env=spec["env"], cwd=spec["cwd"], check=False)
print(json.dumps([done.returncode, done.stdout]))
"""
ORPHAN = """
import json, os, subprocess, sys
spec = json.loads(sys.argv[1])
if os.fork():
    os._exit(0)
done = subprocess.run(spec["command"], capture_output=True, text=True, env=spec["env"], cwd=spec["cwd"], check=False)
with open(spec["done"], "w", encoding="utf-8") as handle:
    json.dump([done.returncode, done.stdout], handle)
"""


class Table:
    """A process table for the walk: {pid: (parent pid, [names])}; a pid it lacks is gone."""

    def __init__(self, rows, unreadable=()):
        self.rows, self.unreadable = rows, unreadable

    def __call__(self, pid):
        """Read one process as process_ancestry's readers do."""
        if pid in self.unreadable:
            raise process_ancestry.Unreadable(f"{pid} is hidden")
        return self.rows.get(pid)


class Steps(RepoCase):
    """The step itself, run as real processes: a stand-in agent, a cleared environment, a grant, a plain terminal."""

    def setUp(self):
        """Make a repo the step records, the person's loop home, a stand-in `claude` program and a working folder."""
        super().setUp()
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = os.path.realpath(root.name)
        for name in ("home", "work", "bin"):
            os.mkdir(os.path.join(self.root, name))
        self.home, self.work = (os.path.join(self.root, name) for name in ("home", "work"))
        self.agent = os.path.join(self.root, "bin", "claude")
        os.symlink(sys.executable, self.agent)
        self.words = ["accept-config", "--repo", self.repo]
        self.command = [sys.executable, os.path.join(SCRIPTS, "loop_gate.py"), *self.words]
        self.cleared = {"ENGINEERING_LOOP_HOME": self.home, person_step.SESSION_ENV: SESSION,
                        "PATH": os.environ.get("PATH", ""), "HOME": self.root,
                        "ENGINEERING_LOOP_SPECS": self.specs_repo()[0]}  # no marker: cleared, not named

    def spec(self, **extra):
        """Return the JSON the stand-in's code reads: the step's command, its fresh environment, its folder."""
        return json.dumps({"command": self.command, "env": self.cleared, "cwd": self.work, **extra})

    def under_agent(self):
        """Run the step as a child of a process named claude, with the cleared environment; return (code, output)."""
        done = subprocess.run([self.agent, "-c", SPAWN, self.spec()], capture_output=True, text=True, check=True)
        return json.loads(done.stdout)

    def in_plain_terminal(self):
        """Run the step as a process with no agent among its parents (an orphan: its parent has ended)."""
        marker = os.path.join(self.root, "done.json")
        subprocess.run([sys.executable, "-c", ORPHAN, self.spec(done=marker)], check=True)
        for _ in range(300):
            if os.path.exists(marker):
                try:
                    with open(marker, encoding="utf-8") as handle:
                        return json.load(handle)
                except ValueError:
                    pass  # written but not yet whole
            time.sleep(0.1)
        self.fail("the step did not finish")

    def grant(self):
        """Write the one-use grant the hook writes when the person answers its prompt with Allow."""
        with mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": self.home}):
            person_step.write_grant("loop_gate.py", self.words, self.work, " ".join(self.command), "toolu_1", SESSION)

    def baseline(self):
        """Return whether the step has recorded the repo's settings."""
        return os.path.exists(os.path.join(self.home, gate_confread.BASELINE))

    @POSIX
    def test_a_cleared_environment_under_an_agent_ancestor_is_refused_without_a_grant(self):
        code, out = self.under_agent()
        self.assertEqual(code, 1, out)
        self.assertIn("accept-config is for a person's own terminal", out)
        self.assertIn("an agent, claude, is among its parent processes", out)
        self.assertNotIn("recorded", out)
        self.assertFalse(self.baseline())

    @POSIX
    def test_the_same_step_runs_with_the_hooks_grant_and_the_grant_serves_once(self):
        self.grant()
        code, out = self.under_agent()
        self.assertEqual(code, 0, out)
        self.assertIn("accept-config: recorded the protected git settings", out)
        self.assertTrue(self.baseline())
        code, out = self.under_agent()  # the grant was used
        self.assertEqual(code, 1, out)
        self.assertIn("no grant", out)

    @POSIX
    def test_a_step_in_a_plain_terminal_runs(self):
        code, out = self.in_plain_terminal()
        self.assertEqual(code, 0, out)
        self.assertIn("accept-config: recorded the protected git settings", out)
        self.assertTrue(self.baseline())

    @POSIX
    def test_each_other_listed_agent_is_one_too(self):
        for name in ("codex", "gemini", "opencode", "cursor-agent"):
            with self.subTest(agent=name):
                os.symlink(sys.executable, os.path.join(self.root, "bin", name))
                done = subprocess.run([os.path.join(self.root, "bin", name), "-c", SPAWN, self.spec()],
                                      capture_output=True, text=True, check=True)
                self.assertEqual(json.loads(done.stdout)[0], 1)

    @POSIX
    def test_a_parent_that_is_some_other_program_does_not_make_a_persons_terminal_an_agents(self):
        """An editor or a shell above the step is no agent: only the listed programs are."""
        other = os.path.join(self.root, "bin", "editor")
        os.symlink(sys.executable, other)
        self.command = [other, "-c", SPAWN, self.spec()]  # the orphan runs the editor, which runs the step
        self.cleared = dict(os.environ)  # the orphan's own environment is not what is being tested
        code, out = self.in_plain_terminal()
        self.assertEqual(json.loads(out)[0], 0, out)


class Reads(unittest.TestCase):
    """The walk of the chain on any system, from a table: found, ended, and failing safe."""

    def test_an_agent_at_any_depth_is_found(self):
        table = Table({10: (9, ["bash"]), 9: (8, ["python3"]), 8: (7, ["claude"]), 7: (1, ["tmux"]), 1: (0, ["init"])})
        self.assertEqual(process_ancestry.walk(table, 10), ("agent", "claude"))
        self.assertIn("claude", process_ancestry.signal(10, table))

    def test_a_chain_that_ends_with_no_agent_is_a_plain_terminal(self):
        table = Table({10: (9, ["bash"]), 9: (8, ["sshd"]), 8: (1, ["login"]), 1: (0, ["init"])})
        self.assertEqual(process_ancestry.walk(table, 10), (None, None))
        self.assertIsNone(process_ancestry.signal(10, table))

    def test_a_parent_that_is_gone_ends_the_chain(self):
        """A daemonised or orphaned process has no parents left to read: a limit the docs name, not a read failure."""
        self.assertEqual(process_ancestry.walk(Table({10: (4242, ["bash"])}), 10), (None, None))

    def test_a_process_that_cannot_be_read_is_never_a_pass(self):
        table = Table({10: (9, ["bash"]), 9: (8, ["python3"]), 8: (1, ["claude"])}, unreadable=(9,))
        self.assertEqual(process_ancestry.walk(table, 10), ("unreadable", 9))
        self.assertIn("could not be read", process_ancestry.signal(10, table))

    def test_a_chain_that_loops_or_is_too_long_is_never_a_pass(self):
        loop = Table({10: (9, ["bash"]), 9: (10, ["bash"])})
        self.assertEqual(process_ancestry.walk(loop, 10)[0], "unreadable")
        long = Table({pid: (pid + 1, ["bash"]) for pid in range(100, 100 + 3 * process_ancestry.MAX_HOPS)})
        self.assertEqual(process_ancestry.walk(long, 100)[0], "unreadable")

    def test_the_root_that_cannot_be_read_ends_the_chain(self):
        table = Table({10: (1, ["bash"])}, unreadable=(1,))
        self.assertEqual(process_ancestry.walk(table, 10), (None, None))

    def test_a_reader_that_cannot_start_at_all_is_never_a_pass(self):
        with mock.patch.object(process_ancestry, "reader", side_effect=process_ancestry.Unreadable("no snapshot")):
            self.assertIn("could not be read", process_ancestry.signal())

    def test_the_names_an_agent_goes_by(self):
        for words in (["claude"], ["/opt/claude-code/bin/claude", "--x"], ["C:\\Tools\\Claude.exe"], ["CLAUDE"],
                      ["node", "/usr/lib/node_modules/@anthropic-ai/claude-code/cli.js"], ["node", "/x/claude"],
                      ["/usr/bin/python3", "/home/u/.local/bin/codex"], ["cursor-agent"], ["opencode.exe"]):
            with self.subTest(words=words):
                self.assertIsNotNone(process_ancestry.agent_name(words), words)
        for words in (["bash"], ["Cursor"], ["Code.exe"], ["node", "/srv/app/server.js"], ["python3", "claudette.py"],
                      ["sshd"], ["/usr/bin/claude-notes"], [""], []):
            with self.subTest(words=words):
                self.assertIsNone(process_ancestry.agent_name(words), words)

    def test_every_agent_the_gate_names_is_listed_but_the_editor(self):
        self.assertEqual(set(gate_agents.AGENTS) - {"cursor"} | {"cursor-agent"}, set(process_ancestry.AGENT_PROGRAMS))

    @unittest.skipUnless(sys.platform.startswith("linux"), "/proc")
    def test_linux_reads_its_own_parent_and_a_gone_or_hidden_process_as_it_should(self):
        parent, names = process_ancestry.proc_read(os.getpid())
        self.assertEqual(parent, os.getppid())
        self.assertTrue(names)
        self.assertIsNone(process_ancestry.proc_read(2 ** 22 + 12345))  # no such process: gone
        denied = OSError(errno.EACCES, "denied")
        with mock.patch("builtins.open", side_effect=denied), self.assertRaises(process_ancestry.Unreadable):
            process_ancestry.proc_read(os.getpid())
        with mock.patch("builtins.open", mock.mock_open(read_data=b"junk")), \
                self.assertRaises(process_ancestry.Unreadable):
            process_ancestry.proc_read(os.getpid())

    def test_macos_reads_the_chain_from_ps_and_a_ps_that_fails_is_never_a_pass(self):
        def ps(output="", code=0, error=None):
            """Return a subprocess.run stand-in that prints what ps would."""
            if error:
                return mock.patch("subprocess.run", side_effect=error)
            return mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], code, output, ""))

        with ps("  501 /Applications/Claude Code/claude\n"):
            self.assertEqual(process_ancestry.ps_read(7), (501, ["claude"]))
        with ps("  501 /usr/local/bin/node\n"), mock.patch.object(
                process_ancestry, "ps_output", side_effect=["501 /usr/local/bin/node", "node /x/@anthropic-ai/"
                                                            "claude-code/cli.js --x"]):
            self.assertEqual(process_ancestry.ps_read(7), (501, ["claude"]))
        with ps("", 1):
            self.assertIsNone(process_ancestry.ps_read(7))  # ps knows no such process: gone
        for broken in (ps("", 2), ps(error=FileNotFoundError("ps")), ps("garbage\n")):
            with broken, self.assertRaises(process_ancestry.Unreadable):
                process_ancestry.ps_read(7)
        with ps(error=FileNotFoundError("ps")), mock.patch.object(process_ancestry, "proc_read", return_value=False):
            self.assertIn("could not be read", process_ancestry.signal())

    def test_windows_reads_the_chain_from_a_snapshot_and_a_snapshot_that_fails_is_never_a_pass(self):
        table = {400: (300, "bash.exe"), 300: (200, "claude.exe"), 200: (4, "explorer.exe")}
        with mock.patch.object(os, "name", "nt"), mock.patch.object(process_ancestry, "windows_table",
                                                                     return_value=table):
            read = process_ancestry.reader()
            self.assertEqual(process_ancestry.walk(read, 400), ("agent", "claude"))
            self.assertEqual(process_ancestry.walk(read, 200), (None, None))  # explorer, then a parent that is gone
            self.assertIsNone(read(4242))
        with mock.patch.object(os, "name", "nt"), mock.patch.object(
                process_ancestry, "windows_table", side_effect=process_ancestry.Unreadable("snapshot failed")):
            self.assertIn("could not be read", process_ancestry.signal(400))


class Wiring(unittest.TestCase):
    """agent_signal reads the markers first and the chain after, and the refusal says which showed the agent."""

    CLEAR = {"CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""}

    def test_a_marker_is_named_as_before_and_the_chain_is_not_read(self):
        with mock.patch.dict(os.environ, {**self.CLEAR, "CLAUDECODE": "1"}), \
                mock.patch.object(process_ancestry, "signal") as read:
            self.assertEqual(check_backlog_scope.agent_signal(), "CLAUDECODE=1")
        read.assert_not_called()

    def test_with_no_marker_an_agent_among_the_parents_is_the_signal(self):
        phrase = "an agent, claude, is among its parent processes"
        with mock.patch.dict(os.environ, self.CLEAR), mock.patch.object(process_ancestry, "signal",
                                                                       return_value=phrase):
            self.assertEqual(check_backlog_scope.agent_signal(), phrase)

    def test_with_no_marker_and_no_agent_among_the_parents_it_is_a_persons_terminal(self):
        with mock.patch.dict(os.environ, self.CLEAR), mock.patch.object(process_ancestry, "signal",
                                                                       return_value=None):
            self.assertIsNone(check_backlog_scope.agent_signal())

    def test_the_refusal_says_a_marker_is_set_or_names_what_was_read(self):
        self.assertIn("(CLAUDECODE=1 is set)", person_step.refusal("approve", "CLAUDECODE=1", "x"))
        phrase = "an agent, claude, is among its parent processes"
        text = person_step.refusal("approve", phrase, "x")
        self.assertIn(f"({phrase})", text)
        self.assertNotIn("is set", text)

    def test_the_cost_of_one_read_is_small(self):
        """What a step pays: one read of the chain on every start of a person's step (Linux: /proc, no process)."""
        if not sys.platform.startswith("linux"):
            self.skipTest("measured on Linux; macOS runs ps once per parent")
        started = time.perf_counter()
        for _ in range(50):
            process_ancestry.signal()
        self.assertLess((time.perf_counter() - started) / 50, 0.05)


if __name__ == "__main__":
    unittest.main()
