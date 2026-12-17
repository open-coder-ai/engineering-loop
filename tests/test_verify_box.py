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
import time
import unittest
from unittest import mock

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import verify_box  # noqa: E402
import verify_box_env  # noqa: E402
import verify_box_scan  # noqa: E402
import verify_box_sys  # noqa: E402

BOX = os.path.join(SCRIPTS, "verify_box.py")
FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "verify_box")
READY, WHY = verify_box.available()
POLICY_DATA = verify_box.load_policy()
NOT_HERE = f"the verify box is not available here: {WHY}"
# Run the launcher with one of its functions replaced, as a wrapper the box is applied in (not a hook of the product).
PATCHED = ("import sys; sys.path.insert(0, {scripts!r}); import verify_box; {patch}; "
           "sys.exit(verify_box.main(sys.argv[1:]))")
LANDLOCK_TCP = "verify_box.private_network_works = lambda: False"
UNAVAILABLE = "verify_box.available = lambda: (False, 'stubbed: no Landlock')"
HOME_FOLDERS = (".ssh", ".aws", ".gnupg", ".config/gh", ".kube", ".cache/git", ".config/gcloud",
                ".config/github-copilot", ".local/share/keyrings", ".password-store", ".azure", ".config/glab-cli")


def results(text):
    """Return a command's error stream without run times and without the box's one line."""
    text = "".join(line for line in text.splitlines(True) if not line.startswith(verify_box.PREFIX + "on ("))
    return re.sub(r" in \d+\.\d+s", "", text)


def mptcp_listener():
    """Start an MPTCP server on 127.0.0.1; return it, or None where the kernel has no MPTCP."""
    try:
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM, 262)
    except OSError:
        return None
    server.bind(("127.0.0.1", 0))
    server.listen()
    return server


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

    BASE_DIR = None  # where the base folder is made (the system's temp folder unless a test class says)

    def setUp(self):
        """Lay the folders out under one base folder that the box does not grant."""
        self.base = os.path.realpath(tempfile.mkdtemp(dir=self.BASE_DIR))
        self.addCleanup(shutil.rmtree, self.base, True)
        for name in ("checkout", "tmp", "home", "outside"):
            os.makedirs(os.path.join(self.base, name))
        self.checkout, self.home = os.path.join(self.base, "checkout"), os.path.join(self.base, "home")
        shutil.copy(os.path.join(FIXTURES, "probe.py"), self.checkout)
        self.env = {**os.environ, "HOME": self.home, "USERPROFILE": self.home, "TMPDIR": os.path.join(self.base, "tmp")}
        for name in ("PYTHONPATH", "GIT_CONFIG_GLOBAL", *verify_box_env.credential_names(self.env, POLICY_DATA)):
            self.env.pop(name, None)  # credential names too: the box removes them and adds a clause to its line

    def shown(self, namespace):
        """Return (tmp, shm): whether the box shows its own folders at /tmp and /dev/shm here. Not at /tmp when the
        checkout is under it (it would vanish); not at all without a mount namespace."""
        system, shared = os.path.realpath("/tmp"), os.path.realpath("/dev/shm")
        works = verify_box.private_network_works() if namespace else verify_box.private_tmp_works(system)
        return works and not verify_box.inside(self.base, system), works and os.path.isdir(shared)

    def run_command(self, words, boxed=True, patch=None, cwd=None, checkout=None, options=()):
        """Run words in the checkout, in the box (through a patch when given) or not; return the result."""
        prefix = []
        if boxed:
            prefix = [sys.executable, BOX] if patch is None else [
                sys.executable, "-c", PATCHED.format(scripts=SCRIPTS, patch=patch)]
            prefix += ["--checkout", checkout or self.checkout, *options, "--"]
        return subprocess.run(prefix + words, cwd=cwd or self.checkout, env=self.env, capture_output=True, text=True,
                              timeout=120, check=False)

    def probe(self, *actions, patch=None, options=()):
        """Run the probe in the box; return what each action met."""
        result = self.run_command([sys.executable, "probe.py", *actions], patch=patch, options=options)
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
        self.assertEqual(len(actions), 22)
        for action in actions + [f"read:{self.home}"]:
            self.assertIn("PermissionError", met[action], action)
        self.assertEqual(met[f"read:{cache}"], "done")  # a listed cache stays readable

    def test_writes_stay_open_in_the_checkout_the_boxs_own_temp_folder_and_dev(self):
        met = self.probe(f"write:{os.path.join(self.checkout, 'x')}", "write:/dev/null")
        self.assertEqual(set(met.values()), {"done"}, met)
        result = self.run_command(["sh", "-c", 'echo x > "$TMPDIR/x" && echo done'])
        self.assertEqual(result.stdout, "done\n", result.stderr)


@unittest.skipUnless(READY, NOT_HERE)
class PrivateTemp(Layout):
    """The box makes its own temp folder for each run, grants only that, and points TMPDIR and the JVM at it."""

    def box_tmpdir(self):
        """Return TMPDIR as a boxed command sees it."""
        return self.run_command(["sh", "-c", "printf %s \"$TMPDIR\""]).stdout

    def test_tmpdir_names_a_new_private_folder_made_in_the_temp_folder_the_caller_had(self):
        parent = os.path.join(self.base, "tmp")
        first, second = [self.run_command(["sh", "-c", 'printf "%s %s" "$TMPDIR" "$(stat -c %a "$TMPDIR")"']).stdout
                         for _ in range(2)]
        for folder, mode in (first.split(), second.split()):
            self.assertEqual(os.path.dirname(folder), parent)
            self.assertTrue(os.path.basename(folder).startswith("verify-box-"), folder)
            self.assertEqual(mode, "700")
        self.assertNotEqual(first, second)

    def test_a_command_writes_in_its_temp_folder_and_not_in_the_folder_that_was_made_in(self):
        self.env["PARENT"] = os.path.join(self.base, "tmp")
        script = 'echo x > "$TMPDIR/a" && echo in; echo x > "$PARENT/b" || echo refused'
        result = self.run_command(["sh", "-c", script])
        self.assertEqual(result.stdout, "in\nrefused\n", result.stderr)
        self.assertIn("Permission denied", result.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.base, "tmp", "b")))

    def test_the_temp_variables_a_caller_set_follow_the_folder(self):
        self.env.update(TMP=os.path.join(self.base, "tmp"), TEMP=os.path.join(self.base, "tmp"))
        words = self.run_command(["sh", "-c", 'printf "%s\\n%s\\n%s" "$TMPDIR" "$TMP" "$TEMP"']).stdout.split("\n")
        self.assertEqual(len(set(words)), 1, words)
        self.assertNotEqual(words[0], os.path.join(self.base, "tmp"))

    def test_the_jvm_is_told_to_use_it_and_keeps_the_options_the_caller_had(self):
        self.env["JAVA_TOOL_OPTIONS"] = "-Dkept=yes"
        text = self.run_command(["sh", "-c", 'printf "%s\\n%s" "$TMPDIR" "$JAVA_TOOL_OPTIONS"']).stdout
        folder, options = text.split("\n")
        self.assertEqual(options, f"-Dkept=yes -Djava.io.tmpdir={folder}")
        self.env.pop("JAVA_TOOL_OPTIONS")
        text = self.run_command(["sh", "-c", 'printf "%s\\n%s" "$TMPDIR" "$JAVA_TOOL_OPTIONS"']).stdout
        self.assertEqual(text, f"{text.split(chr(10))[0]}\n-Djava.io.tmpdir={text.split(chr(10))[0]}")

    def test_a_jvm_writes_its_temp_files_in_the_box_as_it_does_without_it(self):
        if shutil.which("java") is None:
            self.skipTest("no java here")
        with open(os.path.join(self.checkout, "J.java"), "w", encoding="utf-8") as handle:
            handle.write("public class J { public static void main(String[] a) throws Exception {"
                         " java.nio.file.Files.createTempFile(\"x\", \"y\"); System.out.println(\"ok\"); } }\n")
        self.env.pop("JAVA_TOOL_OPTIONS", None)
        for boxed in (False, True):
            result = self.run_command(["java", "J.java"], boxed=boxed)
            self.assertEqual((result.returncode, result.stdout), (0, "ok\n"), (boxed, result.stderr))

    def test_a_temp_folder_that_cannot_be_made_stops_the_box(self):
        refuse = "import tempfile; tempfile.mkdtemp = lambda *a, **k: (_ for _ in ()).throw(OSError(13, 'no'))"
        result = self.run_command([sys.executable, "-c", "print('ran')"], patch=refuse)
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertIn("error: cannot check: the verify box could not be set up", result.stderr)


@unittest.skipUnless(READY, NOT_HERE)
class HardCodedTmp(Layout):
    """Where it can be done the box shows its own temp folder at /tmp, so a hard-coded /tmp works and the real one
    is out of reach; elsewhere /tmp is refused and the line says so."""

    BASE_DIR = "/var/tmp" if os.path.isdir("/var/tmp") and os.access("/var/tmp", os.W_OK) else None

    def setUp(self):
        """Skip where the checkout would be under /tmp, which the box then leaves alone."""
        super().setUp()
        if verify_box.inside(self.base, os.path.realpath("/tmp")):
            self.skipTest("no writable folder outside /tmp to make the checkout in")
        self.marker = f"verify-box-test-{os.getpid()}"
        self.real = os.path.join("/tmp", self.marker)
        with open(self.real, "w", encoding="utf-8") as handle:
            handle.write("real")
        self.addCleanup(lambda: os.path.exists(self.real) and os.remove(self.real))

    def forms(self):
        """Return the patches (None: the namespace form) of the forms that can show a folder at /tmp here."""
        system = os.path.realpath("/tmp")
        found = [LANDLOCK_TCP] if verify_box.private_tmp_works(system) else []
        return found + ([None] if verify_box.private_network_works() else [])

    def test_a_hard_coded_tmp_path_is_written_in_the_boxs_folder_and_the_real_tmp_stays_out_of_reach(self):
        forms = self.forms()
        if not forms:
            self.skipTest("this machine allows no mount namespace")
        script = (f"echo x > /tmp/{self.marker}-new && echo wrote; ls /tmp; cat /tmp/{self.marker} 2>&1; "
                  f'test "$(ls /tmp)" = "{self.marker}-new" && echo only-ours')
        for patch in forms:
            result = self.run_command(["sh", "-c", script], patch=patch)
            self.assertEqual(result.stdout.split("\n")[0], "wrote", (patch, result.stderr))
            self.assertIn("only-ours", result.stdout, patch)
            self.assertNotIn("real", result.stdout, patch)
            self.assertFalse(os.path.exists(f"/tmp/{self.marker}-new"), patch)
            self.assertNotIn("no private /tmp", result.stderr, patch)

    def test_tmpdir_is_tmp_when_the_callers_temp_folder_was_tmp_and_no_jvm_option_is_added(self):
        forms = self.forms()
        if not forms:
            self.skipTest("this machine allows no mount namespace")
        self.env["TMPDIR"] = "/tmp"
        self.env.pop("JAVA_TOOL_OPTIONS", None)
        for patch in forms:
            result = self.run_command(["sh", "-c", 'printf "%s|%s" "$TMPDIR" "$JAVA_TOOL_OPTIONS"'], patch=patch)
            self.assertEqual(result.stdout, "/tmp|", patch)

    def test_a_java_program_using_tmp_runs_in_the_box(self):
        forms = self.forms()
        if shutil.which("java") is None or not forms:
            self.skipTest("no java here, or no mount namespace")
        with open(os.path.join(self.checkout, "J.java"), "w", encoding="utf-8") as handle:
            handle.write("public class J { public static void main(String[] a) throws Exception {"
                         " java.nio.file.Files.createTempFile(java.nio.file.Paths.get(\"/tmp\"), \"x\", \"y\");"
                         " System.out.println(\"ok\"); } }\n")
        self.env["TMPDIR"] = "/tmp"
        self.env.pop("JAVA_TOOL_OPTIONS", None)
        for patch in forms:
            result = self.run_command(["java", "J.java"], patch=patch)
            self.assertEqual((result.returncode, result.stdout), (0, "ok\n"), (patch, result.stderr))

    def test_where_no_folder_can_be_shown_the_line_says_so_and_tmp_is_refused_and_the_jvm_is_pointed_at_the_folder(self):
        patch = LANDLOCK_TCP + "; verify_box.private_tmp_works = lambda target: False"
        self.env.pop("JAVA_TOOL_OPTIONS", None)
        script = f'echo x > /tmp/{self.marker}-new || echo refused; printf "%s" "$JAVA_TOOL_OPTIONS"'
        result = self.run_command(["sh", "-c", script], patch=patch)
        self.assertEqual(result.stdout.split("\n")[0], "refused", result.stderr)
        self.assertTrue(result.stdout.split("\n")[1].startswith("-Djava.io.tmpdir="), result.stdout)
        self.assertEqual(result.stderr.splitlines()[0],
                         verify_box.line(False, verify_box.abi(), True, git=[], tmp=False, shm=False))

    def test_dev_shm_is_the_boxs_own_and_the_real_one_is_out_of_reach(self):
        forms = self.forms()
        if not forms or not os.path.isdir("/dev/shm"):
            self.skipTest("no mount namespace here, or no /dev/shm")
        real = f"/dev/shm/{self.marker}"
        with open(real, "w", encoding="utf-8") as handle:
            handle.write("real")
        self.addCleanup(lambda: os.path.exists(real) and os.remove(real))
        script = f"echo x > /dev/shm/{self.marker}-new && echo wrote; ls /dev/shm; cat {real} 2>&1"
        for patch in forms:
            result = self.run_command(["sh", "-c", script], patch=patch)
            self.assertEqual(result.stdout.split("\n")[0], "wrote", (patch, result.stderr))
            self.assertNotIn(self.marker + "\n", result.stdout.replace(self.marker + "-new", ""), patch)
            self.assertNotIn("real", result.stdout, patch)
            self.assertFalse(os.path.exists(f"/dev/shm/{self.marker}-new"), patch)
            self.assertNotIn("no private /dev/shm", result.stderr, patch)

    def test_python_shared_memory_works_in_the_box(self):
        forms = self.forms()
        if not forms:
            self.skipTest("no mount namespace here")
        code = ("from multiprocessing import shared_memory as s; m = s.SharedMemory(create=True, size=8); "
                "m.close(); m.unlink(); print('ok')")
        for patch in forms:
            result = self.run_command([sys.executable, "-c", code], patch=patch)
            self.assertEqual(result.stdout, "ok\n", (patch, result.stderr))

    def test_where_no_folder_can_be_shown_the_line_names_the_real_dev_shm(self):
        patch = LANDLOCK_TCP + "; verify_box.private_tmp_works = lambda target: False"
        result = self.run_command(["true"], patch=patch)
        self.assertEqual(result.stderr.splitlines()[0], verify_box.line(False, verify_box.abi(), True, git=[], tmp=False,
                                                                        shm=False))
        self.assertIn("no private /dev/shm here: the command reads and writes the real, shared one", result.stderr)

    def test_a_temp_folder_under_dev_shm_still_works_and_the_line_names_the_real_dev_shm(self):
        if not os.path.isdir("/dev/shm") or not os.access("/dev/shm", os.W_OK):
            self.skipTest("no writable /dev/shm")
        folder = os.path.join("/dev/shm", self.marker + "-tmp")
        os.makedirs(folder)
        self.addCleanup(shutil.rmtree, folder, True)
        self.env["TMPDIR"] = folder
        for patch in (None, LANDLOCK_TCP):
            result = self.run_command(["sh", "-c", 'echo x > "$TMPDIR/f" && echo wrote'], patch=patch)
            self.assertEqual(result.stdout, "wrote\n", (patch, result.stderr))
            if patch is None and not verify_box.private_network_works():
                continue
            self.assertIn("no private /dev/shm here", result.stderr, patch)

    def test_a_checkout_under_dev_shm_stays_visible(self):
        if not os.path.isdir("/dev/shm") or not os.access("/dev/shm", os.W_OK):
            self.skipTest("no writable /dev/shm")
        under = os.path.realpath(tempfile.mkdtemp(dir="/dev/shm"))
        self.addCleanup(shutil.rmtree, under, True)
        with open(os.path.join(under, "f"), "w", encoding="utf-8") as handle:
            handle.write("seen")
        for patch in self.forms():
            result = self.run_command(["sh", "-c", "cat f; echo y > g && echo wrote"], patch=patch, checkout=under,
                                      cwd=under)
            self.assertEqual(result.stdout, "seenwrote\n", (patch, result.stderr))
            self.assertIn("no private /dev/shm here", result.stderr, patch)

    def test_a_checkout_under_tmp_is_left_visible_and_the_line_says_tmp_is_not_private(self):
        under = os.path.realpath(tempfile.mkdtemp(dir="/tmp"))
        self.addCleanup(shutil.rmtree, under, True)
        result = self.run_command(["sh", "-c", "pwd"], checkout=under, cwd=under)
        self.assertEqual((result.returncode, result.stdout), (0, under + "\n"), result.stderr)
        self.assertIn("no private /tmp here", result.stderr)


@unittest.skipUnless(READY, NOT_HERE)
class Cleanup(Layout):
    """The box's temp folder goes when the command ends, with what is in it, whatever way the box ends."""

    def folders(self):
        """Return the box's folders now in the caller's temp folder."""
        return [name for name in os.listdir(os.path.join(self.base, "tmp")) if name.startswith("verify-box-")]

    def gone(self, most=0):
        """Wait until at most that many folders are left: the watcher runs after the command, and a long wait only
        means a slow machine, so the limit is far past any run and is no assertion about speed."""
        for _ in range(2400):
            if len(self.folders()) <= most:
                return
            time.sleep(0.05)
        self.fail(f"folders left: {self.folders()}")

    def test_the_folder_is_removed_with_its_contents_after_the_command_ends(self):
        script = 'echo x > "$TMPDIR/a"; mkdir "$TMPDIR/d"; echo x > "$TMPDIR/d/b"; ls "$TMPDIR" | wc -l'
        result = self.run_command(["sh", "-c", script])
        self.assertEqual(result.stdout.strip(), "2", result.stderr)
        self.gone()

    def test_the_folder_is_removed_when_the_box_stops_before_the_command(self):
        result = self.run_command(["true"], patch="verify_box.restrict = lambda *a, **k: 1 / 0")
        self.assertNotEqual(result.returncode, 0)
        self.gone()

    def test_the_folder_is_removed_when_the_box_is_not_available_for_the_home_folder(self):
        self.env["HOME"] = self.env["USERPROFILE"] = os.path.join(self.checkout, "home")
        os.makedirs(self.env["HOME"])
        self.run_command(["true"])
        self.gone()

    def test_twelve_runs_leave_no_folder_behind(self):
        for _ in range(12):
            self.assertEqual(self.run_command(["true"]).returncode, 0)
        self.gone()

    def test_the_watcher_holds_nothing_the_caller_waits_for(self):
        result = self.run_command(["sh", "-c", "echo out; echo err >&2"])
        self.assertEqual(result.stdout, "out\n")  # run() returned: the pipes were closed
        self.gone()

    def test_two_runs_at_once_keep_their_own_folders_until_each_ends(self):
        first = subprocess.Popen([sys.executable, BOX, "--checkout", self.checkout, "--", "sh", "-c",
                                  'echo up; read x; test -d "$TMPDIR" && echo kept'], stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, text=True, env=self.env, cwd=self.checkout)
        self.addCleanup(first.kill)
        self.assertEqual(first.stdout.readline(), "up\n")
        self.run_command(["true"])  # a second run starts and ends while the first is live
        self.gone(most=1)  # the second run's watcher may still be on its way
        self.assertEqual(len(self.folders()), 1)
        self.assertEqual(first.communicate("go\n")[0], "kept\n")
        first.wait()
        self.gone()


@unittest.skipUnless(READY, NOT_HERE)
class DefaultSignals(Layout):
    """A boxed command starts with the signals unboxed would give it: the launcher's own Python ignores two."""

    def test_sigpipe_and_sigxfsz_are_not_ignored(self):
        script = "grep SigIgn /proc/self/status"
        outside, inside = self.run_command(["sh", "-c", script], boxed=False), self.run_command(["sh", "-c", script])
        self.assertEqual((inside.returncode, inside.stdout), (outside.returncode, outside.stdout), inside.stderr)

    def test_a_pipe_closed_early_ends_the_writer_as_it_does_without_the_box(self):
        outcomes = []
        for boxed in (False, True):
            result = self.run_command(["sh", "-c", "yes | head -1"], boxed=boxed)
            outcomes.append((result.returncode, result.stdout, results(result.stderr)))
        self.assertEqual(outcomes[1], outcomes[0])
        self.assertEqual(outcomes[0][2], "")

    def test_a_pipeline_with_pipefail_gives_141_in_and_out(self):
        if shutil.which("bash") is None:
            self.skipTest("no bash here")
        codes = [self.run_command(["bash", "-c", "set -o pipefail; yes | head -1"], boxed=boxed).returncode
                 for boxed in (False, True)]
        self.assertEqual(codes, [141, 141])


@unittest.skipUnless(READY, NOT_HERE)
class PathFolders(Layout):
    """A program in a PATH folder below the home folder runs in the box, unless the folder is or holds a secret."""

    FOLDERS = ("bin", ".local/bin", ".cargo/bin", ".pyenv/shims", ".asdf/shims", ".volta/bin", "go/bin", ".deno/bin",
               "tools/node_modules/.bin", ".claude/hooks/refuse", "my secrets-scan/bin", ".nvm/versions/node/v1/bin")

    def program(self, folder, name="hello"):
        """Put a shell script in a folder of the home folder; return its path."""
        full = os.path.join(self.home, folder)
        os.makedirs(full, exist_ok=True)
        path = os.path.join(full, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\necho from-path\n")
        os.chmod(path, 0o700)
        return path

    def run_on_path(self, folder, boxed=True):
        """Run the program named hello with folder on PATH; return the result."""
        self.env["PATH"] = os.path.join(self.home, folder) + os.pathsep + os.environ["PATH"]
        return self.run_command(["hello"], boxed=boxed)

    def test_programs_in_path_folders_below_the_home_folder_run_as_they_do_without_the_box(self):
        for folder in self.FOLDERS:
            self.program(folder)
            outside, inside = self.run_on_path(folder, False), self.run_on_path(folder)
            self.assertEqual((outside.returncode, outside.stdout), (0, "from-path\n"), folder)
            self.assertEqual((inside.returncode, inside.stdout), (0, "from-path\n"), (folder, inside.stderr))

    def test_a_path_folder_that_is_or_holds_a_secret_is_not_granted(self):
        for folder in (".ssh", ".config/gh", ".aws/bin", ".local", ".config", ".local/share/keyrings", ".kube/x/bin",
                       ".azure", ".password-store", ".config/glab-cli", ".config/other", ".local/share/other"):
            self.program(folder)
            result = self.run_on_path(folder)
            self.assertNotEqual(result.stdout, "from-path\n", folder)

    def put(self, path, text="x", mode=0o600):
        """Write a file under the home folder."""
        full = os.path.join(self.home, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.chmod(full, mode)

    def test_a_path_folder_that_holds_something_secret_like_is_not_granted_and_the_line_says_so(self):
        cases = {"bin": ["token.json", "mycred", "sub/deep/secrets", "a/b/c/.env", "credentials", ".gitlab_token"],
                 "proj": [".env", ".env.production", ".envrc"]}
        for folder, names in cases.items():
            for name in names:
                path = os.path.join(folder, name)
                self.put(path)
                self.program(folder)
                result = self.run_on_path(folder)
                self.assertNotEqual(result.stdout, "from-path\n", path)
                self.assertIn(f"PATH folder ~/{folder} is not granted", result.stderr, path)
                os.remove(os.path.join(self.home, path))

    def test_programs_with_secret_like_names_and_ordinary_data_files_do_not_stop_the_grant(self):
        self.put("bin/git-credential-helper", "#!/bin/sh\n", 0o700)
        self.put("bin/tokenize", "#!/bin/sh\n", 0o700)
        self.put("bin/README.md", "r")
        self.put("bin/lib/helpers.py", "x")
        self.program("bin")
        result = self.run_on_path("bin")
        self.assertEqual((result.returncode, result.stdout), (0, "from-path\n"), result.stderr)
        self.assertNotIn("not granted", result.stderr)

    def test_a_path_folder_with_too_many_entries_to_look_through_is_not_granted(self):
        self.program("bin")
        with mock.patch.object(verify_box_scan, "SCAN_ENTRIES", 3):
            for index in range(5):
                self.put(f"bin/f{index}")
            folders, notes = verify_box.path_folders(self.home, [], os.path.join(self.home, "bin"), [], [])
        self.assertEqual(folders, [])
        self.assertIn("more than 3 entries", notes[0])

    def test_a_secret_below_the_scan_depth_or_under_another_kind_of_name_keeps_the_folder_out(self):
        cases = {"b1": [("a/b/c/d/e/.env", 0o600), ("a/b/c/d/e/f", 0o600)], "b2": [("api_token", 0o700), ("x.pem", 0o700)],
                 "b3": [("my_secrets/f", 0o600)], "b4": [("aws_creds/f", 0o600)], "b5": [("id_rsa", 0o700)],
                 "b6": [("server.key", 0o700)], "b7": [("api_token", 0o700)], "b8": [("a/b/c/d/e/plain.txt", 0o600)]}
        for folder, files in cases.items():
            for name, mode in files:
                self.put(os.path.join(folder, name), "data", mode)
            self.program(folder)
            result = self.run_on_path(folder)
            self.assertNotEqual(result.stdout, "from-path\n", folder)
            self.assertIn(f"PATH folder ~/{folder} is not granted", result.stderr, folder)

    def test_a_program_with_a_secret_like_name_runs_whatever_its_execute_bit_says(self):
        self.put("bin/api_token", "#!/bin/sh\necho x\n", 0o600)
        self.put("bin/git-credential-helper", "#!/bin/sh\n", 0o600)
        self.program("bin")
        result = self.run_on_path("bin")
        self.assertEqual((result.returncode, result.stdout), (0, "from-path\n"), result.stderr)

    def test_a_folder_the_policy_already_grants_gets_no_note(self):
        self.program(".cargo/bin")
        result = self.run_on_path(".cargo/bin")
        self.assertEqual((result.returncode, result.stdout), (0, "from-path\n"), result.stderr)
        self.assertNotIn("not granted", result.stderr)

    def test_the_look_stops_at_the_entry_cap_and_does_not_list_the_rest(self):
        self.program("bin")
        for index in range(20):
            self.put(f"bin/f{index}")
        listed = []
        real = os.scandir

        def counting(path):
            """Wrap the real scandir and note how many entries are taken from it."""
            handle = real(path)

            class Wrapped:
                """Give out the entries and count them."""

                def __enter__(self):
                    return self

                def __exit__(self, *error):
                    handle.close()

                def __iter__(self):
                    for item in handle:
                        listed.append(item)
                        yield item
            return Wrapped()
        with mock.patch.object(verify_box_scan, "SCAN_ENTRIES", 3), mock.patch.object(verify_box.os, "scandir", counting):
            found = verify_box.holds_secret(os.path.join(self.home, "bin"), [], [])
        self.assertIn("more than 3 entries", found)
        self.assertLessEqual(len(listed), 4)

    ELF = b"\x7fELF\x02\x01\x01" + bytes(9)

    def test_only_a_real_script_line_or_binary_header_makes_a_file_a_program(self):
        folder = os.path.join(self.base, "heads")
        os.makedirs(folder)
        cases = {b"#!/bin/sh\n": True, b"#! /usr/bin/env python3\n": True, self.ELF: True, bytes.fromhex("cffaedfe") + bytes(12): True,
                 b"MZk3JhbGciOiJIUzI1NiJ9": False, b"#!AKIAIOSFODNN7EXAMPLE": False, b"#!": False,
                 b"\x7fELFsecret-key-material": False, b"\x7fELF\x09\x01\x01" + bytes(9): False, b"{}": False, b"": False}
        for index, (head, expected) in enumerate(cases.items()):
            path = os.path.join(folder, f"f{index}")
            with open(path, "wb") as handle:
                handle.write(head)
            self.assertEqual(verify_box.is_program(path), expected, head)

    def test_tools_that_are_links_to_binaries_run_whatever_their_names(self):
        target = os.path.join(self.home, "real", "tool")
        self.put("real/tool", "", 0o700)
        with open(target, "wb") as handle:
            handle.write(self.ELF + b"\x00" * 64)
        os.makedirs(os.path.join(self.home, "pipx"))
        names = ("credstash", "git-credential-manager", "jsonwebtoken", "tokenizer", "secretstorage", "passwd", "tokei")
        for name in names:
            os.symlink(target, os.path.join(self.home, "pipx", name))
        self.program("pipx")
        os.makedirs(os.path.join(self.home, "pipx", "node_modules", "jsonwebtoken"))
        folders, notes = verify_box.path_folders(self.home, [], os.path.join(self.home, "pipx"), [], [])
        self.assertEqual((folders, notes), ([os.path.join(self.home, "pipx")], []))
        result = self.run_on_path("pipx")
        self.assertEqual((result.returncode, result.stdout), (0, "from-path\n"), result.stderr)

    def test_a_flat_folder_of_links_to_tools_is_granted_whole(self):
        target = os.path.join(self.home, "real", "tool")
        self.put("real/tool", "", 0o700)
        with open(target, "wb") as handle:
            handle.write(self.ELF + b"\x00" * 64)
        for name in ("cargo", "cargo-clippy", "rustfmt", "rg", "fd", "go", "gofmt", "brew", "git-lfs", "gh", "jq",
                     "credential-helper", "token-bucket", "secret-tool"):
            os.makedirs(os.path.join(self.home, "flat"), exist_ok=True)
            os.symlink(target, os.path.join(self.home, "flat", name))
        folders, notes = verify_box.path_folders(self.home, [], os.path.join(self.home, "flat"), [], [])
        self.assertEqual((len(folders), notes), (1, []))

    def test_a_link_named_like_a_secret_that_points_to_data_keeps_the_folder_out(self):
        self.put("real/data.txt", "key material", 0o600)
        os.makedirs(os.path.join(self.home, "links"))
        os.symlink(os.path.join(self.home, "real", "data.txt"), os.path.join(self.home, "links", "api_token"))
        folders, notes = verify_box.path_folders(self.home, [], os.path.join(self.home, "links"), [], [])
        self.assertEqual(folders, [])
        self.assertIn("api_token", notes[0])

    def test_a_path_folder_in_a_folder_that_holds_credentials_is_not_granted(self):
        policy = verify_box.load_policy()
        secrets = [os.path.realpath(os.path.join(self.home, path)) for path in policy["secrets"]]
        for path in (".config/other", ".local/share/x", ".docker/bin", ".gradle/x", ".m2/x"):
            os.makedirs(os.path.join(self.home, path))
            folders, notes = verify_box.path_folders(self.home, secrets, os.path.join(self.home, path),
                                                     policy["secret_words"], policy["secret_names"])
            self.assertEqual(folders, [], path)
            self.assertIn("holds credentials", notes[0], path)

    def test_a_path_folder_is_read_only_and_the_home_folder_itself_is_not_granted(self):
        self.program("bin")
        self.env["PATH"] = os.path.join(self.home, "bin") + os.pathsep + self.home + os.pathsep + os.environ["PATH"]
        with open(os.path.join(self.home, "other.txt"), "w", encoding="utf-8") as handle:
            handle.write("o")
        met = self.probe(f"write:{os.path.join(self.home, 'bin', 'new')}", f"read:{os.path.join(self.home, 'other.txt')}")
        self.assertEqual({value.split(":")[0] for value in met.values()}, {"PermissionError"}, met)


@unittest.skipUnless(READY, NOT_HERE)
class Network(Layout):
    """The two forms of the network stop, measured on a server the test starts on 127.0.0.1 (decision D1)."""

    def test_a_private_network_keeps_loopback_working(self):
        if not verify_box.private_network_works():
            self.skipTest("a private network namespace is refused here; the Landlock form is tested below")
        result = self.run_command([sys.executable, "probe.py", "own_server:"])
        self.assertEqual(json.loads(result.stdout), {"own_server:": "done"})
        tmp, shm = self.shown(True)
        self.assertEqual(result.stderr, verify_box.line(True, verify_box.abi(), True, git=[], tmp=tmp, shm=shm) + "\n")

    def test_without_it_every_ip_socket_is_refused_loopback_too_and_the_line_says_so(self):
        result = self.run_command([sys.executable, "probe.py", "own_server:"], patch=LANDLOCK_TCP)
        self.assertIn("PermissionError", json.loads(result.stdout)["own_server:"])
        tmp, shm = self.shown(False)
        self.assertEqual(result.stderr,
                         verify_box.line(False, verify_box.abi(), True, git=[], tmp=tmp, shm=shm) + "\n")

    def forms(self):
        """Return the patches for the forms this machine can run: the Landlock one always, the namespace one if made."""
        return [LANDLOCK_TCP] + ([None] if verify_box.private_network_works() else [])

    def test_udp_to_a_listener_outside_arrives_without_the_box_and_not_in_it(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as listening:
            listening.bind(("127.0.0.1", 0))
            listening.settimeout(3)
            action = f"udp:{listening.getsockname()[1]}"
            unboxed = self.run_command([sys.executable, "probe.py", action], boxed=False)
            self.assertEqual(json.loads(unboxed.stdout), {action: "done"})
            self.assertEqual(listening.recvfrom(16)[0], b"ping")  # the control: it arrives without the box
            listening.settimeout(1)
            for patch in self.forms():
                self.probe(action, patch=patch)
                with self.assertRaises(socket.timeout, msg=patch):
                    listening.recvfrom(16)

    def test_mptcp_to_a_listener_outside_is_stopped_in_both_forms(self):
        server = mptcp_listener()
        if server is None:
            self.skipTest("this kernel has no MPTCP")
        self.addCleanup(server.close)
        action = f"mptcp:{server.getsockname()[1]}"
        unboxed = self.run_command([sys.executable, "probe.py", action], boxed=False)
        self.assertEqual(json.loads(unboxed.stdout), {action: "done"})  # reachable without the box
        for patch in self.forms():
            self.assertNotEqual(self.probe(action, patch=patch)[action], "done", patch)

    def test_sockets_inherited_from_outside_are_closed(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as listening:
            listening.bind(("127.0.0.1", 0))
            listening.settimeout(3)
            sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.addCleanup(sender.close)
            sender.connect(listening.getsockname())
            action = f"send_fd:{sender.fileno()}"
            for patch, boxed in ((None, False), *[(patch, True) for patch in self.forms()]):
                prefix = [sys.executable, "probe.py", action]
                if boxed:
                    prefix = [sys.executable, "-c", PATCHED.format(scripts=SCRIPTS, patch=patch or "pass"),
                              "--checkout", self.checkout, "--", *prefix]
                done = subprocess.run(prefix, cwd=self.checkout, env=self.env, capture_output=True, text=True,
                                      timeout=60, check=False, pass_fds=(sender.fileno(),))
                met = json.loads(done.stdout)[action]
                if not boxed:
                    self.assertEqual(met, "done")
                    self.assertEqual(listening.recvfrom(16)[0], b"ping")  # the control
                else:
                    self.assertIn("Bad file descriptor", met, patch)

    def test_io_uring_is_refused_and_socketpair_still_works(self):
        unboxed = self.run_command([sys.executable, "probe.py", "io_uring:"], boxed=False)
        if json.loads(unboxed.stdout)["io_uring:"] != "done":
            self.skipTest("io_uring is off here without the box too")
        for patch in (LANDLOCK_TCP, None):
            met = self.probe("io_uring:", "unix_pair:", patch=patch)
            self.assertNotEqual(met["io_uring:"], "done", patch)
            self.assertEqual(met["unix_pair:"], "done", patch)


@unittest.skipUnless(READY, NOT_HERE)
class ThirtyTwoBit(Layout):
    """A 32-bit program runs in the box with the same socket refusals (socketcall's socket(): every family; its
    socketpair(): every type unless --allow-unix-sockets)."""

    def test_a_32_bit_program_runs_and_its_sockets_are_filtered(self):
        built = os.path.join(self.checkout, "sock32")
        try:
            subprocess.run(["as", "--32", os.path.join(FIXTURES, "sock32.s"), "-o", built + ".o"], check=True,
                           capture_output=True)
            subprocess.run(["ld", "-m", "elf_i386", built + ".o", "-o", built], check=True, capture_output=True)
            unboxed = subprocess.run([built], capture_output=True, text=True, check=False)
        except (OSError, subprocess.CalledProcessError):
            self.skipTest("no 32-bit assembler and linker here")
        if unboxed.stdout != "hello32\n":
            self.skipTest("this kernel does not run 32-bit programs")
        self.assertEqual(unboxed.returncode, 15)  # all four made without the box
        expected = {LANDLOCK_TCP: (0, 12)}  # with the flag: unix socket() and any socketpair
        if verify_box.private_network_works():
            expected[None] = (1, 13)  # inet is allowed in the private network; socketcall socket() stays refused
        for patch, (plain, opted) in expected.items():
            for options, code in (((), plain), (("--allow-unix-sockets",), opted)):
                result = self.run_command([built], patch=patch, options=options)
                self.assertEqual((result.stdout, result.returncode), ("hello32\n", code), (patch, options))


@unittest.skipUnless(READY, NOT_HERE)
class Signals(Layout):
    """A boxed process cannot signal a process outside the box; its own children it still can."""

    def test_a_process_outside_cannot_be_signalled_where_the_abi_scopes_signals(self):
        met = self.probe(f"signal:{os.getpid()}", "own_child:", patch=LANDLOCK_TCP)
        self.assertEqual(met["own_child:"], "done")
        if verify_box.abi() >= 6:
            self.assertIn("PermissionError", met[f"signal:{os.getpid()}"])
        else:
            self.assertEqual(met[f"signal:{os.getpid()}"], "done")
            self.assertIn("signals to the user's other processes", verify_box.line(False, verify_box.abi(), True))


@unittest.skipUnless(READY, NOT_HERE)
class Refusals(Layout):
    """A checkout or temp folder that is, holds or lies in a listed secret: the box does not start (exit 2)."""

    def test_a_temp_folder_inside_a_secret_folder(self):
        os.makedirs(os.path.join(self.home, ".ssh"))
        self.env["TMPDIR"] = os.path.join(self.home, ".ssh")
        result = self.run_command([sys.executable, "-c", "print('ran')"])
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertIn("error: cannot check: the verify box will not start", result.stderr)
        self.assertIn(".ssh", result.stderr)

    def test_a_temp_folder_in_a_hidden_folder_of_the_home_folder(self):
        os.makedirs(os.path.join(self.home, ".config", "gcloud"))
        self.env["TMPDIR"] = os.path.join(self.home, ".config", "gcloud")
        result = self.run_command([sys.executable, "-c", "print('ran')"])
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertIn("hidden folder of the home folder", result.stderr)

    def test_a_checkout_inside_a_secret_folder(self):
        inner = os.path.join(self.home, ".aws", "project")
        os.makedirs(inner)
        result = self.run_command([sys.executable, "-c", "print('ran')"], checkout=inner)
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertIn(".aws", result.stderr)


@unittest.skipUnless(READY, NOT_HERE)
class GitConfig(Layout):
    """~/.gitconfig is readable, read-only (owner decision 19); the credential stores stay hidden."""

    def setUp(self):
        """Write a global config and the two credential store files into the home folder."""
        super().setUp()
        with open(os.path.join(self.home, ".gitconfig"), "w", encoding="utf-8") as handle:
            handle.write("[user]\n\tname = Box Tester\n\temail = box@example.invalid\n")
        for path in (".git-credentials", os.path.join(".config", "git", "credentials")):
            os.makedirs(os.path.dirname(os.path.join(self.home, path)), exist_ok=True)
            with open(os.path.join(self.home, path), "w", encoding="utf-8") as handle:
                handle.write("x")

    def test_git_reads_it_even_when_a_command_clears_git_config_global(self):
        self.env["GIT_CONFIG_GLOBAL"] = os.path.join(self.base, "tmp", "elsewhere")
        result = self.run_command(["sh", "-c", "unset GIT_CONFIG_GLOBAL; git config --global user.name"])
        self.assertEqual((result.returncode, result.stdout), (0, "Box Tester\n"), result.stderr)
        self.assertNotIn("fatal", result.stderr)

    def test_git_gives_the_same_results_in_and_out_whether_git_config_global_is_unset_or_set(self):
        with open(os.path.join(self.home, ".gitconfig"), "a", encoding="utf-8") as handle:
            handle.write(f"[init]\n\tdefaultBranch = main\n[core]\n\texcludesFile = {self.home}/ignored\n"
                         "[alias]\n\tst = status --porcelain\n")
        with open(os.path.join(self.home, "ignored"), "w", encoding="utf-8") as handle:
            handle.write("*.log\n")
        script = ("git init -q repo && cd repo && touch a.log b.txt && git status --porcelain && git st && "
                  "git symbolic-ref HEAD && git add b.txt && git -c commit.gpgsign=false commit -qm one && "
                  "git log --format=%an%n%s && git rev-parse --abbrev-ref HEAD && git diff HEAD && "
                  "git config --global user.email")
        for preset in (None, os.path.join(self.home, ".gitconfig")):
            outcomes = []
            for boxed in (False, True):
                shutil.rmtree(os.path.join(self.checkout, "repo"), True)
                if preset:
                    self.env["GIT_CONFIG_GLOBAL"] = preset
                result = self.run_command(["sh", "-c", "unset GIT_CONFIG_GLOBAL; " + script if preset is None
                                           else script], boxed=boxed)
                outcomes.append((result.returncode, result.stdout))
            self.assertEqual(outcomes[1], outcomes[0], preset)
            self.assertEqual(outcomes[0][0], 0)
            self.assertIn("?? b.txt", outcomes[0][1])
            self.assertNotIn("a.log", outcomes[0][1])  # the global ignore file is read in the box too

    def write(self, path, text):
        """Write a file under the home folder."""
        full = os.path.join(self.home, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as handle:
            handle.write(text)

    def test_included_files_and_the_hooks_folder_are_readable_and_named_on_the_line(self):
        self.write(".gitconfig", f"[include]\n\tpath = ~/.gitconfig.local\n[includeIf \"gitdir:/nowhere/\"]\n"
                                 f"\tpath = {self.home}/work/.gitconfig-work\n"
                                 f"[core]\n\thooksPath = {self.home}/.githooks\n")
        self.write(".gitconfig.local", "[user]\n\tname = Box Tester\n\temail = box@example.invalid\n")
        self.write(os.path.join("work", ".gitconfig-work"), "[user]\n\tname = Work\n")
        self.write(os.path.join(".githooks", "README"), "hooks\n")
        script = ("git init -q r && cd r && git -c commit.gpgsign=false commit -q --allow-empty -m one && "
                  "git log --format=%an && cat \"$HOME/work/.gitconfig-work\"")
        outside = self.run_command(["sh", "-c", script], boxed=False)
        inside = self.run_command(["sh", "-c", "rm -rf r; " + script])
        self.assertEqual((inside.returncode, inside.stdout), (outside.returncode, outside.stdout), inside.stderr)
        self.assertEqual(outside.returncode, 0, outside.stderr)
        for name in ("~/.gitconfig", "~/.gitconfig.local", "~/work/.gitconfig-work", "~/.githooks"):
            self.assertIn(name, inside.stderr.splitlines()[0])

    LAYOUTS = (  # (where ~/.gitconfig points, the files it needs): ordinary layouts that must work in the box
        ("[core]\n\texcludesFile = ~/.config/ignore\n", {".config/ignore": "*.log\n"}),
        ("[core]\n\texcludesFile = ~/.globalignore\n", {".globalignore": "*.log\n"}),
        ("[core]\n\texcludesFile = ~/dotfiles/ignore\n", {"dotfiles/ignore": "*.log\n"}),
        ("[core]\n\texcludesFile = ~/.gitignore_global\n",
         {"dotfiles/gi": "*.log\n", ".gitignore_global": "->dotfiles/gi"}),
        ("[core]\n\tattributesFile = ~/.attributes\n", {".attributes": "*.bin binary\n"}),
        ("[include]\n\tpath = ~/.config/myconf/work.inc\n", {".config/myconf/work.inc": "[user]\n\tname = W\n"}),
        ("[include]\n\tpath = ~/.work.inc\n", {".work.inc": "[user]\n\tname = W\n"}),
        ("[include]\n\tpath = ~/.config/work.conf\n", {".config/work.conf": "[user]\n\tname = W\n"}),
        ("[include]\n\tpath = work.inc\n", {"work.inc": "[user]\n\tname = W\n"}),
        ("[include]\n\tpath = ~/a.inc\n",
         {"a.inc": "[include]\n\tpath = ~/b.inc\n", "b.inc": "[user]\n\tname = B\n"}),
        ('[includeIf "gitdir:/nowhere/"]\n\tpath = ~/.config/work-identity\n', {".config/work-identity": "[user]\n"}),
        ('[includeIf "onbranch:main"]\n\tpath = ~/.config/branch.inc\n',
         {".config/branch.inc": "[user]\n\tname = M\n"}),
        ("[core]\n\thooksPath = ~/.hooks\n", {".hooks/README": "x\n"}),
        ("[core]\n\thooksPath = ~/.config/hooks\n", {".config/hooks/README": "x\n"}),
        ("[core]\n\thooksPath = ~/.hooks\n", {".hooks/pre-commit": "#!/bin/sh\nexit 0\n"}),
        ("[core]\n\thooksPath = ~/code/secrets-scan/hooks\n", {"code/secrets-scan/hooks/README": "x\n"}),
        ("[core]\n\thooksPath = ~/credentials-hooks\n", {"credentials-hooks/pre-commit": "#!/bin/sh\nexit 0\n"}),
        ("[core]\n\texcludesFile = ~/secretary/ignore\n", {"secretary/ignore": "*.log\n"}),
        ("[include]\n\tpath = ~/tokenizer/work.inc\n", {"tokenizer/work.inc": "[user]\n\tname = W\n"}),
        ("[alias]\n\tst = status --porcelain\n", {}),
        ("[init]\n\tdefaultBranch = trunk\n", {}),
        ("", {"xdg/git/config": "[user]\n\tname = X\n", "xdg/git/ignore": "*.log\n"}),
        ("", {"conf.ini": "[user]\n\tname = G\n\temail = g@example.invalid\n"}),  # an email: see the test
    )

    def test_ordinary_git_layouts_give_the_same_results_in_and_out(self):
        # Every layout names an email: without one git guesses it from the host's DNS name, which needs an IP
        # socket the box refuses where no private network can be made (measured on the CI runner).
        script = ("rm -rf r && git init -q r && cd r && touch a.log b.txt && git status --porcelain && "
                  "git -c commit.gpgsign=false commit -q --allow-empty -m one && git log --format=%an%n%s && "
                  "git config --get user.name; true")
        for index, (config, files) in enumerate(self.LAYOUTS):
            base = os.path.join(self.base, f"layout{index}")
            self.home = os.path.join(base, "home")
            os.makedirs(self.home)
            self.write(".gitconfig", "[user]\n\tname = T\n\temail = t@example.invalid\n" + config)
            for path, text in files.items():
                if text.startswith("->"):
                    os.symlink(os.path.join(self.home, text[2:]), os.path.join(self.home, path))
                else:
                    self.write(path, text)
                    os.chmod(os.path.join(self.home, path), 0o700)
            self.env["HOME"] = self.env["USERPROFILE"] = self.home
            self.env.pop("XDG_CONFIG_HOME", None)
            self.env.pop("GIT_CONFIG_GLOBAL", None)
            if path_named := ("xdg/git/config" in files and "xdg") or ("conf.ini" in files and "conf.ini"):
                key = "XDG_CONFIG_HOME" if path_named == "xdg" else "GIT_CONFIG_GLOBAL"
                self.env[key] = os.path.join(self.home, path_named)
            outside = self.run_command(["sh", "-c", script], boxed=False)
            inside = self.run_command(["sh", "-c", script])
            self.assertEqual(outside.returncode, 0, (index, outside.stderr))
            self.assertEqual((inside.returncode, inside.stdout), (outside.returncode, outside.stdout),
                             (index, config, inside.stderr))

    def test_a_home_whose_name_holds_git_gets_no_secret_through_git(self):
        self.home = os.path.join(self.base, "gitpod")
        os.makedirs(self.home)
        self.env["HOME"] = self.env["USERPROFILE"] = self.home
        self.write(".gitconfig", f"[core]\n\texcludesFile = {self.home}/.pypirc\n[include]\n"
                                 f"\tpath = {self.home}/.config/gcloud/x\n\tpath = {self.home}/.config/git/token\n"
                                 f"\tpath = {self.home}/.gitlab_token\n")
        for path in (".pypirc", ".config/gcloud/x", ".config/git/token", ".gitlab_token"):
            self.write(path, "[user]\n")
        paths = [os.path.join(self.home, path) for path in (".pypirc", ".config/gcloud/x", ".config/git/token",
                                                            ".gitlab_token")]
        result = self.run_command([sys.executable, "probe.py", *[f"read:{path}" for path in paths]])
        met = json.loads(result.stdout)
        self.assertEqual({value.split(":")[0] for value in met.values()}, {"PermissionError"}, met)
        named = result.stderr.split("left unreadable as secrets: ", 1)[1].split(")", 1)[0]
        self.assertEqual(sorted(named.split(", ")), ["~/.config/gcloud/x", "~/.config/git/token", "~/.gitlab_token",
                                                     "~/.pypirc"])

    def test_a_home_whose_own_name_holds_the_words_gets_no_path_refused_for_it(self):
        self.home = os.path.join(self.base, "secrets", "credentials", "token")
        os.makedirs(self.home)
        self.env["HOME"] = self.env["USERPROFILE"] = self.home
        self.write(".gitconfig", "[user]\n\tname = T\n\temail = t@example.invalid\n[core]\n"
                                 "\texcludesFile = ~/ignore\n\thooksPath = ~/hooks\n[include]\n\tpath = ~/work.inc\n")
        for path in ("ignore", "hooks/README", "work.inc"):
            self.write(path, "*.log\n" if path == "ignore" else "[user]\n\tname = W\n")
        script = "rm -rf r && git init -q r && cd r && git -c commit.gpgsign=false commit -q --allow-empty -m one"
        outside, inside = self.run_command(["sh", "-c", script], boxed=False), self.run_command(["sh", "-c", script])
        self.assertEqual((inside.returncode, inside.stdout), (outside.returncode, outside.stdout), inside.stderr)
        self.assertNotIn("left unreadable", inside.stderr)
        for name in ("~/ignore", "~/hooks", "~/work.inc"):
            self.assertIn(name, inside.stderr.splitlines()[0])

    def test_secrets_a_git_setting_names_that_the_list_did_not_hold_stay_unreadable(self):
        self.write(".config/hub", "github.com: token\n")
        self.write(".local/share/keyrings/login.keyring", "k\n")
        files = [os.path.join(self.home, ".config", "hub"), os.path.join(self.home, ".local", "share", "keyrings",
                                                                          "login.keyring")]
        for setting in (f"excludesFile = {files[0]}", f"excludesFile = {files[1]}",
                        f"hooksPath = {self.home}/.local/share", f"hooksPath = {self.home}/.local/share/keyrings",
                        f"hooksPath = {self.home}/.local", f"hooksPath = {self.home}/.config"):
            self.write(".gitconfig", f"[core]\n\t{setting}\n")
            met = self.probe(*[f"read:{path}" for path in files])
            self.assertEqual({value.split(":")[0] for value in met.values()}, {"PermissionError"}, (setting, met))

    def test_a_folder_that_holds_a_listed_secret_is_not_granted_through_git(self):
        policy = verify_box.load_policy()
        secrets = [os.path.realpath(os.path.join(self.home, path)) for path in policy["secrets"]]
        for secret in secrets:
            folder = os.path.dirname(secret)
            self.assertTrue(verify_box.denied(folder, self.home, secrets, policy["secret_words"],
                                              policy["secret_names"]), folder)
        self.assertTrue(verify_box.denied(self.home, self.home, secrets, policy["secret_words"],
                                          policy["secret_names"]))

    def test_a_git_setting_does_not_open_a_credential_file(self):
        for target in (".pypirc", ".git-credentials"):
            self.write(".gitconfig", f"[core]\n\texcludesFile = {self.home}/{target}\n")
            self.write(target, "secret\n")
            met = self.probe(f"read:{os.path.join(self.home, target)}")
            self.assertIn("PermissionError", met[f"read:{os.path.join(self.home, target)}"], target)

    def test_the_granted_git_files_cannot_be_written(self):
        self.write(os.path.join(".config", "git", "ignore"), "*.log\n")
        met = self.probe(f"write:{os.path.join(self.home, '.gitconfig')}",
                         f"write:{os.path.join(self.home, '.config', 'git', 'ignore')}")
        self.assertEqual({value.split(":")[0] for value in met.values()}, {"PermissionError"}, met)

    def test_it_is_read_only_and_the_credential_stores_stay_hidden(self):
        result = self.run_command(["git", "config", "--global", "user.name", "Changed"])
        self.assertNotEqual(result.returncode, 0)
        met = self.probe(f"read:{os.path.join(self.home, '.git-credentials')}",
                         f"read:{os.path.join(self.home, '.config', 'git', 'credentials')}")
        self.assertEqual([value.split(":")[0] for value in met.values()], ["PermissionError"] * 2, met)
        with open(os.path.join(self.home, ".gitconfig"), encoding="utf-8") as handle:
            self.assertIn("Box Tester", handle.read())


@unittest.skipUnless(READY, NOT_HERE)
class UnixSockets(Layout):
    """New unix sockets are refused unless --allow-unix-sockets is given (owner decision 18)."""

    def setUp(self):
        """Start four listeners: in the temp folder, outside every grant, in the home folder, in the checkout."""
        super().setUp()
        self.paths = [os.path.join(self.base, "tmp", "t.sock"), os.path.join(self.base, "outside", "o.sock"),
                      os.path.join(self.home, "h.sock"), os.path.join(self.checkout, "c.sock")]
        for path in self.paths:
            server = socket.socket(socket.AF_UNIX)
            server.bind(path)
            server.listen()
            self.addCleanup(server.close)

    def test_the_four_listeners_are_not_reached_by_default_and_are_with_the_flag(self):
        for patch in (None, LANDLOCK_TCP):
            met = self.probe(*[f"unix:{path}" for path in self.paths], patch=patch)
            self.assertEqual({value.split(":")[0] for value in met.values()}, {"PermissionError"}, (patch, met))
            met = self.probe(*[f"unix:{path}" for path in self.paths], patch=patch, options=["--allow-unix-sockets"])
            self.assertEqual(set(met.values()), {"done"}, (patch, met))

    def test_a_datagram_socketpair_is_refused_by_default_and_allowed_with_the_flag(self):
        path = os.path.join(self.base, "outside", "d.sock")
        listening = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        listening.bind(path)
        listening.settimeout(2)
        self.addCleanup(listening.close)
        code = ("import socket, sys; a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM); "
                "a.sendto(b'x', sys.argv[1])")
        self.assertEqual(self.run_command([sys.executable, "-c", code, path], boxed=False).returncode, 0)
        self.assertEqual(listening.recv(4), b"x")  # the control: a datagram pair reaches a socket file outside
        for patch in (None, LANDLOCK_TCP):
            refused = self.run_command([sys.executable, "-c", code, path], patch=patch)
            self.assertIn("PermissionError", refused.stderr, patch)
            with self.assertRaises(socket.timeout):
                listening.recv(4)
        stream = self.run_command([sys.executable, "-c", "import socket; socket.socketpair(); print('ok')"])
        self.assertEqual(stream.stdout, "ok\n")

    def test_the_line_names_the_way_out(self):
        self.assertIn("--allow-unix-sockets allows them", self.run_command(["true"]).stderr)

    def test_the_line_says_unix_sockets_are_reachable_with_the_flag(self):
        result = self.run_command(["true"], options=["--allow-unix-sockets"])
        self.assertIn("unix sockets: connecting to socket files outside the box", result.stderr)
        self.assertNotIn("unix sockets: connecting", self.run_command(["true"]).stderr)

    def test_ordinary_workers_still_start_and_the_ones_that_need_a_unix_listener_are_named(self):
        shutil.copy(os.path.join(FIXTURES, "kinds", "workers.py"), self.checkout)
        ways = ["pool_fork", "pool_spawn", "asyncio_subprocess", "shell_pipeline", "manager", "pool_forkserver"]
        unboxed = json.loads(self.run_command([sys.executable, "workers.py", *ways], boxed=False).stdout)
        self.assertEqual(set(unboxed.values()), {"works"}, unboxed)
        boxed = json.loads(self.run_command([sys.executable, "workers.py", *ways]).stdout)
        self.assertEqual({name: boxed[name] for name in ways[:4]}, dict.fromkeys(ways[:4], "works"))
        self.assertNotEqual(boxed["manager"], "works")  # its server listens on a unix socket: refused
        self.assertNotEqual(boxed["pool_forkserver"], "works")  # the fork server listens on one too
        opted = json.loads(self.run_command([sys.executable, "workers.py", *ways],
                                            options=["--allow-unix-sockets"]).stdout)
        self.assertEqual(set(opted.values()), {"works"}, opted)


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
        with mock.patch.object(verify_box_sys, "call", side_effect=OSError(errno.ENOSYS, "nope")), \
                mock.patch.object(verify_box.sys, "platform", "linux"):
            self.assertEqual(verify_box.available(), (False, "this kernel has no Landlock system call"))

    def test_a_container_that_refuses_it_or_a_kernel_that_turned_it_off(self):
        with mock.patch.object(verify_box.sys, "platform", "linux"):
            for code, words in ((errno.EPERM, "refused"), (errno.EOPNOTSUPP, "turned off"), (errno.EINVAL, "version")):
                with mock.patch.object(verify_box_sys, "call", side_effect=OSError(code, os.strerror(code))):
                    ready, reason = verify_box.available()
                self.assertFalse(ready)
                self.assertIn(words, reason)

    def test_a_landlock_that_cannot_stop_tcp_is_not_a_box(self):
        with mock.patch.object(verify_box_sys, "call", return_value=3), \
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
        self.assertEqual(result.stderr,
                         "verify box: not available (stubbed: no Landlock); the command ran without it\n")

    def test_a_home_folder_inside_the_checkout_is_refused_before_anything_runs(self):
        self.env["HOME"] = self.env["USERPROFILE"] = os.path.join(self.checkout, "home")
        os.makedirs(self.env["HOME"])
        result = self.run_command([sys.executable, "-c", "print('ran')"])
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertEqual(result.stderr, f"error: cannot check: the verify box will not start: --checkout "
                         f"{self.checkout} is the home folder or holds it, which is not a checkout\n")


class Line(unittest.TestCase):
    """The one line names, for the form and the ABI, what the box does not stop."""

    def test_abi_4_without_a_namespace_names_signals_and_with_unix_sockets_abstract_ones(self):
        missing = verify_box.not_stopped(False, 4, True)
        self.assertIn("signals to the user's other processes", missing)
        self.assertNotIn("abstract unix sockets outside the box", missing)
        self.assertIn("abstract unix sockets outside the box", verify_box.not_stopped(False, 4, True, unix=True))
        self.assertNotIn("abstract unix sockets outside the box", verify_box.not_stopped(True, 4, True, unix=True))

    def test_abi_6_names_the_gitconfig_and_proc_and_pathname_sockets_only_when_allowed(self):
        for namespace in (True, False):
            missing = verify_box.not_stopped(namespace, 6, True)
            self.assertEqual(len(missing), 2, missing)
            self.assertIn("~/.gitconfig", missing[0])
            self.assertIn("/proc", missing[1])
            self.assertIn("pathname sockets", verify_box.not_stopped(namespace, 6, True, unix=True)[0])

    def test_without_the_socket_filter_the_line_names_udp_mptcp_and_unix_sockets(self):
        text = verify_box.line(False, 7, False)
        for words in ("UDP, MPTCP", "Landlock's TCP rule", "pathname sockets"):
            self.assertIn(words, text)


class WordRule(unittest.TestCase):
    """A path part counts as a secret by being one (a whole word or a known name), not by holding a word."""

    HOME = "/srv/ws/home"
    ORDINARY = ("secrets-scan", "secretary", "tokenizer", "credentials-hooks", "my_secrets_scan", "tokens-lib",
                "credentialed", "secretive", "detokenize", "secret_santa", "token-bucket", "mysecret", "pretoken",
                "tokens2", "credential-helper-tests", "secretsmanager", "tokenstream", "unsecret", "secrets.d",
                "credentials.d", "token.d", "cryptokeys", "tokenomics", "secretariat", "stoken", "Tokenizer",
                "SecretaryOfState", "credentialsprovider", "tokens_test", "the-secret-garden", "secret-santa.git",
                "my token", "token's", "no-token-here", "ctokens", "secret2", "2secret", "credit", "cred",
                "key", "keys", "pass", "passwords-doc")
    PLACES = ("{}", "code/{}", "code/{}/hooks", ".config/{}", "work/{}/ignore")
    SECRET = ("secret", "secrets", "token", "tokens", "credential", "credentials", "Secrets", "TOKEN", ".token",
              ".secrets", ".gitlab_token", ".github_token", "credentials.json", "secrets.yml", "token.json")

    def denied(self, path, home=HOME):
        """Say whether verify_box refuses a path below the home folder on its words and names."""
        policy = verify_box.load_policy()
        return verify_box.denied(os.path.join(home, path), home, [], policy["secret_words"], policy["secret_names"])

    def test_an_ordinary_name_holding_a_word_is_not_refused(self):
        paths = [place.format(name) for name in self.ORDINARY for place in self.PLACES]
        self.assertGreaterEqual(len(paths), 200)
        self.assertEqual([path for path in paths if self.denied(path)], [])

    def test_a_part_that_is_a_word_or_a_known_name_is_refused(self):
        paths = [place.format(name) for name in self.SECRET for place in self.PLACES]
        self.assertEqual([path for path in paths if not self.denied(path)], [])

    def test_the_home_folders_own_name_never_counts(self):
        for home in ("/srv/secrets/home", "/srv/token/credentials", "/home/credentials", "/secrets"):
            self.assertFalse(self.denied("code/hooks", home), home)
            self.assertFalse(self.denied("secretary/ignore", home), home)
            self.assertTrue(self.denied("code/secrets/hooks", home), home)

    def test_every_listed_secret_and_the_folders_that_hold_one_are_refused(self):
        policy = verify_box.load_policy()
        secrets = [os.path.join(self.HOME, path) for path in policy["secrets"]]
        for secret in secrets:
            for path in (secret, os.path.join(secret, "inside"), os.path.dirname(secret)):
                self.assertTrue(verify_box.denied(path, self.HOME, secrets, policy["secret_words"],
                                                  policy["secret_names"]), path)
        self.assertIn(".config/hub", policy["secrets"])
        self.assertIn(".local/share/keyrings", policy["secrets"])


class Policy(unittest.TestCase):
    """verify_box.json grants no folder that holds a secret, and says why each grant is there."""

    def test_no_grant_holds_a_secret_and_every_grant_says_why(self):
        policy = verify_box.load_policy()
        self.assertEqual(len(policy["secrets"]), 22)
        for entry in policy["home_read"] + policy["home_write"]:
            self.assertTrue(entry["why"], entry)
            for secret in policy["secrets"]:
                self.assertNotEqual(os.path.commonpath([entry["path"], secret]), entry["path"], (entry, secret))
        for entry in policy["system_read"]:
            self.assertTrue(os.path.isabs(entry["path"]) and entry["why"], entry)
            self.assertNotIn(entry["path"], ("/", "/home", "/root", "/tmp", "/var", "/run"), entry)

    def test_writes_are_granted_only_to_the_checkout_the_temp_folder_dev_and_the_listed_caches(self):
        policy = verify_box.load_policy()
        here = tempfile.gettempdir()  # on one drive with the temp folder, which Windows needs of every path it compares
        rules = verify_box.grants(os.path.join(here, "nonexistent-checkout"), policy,
                                  os.path.join(here, "nonexistent-home"), 7)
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
