"""ES-11: `onboard.py doctor --fix` installs what the machine lacks, at one Allow, and nothing else.

A fake package manager and fake checks stand in for the machine: no test installs anything, and each "Never" of the plan
has a test that shows the refusal and a test that the correct form passes.
"""
import io
import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from helpers import SCRIPTS, run_script
import test_project_unpark

sys.path.insert(0, SCRIPTS)
import onboard_doctor as doctor  # noqa: E402
import onboard_fix as fixer  # noqa: E402
import person_step  # noqa: E402
import person_step_text  # noqa: E402

DEBIAN = 'PRETTY_NAME="Ubuntu 24.04"\nID=ubuntu\nID_LIKE=debian\n'
FEDORA = 'ID=fedora\nID_LIKE="rhel centos"\n'
SESSION = "s-es11"
AGENT = {**test_project_unpark.AGENT, person_step.SESSION_ENV: SESSION}
ARGV = ["doctor", "--fix", "--repo", "."]


def host(system="Linux", os_release=DEBIAN, have=("apt-get", "gh", "git"), root=False):
    """Return a Host that finds only the named programs on its PATH."""
    return fixer.Host(system=system, which=lambda name: "/bin/" + name if name in have else None,
                      os_release=os_release if system == "Linux" else "", is_root=root)


def lines(**states):
    """Return doctor results: each keyword is a check name, True for a pass and False for a fix."""
    return [doctor.line(name, "pass" if ok else "fix", f"{name} text", doctor.ALWAYS) for name, ok in states.items()]


def shown(out):
    """Return a patch of the doctor's printing that writes its lines into `out` (its default stream is bound early)."""
    return mock.patch.object(doctor, "show", side_effect=lambda results, stream=None: [
        print(f"doctor: {one['state']}: {one['name']}: {one['text']}", file=out) for one in results])


class Recorder:
    """A fake `subprocess.run` that records every command and answers by a rule; `sudo_ok` is what `sudo -n true` says."""

    def __init__(self, sudo_ok=True, install_code=0):
        """Remember how the fake sudo and the fake package manager answer."""
        self.calls, self.kwargs, self.sudo_ok, self.install_code = [], [], sudo_ok, install_code

    def __call__(self, argv, **kwargs):
        """Record the call and answer it; nothing is run."""
        self.calls.append(list(argv))
        self.kwargs.append(kwargs)
        if argv[:3] == ["sudo", "-n", "true"]:
            code = 0 if self.sudo_ok else 1
        else:
            code = self.install_code
        return SimpleNamespace(returncode=code, stdout="", stderr="E: unable to locate package" if code else "")

    def installs(self):
        """Return the calls that are not the sudo probe."""
        return [call for call in self.calls if call[:3] != ["sudo", "-n", "true"]]


class Plan(unittest.TestCase):
    """The fix is built from the failing lines alone, from the system's own package manager."""

    def test_only_the_failing_lines_packages_are_in_the_fix(self):
        for failing, packages in ((dict(interpreter=False, git=True), ["python3"]),
                                  (dict(interpreter=True, git=False), ["git"]),
                                  (dict(interpreter=False, git=False), ["python3", "git"])):
            todo = fixer.plan(lines(platform=True, **failing, gh=True), host(have=("apt-get", "gh")))
            self.assertEqual(todo["packages"], packages, failing)
            self.assertEqual(todo["commands"], [["apt-get", "install", "-y", *packages]])

    def test_no_package_for_a_line_that_passes(self):
        todo = fixer.plan(lines(platform=True, interpreter=True, git=True, gh=True), host())
        self.assertEqual((todo["packages"], todo["commands"], todo["left"]), ([], [], []))

    def test_gh_is_installed_only_when_it_is_missing_not_when_it_is_not_signed_in(self):
        results = lines(interpreter=True, git=True, gh=False)
        self.assertEqual(fixer.plan(results, host(have=("apt-get", "gh")))["packages"], [])  # sign-in stays printed
        self.assertEqual(fixer.plan(results, host(have=("apt-get", "gh")))["left"], ["gh"])
        self.assertEqual(fixer.plan(results, host(have=("apt-get",)))["packages"], ["gh"])

    def test_every_line_without_a_safe_automatic_form_stays_a_printed_fix(self):
        results = lines(platform=False, interpreter=False, git=True, gh=False, network=False, plugin=False, fetch=False)
        todo = fixer.plan(results, host(have=("apt-get", "gh")))
        self.assertEqual(todo["packages"], ["python3"])
        self.assertEqual(todo["left"], ["platform", "gh", "network", "plugin", "fetch"])

    def test_each_manager_has_its_official_one_command_form(self):
        results = lines(interpreter=False, git=False, gh=False)
        self.assertEqual(fixer.plan(results, host(have=("apt-get",)))["commands"],
                         [["apt-get", "install", "-y", "python3", "git", "gh"]])
        self.assertEqual(fixer.plan(results, host("Darwin", have=("brew",)))["commands"],
                         [["brew", "install", "python", "git", "gh"]])
        winget = fixer.plan(results, host("Windows", have=("winget",)))["commands"]
        self.assertEqual([call[-1] for call in winget], ["Python.Python.3.12", "Git.Git", "GitHub.cli"])
        for call in winget:
            self.assertEqual(call[:6], ["winget", "install", "-e", "--source", "winget", "--id"])  # its own source

    def test_a_platform_the_table_does_not_know_prints_only(self):
        results = lines(interpreter=False, git=False)
        for unknown in (host("FreeBSD", have=("pkg",)), host(os_release=FEDORA, have=("dnf", "apt-get")),
                        host(have=()), host("Darwin", have=()), host("Windows", have=("choco",)),
                        host(os_release="", have=("apt-get",))):
            todo = fixer.plan(results, unknown)
            self.assertEqual((todo["commands"], todo["packages"]), ([], []), unknown)
            self.assertEqual(todo["left"], ["interpreter", "git"])

    def test_debian_is_known_by_id_or_id_like(self):
        results = lines(git=False)
        for text in ('ID=debian\n', 'ID=linuxmint\nID_LIKE="ubuntu debian"\n', "ID='ubuntu'\n"):
            self.assertEqual(fixer.plan(results, host(os_release=text))["packages"], ["git"], text)


class Never(unittest.TestCase):
    """Each Never of the plan: the refusal is shown, and the correct form passes."""

    ALLOWED_WORDS = {"apt-get", "install", "-y", "python3", "git", "gh", "sudo", "-n", "true"}

    def test_no_download_is_piped_to_a_shell_and_no_third_party_source_is_added(self):
        everything = " ".join(word for table in (fixer.PACKAGES, fixer.INSTALL) for value in table.values()
                              for word in (value if isinstance(value, list) else value.values()))
        for bad in ("curl", "wget", "http", "|", ";", "&", "$", "`", "sh -c", "bash", "ppa", "add-apt-repository",
                    "--allow-unauthenticated", "--force-yes", "-o ", "--repo", "tap"):
            self.assertNotIn(bad, everything, bad)
        run = Recorder()
        todo = fixer.plan(lines(interpreter=False, git=False, gh=False), host(have=("apt-get",)))
        self.assertTrue(fixer.execute(todo, run, lambda line: None))  # the correct form passes
        for call, kwargs in zip(run.calls, run.kwargs):
            self.assertFalse(kwargs.get("shell"), call)
            self.assertLessEqual(set(call), self.ALLOWED_WORDS, call)
        self.assertEqual(run.installs(), [["sudo", "-n", "apt-get", "install", "-y", "python3", "git", "gh"]])

    def test_an_install_without_the_allow_runs_nothing(self):
        run = Recorder()
        out = io.StringIO()
        with mock.patch.object(doctor, "checks", return_value=lines(interpreter=True, git=False, gh=True)), \
                mock.patch.object(fixer, "agent_signal", return_value=None):
            code = fixer.fix(SimpleNamespace(repo="."), ARGV, host=host(root=True), run=run,
                             ask=lambda question: False, say=lambda text: print(text, file=out))
        self.assertEqual((code, run.calls), (1, []))
        self.assertIn("no Allow", out.getvalue())
        self.assertIn("apt-get install -y git", out.getvalue())  # the person is shown the one fix

    def test_with_the_allow_the_same_fix_runs_and_a_recheck_follows(self):
        run, out = Recorder(), io.StringIO()
        answers = [lines(interpreter=True, git=False, gh=True), lines(interpreter=True, git=True, gh=True)]
        with mock.patch.object(doctor, "checks", side_effect=answers) as checks, \
                mock.patch.object(fixer, "agent_signal", return_value=None), shown(out):
            code = fixer.fix(SimpleNamespace(repo="."), ARGV, host=host(root=True), run=run,
                             ask=lambda question: True, say=lambda text: print(text, file=out))
        self.assertEqual(code, 0)
        self.assertEqual(run.calls, [["apt-get", "install", "-y", "git"]])  # root: no sudo, one command, git only
        self.assertEqual(checks.call_count, 2)  # the checks, the fix, the checks again
        self.assertIn("doctor: pass: git:", out.getvalue())

    def test_a_terminal_with_no_one_to_answer_is_no_allow(self):
        for stdin in (io.StringIO("y\n"), None):
            with mock.patch.object(sys, "stdin", stdin):  # a pipe or a closed stdin is not a person at a terminal
                self.assertFalse(fixer.terminal_allow("Allow it? [y/N] "), stdin)
        tty = mock.Mock()
        tty.isatty.return_value = True
        with mock.patch.object(sys, "stdin", tty):
            for said, allowed in (("y", True), ("YES", True), ("", False), ("n", False), ("sure", False)):
                with mock.patch("builtins.input", return_value=said):
                    self.assertEqual(fixer.terminal_allow("?"), allowed, said)

    def test_a_failing_install_stops_the_fix_and_says_so_without_a_recheck(self):
        run, out = Recorder(install_code=100), io.StringIO()
        with mock.patch.object(doctor, "checks", return_value=lines(git=False)) as checks, \
                mock.patch.object(fixer, "agent_signal", return_value=None):
            code = fixer.fix(SimpleNamespace(repo="."), ARGV, host=host(root=True), run=run, ask=lambda q: True,
                             say=lambda text: print(text, file=out))
        self.assertEqual((code, checks.call_count), (1, 1))
        self.assertIn("failed (exit 100)", out.getvalue())
        self.assertIn("apt-get update", out.getvalue())

    def test_an_unknown_platform_prints_the_fixes_and_never_asks_or_runs(self):
        run, out = Recorder(), io.StringIO()
        asked = []
        with mock.patch.object(doctor, "checks", return_value=lines(interpreter=False, git=False)), \
                mock.patch.object(fixer, "agent_signal", return_value=None), shown(out):
            code = fixer.fix(SimpleNamespace(repo="."), ARGV, host=host("FreeBSD", have=("pkg",)), run=run,
                             ask=lambda q: asked.append(q) or True, say=lambda text: print(text, file=out))
        self.assertEqual((code, run.calls, asked), (1, [], []))
        self.assertIn("doctor: fix: interpreter: interpreter text", out.getvalue())  # printed as `doctor` prints it
        self.assertIn("nothing was installed", out.getvalue())

    def test_a_machine_with_nothing_failing_installs_nothing_and_exits_0(self):
        run = Recorder()
        with mock.patch.object(doctor, "checks", return_value=lines(interpreter=True, git=True, gh=True)), \
                mock.patch.object(fixer, "agent_signal", return_value=None):
            code = fixer.fix(SimpleNamespace(repo="."), ARGV, host=host(), run=run, ask=lambda q: True, say=print)
        self.assertEqual((code, run.calls), (0, []))


class Sudo(unittest.TestCase):
    """Root, a passwordless sudo, or the one line for the person: a password is never stored, asked for or piped."""

    def todo(self, root):
        """Return a git-only fix on a Debian host that is, or is not, root."""
        return fixer.plan(lines(git=False), host(root=root))

    def test_as_root_apt_runs_with_no_sudo_at_all(self):
        run = Recorder()
        self.assertTrue(fixer.execute(self.todo(True), run, lambda line: None))
        self.assertEqual(run.calls, [["apt-get", "install", "-y", "git"]])

    def test_a_passwordless_sudo_runs_the_fix_through_sudo_n_after_one_probe(self):
        run = Recorder(sudo_ok=True)
        self.assertTrue(fixer.execute(self.todo(False), run, lambda line: None))
        self.assertEqual(run.calls, [["sudo", "-n", "true"], ["sudo", "-n", "apt-get", "install", "-y", "git"]])

    def test_a_sudo_that_needs_a_password_runs_nothing_and_prints_the_one_line_and_why(self):
        run, said = Recorder(sudo_ok=False), []
        self.assertFalse(fixer.execute(self.todo(False), run, said.append))
        self.assertEqual(run.calls, [["sudo", "-n", "true"]])  # the probe only: no install, no password prompt
        text = "\n".join(said)
        self.assertIn("sudo needs your password", text)
        self.assertIn("never stores, asks for or pipes", text)
        self.assertIn("    sudo apt-get install -y git", text)

    def test_no_sudo_program_is_the_same_as_a_password_needed(self):
        def missing(argv, **kwargs):
            raise FileNotFoundError("sudo")
        said = []
        self.assertFalse(fixer.execute(self.todo(False), missing, said.append))
        self.assertIn("sudo apt-get install -y git", "\n".join(said))

    def test_no_command_has_a_password_a_terminal_or_a_stdin_to_read_one_from(self):
        run = Recorder()
        fixer.execute(self.todo(False), run, lambda line: None)
        for call, kwargs in zip(run.calls, run.kwargs):
            self.assertEqual(kwargs.get("input"), "", call)  # stdin is closed at once: nothing can be piped in
            self.assertNotIn("-S", call)
            self.assertNotIn("-A", call)
        self.assertTrue(all(call[:2] == ["sudo", "-n"] for call in run.calls))  # -n: never ask

    def test_brew_and_winget_never_use_sudo(self):
        for system, have in (("Darwin", ("brew",)), ("Windows", ("winget",))):
            run = Recorder()
            todo = fixer.plan(lines(git=False), host(system, have=have))
            self.assertTrue(fixer.execute(todo, run, lambda line: None))
            self.assertFalse(any("sudo" in call for call in run.calls), system)


class Grant(unittest.TestCase):
    """In an agent's shell the app's permission prompt is the Allow: no grant, no fix."""

    def setUp(self):
        """Give the step its own loop folder, as an agent's shell in a session names it."""
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = home.name
        patch = mock.patch.dict(os.environ, {**AGENT, "ENGINEERING_LOOP_HOME": self.home})
        patch.start()
        self.addCleanup(patch.stop)

    def fix(self, run):
        """Run the fix as an agent's shell would; return (exit code, output)."""
        out = io.StringIO()
        with mock.patch.object(doctor, "checks", side_effect=[lines(git=False), lines(git=True)]), shown(out):
            code = fixer.fix(SimpleNamespace(repo="."), ARGV, host=host(root=True), run=run,
                             ask=lambda q: self.fail("an agent's shell is never asked at a terminal"),
                             say=lambda text: print(text, file=out))
        return code, out.getvalue()

    def test_a_session_with_no_person_cannot_install(self):
        run = Recorder()
        code, out = self.fix(run)
        self.assertEqual((code, run.calls), (1, []))
        self.assertIn("permission prompt", out)
        self.assertNotIn("doctor: fix", out)  # not even the checks ran

    def test_the_grant_of_another_line_or_session_is_no_allow(self):
        person_step.write_grant("onboard.py", ["doctor", "--fix", "--repo", "elsewhere"], os.getcwd(), "x", "t", SESSION)
        person_step.write_grant("onboard.py", ARGV, os.getcwd(), "x", "t", "another-session")
        run = Recorder()
        self.assertEqual((self.fix(run)[0], run.calls), (1, []))

    def test_the_prompts_grant_is_the_allow_and_serves_once(self):
        person_step.write_grant("onboard.py", ARGV, os.getcwd(), "x", "t", SESSION)
        run = Recorder()
        self.assertEqual((self.fix(run)[0], run.calls), (0, [["apt-get", "install", "-y", "git"]]))
        again = Recorder()
        self.assertEqual((self.fix(again)[0], again.calls), (1, []))  # used: the next fix is the next prompt


class Prompt(unittest.TestCase):
    """The permission prompt names each package, and the step is a person's."""

    def test_doctor_fix_is_a_persons_step_and_plain_doctor_is_not(self):
        self.assertEqual(person_step.step_of(["python3", "/p/onboard.py", "doctor", "--fix"]),
                         ("onboard.py", ["doctor", "--fix"]))
        self.assertEqual(person_step.step_of(["python3", "onboard.py", "doctor", "--repo", ".", "--fix"])[1][0], "doctor")
        self.assertEqual(person_step.step_of(["python3", "onboard.py", "doctor", "--fix=1"])[1][0], "doctor")
        for words in (["doctor"], ["doctor", "--repo", "."], ["status"], ["run", "--remote", "local"]):
            self.assertIsNone(person_step.step_of(["python3", "/p/onboard.py", *words]), words)

    def test_the_prompt_names_each_package_the_fix_installs_and_that_nothing_else_is(self):
        results = lines(platform=True, interpreter=False, git=False)
        with mock.patch.object(fixer, "Host", return_value=host(have=("apt-get",))), \
                mock.patch.object(doctor, "machine", return_value=results):
            reason = person_step_text.ask_reason("onboard.py", ["doctor", "--fix"])
        for text in ("a person's step (onboard.py doctor)", "install python3, git, gh with apt-get", "and nothing else",
                     "sudo -n apt-get install -y python3 git gh", "No download is piped to a shell",
                     "no third-party repository", "no password is stored, asked for or piped", "Deny and it does not run"):
            self.assertIn(text, reason)

    def test_a_machine_that_lacks_nothing_says_so_at_the_prompt(self):
        with mock.patch.object(fixer, "Host", return_value=host()), \
                mock.patch.object(doctor, "machine", return_value=lines(platform=True, interpreter=True, git=True)):
            self.assertIn("no package is installed", fixer.preview())


class HookAsks(unittest.TestCase):
    """The plugin's own hook sends `doctor --fix` to the permission prompt, and where none is assured it is refused."""

    def setUp(self):
        """Give the hook its own loop folder and a plain working folder."""
        home, work = tempfile.TemporaryDirectory(), tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.addCleanup(work.cleanup)
        self.home, self.work = home.name, os.path.realpath(work.name)

    def answer(self, command, mode="auto"):
        """Send a pre-tool hook event and return the hook's parsed answer, or None when it is silent."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": self.work, "session_id": SESSION,
                   "tool_use_id": "toolu_1", "tool_input": {"command": command}, "permission_mode": mode}
        code, out, err = run_script("loop_gate.py", "hook", env={"ENGINEERING_LOOP_HOME": self.home,
                                                                   "ENGINEERING_LOOP_SPECS": ""},
                                    stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out) if out.strip() else None

    def grants(self):
        """Return the names of the unused grants on disk."""
        folder = os.path.join(self.home, person_step.GRANT_DIR)
        return [name for name in (os.listdir(folder) if os.path.isdir(folder) else []) if not name.endswith(".used.json")]

    def test_it_asks_in_every_mode_that_has_a_person_and_records_a_grant_for_that_line(self):
        for command in ("python3 /p/scripts/onboard.py doctor --fix", "python3 onboard.py doctor --repo . --fix",
                        "sudo -u me python3 onboard.py doctor --fix", "bash -c 'python3 onboard.py doctor --fix'"):
            for mode in ("auto", "default", "acceptEdits", "plan"):
                said = self.answer(command, mode)
                self.assertEqual(said["hookSpecificOutput"]["permissionDecision"], "ask", (command, mode))
                self.assertIn("a person's step (onboard.py doctor)", said["permissionDecisionReason"])
                self.assertEqual(len(self.grants()), 1, command)

    def test_it_is_refused_where_no_person_can_answer_and_no_grant_is_written(self):
        for mode in ("bypassPermissions", "dontAsk", "", "unknown"):
            said = self.answer("python3 onboard.py doctor --fix", mode)
            self.assertEqual(said["hookSpecificOutput"]["permissionDecision"], "deny", mode)
            self.assertIn("no prompt is assured", said["permissionDecisionReason"])
            self.assertEqual(self.grants(), [], mode)

    def test_the_hook_never_answers_allow_and_leaves_the_read_only_forms_alone(self):
        for mode in ("auto", "bypassPermissions"):
            said = self.answer("python3 onboard.py doctor --fix", mode)
            self.assertNotEqual(said["hookSpecificOutput"]["permissionDecision"], "allow", mode)
        for command in ("python3 onboard.py doctor", "python3 onboard.py doctor --repo .", "python3 onboard.py status"):
            self.assertIsNone(self.answer(command), command)


if __name__ == "__main__":
    unittest.main()
