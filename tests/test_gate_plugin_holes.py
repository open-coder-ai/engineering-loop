"""C-G3 rows 1-6: the plugin guard reads tar's option forms, a shell -c's quoting, git's magic pathspecs, Windows device
prefixes and case-blind names, and a correct command of each kind still passes."""
import ntpath
import os
import sys
import types
from unittest import mock

from helpers import SCRIPTS, bashed, run_script, write
import test_gate_plugin_reach

sys.path.insert(0, SCRIPTS)
import gate_trust  # noqa: E402


class OnItemBranch(test_gate_plugin_reach.PluginReach):
    """The checkout holding the plugin is on an item branch, where a write to the plugin is refused."""

    def setUp(self):
        """Leave main, as a loop session does."""
        super().setUp()
        self.git("checkout", "-q", "-B", "loop/001-x", repo=self.checkout)


for _name in dir(test_gate_plugin_reach.PluginReach):
    if _name.startswith("test_"):
        setattr(OnItemBranch, _name, None)  # the base's own tests run in its module


class TarForms(OnItemBranch):
    """Row 1: -C<dir>, abbreviated long options, bundles and an extract into the cwd."""

    def test_every_form_that_extracts_into_the_plugin_is_refused(self):
        scripts = bashed(os.path.join(self.root, "scripts"))
        for command in (f"tar -xf a.tar -C{scripts}", f"tar -xf a.tar --direc={scripts}",
                        f"tar -x -f a.tar --dir {scripts}", f"tar --extr -f a.tar --directory={scripts}",
                        f"tar -xvC {scripts} -f a.tar", f"tar xvCf {scripts} a.tar", f"tar -xC{scripts} -f a.tar",
                        f"tar --get -f a.tar --directory {scripts}"):
            self.assertTrue(self.refused(command, self.outside), command)

    def test_an_extract_with_no_C_goes_into_the_cwd(self):
        scripts = os.path.join(self.root, "scripts")
        for command in ("tar -xf a.tar", "tar xvf a.tar", "tar --extract --file=a.tar"):
            self.assertTrue(self.refused(command, scripts), command)

    def test_the_correct_forms_pass(self):
        scripts = bashed(os.path.join(self.root, "scripts"))
        outside = bashed(self.outside)
        for command in (f"tar -xf a.tar -C{outside}", f"tar -x -f a.tar --dir {outside}",
                        f"tar -xvC {outside} -f a.tar", f"tar -tf a.tar -C{scripts}", f"tar -xOf a.tar x",
                        f"tar -cf {outside}/o.tar -C{scripts} .", "tar -xf a.tar", f"tar -tvf a.tar"):
            self.assertFalse(self.refused(command, self.outside if "outside" in command or command == "tar -xf a.tar"
                                          else scripts), command)
        self.assertFalse(self.refused("tar -xf a.tar", self.outside))
        self.assertFalse(self.refused("tar -xf a.tar", self.checkout))


class PositionalQuoting(OnItemBranch):
    """Rows 2 and 3: an argument with a quote, and "x$@", change nothing about what is judged."""

    def test_an_argument_that_holds_a_quote_or_a_split_word_is_judged_as_what_bash_runs(self):
        for script, args in ((r'echo "$1x"; echo y | tee "$2" #"', ['"', self.script]),
                             ('echo y | tee "x$@"', ["a", self.script]),
                             ('echo y | tee x"$@"', ["a", self.script])):
            command = f"bash -c '{script}' _ " + " ".join("'" + arg.replace("'", "'\"'\"'") + "'" for arg in args)
            self.assertTrue(self.refused(command, self.outside), command)

    def test_a_correct_use_of_arguments_passes(self):
        for command in ("bash -c 'echo \"$1x\"' _ a", f"bash -c 'cat \"$1\"' _ '{self.script}'",
                        "bash -c 'echo y | tee \"$1\"' _ " + os.path.join(self.outside, "o.txt"),
                        "bash -c 'echo \"v$1\"' _ 'a$b'"):
            self.assertFalse(self.refused(command, self.outside), command)


class GitPathspecs(OnItemBranch):
    """Row 4: magic pathspecs, an exclude-only list and a pathspec file."""

    def setUp(self):
        """Put the repo on an item branch, so that a write to the plugin's tree is refused."""
        super().setUp()
        write(self.checkout, "notes.txt", "n\n")
        write(self.checkout, "list.txt", "notes.txt\n")
        write(self.checkout, "bad.txt", "plugins/engineering-loop/scripts/loop_gate.py\n")

    def test_magic_and_listed_pathspecs_that_land_in_the_plugin_are_refused(self):
        sub = os.path.join(self.checkout, "docs")
        os.makedirs(sub, exist_ok=True)
        for command, cwd in (("git rm -r :/plugins/engineering-loop/scripts", sub),
                             ("git rm -r ':(top)plugins/engineering-loop/scripts'", sub),
                             ("git rm --pathspec-from-file=bad.txt", self.checkout),
                             ("git rm --pathspec-from-file bad.txt", self.checkout),
                             ("git restore ':!list.txt'", self.checkout), ("git rm -r 'plugins/engineering-*'", self.checkout)):
            self.assertTrue(self.refused(command, cwd), command)

    def test_pathspecs_that_land_elsewhere_pass(self):
        sub = os.path.join(self.checkout, "docs")
        os.makedirs(sub, exist_ok=True)
        for command, cwd in (("git rm notes.txt", self.checkout), ("git rm --pathspec-from-file=list.txt", self.checkout),
                             ("git rm :/notes.txt", sub), ("git restore ':(top)notes.txt'", sub),
                             ("git rm -- 'not-here/*'", self.checkout)):
            self.assertFalse(self.refused(command, cwd), command)


class WindowsNames(OnItemBranch):
    """Rows 5 and 6, on a Linux runner with ntpath standing in for os: device prefixes, case and trailing dots."""

    def judged(self, command):
        """Return the refusals of plugin_words for a Windows command."""
        root = "D:\\a\\engineering-loop\\plugins\\engineering-loop"
        shim = types.SimpleNamespace(path=ntpath, sep="\\", environ=os.environ, pathsep=";", name="nt")
        with mock.patch.object(gate_trust, "PLUGIN_ROOT", root), mock.patch.object(gate_trust, "os", shim), \
                mock.patch.object(gate_trust, "developing", return_value=False):
            program, *args = command.split()
            return gate_trust.plugin_words(program, args, "D:\\work")

    def test_device_prefixed_and_case_blind_names_are_refused(self):
        for command in (r"rm -rf \\?\D:\a\engineering-loop\plugins\engineering-loop\scripts",
                        "rm -rf //?/D:/a/engineering-loop/plugins/engineering-loop/scripts",
                        r"rm -rf \\.\D:\a\engineering-loop\plugins\engineering-loop\scripts",
                        r"cp -r src\ENGINEERING-LOOP D:\a\engineering-loop\plugins",
                        r"cp -r src\engineering-loop. D:\a\engineering-loop\plugins"):
            self.assertTrue(self.judged(command), command)

    def test_the_same_forms_elsewhere_pass(self):
        for command in (r"rm -rf \\?\D:\a\other\scripts", "rm -rf //?/D:/a/other/scripts",
                        r"cp -r src\other D:\a\engineering-loop\plugins", r"cp -r src\ENGINEERING-LOOP.x D:\work"):
            self.assertFalse(self.judged(command), command)


