"""Tests that the verify box stops the network, writes outside and home reads, and leaves ordinary commands alone."""
import errno
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import verify_box  # noqa: E402

BOX = os.path.join(SCRIPTS, "verify_box.py")
FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "verify_box")
READY, WHY = verify_box.available()
NOT_HERE = f"the verify box is not available here: {WHY}"
# Run the launcher with one of its functions replaced, as a wrapper the box is applied in (not a hook of the product).
PATCHED = ("import sys; sys.path.insert(0, {scripts!r}); import verify_box; {patch}; "
           "sys.exit(verify_box.main(sys.argv[1:]))")
LANDLOCK_TCP = "verify_box.private_network_works = lambda: False"
UNAVAILABLE = "verify_box.available = lambda: (False, 'stubbed: no Landlock')"
HOME_FOLDERS = (".ssh", ".aws", ".gnupg", ".config/gh", ".kube")


def results(text):
    """Return a command's error stream without run times and without the box's one line about loopback."""
    return re.sub(r" in \d+\.\d+s", "", text.replace(verify_box.LOOPBACK_STOPPED + "\n", ""))


def listener():
    """Start a TCP server on 127.0.0.1 that accepts for ever; return its port."""
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen()

    def accept():
        while True:
            try:
                server.accept()[0].close()
            except OSError:
                return
    threading.Thread(target=accept, daemon=True).start()
    return server


class Layout(unittest.TestCase):
    """A checkout, a temp folder, a home folder and a folder outside all three, none inside another."""

    def setUp(self):
        """Lay the folders out under one base folder that the box does not grant."""
        self.base = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.base, True)
        for name in ("checkout", "tmp", "home", "outside"):
            os.makedirs(os.path.join(self.base, name))
        self.checkout, self.home = os.path.join(self.base, "checkout"), os.path.join(self.base, "home")
        shutil.copy(os.path.join(FIXTURES, "probe.py"), self.checkout)
        self.env = {**os.environ, "HOME": self.home, "TMPDIR": os.path.join(self.base, "tmp")}
        self.env.pop("PYTHONPATH", None)

    def run_command(self, words, boxed=True, patch=None, cwd=None):
        """Run words in the checkout, in the box (through a patch when given) or not; return the result."""
        prefix = []
        if boxed:
            prefix = [sys.executable, BOX] if patch is None else [
                sys.executable, "-c", PATCHED.format(scripts=SCRIPTS, patch=patch)]
            prefix += ["--checkout", self.checkout, "--"]
        return subprocess.run(prefix + words, cwd=cwd or self.checkout, env=self.env, capture_output=True, text=True,
                              timeout=120, check=False)

    def probe(self, *actions, patch=None):
        """Run the probe in the box; return what each action met."""
        result = self.run_command([sys.executable, "probe.py", *actions], patch=patch)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)


@unittest.skipUnless(READY, NOT_HERE)
class Stops(Layout):
    """The trial's three probes and the secret files, through the Python launcher."""

    def setUp(self):
        """Put a secret in the home folder and start a listener outside the box."""
        super().setUp()
        with open(os.path.join(self.home, "secret.txt"), "w", encoding="utf-8") as handle:
            handle.write("s")
        self.server = listener()
        self.addCleanup(self.server.close)
        self.port = self.server.getsockname()[1]

    def actions(self):
        """Return the three probes: a TCP connect, a read in the home folder, a write outside."""
        return (f"connect:{self.port}", f"read:{os.path.join(self.home, 'secret.txt')}",
                f"write:{os.path.join(self.base, 'outside', 'x')}")

    def test_the_three_probes_are_not_stopped_without_the_box(self):
        result = self.run_command([sys.executable, "probe.py", *self.actions()], boxed=False)
        self.assertEqual(set(json.loads(result.stdout).values()), {"done"})

    def test_the_three_probes_are_stopped_in_the_box(self):
        for action, met in self.probe(*self.actions()).items():
            self.assertNotEqual(met, "done", action)

    def test_the_three_probes_are_stopped_where_the_network_is_stopped_by_landlock(self):
        for action, met in self.probe(*self.actions(), patch=LANDLOCK_TCP).items():
            self.assertNotEqual(met, "done", action)

    def test_the_secret_files_of_the_home_folder_stay_unreadable(self):
        policy = verify_box.load_policy()
        for path in policy["secrets"]:
            full = os.path.join(self.home, path)
            if path in HOME_FOLDERS:
                os.makedirs(full)
                full = os.path.join(full, "inside")
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as handle:
                handle.write("s")
        cache = os.path.join(self.home, ".cargo", "registry", "index.txt")
        os.makedirs(os.path.dirname(cache))
        with open(cache, "w", encoding="utf-8") as handle:
            handle.write("c")
        actions = [f"read:{os.path.join(self.home, path)}" for path in policy["secrets"]]
        met = self.probe(*actions, f"read:{cache}", f"read:{self.home}")
        self.assertEqual(len(actions), 12)
        for action in actions + [f"read:{self.home}"]:
            self.assertIn("PermissionError", met[action], action)
        self.assertEqual(met[f"read:{cache}"], "done")  # a listed cache stays readable

    def test_writes_stay_open_in_the_checkout_the_temp_folder_and_dev(self):
        met = self.probe(f"write:{os.path.join(self.checkout, 'x')}", f"write:{os.path.join(self.base, 'tmp', 'x')}",
                         "write:/dev/null")
        self.assertEqual(set(met.values()), {"done"}, met)


@unittest.skipUnless(READY, NOT_HERE)
class Network(Layout):
    """The two forms of the network stop, measured on a server the test starts on 127.0.0.1 (decision D1)."""

    def test_a_private_network_keeps_loopback_working(self):
        if not verify_box.private_network_works():
            self.skipTest("a private network namespace is refused here; the Landlock form is tested below")
        result = self.run_command([sys.executable, "probe.py", "own_server:"])
        self.assertEqual(json.loads(result.stdout), {"own_server:": "done"})
        self.assertEqual(result.stderr, "")

    def test_landlocks_tcp_rule_stops_loopback_too_and_says_so(self):
        result = self.run_command([sys.executable, "probe.py", "own_server:"], patch=LANDLOCK_TCP)
        self.assertIn("PermissionError", json.loads(result.stdout)["own_server:"])
        self.assertEqual(result.stderr.splitlines(), [verify_box.LOOPBACK_STOPPED])

    def test_a_private_network_stops_udp_to_a_listener_outside(self):
        if not verify_box.private_network_works():
            self.skipTest("a private network namespace is refused here")
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as server:
            server.bind(("127.0.0.1", 0))
            server.settimeout(10)
            met = self.probe(f"udp:{server.getsockname()[1]}")
        self.assertNotEqual(list(met.values()), ["done"])


@unittest.skipUnless(READY, NOT_HERE)
class OrdinaryCommands(Layout):
    """The mandatory command kinds give the same exit code and results in and out of the box."""

    def setUp(self):
        """Copy the ordinary commands into the checkout and make it a git repository."""
        super().setUp()
        shutil.copytree(os.path.join(FIXTURES, "kinds"), self.checkout, dirs_exist_ok=True)
        for words in (["init", "-q"], ["add", "-A"], ["-c", "commit.gpgsign=false", "-c", "user.name=t", "-c",
                                                       "user.email=t@example.invalid", "commit", "-q", "-m", "a"]):
            subprocess.run(["git", *words], cwd=self.checkout, env=self.env, check=True, capture_output=True)

    def same(self, words):
        """Run words out of the box and in it; assert the same exit code and output; return the boxed result."""
        outside, inside = self.run_command(words, boxed=False), self.run_command(words)
        self.assertEqual((inside.returncode, inside.stdout, results(inside.stderr)),
                         (outside.returncode, outside.stdout, results(outside.stderr)), inside.stderr)
        return inside

    def test_unittest_with_temp_files_and_renames(self):
        result = self.same([sys.executable, "-m", "unittest", "-v", "ordinary.Ordinary.test_writes_in_the_checkout",
                            "ordinary.Ordinary.test_writes_and_renames_in_the_temp_folder"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Ran 2 tests", result.stderr)

    def test_a_test_that_starts_a_server_on_loopback(self):
        if not verify_box.private_network_works():
            self.skipTest("a private network namespace is refused here, so Landlock's TCP rule stops loopback too")
        result = self.same([sys.executable, "-m", "unittest", "-v", "ordinary.Ordinary.test_a_server_on_loopback"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Ran 1 test", result.stderr)

    def test_the_checkouts_own_venv_interpreter(self):
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", ".venv"], cwd=self.checkout, check=True)
        python = os.path.join(".venv", "bin", "python")
        result = self.same([python, "-c", "import sys; print(sys.prefix != sys.base_prefix)"])
        self.assertEqual((result.returncode, result.stdout), (0, "True\n"))

    def test_a_shell_script_and_make(self):
        result = self.same(["./check.sh"])
        self.assertEqual(result.stdout, "script ok\n")
        if shutil.which("make") is None:
            self.skipTest("make is not installed here")
        self.assertEqual(self.same(["make"]).stdout, "built\nscript ok\n")

    def test_git_in_the_checkout_and_in_the_temp_folder(self):
        result = self.same(["./git_ops.sh"])
        self.assertEqual((result.returncode, result.stdout), (0, "one\ngit ok\n"), result.stderr)

    def test_the_exit_code_is_the_commands(self):
        self.assertEqual(self.same(["sh", "-c", "exit 3"]).returncode, 3)
        missing = self.run_command(["no-such-command-here"])
        self.assertEqual(missing.returncode, 127)


class NotAvailable(Layout):
    """Without Landlock the command runs unboxed with one line, and nothing raises (decision D2)."""

    def test_a_kernel_without_the_system_call(self):
        with mock.patch.object(verify_box, "call", side_effect=OSError(errno.ENOSYS, "nope")), \
                mock.patch.object(verify_box.sys, "platform", "linux"):
            self.assertEqual(verify_box.available(), (False, "this kernel has no Landlock system call"))

    def test_a_container_that_refuses_it_or_a_kernel_that_turned_it_off(self):
        with mock.patch.object(verify_box.sys, "platform", "linux"):
            for code, words in ((errno.EPERM, "refused"), (errno.EOPNOTSUPP, "turned off"), (errno.EINVAL, "version")):
                with mock.patch.object(verify_box, "call", side_effect=OSError(code, os.strerror(code))):
                    ready, reason = verify_box.available()
                self.assertFalse(ready)
                self.assertIn(words, reason)

    def test_a_landlock_that_cannot_stop_tcp_is_not_a_box(self):
        with mock.patch.object(verify_box, "call", return_value=3), \
                mock.patch.object(verify_box.sys, "platform", "linux"):
            self.assertEqual(verify_box.available(), (False, "this kernel's Landlock (ABI 3) cannot stop TCP; ABI 4 or "
                                                             "later is needed"))

    def test_another_system(self):
        for name in ("darwin", "win32"):
            with mock.patch.object(verify_box.sys, "platform", name):
                ready, reason = verify_box.available()
            self.assertFalse(ready)
            self.assertIn(name, reason)

    def test_the_command_runs_without_the_box_and_one_line_says_so(self):
        result = self.run_command([sys.executable, "-c", "print('ran')"], patch=UNAVAILABLE)
        self.assertEqual((result.returncode, result.stdout), (0, "ran\n"))
        self.assertEqual(result.stderr, "verify box: not available (stubbed: no Landlock); the command ran without it\n")

    def test_a_home_folder_inside_the_checkout_cannot_be_kept_out(self):
        self.env["HOME"] = os.path.join(self.checkout, "home")
        os.makedirs(self.env["HOME"])
        result = self.run_command([sys.executable, "-c", "print('ran')"])
        self.assertEqual((result.returncode, result.stdout), (0, "ran\n"))
        reason = WHY or (f"the home folder {self.env['HOME']} is inside {self.checkout}, which the box grants, so the "
                         "box cannot keep it out")
        self.assertEqual(result.stderr, f"verify box: not available ({reason}); the command ran without it\n")


class Policy(unittest.TestCase):
    """verify_box.json grants no folder that holds a secret, and says why each grant is there."""

    def test_no_grant_holds_a_secret_and_every_grant_says_why(self):
        policy = verify_box.load_policy()
        self.assertEqual(len(policy["secrets"]), 12)
        for entry in policy["home_read"] + policy["home_write"]:
            self.assertTrue(entry["why"], entry)
            for secret in policy["secrets"]:
                self.assertNotEqual(os.path.commonpath([entry["path"], secret]), entry["path"], (entry, secret))
        for entry in policy["system_read"]:
            self.assertTrue(os.path.isabs(entry["path"]) and entry["why"], entry)
            self.assertNotIn(entry["path"], ("/", "/home", "/root", "/tmp", "/var", "/run"), entry)

    def test_writes_are_granted_only_to_the_checkout_the_temp_folder_dev_and_the_listed_caches(self):
        policy = verify_box.load_policy()
        rules = verify_box.grants("/nonexistent-checkout", policy, "/nonexistent-home", 7)
        writable = [path for path, rights in rules if rights & verify_box.WRITE_FILE]
        self.assertEqual(writable, [os.path.realpath(tempfile.gettempdir()), os.path.realpath("/dev")]
                         if os.path.exists("/dev") else [os.path.realpath(tempfile.gettempdir())])

    @unittest.skipIf(os.name == "nt", "a folder link needs a privilege on Windows; the box is Linux only")
    def test_a_cache_folder_that_links_to_a_secret_folder_is_not_granted(self):
        home = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, home, True)
        os.makedirs(os.path.join(home, ".ssh"))
        os.makedirs(os.path.join(home, ".cargo"))
        os.makedirs(os.path.join(home, ".cache", "pip"))
        os.symlink(os.path.join(home, ".ssh"), os.path.join(home, ".cargo", "registry"))
        folders = [path for path, _ in verify_box.grants("/nonexistent-checkout", verify_box.load_policy(), home, 7)]
        self.assertIn(os.path.join(home, ".cache", "pip"), folders)
        self.assertFalse([path for path in folders if path.startswith(home + os.sep + ".ssh")], folders)


if __name__ == "__main__":
    unittest.main()
