"""GATE-FIX-4: C-G3-22 (git fetch -P), C-G3-19 (a Windows script word with backslashes) and C-S-n11 (what the gate
refuses of a shell delete of .run/), each with a test of the reproduced case and of the correct one."""
import ntpath
import os
import sys
import types
import unittest
from unittest import mock

from helpers import SCRIPTS, write
import test_loop_gate

sys.path.insert(0, SCRIPTS)
import gate_layout2_account  # noqa: E402
import gate_trust  # noqa: E402
import gate_trust_scripts  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class FetchPrunesTags(unittest.TestCase):
    """C-G3-22: -P is --prune-tags, which is refused in the specs repo as --prune-tags and -p are."""

    def refused(self, *args):
        """Return the refusal of git fetch with these words."""
        return gate_layout2_account.network_or_pager("fetch", list(args))

    def test_every_spelling_of_prune_tags_is_refused(self):
        for args in (("origin", "-P"), ("-P", "origin"), ("-vP", "origin"), ("origin", "-aP"), ("-qPk", "origin"),
                     ("origin", "--prune-tags"), ("origin", "--prune-t"), ("origin", "-p"), ("origin", "-f")):
            self.assertTrue(self.refused(*args), args)

    def test_a_P_that_is_a_value_and_a_plain_fetch_pass(self):
        for args in (("origin",), ("origin", "main"), ("-jP", "origin"), ("-j", "P", "origin"), ("-v", "origin"),
                     ("-oP", "origin"), ("--no-tags", "origin"), ("-a", "-q", "origin")):
            self.assertFalse(self.refused(*args), args)


class WindowsScriptWord(unittest.TestCase):
    """C-G3-19: a backslash is a path separator on Windows, so a plugin script word with them is a plugin script there;
    on Linux and macOS bash reads it as an escape, so it is not one."""

    ROOT = "D:\\a\\el\\plugins\\engineering-loop"

    def shim(self):
        """Return os as Windows has it, to the extent plugin_script reads it."""
        path = types.SimpleNamespace(sep="\\", isabs=ntpath.isabs, realpath=ntpath.normpath, join=ntpath.join,
                                     isfile=lambda found: True)
        return types.SimpleNamespace(path=path, sep="\\", environ=os.environ, pathsep=";", name="nt")

    def on_windows(self):
        """Patch the shim in, with the plugin at ROOT."""
        shim = self.shim()
        return mock.patch.multiple(gate_trust, os=shim, PLUGIN_ROOT=self.ROOT), \
            mock.patch.object(gate_trust_scripts, "os", shim)

    def test_a_script_word_with_backslashes_is_a_plugin_script_on_windows(self):
        first, second = self.on_windows()
        script = self.ROOT + "\\scripts\\collect_run_summary.py"
        with first, second:
            self.assertEqual(gate_trust_scripts.plugin_script(script, ""), script)
            self.assertEqual(gate_trust_scripts.plugin_script(f'"{script}"', ""), script)
            self.assertEqual(gate_trust_scripts.without_plugin_scripts(f'python "{script}" save-findings move'),
                             'python  save-findings move')

    def test_a_windows_word_that_is_not_a_plugin_script_is_not_one(self):
        first, second = self.on_windows()
        for word in ("D:\\a\\other\\scripts\\x.py", self.ROOT + "\\hooks\\x.py", self.ROOT + "\\scripts\\..\\..\\x.py",
                     self.ROOT + "\\scripts\\$x.py", self.ROOT + "\\scripts\\*.py", "scripts\\x.py"):
            with first, second:
                self.assertIsNone(gate_trust_scripts.plugin_script(word, ""), word)

    def test_a_backslash_elsewhere_is_still_not_a_plugin_script(self):
        scripts = os.path.join(ROOT, "plugins", "engineering-loop", "scripts")
        with mock.patch.object(gate_trust, "PLUGIN_ROOT", os.path.join(ROOT, "plugins", "engineering-loop")):
            plain = os.path.join(scripts, "loop_gate.py")
            self.assertEqual(gate_trust_scripts.plugin_script(plain, ""), os.path.realpath(plain))
            words = [plain.replace("loop_gate", "loop\\_gate")]
            if os.sep == "/":  # where a backslash is a separator too (Windows), a doubled one is the same file
                words.append(plain.replace("scripts", "scripts\\"))
            for word in words:
                self.assertIsNone(gate_trust_scripts.plugin_script(word, ""), word)


class ShellDeleteOfRun(test_loop_gate.LoopGate):
    """C-S-n11: the gate refuses a shell delete of a spec's .run/ from the production repo, not from the specs repo;
    ship and gate-layers.md say so."""

    def test_a_delete_from_the_production_repo_is_refused_and_the_scripts_own_delete_is_not_a_shell_delete(self):
        self.small_task()
        write(self.spec, ".run/run-log.jsonl", "{}\n")
        for command in (f"rm -rf {self.spec}/.run", f"rm {self.spec}/.run/run-log.jsonl"):
            answer = self.hook(command, cwd=self.repo)
            self.assertEqual(answer and answer["permissionDecision"], "deny", command)
        self.assertIsNone(self.hook(f'python "{ROOT}/plugins/engineering-loop/scripts/keep_run_log.py" '
                                    f'{self.spec} --remove-run', cwd=self.repo))

    def test_the_text_says_where_the_gate_refuses(self):
        with open(os.path.join(ROOT, "plugins", "engineering-loop", "skills", "ship", "references", "end-of-run.md"),
                  encoding="utf-8") as handle:
            ship = handle.read()
        with open(os.path.join(ROOT, "plugins", "engineering-loop", "skills", "rules", "gate-layers.md"),
                  encoding="utf-8") as handle:
            layers = handle.read()
        self.assertIn("refuses a shell delete of `.run/` only from the production repo", ship)
        self.assertNotIn("the gate refuses a shell delete of `.run/`, so", ship)
        self.assertIn("the same writes started in the specs repo", layers)


for _name in dir(test_loop_gate.LoopGate):
    if _name.startswith("test_"):
        setattr(ShellDeleteOfRun, _name, None)  # the base's own tests run in its module
