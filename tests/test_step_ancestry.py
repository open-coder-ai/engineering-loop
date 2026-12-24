"""STEP-ANCESTRY: a person's step in an agent's process tree runs only with the hook's grant, whatever the environment says.

Review L1 measured that inline code can clear CLAUDECODE, AI_AGENT and CHOCK_AGENT_COMMIT without naming them, then run
a step that records "accept-config: recorded" with no person. The step also reads its parent chain now: a `claude`
process (or another listed agent) among its ancestors makes it an agent's shell. Four things are tested: a step with a
cleared environment under an agent ancestor is refused without a grant; the same step runs with one; a step in a plain
terminal runs; and the read of the chain fails safe, so a process it cannot read is never a pass.
"""
import contextlib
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

    @POSIX
    def test_a_chain_of_two_programs_that_are_no_agent_is_a_persons_terminal(self):
        """A real chain, step <- shell-like <- editor <- (the person's session, which has ended), with no agent in it."""
        shell, editor = (os.path.join(self.root, "bin", name) for name in ("shell-like", "editor"))
        for path in (shell, editor):
            os.symlink(sys.executable, path)
        inner = self.spec()
        middle = json.dumps({"command": [shell, "-c", SPAWN, inner], "env": dict(os.environ), "cwd": self.work})
        self.command, self.cleared = [editor, "-c", SPAWN, middle], dict(os.environ)
        code, out = self.in_plain_terminal()
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(json.loads(out)[1])[0], 0, out)

    @POSIX
    def test_a_new_pid_namespace_does_not_hide_the_agent(self):
        """`unshare -Urpf` runs the step with its parent read as 0, with or without its own /proc: refused, not passed."""
        if subprocess.run(["unshare", "-Urpf", "true"], capture_output=True, check=False).returncode != 0:
            self.skipTest("this system lets no process make a PID namespace (unshare -Urpf)")
        step = self.command
        for extra in ([], ["--mount-proc"]):
            with self.subTest(extra=extra):
                self.command = ["unshare", "-Urpf", *extra, *step]
                code, out = self.under_agent()
                self.assertEqual(code, 1, out)
                self.assertIn("could not be read", out)
                self.assertNotIn("recorded", out)
                self.assertFalse(self.baseline())

    @POSIX
    def test_root_in_a_new_pid_namespace_with_the_hosts_proc_does_not_hide_the_agent(self):
        """Root's `unshare -pf` (no --mount-proc, no user namespace): /proc is the host's, the parent reads as 0."""
        if os.geteuid() != 0 or subprocess.run(["unshare", "-pf", "true"], capture_output=True,
                                               check=False).returncode != 0:
            self.skipTest("a root process that can make a PID namespace (unshare -pf) is needed")
        self.command = ["unshare", "-pf", *self.command]
        code, out = self.under_agent()
        self.assertEqual(code, 1, out)
        self.assertIn("could not be read", out)
        self.assertNotIn("recorded", out)
        self.assertFalse(self.baseline())

    @POSIX
    def test_root_in_a_pid_namespace_with_its_own_proc_is_the_documented_limit_and_a_persons_terminal_runs(self):
        if os.geteuid() != 0 or subprocess.run(["unshare", "-pf", "--mount-proc", "true"], capture_output=True,
                                               check=False).returncode != 0:
            self.skipTest("a root process that can make a PID namespace (unshare -pf --mount-proc) is needed")
        self.command = ["unshare", "-pf", "--mount-proc", *self.command]
        code, out = self.in_plain_terminal()  # a person's terminal: no agent above it
        self.assertEqual(code, 0, out)
        self.assertIn("accept-config: recorded", out)

    @POSIX
    def test_a_user_namespace_alone_is_refused_as_an_agents_and_is_the_named_cost(self):
        """`unshare -Ur`: a user namespace that is not the host's hides what is above it (a rootless container's shell
        pays the same, SECURITY.md); a person runs the step from the host."""
        if subprocess.run(["unshare", "-Ur", "true"], capture_output=True, check=False).returncode != 0:
            self.skipTest("this system lets no process make a user namespace (unshare -Ur)")
        self.command = ["unshare", "-Ur", *self.command]
        code, out = self.in_plain_terminal()
        self.assertEqual(code, 1, out)
        self.assertIn("could not be read", out)

    @POSIX
    def test_a_fake_proc_made_in_a_user_and_mount_namespace_hides_nothing(self):
        """`unshare -Urm` with a tmpfs over /proc holding a fake self, ns links and a ppid-0 stat: it is not procfs."""
        fake = (
            "import os,sys; os.makedirs('/proc/self/ns',exist_ok=True); sys.path.insert(0,sys.argv[1]);"
            "import process_ancestry as a; print(a.signal(start=0))")
        done = subprocess.run(["unshare", "-Urm", "sh", "-c", f"mount -t tmpfs fake /proc && exec {sys.executable} -c "
                               f"\"{fake}\" {SCRIPTS}"], capture_output=True, text=True, check=False)
        if done.returncode != 0:
            self.skipTest(f"this system lets no process mount a tmpfs in a user namespace: {done.stderr[:200]}")
        self.assertNotEqual(done.stdout.strip(), "None", done.stdout)
        self.assertIn("could not be read", done.stdout)


class Namespaces(unittest.TestCase):
    """The end of a chain at pid 0 or 1, read against the namespaces (mocked facts; the real ones are in Steps)."""

    HOST = process_ancestry.INITIAL_PID_NAMESPACE

    def hides(self, facts):
        """Return namespace_hides for these facts: (PID namespace inode, /proc/1 differs, own user namespace, a /proc of
        another PID namespace)."""
        with mock.patch.object(process_ancestry, "namespace_facts", return_value=facts):
            return process_ancestry.namespace_hides()

    def test_the_hosts_own_namespaces_and_a_containers_hide_nothing(self):
        self.assertFalse(self.hides((self.HOST, False, False, False)))  # a person's terminal
        self.assertTrue(self.hides((self.HOST, False, True, False)))  # a user namespace alone (rootless container)
        self.assertFalse(self.hides((4026532500, False, False, False)))  # a container (its own PID namespace, the host's users)
        self.assertFalse(self.hides(None))  # no /proc namespaces (macOS, Windows): nothing to read

    def test_a_pid_namespace_with_its_own_users_or_another_proc_1_hides_the_parents(self):
        self.assertTrue(self.hides((4026532500, False, True, False)))  # unshare -Urpf, with --mount-proc
        self.assertTrue(self.hides((4026532500, True, False, False)))  # /proc/1 is in another namespace
        self.assertTrue(self.hides((4026532500, True, True, False)))  # unshare -Urpf, without it

    def test_a_proc_of_another_pid_namespace_hides_the_parents_even_with_no_user_namespace_of_its_own(self):
        """Root's `unshare -pf` with no new /proc: the host's /proc names this process by its number outside."""
        self.assertTrue(self.hides((4026532500, False, False, True)))
        self.assertTrue(self.hides((self.HOST, False, False, True)))
        self.assertFalse(self.hides((4026532500, False, False, False)))  # a new /proc (--mount-proc) agrees with getpid

    def test_a_proc_that_is_not_procfs_is_unreadable_and_a_real_one_is_not(self):
        import process_ancestry_ns as ns
        with mock.patch("ctypes.CDLL") as libc:
            def statfs(path, buffer):
                """Write the f_type of a tmpfs (0x01021994) into the buffer, as statfs does."""
                buffer[:8] = (0x01021994).to_bytes(8, sys.byteorder)
                return 0
            libc.return_value.statfs = statfs
            with self.assertRaises(process_ancestry.Unreadable):
                ns.procfs_is_real()
            libc.return_value.statfs = lambda path, buffer: (buffer.__setitem__(slice(0, 8), (0x9FA0).to_bytes(
                8, sys.byteorder)), 0)[1]
            ns.procfs_is_real()  # procfs: no error
            libc.return_value.statfs = lambda path, buffer: -1
            with self.assertRaises(process_ancestry.Unreadable):
                ns.procfs_is_real()

    def test_a_mount_over_a_process_hides_and_a_containers_masks_do_not(self):
        import process_ancestry_ns as ns
        def info(*points):
            """Return mountinfo text for these mount points."""
            return "".join(f"{n} 1 0:{n} / {point} ro - tmpfs tmpfs ro\n" for n, point in enumerate(points, 20))
        for points, expected in ((("/", "/proc", "/proc/sys", "/proc/acpi", "/proc/kcore", "/proc/scsi"), False),
                                 (("/", "/proc", "/proc/self/ns/pid"), True), (("/", "/proc", "/proc/123/stat"), True),
                                 (("/", "/proc", "/proc/thread-self"), True), (("/", "/proc", "/procfs/x"), False),
                                 (("/", "/proc", "/proc/12abc"), False)):
            with self.subTest(points=points), mock.patch("builtins.open", mock.mock_open(read_data=info(*points))):
                self.assertEqual(ns.mounted_over_a_process(), expected)
        with mock.patch("builtins.open", side_effect=OSError("denied")), self.assertRaises(process_ancestry.Unreadable):
            ns.mounted_over_a_process()

    def test_a_link_that_cannot_be_read_does_not_read_as_the_same_namespace(self):
        denied = OSError(errno.EACCES, "denied")
        import process_ancestry_ns as ns
        absent = not os.path.isdir("/proc/self/ns")  # macOS, Windows: say there is one, so the read is reached
        there = (mock.patch("os.path.isdir", return_value=True), mock.patch.object(ns, "procfs_is_real")) if absent \
            else (contextlib.nullcontext(), contextlib.nullcontext())
        with there[0], there[1], mock.patch("os.readlink", side_effect=denied), \
                self.assertRaises(process_ancestry.Unreadable):
            process_ancestry.namespace_facts()

    def test_a_parent_that_cannot_be_read_says_why_and_the_way_out(self):
        table = Table({10: (9, ["bash"]), 9: (8, ["sudo"])}, unreadable=(9,))
        text = process_ancestry.signal(10, table)
        self.assertIn("parent process 9 could not be read", text)
        if os.path.isdir("/proc/self"):
            self.assertIn("hidepid=1", text)
            self.assertIn("run the step from a shell whose parent processes you own, or as the parent's user", text)

    def test_the_chain_ends_clear_or_unreadable_by_the_namespace(self):
        table = Table({10: (1, ["bash"]), 1: (0, ["init"])})
        self.assertEqual(process_ancestry.walk(table, 10, hides=lambda: False), (None, None))
        self.assertEqual(process_ancestry.walk(table, 10, hides=lambda: True), ("unreadable", 0))
        self.assertEqual(process_ancestry.walk(Table({}), 0, hides=lambda: True), ("unreadable", 0))  # getppid() is 0
        self.assertEqual(process_ancestry.walk(Table({}), 0, hides=lambda: False), (None, None))
        self.assertEqual(process_ancestry.walk(Table({10: (1, ["bash"])}, unreadable=(1,)), 10, hides=lambda: True),
                         ("unreadable", 1))

    def test_a_namespace_that_cannot_be_read_is_never_a_pass(self):
        table = Table({10: (1, ["bash"]), 1: (0, ["init"])})
        with mock.patch.object(process_ancestry, "namespace_facts", side_effect=process_ancestry.Unreadable("x")):
            self.assertEqual(process_ancestry.walk(table, 10), ("unreadable", 0))

    def test_a_gone_parent_is_not_asked_of_the_namespace(self):
        """An ended parent is the daemon case (the docs name it), not a namespace one: no namespace read happens."""
        with mock.patch.object(process_ancestry, "namespace_facts", side_effect=AssertionError("read")):
            self.assertEqual(process_ancestry.walk(Table({10: (4242, ["bash"])}), 10), (None, None))

    @unittest.skipUnless(sys.platform.startswith("linux"), "/proc")
    def test_this_process_reads_its_own_namespace_facts(self):
        facts = process_ancestry.namespace_facts()
        self.assertIsInstance(facts[0], int)
        self.assertEqual(len(facts), 4)
        self.assertFalse(facts[3], "this process's own /proc names it by its own pid")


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

    def test_a_chain_that_loops_says_so_and_stays_a_refusal(self):
        loop = Table({10: (9, ["bash"]), 9: (10, ["bash"])})
        self.assertIn("runs in a circle: the system gave a finished program's number to a new one; run the step again",
                      process_ancestry.signal(10, loop))

    def test_a_chain_that_is_too_long_says_so_and_stays_a_refusal(self):
        long = Table({pid: (pid + 1, ["bash"]) for pid in range(100, 100 + 3 * process_ancestry.MAX_HOPS)})
        self.assertIn(f"the line of parent processes is longer than {process_ancestry.MAX_HOPS}",
                      process_ancestry.signal(100, long))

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
            with mock.patch.object(os, "name", "posix"):  # on Windows the reader is the process table, not ps
                read = process_ancestry.reader()
            self.assertIn("could not be read", process_ancestry.signal(read=read))

    def test_windows_reads_the_script_of_a_node_run_agent_and_never_passes_one_it_cannot_read(self):
        lines = {301: '"C:\\Program Files\\nodejs\\node.exe" C:\\u\\@anthropic-ai\\claude-code\\cli.js --x',
                 302: 'node.exe C:\\u\\npm\\gemini.js', 303: '"C:\\n\\node.exe" C:\\u\\opencode', 304: "node.exe C:\\app\\server.js"}
        for pid, agent in ((301, "claude"), (302, "gemini"), (303, "opencode"), (304, None)):
            table = {400: (pid, "bash.exe"), pid: (200, "node.exe"), 200: (4, "explorer.exe")}
            with self.subTest(pid=pid), mock.patch.object(os, "name", "nt"), \
                    mock.patch.object(process_ancestry, "windows_table", return_value=table), \
                    mock.patch.object(process_ancestry, "windows_command_line", side_effect=lambda p: lines[p]):
                result = process_ancestry.walk(process_ancestry.reader(), 400, hides=lambda: False)
                self.assertEqual(result, ("agent", agent) if agent else (None, None))
        table = {400: (301, "bash.exe"), 301: (200, "node.exe"), 200: (4, "explorer.exe")}
        with mock.patch.object(os, "name", "nt"), mock.patch.object(process_ancestry, "windows_table",
                                                                     return_value=table), \
                mock.patch.object(process_ancestry, "windows_command_line",
                                  side_effect=process_ancestry.Unreadable("denied")):
            self.assertEqual(process_ancestry.walk(process_ancestry.reader(), 400, hides=lambda: False),
                             ("unreadable", 301))

    def test_the_words_of_a_windows_command_line(self):
        self.assertEqual(process_ancestry.command_words('"C:\\a b\\node.exe" x.js "y z"'),
                         ["C:\\a b\\node.exe", "x.js", "y z"])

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
