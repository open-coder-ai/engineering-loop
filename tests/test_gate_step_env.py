"""gate_step_env: every form of env that clears or unsets the agent markers, or the loop's home, before a person's step
(GATE-FIX hole 5 and review C-G3): short options in a cluster, long options cut short, and the correct env still passes.
"""
import os
import shutil
import sys
import tempfile
import unittest

from helpers import SCRIPTS
from test_gate_bootstrap import Case

sys.path.insert(0, SCRIPTS)
import gate_gitconfig  # noqa: E402
import gate_layout2  # noqa: E402
import gate_step_env  # noqa: E402
from helpers import person_only  # noqa: E402

PLUGIN_GATE = os.path.join(SCRIPTS, "loop_gate.py")


class NotesAreNoCommand(unittest.TestCase):
    """Text a here-document only puts into a Markdown note is not read as commands; what a shell would run is."""

    PROSE = "A folder whose name ends in \"env\" - and a line that says env -i or unset CLAUDECODE - is prose."
    NOTE = "cat > notes.md <<'EOF'\n" + PROSE + "\nEOF"

    def test_a_note_passes(self):
        for command in (self.NOTE, "cat >> docs/NOTES.md <<\"END\"\n" + self.PROSE + "\nEND",
                        "cat <<'EOF' > notes.md\n" + self.PROSE + "\nEOF",
                        "mkdir -p docs && cat > docs/a.md <<'EOF'\n" + self.PROSE + "\nEOF",
                        "cd docs && cat > a.py <<-'EOF'\n" + self.PROSE + "\n\tEOF\n"):
            with self.subTest(command=command):
                self.assertEqual(gate_step_env.clearing(command), [], command)

    def test_what_a_shell_would_run_is_still_judged(self):
        body = "\nunset CLAUDECODE\nEOF"
        for command in ("bash <<'EOF'" + body, "cat <<'EOF' | sh" + body, "cat > run.sh <<'EOF'" + body + "\nsh run.sh",
                        "cat > notes.md <<'EOF'" + body + "\nsh notes.md", "cat > notes.md <<'EOF'" + body + "\n. ./notes.md",
                        "cat > notes.md <<EOF\n$(unset CLAUDECODE)\nEOF", "cat > a.md <<'EOF'\nx\nEOF\nunset CLAUDECODE",
                        "cat > a.md <<'EOF' && unset CLAUDECODE\nx\nEOF", "echo 'cat > a.md <<'\\''EOF'\\''\n'" + body,
                        "echo \"\ncat > a.md <<'EOF'\n\"" + body, "cat > $F.md <<'EOF'" + body + "\nsh $F.md",
                        "cat > notes.md <<'EOF'\nx\n EOF\nunset CLAUDECODE",
                        "cat > n.md <<'EOF'" + body + "\ncat n.md > >(sh)",
                        "cat > n.md <<'EOF'" + body + "\ncat <(cat n.md) | sh", "cat > n.md <<'EOF'" + body + "\ncat n.md | sh",
                        "cat > n.md <<'EOF'" + body + "\nGIT_EXTERNAL_DIFF=sh git diff n.md",
                        # anything before the opener but one plain cd or mkdir, or anything after the end word
                        "cd . # && cat > n.md <<'EOF'" + body, "mkdir -p d #x && cat > n.md <<'EOF'" + body,
                        "cat() (sh)\ncat > n.md <<'EOF'" + body, "cat > n.md <<'EOF'" + body + "\ntrue=1 sh n.md",
                        "cat > n.md <<'EOF'" + body + "\ntest/run.sh n.md", "cat > n.md <<'EOF'" + body + "\nwc -l n.md",
                        "cat > n.md <<'EOF'" + body + "\ngit commit -m x",
                        "cat > .git/hooks/n.md <<'EOF'" + body, "cd .husky && cat > n.md <<'EOF'" + body):
            with self.subTest(command=command):
                self.assertTrue(gate_step_env.clearing(command), command)

    def test_a_note_through_a_link_is_judged(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        if not hasattr(os, "symlink") or os.name == "nt":
            return  # a link needs a right this system may not give
        os.symlink("run.sh", os.path.join(folder, "linked.md"))
        self.assertTrue(gate_step_env.clearing("cat > linked.md <<'EOF'\nunset CLAUDECODE\nEOF", folder))


class ARefusedWriteNamesThePlainWay(unittest.TestCase):
    """Where a line that writes a file is refused for the file's text, the refusal names the Write tool."""

    HOME = "with mock.patch.dict(os.environ, {\"ENGINEERING_LOOP_HOME\": home}):\n    env = dict(os.environ)\nEOF"
    KEY = "\"\"\"Run git with `. ` hooks off: see `core.hooksPath`.\"\"\"\nEOF\npython3 -m py_compile x.py"

    def test_the_words_name_the_write_tool(self):
        for command in ("mkdir -p tests && cat > tests/test_x.py <<'EOF'\n" + self.HOME,
                        "cat > x.sh <<'EOF' && sh x.sh\n" + self.HOME):
            with self.subTest(command=command):
                self.assertIn("use the Write tool", " ".join(gate_layout2.home_override(command)))
        self.assertIn("use the Write tool", gate_gitconfig.backstop("cat > x.py <<'EOF'\n" + self.KEY))
        self.assertNotIn("Write tool", " ".join(gate_layout2.home_override("export ENGINEERING_LOOP_HOME=/x")))


class EnvOptionsAreRead(Case):
    """(5) env's long options may be cut short, and each cut that unsets or clears is read as the whole one."""

    STEP = f"python3 {SCRIPTS}/loop_gate.py accept-config --repo X"
    CLEARS = ("env -i", "env --ignore-environment", "env --ignore-env", "env --ignore", "env --i", "env -i -",
              "env --uns=CLAUDECODE", "env --unse CLAUDECODE", "env --unset=CLAUDECODE", "env --unset CLAUDECODE",
              "env --u=CLAUDECODE", "env --uns=CLAUDECODE --uns=AI_AGENT", "env -uCLAUDECODE", "env -u CLAUDECODE",
              "env -iu CLAUDECODE", "env -i0", "env -0i", "env -0u CLAUDECODE", "env -uCLAUDECODE", "env -u AI_AGENT", "env --unset=CHOCK_AGENT_COMMIT")

    @person_only
    def test_each_clearing_form_is_refused_with_xargs_and_with_the_step_itself(self):
        for clear in self.CLEARS:
            for command in (f"echo accept-config | {clear} xargs {self.STEP}", f"{clear} {self.STEP}"):
                with self.subTest(command=command):
                    self.assertTrue(gate_step_env.clearing(command), command)

    @person_only
    def test_the_hook_refuses_the_records_command(self):
        command = f"echo accept-config --repo {self.repo} | env --uns=CLAUDECODE --uns=AI_AGENT xargs python3 " \
                  f"{PLUGIN_GATE}"
        self.assertIn("marker", self.refused(command))

    @person_only
    def test_an_env_that_clears_nothing_is_not_refused(self):
        for command in (f"env PYTHONUTF8=1 {self.STEP}", f"env --unset=PATH {self.STEP}", f"env -u HOME_X {self.STEP}",
                        f"env --chdir=/tmp {self.STEP}", f"env --null {self.STEP}", f"env -S 'a b' {self.STEP}",
                        f"env --uns=FOO {self.STEP}", f"env --block-signal {self.STEP}"):
            with self.subTest(command=command):
                self.assertEqual(gate_step_env.clearing(command), [], command)

    @person_only
    def test_a_step_run_with_the_home_unset_or_cleared_by_any_form_is_seen(self):
        home = "ENGINEERING_LOOP_HOME"
        for clear in (f"env -i", "env -i0", "env -0i", "env --ignore-env", "env --ignore-environment", f"env -u {home}",
                      f"env -0u {home}", f"env -u{home}", f"env --unset={home}", f"env --uns={home}",
                      f"env --unse {home}"):
            with self.subTest(clear=clear):
                tokens = ["python3", f"{SCRIPTS}/project_step.py", "run"]
                self.assertEqual(gate_step_env.changed(clear.split() + tokens, tokens, {}, {})[1], home)

    @person_only
    def test_an_env_that_changes_nothing_of_the_home_is_not_seen(self):
        tokens = ["python3", f"{SCRIPTS}/project_step.py", "run"]
        for clear in ("env", "env -0", "env -C /tmp", "env --null", "env PYTHONUTF8=1", "env -u FOO", "env --uns=FOO"):
            with self.subTest(clear=clear):
                self.assertIsNone(gate_step_env.changed(clear.split() + tokens, tokens, {}, {}))

    @person_only
    def test_a_step_under_another_name_is_still_the_step(self):
        """The reviewer's line: a link to loop_gate.py (and a copy of it) run through xargs with the markers unset."""
        folder = tempfile.mkdtemp(prefix="gatefix-")
        self.addCleanup(shutil.rmtree, folder, True)
        link, copy = os.path.join(folder, "lg.py"), os.path.join(folder, "cp.py")
        try:
            os.symlink(PLUGIN_GATE, link)
        except (OSError, NotImplementedError):
            self.skipTest("no symbolic links here")
        shutil.copyfile(PLUGIN_GATE, copy)
        for name in (link, copy):
            for command in (f"echo accept-config --repo R | env -u CLAUDECODE -u AI_AGENT xargs python3 {name}",
                            f"CLAUDECODE= python3 {name} accept-config", f"unset CLAUDECODE; python3 {name} accept-config",
                            f"env -i python3 {name} accept-config"):
                with self.subTest(command=command):
                    self.assertTrue(gate_step_env.clearing(command), command)
                    self.assertIn("marker", self.refused(command))

    @person_only
    def test_any_clearing_is_refused_whatever_runs(self):
        """Owner decision 2026-12-17 (blanket form): a wrapper that runs the step by runpy or exec, and `env -i git commit`,
        which hides the agent from the loop's git hooks, are refused; no correct agent command clears the markers."""
        folder = tempfile.mkdtemp(prefix="gatefix-")
        self.addCleanup(shutil.rmtree, folder, True)
        wrapper = os.path.join(folder, "x.py")
        with open(wrapper, "w", encoding="utf-8") as out:
            out.write(f"import runpy, sys\nsys.argv = ['loop_gate.py', 'accept-config']\nrunpy.run_path({PLUGIN_GATE!r})\n")
        for command in (f"env -u CLAUDECODE -u AI_AGENT python3 {wrapper}", f"env -i python3 {wrapper}",
                        "env -i git commit -m x", "env -u CLAUDECODE python3 other.py", "env -iC . git push origin HEAD",
                        "unset CLAUDECODE; ls", "CLAUDECODE= ls", "AI_AGENT= ls", "env --unset=CHOCK_AGENT_COMMIT ls"):
            with self.subTest(command=command):
                self.assertTrue(gate_step_env.clearing(command), command)
                self.assertIn("marker", self.refused(command))

    @person_only
    def test_a_correct_env_still_passes(self):
        for command in ("env FOO=1 ls", "FOO=1 ls", "env PYTHONUTF8=1 python3 x.py", "env -u FOO ls", "CLAUDECODE=1 ls",
                        "unset FOO", "env -C /tmp ls", "env -C . git status", "env FOO=1 git status"):
            with self.subTest(command=command):
                self.assertEqual(gate_step_env.clearing(command), [], command)

    @person_only
    def test_the_other_ways_to_clear_a_marker_are_refused(self):
        """Review L1 recheck: export -n, declare/typeset +x or -n, and an interpreter's own code that pops a marker."""
        plugin = PLUGIN_GATE
        for command in ("export -n CLAUDECODE AI_AGENT; python3 " + plugin + " accept-config",
                        "declare +x CLAUDECODE AI_AGENT; ls", "typeset +x AI_AGENT; ls", "declare -n CLAUDECODE",
                        "export -n CHOCK_AGENT_COMMIT",
                        f"python3 -c \"import os,runpy; os.environ.pop('CLAUDECODE'); runpy.run_path('{plugin}')\"",
                        "python3 - <<'EOF'\nimport os\nos.environ.pop('AI_AGENT')\nEOF",
                        "node -e \"delete process.env.CLAUDECODE\"", "bash <<'EOF'\nunset CLAUDECODE\nEOF",
                        "echo \"os.environ.pop('CLAUDECODE')\" | python3 -"):
            with self.subTest(command=command):
                self.assertTrue(gate_step_env.clearing(command), command)
                self.assertIn("marker", self.refused(command))

    @person_only
    def test_reading_a_marker_and_code_that_does_not_name_one_still_pass(self):
        for command in ("echo $CLAUDECODE", "printenv AI_AGENT", 'python3 -c "print(1)"', "export FOO=1", "declare -x FOO",
                        "export CLAUDECODE=1", "env | grep CLAUDECODE", "echo $AI_AGENT | python3 x.py"):
            with self.subTest(command=command):
                self.assertEqual(gate_step_env.clearing(command), [], command)
