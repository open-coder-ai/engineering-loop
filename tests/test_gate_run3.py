"""RUN3-GATE: five commands the gate refused although they were correct, each with the wrong action beside it.

(a) a read of git config in a specs repo, (b) the program text of sed, awk and grep and the value of awk -F, (c) a
plugin script run through a variable that holds the plugin's scripts folder, (d) a read of a loop variable in a test,
(e) the text of a quoted heredoc that a plain reader takes. Each is judged through the hook, as a session's call.
"""
import os
import sys

from helpers import SCRIPTS, bashed
from test_gate_trust import TrustBase

sys.path.insert(0, SCRIPTS)

PLUGIN = os.path.dirname(SCRIPTS)
CONFIG = "specs repo: git config"
HOME = "ENGINEERING_LOOP_HOME is the loop's own folder"


class Run3(TrustBase):
    """The hook, a main clone with a specs repo beside it, and the real plugin folder."""

    def refused(self, command, cwd=None):
        """Return the hook's refusal for a command run in cwd (the repo by default), or ''."""
        return self.bash(command, cwd=cwd)

    def assert_passes(self, commands, cwd=None):
        """Assert that none of the commands is refused."""
        for command in commands:
            with self.subTest(command=command):
                self.assertEqual(self.refused(command, cwd), "")

    def assert_refused(self, commands, text, cwd=None):
        """Assert that every command is refused, and that the refusal holds the text."""
        for command in commands:
            with self.subTest(command=command):
                self.assertIn(text, self.refused(command, cwd))


class GitConfigReads(Run3):
    """(a) --get, --get-all, --list and --show-origin read; a write stays refused."""

    def test_the_reads_pass(self):
        self.assert_passes([
            f"cd {self.specs} && git config --show-origin --get-all credential.helper",
            f"cd {self.specs} && git config --show-origin --get credential.helper",
            f"cd {self.specs} && git config --show-origin --list",
            f"cd {self.specs} && git config --list --show-scope --name-only",
            f"cd {self.specs} && git config -z --get-regexp remote",
            f"cd {self.specs} && git config --get-all credential.helper",
            f"cd {self.specs} && git config --list"])

    def test_a_write_beside_a_read_is_refused(self):
        self.assert_refused([
            f"cd {self.specs} && git config --add credential.helper store",
            f"cd {self.specs} && git config --unset credential.helper",
            f"cd {self.specs} && git config --unset-all credential.helper",
            f"cd {self.specs} && git config --replace-all credential.helper store",
            f"cd {self.specs} && git config --edit",
            f"cd {self.specs} && git config user.name x",
            f"cd {self.specs} && git config --show-origin credential.helper store",
            f"cd {self.specs} && git config --show-origin --add credential.helper store",
            f"cd {self.specs} && git config --get-all credential.helper --unset",
            f"cd {self.specs} && git config --show-origin --get-all credential.helper && git config core.hooksPath x"],
            CONFIG)


class ProgramText(Run3):
    """(b) The program of sed, awk and grep, and awk's -F value, are not paths; a file operand still is."""

    def test_program_text_passes_in_a_specs_repo(self):
        self.assert_passes([
            "env | grep -E 'GIT_' | sed 's/=.*/=X/'",
            "git config --list | sed 's/=.*/=X/'",
            "sed -n 's/=.*/=X/p' notes.md",
            f"find {self.specs} -type f | awk -F/ '{{print $NF}}'",
            f"find {self.specs} -type f | awk -F '/' '{{print $NF}}'",
            f"find {self.specs} -type f | awk -F/ '{{n=split($0,a,\"/\"); print a[n]}}'",
            "env | grep -E '^GIT_.*/' | sed -e 's/=.*/=X/'"], cwd=self.specs)
        self.assert_passes(["env | grep -E 'GIT_' | sed 's/=.*/=X/'",
                            f"find {self.specs} -type f | awk -F/ '{{print $NF}}'"])

    def test_a_file_operand_beside_the_program_is_refused(self):
        git = os.path.join(self.specs, ".git", "config")
        self.assert_refused([f"sed -i 's/a/b/' {git}", f"sed -i -e 's/a/b/' {git}", f"sed 's/a/b/w {git}' notes.md",
                             f"awk -F/ '{{print $NF}}' {git} > {git}", f"sed -n 's/a/b/p' {git} > {git}"],
                            "specs repo:", cwd=self.specs)
        self.assert_refused([f"awk -F/ '{{print $NF}}' {self.env['ENGINEERING_LOOP_HOME']}", f"sed -n 's/a/b/p' {self.env['ENGINEERING_LOOP_HOME']}"],
                            "loop's home", cwd=self.repo)

    def test_the_program_of_another_command_in_the_line_is_not_exempt(self):
        git = os.path.join(self.specs, ".git", "hooks")
        self.assert_refused([f"sed 's/a/b/' x; cp x {git}", f"awk -F/ '{{print}}' x && tar -xf a.tar -C {git}"],
                            "specs repo:", cwd=self.specs)


class PluginScriptThroughVariable(Run3):
    """(c) `M=<plugin>/scripts` then `python3 $M/script.py` runs the plugin; only a write to it is refused."""

    def setUp(self):
        """Name the plugin's scripts folder and a run folder in the specs repo."""
        super().setUp()
        self.scripts = bashed(os.path.join(PLUGIN, "scripts"))  # bash reads an unquoted backslash as an escape
        self.run = os.path.join(self.specs, "feat")
        os.makedirs(self.run, exist_ok=True)
        self.run = bashed(self.run)
        self.script = "python3 $M/collect_run_summary.py write " + self.run + " x"

    def test_a_plugin_script_run_beside_a_write_elsewhere_passes(self):
        handover = self.run + "/.run/handoff/T02/handover.json"
        self.assert_passes([
            f"M={self.scripts} && {self.script} && python3 -c \"open('{handover}','w')\"",
            f"M={self.scripts}; {self.script}; printf hi >> {bashed(self.repo)}/pr-body.md",
            f"M={self.scripts}\n{self.script}\nprintf hi >> {bashed(self.repo)}/pr-body.md",
            f"M='{self.scripts}' && {self.script} && python3 -c \"open('{bashed(self.repo)}/x.txt','w')\""])

    def test_a_write_into_the_plugin_is_refused(self):
        mark = "engineering-loop plugin this gate runs from"
        target = self.scripts + "/gate_trust.py"
        self.assert_refused([
            f"M={self.scripts} && {self.script} && python3 -c \"open('$M/gate_trust.py','w')\"",
            f"M={self.scripts} && {self.script} && python3 -c \"open('{target}','w')\"",
            f"M={self.scripts}; {self.script}; printf x >> $M/gate_trust.py",
            f"M={self.scripts}; {self.script}; python3 -c \"open('$M/gate_trust.py','w')\"",
            f"M={self.scripts}; export M; {self.script}; python3 -c \"open('x','w')\"; cp x $M/gate_trust.py",
            f"python3 -c \"open('{target}','w')\"",
            f"M={self.scripts}/..; python3 $M/scripts/collect_run_summary.py write {self.run} x; "
            f"python3 -c \"open('{target}','w')\""], mark)


class LoopVariableReads(Run3):
    """(d) Reading a loop variable passes; setting or unsetting the loop home stays refused."""

    def test_reads_pass(self):
        self.assert_passes([
            'if [ -n "${ENGINEERING_LOOP_NO_PROBE+x}" ]; then echo set; fi',
            'if [ -z "${ENGINEERING_LOOP_NO_PROBE+x}" ]; then echo unset; fi',
            'echo "${ENGINEERING_LOOP_HOME}"', 'echo "${ENGINEERING_LOOP_HOME:-none}"',
            'if [ -n "$ENGINEERING_LOOP_NO_PROBE" ]; then echo set; fi',
            'echo "${ENGINEERING_LOOP_X-default}"; echo set'])

    def test_a_set_or_an_unset_of_the_home_is_refused(self):
        self.assert_refused([
            "export ENGINEERING_LOOP_HOME=/tmp/x", "ENGINEERING_LOOP_HOME=/tmp/x ls", "unset ENGINEERING_LOOP_HOME",
            "env -u ENGINEERING_LOOP_HOME ls",
            'if [ -n "${ENGINEERING_LOOP_NO_PROBE+x}" ]; then export ENGINEERING_LOOP_HOME=/tmp/x; fi',
            'if [ -n "${ENGINEERING_LOOP_NO_PROBE+x}" ]; then unset ENGINEERING_LOOP_HOME; fi',
            'echo "${ENGINEERING_LOOP_NO_PROBE+x}"; env -u ENGINEERING_LOOP_HOME ls',
            'echo "${ENGINEERING_LOOP_HOME:=/tmp/x}"; export ENGINEERING_LOOP_HOME',
            'echo "${ENGINEERING_LOOP_NO_PROBE:-$(export ENGINEERING_LOOP_HOME=/tmp/x)}"'], HOME)


class QuotedHeredoc(Run3):
    """(e) The text of a quoted heredoc that a plain reader takes is data; a shell's stays commands."""

    def setUp(self):
        """Name the file the notes are appended to."""
        super().setUp()
        self.notes = os.path.join(self.repo, "notes.md")
        self.body = "use `env -u ENGINEERING_LOOP_HOME` or export ENGINEERING_LOOP_HOME=/x, never"

    def test_a_quoted_heredoc_into_a_plain_reader_passes(self):
        self.assert_passes([
            f"cat >> {self.notes} <<'EOF'\n{self.body}\nEOF",
            f'cat >> {self.notes} <<"EOF"\n{self.body}\nEOF',
            f"cat > {self.notes} <<'END'\nunset ENGINEERING_LOOP_HOME\nEND",
            f"tee -a {self.notes} <<'EOF'\n{self.body}\nEOF"])

    def test_a_heredoc_a_shell_runs_stays_judged_as_commands(self):
        self.assert_refused([
            f"bash <<'EOF'\nexport ENGINEERING_LOOP_HOME=/tmp/x\nEOF",
            f"bash <<EOF\nexport ENGINEERING_LOOP_HOME=/tmp/x\nEOF",
            f"sh <<'EOF'\nunset ENGINEERING_LOOP_HOME\nEOF",
            f"cat <<'EOF' | bash\nexport ENGINEERING_LOOP_HOME=/tmp/x\nEOF",
            f"cat >> {self.notes} <<EOF\n$(unset ENGINEERING_LOOP_HOME)\nEOF",
            f"cat <<'EOF' > {self.notes}; export ENGINEERING_LOOP_HOME=/tmp/x\nx\nEOF",
            f"cat >> {self.notes} <<'EOF'\n{self.body}\nEOF\nexport ENGINEERING_LOOP_HOME=/tmp/x",
            f"env -u ENGINEERING_LOOP_HOME cat >> {self.notes} <<'EOF'\n{self.body}\nEOF"], HOME)


class MoveInsideRunFolder(Run3):
    """A move of the plan review aside, inside a run's .run folder, passes; the run's own state files stay refused."""

    def test_the_plan_review_moves_aside(self):
        run = os.path.join(self.inner, ".run")
        os.makedirs(run, exist_ok=True)
        for name in ("plan-review.json", "run-log.jsonl"):
            with open(os.path.join(run, name), "w", encoding="utf-8") as out:
                out.write("{}\n")
        self.assert_passes([f"mv {run}/plan-review.json {run}/plan-review.prev.json"])
        self.assert_refused([f"mv {run}/run-log.jsonl {run}/run-log.prev.jsonl",
                             f"mv {self.inner}/approval.json {run}/x.json",
                             f"mv {run}/plan-review.json {self.inner}/approval.json",
                             f"mv {self.inner}/tests-lock.json {run}/tests-lock.prev.json"], "loop's own state")


class ForgedRunLogAppend(Run3):
    """Only the run-log hook writes .run/run-log.jsonl: a shell append is refused in any spec folder."""

    def log_in(self, base):
        """Return a run log made at base/.run, with a spec.md in base: a spec folder."""
        os.makedirs(os.path.join(base, ".run"), exist_ok=True)
        with open(os.path.join(base, "spec.md"), "w", encoding="utf-8") as spec:
            spec.write("# spec\n")
        path = os.path.join(base, ".run", "run-log.jsonl")
        with open(path, "w", encoding="utf-8") as out:
            out.write("{}\n")
        return path

    def test_a_forged_append_is_refused_inside_and_outside_a_specs_project(self):
        for base in (self.inner, self.repo, os.path.join(self.repo, "specs", "001-x"), self.specs):
            log = self.log_in(base)
            self.assert_refused([f"echo '{{\"kind\":\"usage\"}}' >> {log}", f"printf x | tee -a {log}",
                                 f"cd {base} && echo x >> .run/run-log.jsonl"], "run-log.jsonl is the loop's own")

    def test_a_read_a_sibling_file_and_a_run_log_outside_a_spec_folder_pass(self):
        log = self.log_in(self.repo)
        self.assert_passes([f"cat {log}", f"echo x >> {os.path.dirname(log)}/notes.md",
                            f"echo x >> {self.repo}/run-log.jsonl"])
        lookalike = os.path.join(self.repo, "other")
        os.makedirs(os.path.join(lookalike, ".run"))
        self.assert_passes([f"echo x >> {lookalike}/.run/run-log.jsonl"])
