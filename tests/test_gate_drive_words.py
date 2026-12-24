"""On Windows, the Git Bash reading hands every rule a /d/... path as D:/...; elsewhere the test stands a folder in for
the drive, so the same lines are judged on every system."""
import os
import posixpath
import re
import sys
from unittest import mock

from gate_patch import patch_gate
from helpers import SCRIPTS, bashed
import test_gate_layout2
import test_gate_plugin_reach
from test_gate_plugin_reach import MARK

sys.path.insert(0, SCRIPTS)
import gate_readings  # noqa: E402
import loop_gate  # noqa: E402

REFUSED = (
    "rm {F}", "rm {U}", "rm /tmp/..{F}", "mv {F} /tmp/gone", "cp README.md {F}", "echo x | tee {F}", "echo x > {F}",
    "echo x >> {F}", "echo x 2> {F}", "sed -i s/gate/x/ {F}", "touch {F}", "chmod 000 {F}", "P={F}; rm $P",
    "P={F}; Q=/tmp/x; Q+=/../..$P; rm $Q", "cp README.md --target-directory={D}", "cd {M}/ && rm {R}",
    "cd {M}/ && echo x > {R}",
)

PASSES = (
    "cat {F}", "head -5 {F}", "grep -n gate {F}", "awk '/d/' f.txt", "sed -n '/c/p' f.txt", "sed '/c/d' f.txt",
    'grep -r "/c/" src', "ls /c/", "curl https://h/d/x", "docker run -v /c/work:/w img", "make build OUT=/d/work/out",
    "echo x > /d/work/out", "cp f.txt /d/work/out",
)


def stand_in_drive(case, drive):
    """Stand the folder `drive` in for drive D where the system has no drives; return how a path on it is spelled."""
    if os.name == "nt":
        return lambda path: "/" + bashed(path)[0].lower() + bashed(path)[2:]

    def mounted(value):
        path = posixpath.normpath(value) if value.startswith("/") else value
        found = re.match(r"/[dD](?:/(.*))?$", path, re.DOTALL)
        return posixpath.join(drive, found.group(1) or "") if found else value

    for patch in (mock.patch.object(gate_readings, "drive_path", mounted), patch_gate("drive_path", mounted)):
        patch.__enter__()
        case.addCleanup(patch.__exit__, None, None, None)
    return lambda path: "/d" + path[len(drive):]


def git_bash_findings(case, command, cwd, session=None):
    """Return the findings of the Git Bash reading of a command, judged as the hook judges it."""
    loop_gate.known.cache_clear()
    settings = {**case.env, **({"CLAUDE_PROJECT_DIR": session} if session else {})}
    with mock.patch.dict(os.environ, settings), gate_readings.as_git_bash():
        return loop_gate.judge(command, cwd)


class DriveWords(test_gate_plugin_reach.PluginReach):
    """The plugin, named as Git Bash names a path on a Windows drive."""

    def setUp(self):
        """Stand the folder above the checkout in for drive D: outside the plugin's repo, as a drive's root is."""
        super().setUp()
        self.drive = os.path.dirname(self.checkout)
        self.git_bash = stand_in_drive(self, self.drive)

    def written(self, line):
        """Return a line of the lists with the plugin's file and folder written in."""
        upper = self.git_bash(self.script)
        return line.format(F=self.git_bash(self.script), D=self.git_bash(self.root), U="/" + upper[1].upper() + upper[2:],
                           R=bashed(os.path.relpath(self.script, self.drive)),
                           M=self.git_bash(self.drive))

    def found(self, line):
        """Return the findings for a line of the lists, from a folder outside every repo."""
        return git_bash_findings(self, self.written(line), self.outside)

    def test_a_write_to_the_plugin_by_its_drive_path_is_refused(self):
        self.assertEqual([line for line in REFUSED if not any(MARK in item for item in self.found(line))], [])

    def test_a_read_of_it_and_words_that_are_no_path_pass(self):
        refused = {line: self.found(line) for line in PASSES}
        self.assertEqual({line: found for line, found in refused.items() if found}, {})


class LoopHomeAndSpecs(test_gate_layout2.Layout2Base):
    """The loop's home and the specs repo, named by their Git Bash paths from a feature session."""

    def setUp(self):
        """Stand the folder above both in for drive D."""
        super().setUp()
        self.git_bash = stand_in_drive(self, os.path.dirname(self.home))

    def test_a_write_to_either_by_its_drive_path_is_refused(self):
        home, other = self.git_bash(self.home), self.git_bash(self.theirs_folder)
        lines = (f"rm {home}/person-step-grants/a.json", f"echo x > {home}/person-step-grants/a.json",
                 f"rm {other}/spec.md", f"echo x > {other}/spec.md", f"sed -i s/x/y/ {other}/plan.md")
        passed = [line for line in lines if not git_bash_findings(self, line, self.mine, self.mine)]
        self.assertEqual(passed, [])

    def test_a_pattern_that_reads_like_the_drive_above_them_passes(self):
        lines = ('grep -r "/d/" src', "grep -rn -m 2 /d/ src", "grep -e /d/ -r src", "rg /d/ src", "awk '/d/' f.txt")
        found = {line: git_bash_findings(self, line, self.mine, self.mine) for line in lines}
        self.assertEqual({line: said for line, said in found.items() if said}, {})


for _name in dir(test_gate_plugin_reach.PluginReach):
    if _name.startswith("test_") and _name not in vars(DriveWords):
        setattr(DriveWords, _name, None)  # the base's own tests run in its module
del _name
