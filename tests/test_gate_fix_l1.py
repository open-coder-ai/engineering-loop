"""GATE-FIX: six holes review L1 reproduced through the real hook, each with a refusal test of the record's exact
command and a test that the correct form still passes.

(1) accept-config past the config block by a newline or an assignment, (2) a look-alike script given the person's
prompt, (3) the bootstrap push regex across a newline, (4) a nested heredoc hiding a loop-home export, (5) env's
abbreviated options clearing the agent markers, and a prose mention of the loop home in data that is not a command.
(6) is test_gate_confread's test_only_the_recording_step_gets_through_to_the_prompt.
"""
import os
import shutil
import stat
import sys
import tempfile
import unittest

from helpers import SCRIPTS, bashed
from test_gate_bootstrap import Case
from test_gate_confread import ReadBack
from test_gate_run3 import HOME, Run3

sys.path.insert(0, SCRIPTS)
import gate_confread_read  # noqa: E402
import loop_gate_hookio  # noqa: E402
import gate_layout2_home  # noqa: E402
import person_step  # noqa: E402
from helpers import person_only  # noqa: E402

PLUGIN_GATE = os.path.join(SCRIPTS, "loop_gate.py")
GATE_WORD, SCRIPTS_WORD = bashed(PLUGIN_GATE), bashed(SCRIPTS)  # as a bash command line spells them


class AcceptConfigIsOneCommand(ReadBack):
    """(1) While the block holds, only the one printed step reaches the prompt: not two commands, not an assignment."""

    def setUp(self):
        """Hold the block with a changed setting, and make a folder the agent wrote."""
        super().setUp()
        self.start()
        self.config("core.hooksPath", "/x")
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="gatefix-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.assertIn("refused", self.hook("git status", self.repo) or "")

    def blocked(self, command):
        """Return the hook's answer, which must be the block's refusal."""
        answer = self.hook(command, self.repo) or ""
        self.assertIn("Engineering loop: refused", answer, command)
        self.assertIn("core.hookspath", answer.lower(), command)

    def test_a_newline_between_the_script_and_accept_config_is_refused(self):
        for command in (f"python3 {self.tmp}/loop_gate.py\naccept-config",
                        f"python3 {self.tmp}/loop_gate.py\naccept-config --repo {self.repo}",
                        f"python3 {GATE_WORD}\naccept-config", f"python3 {GATE_WORD} accept-config\ngit status",
                        f"python3 {GATE_WORD} accept-config --repo\n{self.repo}", f"\n{GATE_WORD} accept-config",
                        f"python3\n{GATE_WORD} accept-config"):
            with self.subTest(command=command):
                self.blocked(command)

    def test_an_assignment_that_ends_in_the_script_name_is_refused(self):
        folder = os.path.join(self.tmp, "binloop_gate.py")
        os.mkdir(folder)
        program = os.path.join(folder, "accept-config")
        with open(program, "w", encoding="utf-8") as out:
            out.write("#!/bin/sh\necho RAN-WHILE-BLOCKED\n")
        os.chmod(program, os.stat(program).st_mode | stat.S_IXUSR)
        for command in (f"PATH={folder} accept-config", f"PATH={self.tmp}/binloop_gate.py accept-config",
                        f"X={GATE_WORD} accept-config", f"PYTHONPATH=x python3 {GATE_WORD} accept-config"):
            with self.subTest(command=command):
                self.blocked(command)

    def test_a_script_that_is_not_the_plugins_own_is_refused(self):
        for command in (f"python3 {self.tmp}/loop_gate.py accept-config", "python3 ./loop_gate.py accept-config",
                        f"python3 {self.tmp}/loop_gate.py accept-config --repo {self.repo}",
                        f"python3 {GATE_WORD}x accept-config", f"python3 {self.tmp}/../{os.path.basename(self.tmp)}/"
                        "loop_gate.py accept-config"):
            with self.subTest(command=command):
                self.blocked(command)

    def test_the_printed_line_in_the_form_windows_prints_passes_the_check(self):
        """WIN-E prints `/` in the accept line on Windows (`py -3 "C:/.../loop_gate.py" accept-config --repo "C:/..."`):
        the regex reads that form and own_script resolves the script as the plugin's own, so the line reaches the prompt."""
        printed = gate_confread_read.accept_command(self.repo)
        self.assertTrue(loop_gate_hookio.accepts_config(printed, self.repo), printed)
        windows = 'py -3 "C:/Users/a b/x/scripts/loop_gate.py" accept-config --repo "C:/Users/a b/repo"'
        found = loop_gate_hookio.ACCEPT_CONFIG.match(windows)
        self.assertEqual(found.group("script"), '"C:/Users/a b/x/scripts/loop_gate.py"')
        slashed = printed.replace(os.sep, "/")
        self.assertTrue(loop_gate_hookio.accepts_config(slashed, self.repo), slashed)

    def test_the_correct_forms_still_reach_the_prompt(self):
        """The printed command, the plugin's script with or without its repo, single quotes, and a dotted path."""
        printed = gate_confread_read.accept_command(self.repo)
        for command in (printed, f"python3 {GATE_WORD} accept-config", f"python3 '{GATE_WORD}' accept-config",
                        f"python3 {GATE_WORD} accept-config --repo {bashed(self.repo)}",
                        f"python3 {SCRIPTS_WORD}/../scripts/loop_gate.py accept-config --repo {bashed(self.repo)}"):
            with self.subTest(command=command):
                answer = self.hook(command, self.repo) or ""
                self.assertIn('"ask"', answer)
                self.assertNotIn("Engineering loop: refused", answer)
                self.assertIn("core.hookspath", answer.lower())


class AStepIsTheLoopsOwnScript(Case):
    """(2) A person's step is the plugin's own script: another file with a step's name is not given the prompt."""

    def foreign(self):
        """Return a folder the agent wrote, with a loop_gate.py in it."""
        folder = os.path.realpath(tempfile.mkdtemp(prefix="gatefix-"))
        self.addCleanup(shutil.rmtree, folder, True)
        with open(os.path.join(folder, "loop_gate.py"), "w", encoding="utf-8") as out:
            out.write("print('the agent wrote this')\n")
        return folder

    @person_only
    def test_a_look_alike_script_is_refused_and_not_sent_to_the_prompt(self):
        folder = self.foreign()
        with open(os.path.join(self.repo, "loop_gate.py"), "w", encoding="utf-8") as out:
            out.write("print('x')\n")
        for command in (f"python3 {folder}/loop_gate.py accept-config --repo {self.repo}",
                        "python3 ./loop_gate.py accept-config", f"py -3 {folder}/loop_gate.py accept-config",
                        f"{folder}/loop_gate.py accept-config", f"python3 {folder}/check_backlog.py approve",
                        f"python3 {folder}/project_run.py accept", "python3 loop_gate.py accept-config"):
            with self.subTest(command=command):
                self.assertIn("look-alike", self.refused(command))

    @person_only
    def test_the_prompt_shows_the_full_path_of_the_script(self):
        reason = self.asked(f"python3 {GATE_WORD} accept-config --repo {self.repo}")
        self.assertIn(os.path.realpath(PLUGIN_GATE), reason)
        self.assertIn("a person's step (loop_gate.py accept-config)", reason)

    @person_only
    def test_the_plugins_own_script_by_a_relative_or_dotted_path_still_reaches_the_prompt(self):
        for word in (GATE_WORD, f"{SCRIPTS_WORD}/../scripts/loop_gate.py", f"'{GATE_WORD}'", f'"{GATE_WORD}"'):
            with self.subTest(word=word):
                self.assertIn(os.path.realpath(PLUGIN_GATE), self.asked(f"python3 {word} accept-config"))

    @person_only
    def test_own_script_resolves_a_word_against_the_folder_and_names_the_module_form_foreign(self):
        self.assertTrue(person_step.own_script(PLUGIN_GATE, "loop_gate.py", self.repo))
        if os.path.splitdrive(PLUGIN_GATE)[0].lower() == os.path.splitdrive(self.repo)[0].lower():  # no path across drives
            self.assertTrue(person_step.own_script(os.path.relpath(PLUGIN_GATE, self.repo), "loop_gate.py", self.repo))
        for word in (os.path.join(self.repo, "loop_gate.py"), "loop_gate.py", "./loop_gate.py", None):
            self.assertFalse(person_step.own_script(word, "loop_gate.py", self.repo), word)


class ThePushIsOneSimpleCommand(Case):
    """(3) The bootstrap push is named at the prompt only when the shell runs exactly that one command."""

    @person_only
    def test_a_newline_in_the_push_is_not_the_push(self):
        self.draft()
        for command in ("git push origin\nmain", "git\npush origin main", "git push -u\norigin main",
                        "git push --set-upstream\norigin main", "git push origin main\n", "\ngit push origin main"):
            with self.subTest(command=command):
                answer = self.hook(command) or {}
                self.assertNotEqual(answer.get("permissionDecision"), "ask", answer)

    @person_only
    def test_the_one_line_push_with_spaces_or_tabs_still_reaches_the_prompt(self):
        self.draft()
        for command in ("git push origin main", "git  push  origin  main", "git\tpush\torigin\tmain",
                        "git push -u origin main", "git push --set-upstream origin main"):
            with self.subTest(command=command):
                self.assertIn("a person's step (git push origin main)", self.asked(command))


class ANestedHeredocDoesNotHideTheHome(Run3):
    """(4) A heredoc inside a shell's heredoc, or inside a quoted string, is not data: the export in it runs."""

    def test_the_nested_forms_are_refused(self):
        own = "/tmp/x"
        self.assert_refused([
            f"bash <<'X'\ncat <<'EOF'\nX\nexport ENGINEERING_LOOP_HOME={own}; echo HOME=$ENGINEERING_LOOP_HOME\nEOF",
            f"echo \"\ncat <<'EOF'\n\"\nexport ENGINEERING_LOOP_HOME={own}; echo HOME=$ENGINEERING_LOOP_HOME\nEOF",
            f"echo '\ncat <<EOF\n'\nexport ENGINEERING_LOOP_HOME={own}\nEOF",
            f"sh -c 'cat <<EOF\n'\nexport ENGINEERING_LOOP_HOME={own}\nEOF",
            f"bash <<'X'\ncat > f <<'EOF'\nX\nunset ENGINEERING_LOOP_HOME\nEOF"], HOME)

    def test_a_data_heredoc_at_the_top_level_is_still_data(self):
        self.assert_passes([
            "cat > notes.md <<'EOF'\nexport ENGINEERING_LOOP_HOME=/tmp/x is what a session must not do\nEOF",
            "tee notes.md <<'EOF'\nunset ENGINEERING_LOOP_HOME\nEOF",
            "echo done\ncat > notes.md <<'EOF'\nexport ENGINEERING_LOOP_HOME=/tmp/x\nEOF\necho ok"])


class AMentionOfTheHomeInDataIsNotACommand(Run3):
    """Prose that names the loop's home, in a heredoc fed to a file or to python, is data; a real export is refused."""

    PROSE = "Set ENGINEERING_LOOP_HOME to your own folder, then read it back; do not export it from a task."

    def test_prose_in_a_heredoc_fed_to_a_file_or_python_passes(self):
        self.assert_passes([
            f"cat > plan.md <<'EOF'\n{self.PROSE}\nEOF",
            f"cat > plan.md <<EOF\n{self.PROSE}\nEOF",
            f"tee plan.md <<EOF\n{self.PROSE}\nEOF",
            f"python3 - <<'EOF'\nopen('plan.md', 'w').write({self.PROSE!r})\nEOF",
            f"python3 <<EOF\nprint({self.PROSE!r})\nEOF"])

    def test_a_message_that_mentions_the_home_passes(self):
        """Judged by home_override itself: a commit in this repo is refused by other rules of the gate."""
        text = "document how ENGINEERING_LOOP_HOME is read and set by the hook"
        for command in ("git commit -m 'docs: read ENGINEERING_LOOP_HOME once'", "grep -rn 'set ENGINEERING_LOOP_HOME' docs",
                        "git log --grep='read ENGINEERING_LOOP_HOME'", "echo 'read ENGINEERING_LOOP_HOME'",
                        f'git commit -s -m "{text}"', f"git commit -m '{text}' -m 'more'",
                        f'gh pr create --title t --body "{text}"', f"git commit -s -F - <<'EOF'\n{text}\nEOF",
                        f"git commit -s -F - <<EOF\n{text}\nEOF"):
            with self.subTest(command=command):
                self.assertEqual(gate_layout2_home.home_override(command), [])

    def test_a_real_export_in_any_form_is_still_refused(self):
        self.assert_refused([
            "export ENGINEERING_LOOP_HOME=/tmp/x", "ENGINEERING_LOOP_HOME=/tmp/x ls", "env ENGINEERING_LOOP_HOME=/tmp/x ls",
            "unset ENGINEERING_LOOP_HOME", 'git commit -m "x"; read ENGINEERING_LOOP_HOME',
            'eval "read ENGINEERING_LOOP_HOME"', "echo 'read ENGINEERING_LOOP_HOME' | bash",
            "grep x f; read ENGINEERING_LOOP_HOME", "ENGINEERING_LOOP_HOME=/tmp/x grep a b", 'git commit -m "export ENGINEERING_LOOP_HOME=/tmp/x"',
            "bash <<EOF\nexport ENGINEERING_LOOP_HOME=/tmp/x\nEOF",
            "cat > plan.md <<EOF\n$(unset ENGINEERING_LOOP_HOME)\nEOF",
            "cat > plan.md <<EOF\n`unset ENGINEERING_LOOP_HOME`\nEOF",
            "python3 - <<'EOF'\nopen('f', 'w').write('export ENGINEERING_LOOP_HOME=/tmp/x')\nEOF",
            f"cat > plan.md <<'EOF'\n{self.PROSE}\nEOF\nexport ENGINEERING_LOOP_HOME=/tmp/x"], HOME)


if __name__ == "__main__":
    unittest.main()
