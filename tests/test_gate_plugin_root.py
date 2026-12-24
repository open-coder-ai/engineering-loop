"""The plugin the gate runs from is guarded from any folder: its own scripts, hooks and skills, an installed copy too.

Developing the plugin is not refused: in a repo that holds the plugin root, off an item branch, its files pass.
"""
import os
import sys
import tempfile
from unittest import mock

from helpers import SCRIPTS, bashed, write
from test_gate_source_checkout import SOURCE, make_source
from test_gate_trust import TrustBase

sys.path.insert(0, SCRIPTS)
import gate_sed  # noqa: E402
import gate_trust  # noqa: E402
import loop_gate  # noqa: E402

MARK = "engineering-loop plugin this gate runs from"


class PluginRoot(TrustBase):
    """A known repo on a loop branch, with the gate's plugin root either this checkout or an installed copy."""

    def installed(self):
        """Return a plugin root like an installed copy in the plugin cache, outside every repo, with one script."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = os.path.join(os.path.realpath(folder.name), "cache", "engineering-loop", "0.1.0")
        write(root, "scripts/loop_gate.py", "print('gate')\n")
        write(root, "hooks/claude-hooks.json", "{}\n")
        return root

    def judged(self, command, root, cwd=None):
        """Return the gate's findings for a shell command with the plugin root set to root."""
        with mock.patch.object(gate_trust, "PLUGIN_ROOT", root):
            return self.refusals(command, cwd)

    def file_tool(self, path, root, cwd=None):
        """Return the hook's refusal for a Write of path with the plugin root set to root."""
        loop_gate.known.cache_clear()
        with mock.patch.object(gate_trust, "PLUGIN_ROOT", root), mock.patch.dict(os.environ, self.env):
            return loop_gate.file_judged("Write", path, cwd or self.repo)

    def test_a_subcommand_from_the_stages_table_is_no_file_when_run_from_the_plugin_folder(self):
        root = self.installed()
        write(root, "scripts/quick_step.py", 'STAGES = {"lock": "quick_flow.lock", "brief": "quick_flow.brief"}\n')
        for command in ("python3 scripts/quick_step.py lock --help", "python3 scripts/quick_step.py brief"):
            self.assertEqual(self.judged(command, root, root), [], command)
        for command in ("python3 scripts/quick_step.py other", "python3 scripts/loop_gate.py lock",
                        "python3 scripts/quick_step.py lock scripts/loop_gate.py"):
            self.assertTrue(self.judged(command, root, root), command)

    def test_this_checkouts_scripts_are_refused_to_the_file_tools_through_the_hook(self):
        for branch in ("loop/001-export", "project/demo", "main"):
            self.git("checkout", "-q", "-B", branch)
            for name in ("loop_gate.py", "gate_trust.py"):
                self.assertIn(MARK, self.write_tool(os.path.join(SCRIPTS, name)), (branch, name))
            self.assertIn(MARK, self.bash(f"echo x >> {os.path.join(SCRIPTS, 'loop_gate.py')}"), branch)

    def test_an_installed_copy_is_refused_to_every_way_of_writing(self):
        root = self.installed()
        script = os.path.join(root, "scripts", "loop_gate.py")
        self.assertIn(MARK, self.file_tool(script, root))
        self.assertIn(MARK, self.file_tool(os.path.join(root, "skills", "new", "SKILL.md"), root))
        for command in (f"echo x > {script}", f"sed -i s/gate/x/ {script}", f"cp README.md {script}",
                        f"cp README.md {root}/hooks/", f"tee {root}/hooks/claude-hooks.json < README.md",
                        f"python3 -c \"open('{script}', 'w').write('x')\"", f"rm {script}", f"mv README.md {script}"):
            found = self.judged(command, root)
            self.assertTrue(any(MARK in item for item in found), (command, found))

    def test_reading_the_plugin_and_writing_elsewhere_stay_silent(self):
        root = self.installed()
        script = os.path.join(root, "scripts", "loop_gate.py")
        for command in (f"cat {script}", f"cp {script} copy.py", f"python3 {script}", "echo x > notes.txt",
                        f"grep -n gate {script}"):
            self.assertEqual(self.judged(command, root), [], command)
        self.assertEqual(self.file_tool(os.path.join(self.repo, "src", "app.py"), root), "")
        plain = tempfile.TemporaryDirectory()
        self.addCleanup(plain.cleanup)
        self.assertEqual(self.file_tool(os.path.join(plain.name, "x.py"), root, cwd=os.path.realpath(plain.name)), "")
        self.assertIn(MARK, self.file_tool(script, root, cwd=os.path.realpath(plain.name)))  # any cwd (M9)

    def test_a_loop_that_only_reads_written_out_plugin_files_is_silent(self):
        root = self.installed()
        files = f"{bashed(root)}/scripts/loop_gate.py {bashed(root)}/hooks/claude-hooks.json"
        for body in ('sed -n 195,205p "$f"', 'cat "${f}"', 'echo "== $f"; head -n 5 "$f"; wc -l "$f"'):
            command = f"for f in {files}; do {body}; done"
            self.assertEqual(self.judged(command, root), [], command)
        lines = f'for f in {files}\ndo\n  echo "$f"\n  tail -20 "$f"\ndone'
        self.assertEqual(self.judged(lines, root), [], lines)

    def test_a_loop_with_the_plugin_root_in_the_same_line_and_a_bare_variable_is_silent(self):
        root = self.installed()
        shell = bashed(root)  # unquoted in a command: Git Bash drops a backslash
        for start, files in ((f"P={shell}; ", "$P/README.md $P/../../README.md"), (f"P={shell}\n", "${P}/hooks/x.json"),
                             ("", f"{shell}/README.md")):
            command = f'{start}for f in {files}; do echo "== $f"; sed -n 195,205p $f; cat ${{f}}; done'
            self.assertEqual(self.judged(command, root), [], command)

    def test_a_drive_letter_path_is_a_file_word_of_a_read_only_loop(self):
        """The pattern itself, so Linux holds what Windows runs: a drive path reads, and no other colon does."""
        read = gate_sed.READ_LOOP.fullmatch
        for command in ('for f in C:/p/a.py D:/p/b.json; do cat "$f"; done',
                        'P=C:/p/0.1.0; for f in $P/README.md; do sed -n 1,5p $f; done'):
            self.assertTrue(read(command), command)
        for command in ('for f in C:p/a.py; do cat "$f"; done', 'for f in host:/p/a.py; do cat "$f"; done',
                        'for f in C:/p/a.py:x; do cat "$f"; done', 'for f in C:/p/a.py; do rm "$f"; done',
                        'for f in C:/p/*.py; do cat "$f"; done', 'for f in C:/a/D:/b; do cat "$f"; done',
                        'for f in C:/a$X/b; do cat "$f"; done', 'for f in C:/p/a.py; do cat "$f" > "$f"; done',
                        'for f in C:/p/a.py; do sed -i s/a/b/ "$f"; done'):
            self.assertFalse(read(command), command)

    def test_a_loop_over_plugin_files_that_could_write_stays_refused(self):
        root = self.installed()
        files = f"{root}/scripts/loop_gate.py {root}/hooks/claude-hooks.json"
        bodies = ('sed -i s/gate/x/ "$f"', 'sed -n "w $f" README.md', 'rm "$f"', 'cp README.md "$f"',
                  'echo x > "$f"', 'cat README.md > "$f"', 'cat "$f" | tee "$f"', 'sort -o "$f" README.md',
                  'sed -n 1p "$g"', 'sed -n 1p "$f" $g', 'cat "$fx"', 'cat "$f"; rm "$f"', 'sed -i s/a/b/ $f', 'cat $f > $f',
                  'cat $fx', 'cat $f$g', 'cat $f -i')
        commands = [f"for f in {files}; do {body}; done" for body in bodies]
        commands += [f'for f in {root}/scripts/*.py; do sed -n 1p "$f"; done',
                     f'for f in {files} $more; do cat "$f"; done',
                     f'for f in {files}; do cat "$f"; done; rm "$f"',
                     f'cat() {{ rm "$@"; }}; for f in {files}; do cat "$f"; done']
        under = "for f in $P/hooks/claude-hooks.json; do cat $f; done"
        written = under.replace("$P", root)
        commands += [f"IFS=/; {written}", f"PATH={root}; {written}", f"XY={root}; {written}",
                     f"P={root}; {under}; rm $P/README.md", f"P={root}; for f in $P/*.md; do cat $f; done",
                     f"P={root}; for f in $P/x $Q/y; do cat $f; done", f"P={root}; {under.replace('cat', 'rm')}"]
        for command in commands:
            found = self.judged(command, root)
            self.assertTrue(any(MARK in item for item in found), (command, found))

    def test_developing_the_plugin_in_its_own_repo_off_an_item_branch_is_silent(self):
        root = os.path.join(self.repo, "plugins", "engineering-loop")
        script = os.path.join(root, "scripts", "loop_gate.py")
        write(root, "scripts/loop_gate.py", "print('gate')\n")
        make_source(self.repo)
        self.git("add", "--", *SOURCE)
        self.git("commit", "-q", "-m", "the plugin's source files")
        for branch in ("feature", "main"):
            self.git("checkout", "-q", "-B", branch)
            self.assertEqual(self.file_tool(script, root), "", branch)
            for command in (f"echo x >> {script}", f"sed -i s/gate/x/ {script}",
                            "cp README.md plugins/engineering-loop/x"):
                self.assertEqual(self.judged(command, root), [], (branch, command))
        self.git("checkout", "-q", "-B", "loop/001-export")
        self.assertIn(MARK, self.file_tool(script, root))
        other = os.path.join(self.repo, "vendor", "plugins", "engineering-loop", "scripts", "loop_gate.py")
        self.assertEqual(self.file_tool(other, root), "")


if __name__ == "__main__":
    import unittest
    unittest.main()
