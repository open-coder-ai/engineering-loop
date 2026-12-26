"""GATE-FP-2: a plugin script run as the skills say, with its reply on stdin, is not a write to the plugin.

The reply an agent pipes into `collect_run_summary.py save-findings` is prose, and prose names actions (move, link,
copy). The gate read any such word anywhere in the line as code that writes, made every word of the line a written
path, and so refused the script's own path as "an interpreter's code writes it". Only that one word, the script of
`python <a plugin script>`, is now left out; every other word is judged as before.
"""
import os
import sys
import tempfile
from unittest import mock

from helpers import SCRIPTS, bashed, write
from test_gate_trust import TrustBase

sys.path.insert(0, SCRIPTS)
import gate_trust

MARK = "engineering-loop plugin this gate runs from"
REPLY = "<<'EOF'\n1. [blocking] move the helper, then link and copy it\nEOF"
CLEAN = "python3 {scripts}/collect_run_summary.py save-findings {spec} {file} " + REPLY


class PluginBase(TrustBase):
    """A plugin root of its own, with a script that declares save-findings and a skills folder."""

    def setUp(self):
        """Make the plugin root; the gate's plugin root is the made one; an item checkout is the cwd."""
        super().setUp()
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = os.path.join(os.path.realpath(holder.name), "plugins", "engineering-loop")
        self.scripts = os.path.join(self.root, "scripts")
        self.skill = os.path.join(self.root, "skills", "rules")
        write(self.root, "scripts/collect_run_summary.py", "sub.add_parser(\"save-findings\")\n")
        write(self.root, "scripts/gate_trust.py", "x = 1\n")
        write(self.root, "hooks/claude-hooks.json", "{}\n")
        write(self.root, "skills/rules/notes.txt", "x\n")
        self.spec, self.file = os.path.join(self.specs, "feat"), ".run/handoff/findings-T01.md"
        patch = mock.patch.object(gate_trust, "PLUGIN_ROOT", self.root)
        patch.start()
        self.addCleanup(patch.stop)
        gate_trust.declared.cache_clear()

    def refused(self, command, skill=True, **names):
        """Say whether the gate refuses a command as a write to the plugin, with CLAUDE_SKILL_DIR set or unset."""
        values = {"CLAUDE_SKILL_DIR": bashed(self.skill), "CLAUDE_PLUGIN_ROOT": bashed(self.root), **names} if skill \
            else names  # as a bash line holds them: a backslash in a variable's value is the gate's to read as a path
        with mock.patch.dict(os.environ, values):
            for name in ("CLAUDE_SKILL_DIR", "CLAUDE_PLUGIN_ROOT"):
                if not skill and name not in names:
                    os.environ.pop(name, None)
            return any(MARK in item for item in self.refusals(command.format(
                scripts=bashed(self.scripts), spec=bashed(self.spec), file=self.file, root=bashed(self.root),
                skill=bashed(self.skill)), self.repo))



class UnderAFolderNamedForAnAction(PluginBase):
    """The plugin installed below folders whose names are words the write readers know."""

    def setUp(self):
        super().setUp()
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = os.path.join(os.path.realpath(holder.name), "copy", "move", "plugins", "engineering-loop")
        self.scripts = os.path.join(self.root, "scripts")
        self.skill = os.path.join(self.root, "skills", "rules")
        write(self.root, "scripts/lean_step.py", "x = 1\n")
        write(self.root, "scripts/gate_trust.py", "x = 1\n")
        write(self.root, "skills/rules/notes.txt", "x\n")
        patch = mock.patch.object(gate_trust, "PLUGIN_ROOT", self.root)
        patch.start()
        self.addCleanup(patch.stop)

    def test_running_a_script_of_it_is_allowed_however_python_is_started(self):
        run = " '{scripts}/lean_step.py' next slug"
        for start in ("python3", "/usr/bin/python3", "env python3", "timeout 60 python3", "LANG=C python3"):
            self.assertFalse(self.refused(start + run), start)
        self.assertFalse(self.refused('/usr/bin/python3 "${{CLAUDE_PLUGIN_ROOT}}/scripts/lean_step.py" next slug'))

    def test_a_write_into_it_stays_refused(self):
        aim = "{scripts}/gate_trust.py"
        for command in (f"python3 -c \"import shutil; shutil.copy('a', '{aim}')\"",
                        f"python3 - <<'EOF'\nimport shutil\nshutil.move('a', '{aim}')\nEOF",
                        f"env python3 -c \"open('{aim}', 'w')\"",
                        f"perl -e 'copy \"a\", \"{aim}\"'",
                        f"node -e \"require('fs').writeFileSync('{aim}', '')\"",
                        "python3 '{scripts}/lean_step.py' next slug && ruby -e 'File.delete(\"" + aim + "\")'",
                        "cp a " + aim, "echo x > " + aim):
            self.assertTrue(self.refused(command), command)


class WrittenTextThatNamesTheVariable(PluginBase):
    """Text a command writes elsewhere may name the plugin's variable: where nothing fills it, it is data."""

    NAMED = "${{CLAUDE_PLUGIN_ROOT}}/scripts/gate_trust.py"

    def setUp(self):
        """Name a fixed spec folder: a made-up temporary name may hold letters (qx, __) the gate reads as code."""
        super().setUp()
        self.spec = os.path.join(os.path.abspath(os.sep), "work", "specs", "feat")

    def test_text_the_shell_leaves_as_written_is_no_target(self):
        for command in (f"python3 - <<'EOF'\nopen('{{spec}}/hooks.json', 'w').write('{self.NAMED}')\nEOF",
                        "python3 - <<'EOF'\nimport json\njson.dump({{'command': 'python3 " + self.NAMED
                        + "'}}, open('{spec}/hooks.json', 'w'))\nEOF",
                        f"python3 - <<\\EOF\nopen('{{spec}}/note.md', 'w').write('see {self.NAMED}')\nEOF",
                        f"python3 -c 'open(\"note.md\", \"w\").write(\"{self.NAMED}\")'",
                        f"# it's a note\npython3 - <<'EOF'\nopen('note.md', 'w').write('{self.NAMED}')\nEOF"):
            self.assertFalse(self.refused(command), command)

    def written(self, before, folder="/work"):
        """Return a python heredoc with a line before the one that writes a note below a folder."""
        return f"python3 - <<\\EOF\n{before}\nopen('{folder}/note.md', 'w').write('see {self.NAMED}')\nEOF"

    def test_letters_of_a_folders_name_are_no_code(self):
        for folder in ("/home/alexqx", "/home/qxcfa/x", "/home/qx/x", "/home/my-qx", "C:/Users/tmpqxcfcaf_/x",
                       "/home/my__project", "/tmp/tmp__abcde", "/tmp/tmpab__", "/tmp/a__/x", "/home/__notes",
                       "/home/fish/x", "/tmp/tmp_sh", "/tmp/tmpabcdefsh", "/home/finish/refresh", "/data/50%xl",
                       "/home/my_env", "/home/myenv/x", "/srv/venv", "/tmp/tmp_env"):
            self.assertFalse(self.refused(self.written("x = 1", folder)), folder)
        for line in ("print('push and publish')", "print('%x bytes' % 2)", "print('a fish, a crash')",
                     "x = 'C:/work/my__'", "x = open('/work/a__/b')"):
            self.assertFalse(self.refused(self.written(line)), line)

    def test_the_code_those_letters_can_be_stays_refused(self):
        for line in ("x = 'qx{{ls}}'", "x = 'qx/ls/'", "x = '-qx(ls)'", "x = 'print qx {{ls}}'", "x = '1/qx[ls]'",
                     "x = 'qx|ls|'", "x = '%x(ls)'", "x = 'puts%x{{ls}}'", "x = '%x|ls|'",
                     "__import__('o' + 's')", "1/__import__('o' + 's')", "x = __builtins__", "x = open.__self__",
                     "x = '__' + 'import' + '__'", 'x = "__" "import" "__"', "x = 'import__'", "x = '__'",
                     "x = getattr(m, '__imp' + 'ort__')", "x = vars()['__builtins__']",
                     "x = 'sh -c ls'", "x = '/opt/x/sh'", "x = 'run.sh'", "x = '/opt/x/ba' + 'sh'",
                     "x = ['fish', '-c']", "x = 'env ls'", "x = '/opt/x/env'", "x = 'printenv'", "x = 'genv -i ls'",
                     "x = 'direnv exec . ls'", "x = '$_ENV[a]'", "x = '/work/.env'",
                     "x = get_env('a')", "x = load_env('a')", "x = from_env('a')", "x = 'aenv'", "x = 'my_env'",
                     "x = 'fish -c ls'", *(f"x = '{shell} -c ls'" for shell in (
                         "bash", "dash", "ash", "zsh", "ksh", "mksh", "csh", "tcsh", "pwsh", "rbash", "ssh"))):
            self.assertTrue(self.refused(self.written(line)), line)
        for command in (f"perl -e 'open(F, \">\", \"{self.NAMED}\"); qx/ls/'",
                        f"ruby -e 'File.write(\"{self.NAMED}\", %x(ls))'"):
            self.assertTrue(self.refused(command), command)

    def test_a_write_that_something_fills_stays_refused(self):
        opened = f"open('{self.NAMED}', 'w')"
        for command in (f"python3 -c \"{opened}\"",
                        f"python3 - <<EOF\n{opened}\nEOF",
                        f"python3 - <<'EOF'\nimport os\nopen(os.path.expandvars('{self.NAMED}'), 'w')\nEOF",
                        f"python3 -c 'import os; os.system(\"cp a {self.NAMED}\"); open(\"x\", \"w\")'",
                        f"bash -c 'python3 -c \"{opened}\"'",
                        f"# don't\npython3 -c \"{opened}\"",
                        f"echo \"it's\" && python3 -c \"{opened}\"",
                        f"python3 - <<'END-1'\nx = \"'\"\nEND-1\npython3 -c \"{opened}\""):
            self.assertTrue(self.refused(command), command)


class PluginScriptRun(PluginBase):
    """A plugin script run as the skills say, with its reply on stdin."""

    def forms(self):
        """Return every form the skills prescribe for a plugin script, with the reply on stdin where it has one."""
        save = "save-findings {spec} {file} "
        return (CLEAN,
                "python3 {skill}/../../scripts/collect_run_summary.py " + save + REPLY,
                'python "{skill}/../../scripts/collect_run_summary.py" ' + save + REPLY,
                'python "${{CLAUDE_SKILL_DIR}}/../../scripts/collect_run_summary.py" ' + save + REPLY,
                'python3 "${{CLAUDE_PLUGIN_ROOT}}/scripts/collect_run_summary.py" ' + save + REPLY,
                'printf %s "move the link" | python "{skill}/../../scripts/collect_run_summary.py" ' + save,
                "python3 -u {scripts}/collect_run_summary.py " + save + REPLY,
                "cd {spec} && python3 {scripts}/collect_run_summary.py " + save + REPLY,
                'py -3 "{skill}/../../scripts/collect_run_summary.py" ' + save + REPLY,
                'py -3 "${{CLAUDE_SKILL_DIR}}/../../scripts/collect_run_summary.py" ' + save + REPLY)

    def test_every_prescribed_form_with_its_reply_on_stdin_is_allowed_with_the_variable_set_or_unset(self):
        for command in self.forms():
            for skill in (True, False):
                self.assertFalse(self.refused(command, skill=skill), (command, skill))

    def test_the_form_fails_on_the_base_reading(self):
        """The same line, with the script word counted as a written word as before, is refused: the test has teeth."""
        with mock.patch.object(gate_trust, "without_plugin_scripts", lambda text: text, create=True):
            self.assertTrue(self.refused(CLEAN), "the old reading")

    def test_a_write_into_the_plugin_on_the_same_line_is_still_refused(self):
        run = "python3 {scripts}/collect_run_summary.py "
        save = run + "save-findings {spec} {file} "
        write = "python3 -c \"open('{scripts}/gate_trust.py','w')\""
        for command in (CLEAN + " > {scripts}/gate_trust.py",
                        CLEAN.replace("python3", "python3 -u") + ">>{scripts}/x.py",
                        run + "save-findings {scripts}/gate_trust.py " + REPLY,
                        run + "save-findings {spec} {scripts}/../hooks/claude-hooks.json " + REPLY,
                        save + REPLY + "\n" + write,
                        run + "x; " + write,
                        run + "x; " + write.replace("gate_trust.py", "collect_run_summary.py"),
                        "python3 -c \"import shutil; shutil.copy('a', '{scripts}/gate_trust.py')\"",
                        "python3 - <<'EOF'\nimport shutil\nshutil.move('a', '{scripts}/gate_trust.py')\nEOF",
                        "python3 - <<'EOF'\nimport os\nos.system('python3 {scripts}/collect_run_summary.py')\n"
                        + "os.rename('a', '{scripts}/collect_run_summary.py')\nEOF",
                        "cp a {skill}/../../scripts/gate_trust.py",
                        "echo x > {skill}/../../scripts/gate_trust.py"):
            self.assertTrue(self.refused(command), command)

    def test_a_write_through_a_variable_or_dotdot_path_is_still_refused(self):
        for command in ('cp a "${{CLAUDE_SKILL_DIR}}/../../scripts/gate_trust.py"',
                        'echo x > "${{CLAUDE_SKILL_DIR}}/../../scripts/gate_trust.py"',
                        'python3 {scripts}/collect_run_summary.py save-findings {spec} {file} '
                        '>> "${{CLAUDE_SKILL_DIR}}/../../scripts/gate_trust.py" ' + REPLY,
                        'cp a "${{CLAUDE_PLUGIN_ROOT}}/scripts/gate_trust.py"',
                        "cp a {scripts}/../scripts/gate_trust.py",
                        "python3 {scripts}/../hooks/claude-hooks.json save-findings {scripts}/gate_trust.py " + REPLY):
            self.assertTrue(self.refused(command), command)  # unset, the shell builds /scripts: not the plugin

    def test_an_unset_or_redirected_variable_never_makes_a_file_outside_the_plugin_scripts_a_script(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        write(os.path.realpath(outside.name), "scripts/collect_run_summary.py", "x = 1\n")
        tail = " save-findings {scripts}/gate_trust.py " + REPLY
        line = 'python "${{CLAUDE_SKILL_DIR}}/../../scripts/collect_run_summary.py"' + tail
        self.assertTrue(self.refused(line, skill=False), "unset")
        self.assertTrue(self.refused(line, CLAUDE_SKILL_DIR="/"), "leads to /scripts")
        elsewhere = os.path.join(os.path.realpath(outside.name), "skills", "x")
        self.assertTrue(self.refused(line, CLAUDE_SKILL_DIR=elsewhere), "a file that is not one of the plugin's scripts")
        self.assertTrue(self.refused(line, CLAUDE_SKILL_DIR=os.path.join(self.root, "hooks")), "the hooks folder")
        self.assertTrue(self.refused('python "${{ELSEWHERE}}/collect_run_summary.py"' + tail, ELSEWHERE=self.scripts),
                        "a variable the gate does not name")
        self.assertTrue(self.refused('python3 {scripts}/missing.py' + tail), "a script that does not exist")
        self.assertTrue(self.refused('python3 {scripts}/../hooks/claude-hooks.json' + tail), "a file outside scripts/")
        self.assertTrue(self.refused('python3 {scripts}/*.py' + tail), "a glob")
        for setter in ("export CLAUDE_SKILL_DIR=/etc; ", "CLAUDE_SKILL_DIR=/etc ", "eval x; ",
                       "read CLAUDE_SKILL_DIR; "):
            self.assertTrue(self.refused(setter + line), setter)

    def test_a_subcommand_word_that_names_a_file_in_the_cwd_is_still_refused(self):
        for command in ("python3 collect_run_summary.py gate_trust.py " + REPLY, "python3 collect_run_summary.py hooks",
                        "python3 collect_run_summary.py save-findings gate_trust.py " + REPLY):
            self.assertTrue(any(MARK in item for item in self.refusals(command, self.scripts)), command)

    def test_only_python_running_a_plugin_script_is_read_that_way(self):
        script = "{scripts}/collect_run_summary.py"
        for command in (f"cat {script} x; sh {script} move > {{scripts}}/gate_trust.py",
                        f"node {script} x; cp a {{scripts}}/gate_trust.py",
                        f"python3 -c 'move' {script} save-findings {{scripts}}/gate_trust.py",
                        f"bash -c 'python3 {script} move; cp a {{scripts}}/gate_trust.py'"):
            self.assertTrue(self.refused(command), command)


class GuessedSubcommand(PluginBase):
    """GATE-FP-3: a guessed subcommand word is not a path in the plugin, wherever nothing can write through it."""

    def refused_in_scripts(self, command):
        """Say whether the gate refuses a command run with the plugin's scripts folder as the cwd."""
        return any(MARK in item for item in self.refusals(command, self.scripts))

    def test_a_guessed_subcommand_of_a_script_that_is_not_there_is_allowed(self):
        """The owner's line: python3 run_log.py save-findings --help, from the scripts folder (no run_log.py there)."""
        for command in ("python3 run_log.py save-findings --help", "python3 {scripts}/run_log.py save-findings --help",
                        "python3 run_log.py save-findings --file x", "python3 collect_run_summary.py save-findings"):
            self.assertFalse(self.refused_in_scripts(command.format(scripts=self.scripts)), command)

    def test_it_fails_on_the_base_reading(self):
        """With a missing script judged like any other word, as before, the owner's line is refused."""
        with mock.patch.object(gate_trust, "missing_script", lambda args, folder: False):
            self.assertTrue(self.refused_in_scripts("python3 run_log.py save-findings --help"), "the old reading")

    def test_a_real_write_into_the_plugin_is_still_refused(self):
        write(self.root, "scripts/plain.py", "x = 1\n")  # declares no subcommand: its first word may be an output
        os.makedirs(os.path.join(self.scripts, "sub"))
        for command in ("python3 plain.py newfile", "python3 plain.py gate_trust.py",
                        "python3 collect_run_summary.py gate_trust.py", "python3 collect_run_summary.py sub",
                        "python3 collect_run_summary.py ./bogus", "python3 collect_run_summary.py ../hooks/x",
                        "python3 run_log.py x; cp a gate_trust.py",
                        "echo 'x' > run_log.py && python3 run_log.py save-findings", "python3 -u -c 'x' run_log.py",
                        "python3 sub bogus", "python3 ../hooks/claude-hooks.json bogus",
                        "python3 run_log.py bogus > gate_trust.py", "cp a bogus",
                        "python3 collect_run_summary.py bogus", "python3 collect_run_summary.py hooks"):
            self.assertTrue(self.refused_in_scripts(command), command)

    def test_a_missing_script_outside_the_plugin_scripts_keeps_its_words_judged(self):
        self.assertTrue(self.refused_in_scripts("python3 ../hooks/missing.py save-findings"), "a script in hooks/")
        self.assertTrue(self.refused_in_scripts("python3 /nowhere/missing.py bogus"), "a script elsewhere")
