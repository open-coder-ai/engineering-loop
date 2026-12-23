"""The loop's own git uses gh's sign-in by itself, for github.com and its own calls only: what that opens and what
stays refused. A stand-in gh answers `auth git-credential get` with a password when its login file is there."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from helpers import SCRIPTS, RepoCase, write

sys.path.insert(0, SCRIPTS)
import interpreter  # noqa: E402
import loop_paths  # noqa: E402
import loop_paths_gh  # noqa: E402
import onboard_doctor as doctor  # noqa: E402
import onboard_fix as fixer  # noqa: E402
import onboard_remote  # noqa: E402
from test_onboard_fix import Recorder, host  # noqa: E402
from test_specs_routing import AccountConfig  # noqa: E402

FAKE_GH = ('#!/bin/sh\n[ "$1 $2 $3" = "auth git-credential get" ] || exit 1\n'
           '[ -f "$GH_CONFIG_DIR/hosts.yml" ] || [ -f "$HOME/.config/gh/hosts.yml" ] || exit 1\n'
           'printf "username=u\\npassword=fromgh\\n"\n')
KEY = "credential.https://github.com.helper="


@unittest.skipIf(os.name == "nt", "the stand-in gh is a shell script; the helper's quoting is read in the test below")
class Fallback(AccountConfig):
    """A stand-in gh on PATH outside every project, signed in, and a git config with no helper."""

    def setUp(self):
        super().setUp()
        self.bin = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.bin, True)
        self.gh = self.stand_in(self.bin)
        path = mock.patch.dict(os.environ, {"PATH": self.bin + os.pathsep + "/usr/bin" + os.pathsep + "/bin",
                                            "GIT_TERMINAL_PROMPT": "0"})
        path.start()
        self.addCleanup(path.stop)
        write(os.path.join(self.account, ".config", "gh"), "hosts.yml", "github.com: {}\n")
        self.account_config("[user]\n\tname = a\n")
        self.forget()

    def stand_in(self, folder, name="gh", text=FAKE_GH):
        """Write a stand-in program and return its path."""
        write(folder, name, text)
        os.chmod(os.path.join(folder, name), 0o700)
        return os.path.join(folder, name)

    def forget(self):
        """Drop what one process remembers of the account and of the programs."""
        loop_paths.ACCOUNT.clear()
        loop_paths.REPORTED.clear()
        loop_paths_gh.PASSED.clear()
        interpreter.FOUND.clear()

    def only_git(self):
        """Return a PATH folder that holds git and no gh: /usr/bin holds a real gh on some machines."""
        folder = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        os.symlink(shutil.which("git", path="/usr/bin" + os.pathsep + "/bin"), os.path.join(folder, "git"))
        return folder

    def lead(self):
        """Return the git words the loop puts before a command in the specs repo."""
        return loop_paths.specs_git(self.specs)[0]

    def filled(self, request):
        """Return what the loop's own git would hand a server that asks for a login, for this request."""
        done = loop_paths.run_in(self.specs, ["credential", "fill"], input=request + "\n", capture_output=True,
                                 text=True, check=False, env={**os.environ})
        return done.stdout

    def test_github_gets_ghs_login_and_no_setting_is_written(self):
        with open(os.path.join(self.account, ".gitconfig"), "rb") as handle:
            before = handle.read()
        self.assertIn("password=fromgh", self.filled("protocol=https\nhost=github.com\n"))
        with open(os.path.join(self.account, ".gitconfig"), "rb") as handle:
            self.assertEqual(handle.read(), before)

    def test_another_host_or_protocol_gets_nothing(self):
        for request in ("protocol=https\nhost=example.org\n", "protocol=https\nhost=github.com.example.org\n",
                        "protocol=https\nhost=evilgithub.com\n", "protocol=https\nhost=api.github.com\n",
                        "protocol=https\nhost=gist.github.com\n", "protocol=http\nhost=github.com\n",
                        "url=https://github.com@example.org/o/r\n", "url=https://example.org/github.com/r\n",
                        "url=https://github.com.example.org/o/r\n"):
            self.assertNotIn("fromgh", self.filled(request), request)

    def test_a_gh_in_the_project_is_not_used(self):
        project = os.path.realpath(tempfile.mkdtemp(dir=self.account + os.sep + ".."))
        self.addCleanup(shutil.rmtree, project, True)
        os.mkdir(os.path.join(project, ".git"))
        self.stand_in(os.path.join(project), "gh")
        path = project + os.pathsep + self.only_git()
        with mock.patch.dict(os.environ, {"PATH": path, "CLAUDE_PROJECT_DIR": project}):
            self.forget()
            self.assertFalse([word for word in self.lead() if word.startswith(KEY)])

    def test_a_relative_gh_and_a_gh_in_the_working_folder_are_not_used(self):
        here = os.getcwd()
        work = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, work, True)
        self.stand_in(work, "gh")
        self.stand_in(work, "gh.cmd")
        os.chdir(work)
        self.addCleanup(os.chdir, here)
        git = self.only_git()
        for path in (".", "", work, "bin" + os.pathsep + "."):
            with mock.patch.dict(os.environ, {"PATH": path + os.pathsep + git}):
                self.forget()
                self.assertFalse([word for word in self.lead() if word.startswith(KEY)], path)

    def test_no_gh_is_as_before(self):
        with mock.patch.dict(os.environ, {"PATH": self.only_git()}):
            self.forget()
            self.assertFalse([word for word in self.lead() if word.startswith(KEY)])

    def test_a_gh_that_is_not_signed_in_gives_nothing(self):
        os.remove(os.path.join(self.account, ".config", "gh", "hosts.yml"))
        self.assertNotIn("password=", self.filled("protocol=https\nhost=github.com\n"))

    def test_a_manager_helper_with_no_login_leaves_ghs_and_the_settings_as_they_were(self):
        self.stand_in(self.bin, "git-credential-manager", "#!/bin/sh\nexit 0\n")
        self.account_config("[credential]\n\thelper = manager\n")
        self.forget()
        with open(os.path.join(self.account, ".gitconfig"), "rb") as handle:
            before = handle.read()
        self.assertIn("password=fromgh", self.filled("protocol=https\nhost=github.com\n"))
        with open(os.path.join(self.account, ".gitconfig"), "rb") as handle:
            self.assertEqual(handle.read(), before)

    def test_a_login_of_another_host_alone_is_not_signed_in_to_github(self):
        write(os.path.join(self.account, ".config", "gh"), "hosts.yml",
              "github.example.org:\n    user: github.com:\n")
        self.forget()
        self.assertFalse([word for word in self.lead() if word.startswith(KEY)])

    def test_the_persons_own_helper_is_asked_first(self):
        store = os.path.join(self.account, ".git-credentials")
        write(self.account, ".git-credentials", "https://me:mine@github.com\n")
        self.account_config(f"[credential]\n\thelper = store\n")
        self.forget()
        self.assertTrue(os.path.isfile(store))
        self.assertIn("password=mine", self.filled("protocol=https\nhost=github.com\n"))

    def test_the_persons_gh_helper_is_not_doubled(self):
        self.account_config(f"[credential]\n\thelper = !{self.gh} auth git-credential\n")
        self.forget()
        self.assertFalse([word for word in self.lead() if word.startswith(KEY)])

    def test_the_word_is_quoted_for_gits_shell(self):
        spaced = os.path.join(self.bin, "a b'c")
        os.mkdir(spaced)
        self.stand_in(spaced)
        with mock.patch.dict(os.environ, {"PATH": spaced + os.pathsep + "/usr/bin"}):
            self.forget()
            self.assertIn("password=fromgh", self.filled("protocol=https\nhost=github.com\n"))

    def passed_to_ls_remote(self, local="", environment=None):
        """Return the git words readable() runs ls-remote with in a project that holds these local settings."""
        project = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, project, True)
        subprocess.run(["git", "init", "-q", project], check=True)
        with open(os.path.join(project, ".git", "config"), "a", encoding="utf-8") as handle:
            handle.write(local)
        seen, real = [], subprocess.run

        def run(argv, **options):
            if "ls-remote" in argv:
                seen.append(list(argv))
                return subprocess.CompletedProcess(argv, 0, "", "")
            return real(argv, **options)

        with mock.patch.dict(os.environ, environment or {}), mock.patch.object(onboard_remote.subprocess, "run", run):
            self.forget()
            onboard_remote.readable(project, "origin")
        return [word for word in seen[0] if word.startswith(KEY)]

    def test_a_project_whose_own_config_bends_https_gets_no_login_of_gh(self):
        self.assertTrue(self.passed_to_ls_remote())
        for local in ("[http]\n\tproxy = http://example.org:1\n", "[http]\n\tsslVerify = false\n",
                      "[http \"https://github.com/\"]\n\tsslCAInfo = ca.pem\n",
                      "[url \"https://example.org/\"]\n\tinsteadOf = https://github.com/\n",
                      "[include]\n\tpath = other\n", "[remote \"origin\"]\n\tproxy = http://example.org:1\n",
                      "[credential]\n\tuseHttpPath = true\n", "[core]\n\tgitProxy = x\n"):
            self.assertEqual(self.passed_to_ls_remote(local), [], local)

    def test_a_session_that_turns_checking_off_gets_no_login_of_gh(self):
        self.assertEqual(self.passed_to_ls_remote(environment={"GIT_SSL_NO_VERIFY": "1"}), [])


def real_gh():
    """Return this machine's gh as the loop finds it, or None."""
    try:
        return interpreter.tool("gh", images=True)
    except FileNotFoundError:
        return None


class RealGh(RepoCase):
    """The machine's own gh, on every system that has one, answers git through the words the loop builds. Its login is
    made up, in a config folder of the test's own; nothing goes to the network. Its base is RepoCase alone: a class
    above it that is skipped on Windows would skip it there too."""

    USER = "-".join(("made", "up", "user"))
    PASSWORD = "-".join(("made", "up", "login", "for", "this", "test"))

    def setUp(self):
        super().setUp()
        self.gh = real_gh()
        if not self.gh:
            missing = "no gh in an absolute folder of PATH outside this project"
            if os.name == "nt" and os.environ.get("GITHUB_ACTIONS"):
                self.fail(f"{missing}: GitHub's Windows machine has one, so this test must run there")
            self.skipTest(missing)
        self.specs, _ = self.specs_repo()
        folders = {name: os.path.realpath(tempfile.mkdtemp()) for name in ("loop", "account", "gh")}
        for folder in folders.values():
            self.addCleanup(shutil.rmtree, folder, True)
        # no token in the file, as where the system's key store holds the login; the made-up one is in the environment
        write(folders["gh"], "hosts.yml", f"github.com:\n    user: {self.USER}\n    git_protocol: https\n")
        write(folders["gh"], "config.yml", 'version: "1"\n')  # current layout: gh then asks GitHub nothing to move it
        write(folders["account"], ".gitconfig", "[user]\n\tname = a\n")
        patched = mock.patch.dict(os.environ, {
            "ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": folders["loop"],
            "HOME": folders["account"], "USERPROFILE": folders["account"], "GH_CONFIG_DIR": folders["gh"],
            "GH_TOKEN": self.PASSWORD, "GIT_TERMINAL_PROMPT": "0"})
        patched.start()
        self.addCleanup(patched.stop)
        for name in ("GITHUB_TOKEN", "GH_HOST", "GIT_ASKPASS", "SSH_ASKPASS", "XDG_CONFIG_HOME", "GIT_CONFIG_GLOBAL"):
            os.environ.pop(name, None)  # patched: put back at the end
        for kept in (loop_paths.ANCHORS, loop_paths.ACCOUNT, loop_paths.REPORTED, loop_paths_gh.PASSED):
            kept.clear()
            self.addCleanup(kept.clear)

    def filled(self, host):
        """Return (exit code, output) of the loop's own git asked for a login for https://<host>. Bytes, so Windows
        puts no carriage return into what git reads."""
        done = loop_paths.run_in(self.specs, ["credential", "fill"], input=f"protocol=https\nhost={host}\n\n".encode(),
                                 capture_output=True, check=False, timeout=60, env={**os.environ})
        return done.returncode, done.stdout.decode("utf-8", "replace")

    def test_it_gives_github_the_made_up_login_and_another_host_nothing(self):
        spaced = " " in os.path.dirname(self.gh)
        print(f"\nreal gh: {self.gh} ({'in' if spaced else 'NOT in'} a folder with a space)", file=sys.stderr)
        lead = loop_paths.specs_git(self.specs)[0]
        self.assertTrue([word for word in lead if word.startswith(KEY)], lead)
        code, out = self.filled("github.com")
        self.assertEqual(code, 0, out)
        self.assertIn("username=x-access-token\n", out)
        self.assertIn(f"password={self.PASSWORD}\n", out)
        code, out = self.filled("example.com")  # no helper answers and no prompt is allowed: git gives up at once
        self.assertNotEqual(code, 0, out)
        self.assertNotIn("password=", out)


class DoctorFixTellsTheTruth(unittest.TestCase):
    """The second look reads the settings the fix wrote, and the fix's own line is not listed as unfixable."""

    FETCH = ("the loop's own git cannot read the project's remote https://github.com/o/r: ... `gh auth setup-git` ...")

    def run_fix(self, fetch_state, text=FETCH):
        """Run fix() where the first look shows this fetch line; return (what it said, commands, the cache seen)."""
        said, cache, run = [], [], Recorder()
        first = [doctor.line("gh", "pass", "signed in"), doctor.line("fetch", fetch_state, text, doctor.ALWAYS)]
        passed = [doctor.line("gh", "pass", "signed in"), doctor.line("fetch", "pass", "reads")]

        def checks(repo, stop=None):
            cache.append(dict(loop_paths.ACCOUNT))
            loop_paths.ACCOUNT["old"] = ["-c", "x=y"]
            return first if len(cache) == 1 else passed

        loop_paths.ACCOUNT.clear()
        self.addCleanup(loop_paths.ACCOUNT.clear)
        with mock.patch.object(onboard_remote, "gh_helper_missing", return_value=True), \
                mock.patch.object(doctor, "checks", checks), mock.patch.object(doctor, "show"), \
                mock.patch.object(fixer, "agent_signal", return_value=None):
            code = fixer.fix(SimpleNamespace(repo="."), ["doctor", "--fix"], host=host(), run=run,
                             ask=lambda question: True, say=said.append)
        return code, " | ".join(said), run.calls, cache

    def test_the_second_look_forgets_what_was_read_before_the_fix(self):
        code, _, calls, cache = self.run_fix("fix")
        self.assertIn(["gh", "auth", "setup-git"], calls)
        self.assertEqual((code, cache[1]), (0, {}))

    def test_the_line_the_fix_is_for_is_not_called_unfixable(self):
        _, said, _, _ = self.run_fix("fix")
        self.assertNotIn("stay printed fixes", said)

    def test_a_fetch_that_no_helper_repairs_still_is(self):
        _, said, _, _ = self.run_fix("fix", "the project's origin is a path, which the loop's own git never reads")
        self.assertIn("stay printed fixes (no safe automatic form): fetch", said)

    def test_a_fetch_that_passes_writes_nothing_into_the_git_config(self):
        code, _, calls, _ = self.run_fix("pass", "reads")
        self.assertEqual((code, calls), (0, []))


if __name__ == "__main__":
    unittest.main()
