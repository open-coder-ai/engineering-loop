"""Tests that the loop gate stays silent on ordinary work. The commands an agent runs in normal work (fixtures/
gate_plain_corpus.json: git reads, git in the specs repo, file work, reads of .git and of the loop's records beside
unrelated writes, quoting forms, test and build runs, gh reads, the plugin's own read commands) are each piped through
loop_gate.py hook in every cell: a lead session on the default branch, an unmarked loop-branch session and a marked
item session, with a project and with none, the specs folder outside the loop's home and inside it (the setup skill's
default). A command the gate refuses although it is ordinary work is not dropped from the list: the data file names it
under known_refusals, with its cell and the refusal text, and the test asserts that list exactly."""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor

import helpers
from helpers import SCRIPTS, bashed, run_script, write
from test_gate_plain_work import BRANCH, Round4

sys.path.insert(0, SCRIPTS)
import gate_unread  # noqa: E402

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "gate_plain_corpus.json")
SHOWN = 400  # characters of one refusal the mismatch message shows


def mismatch(found, known, took):
    """Return the message of a failed sweep: each unexpected refusal with its text (first SHOWN characters) and the
    seconds the hook took, so a refusal seen once names its cause."""
    lines = [f"{key[0]} | {key[1]} | hook took {took.get(key, 0):.1f}s | {found[key][:SHOWN]!r}"
             for key in sorted(found) if key not in known]
    return "the commands the gate refused, against known_refusals\n" + "\n".join(lines)


PLACES = ("__SPECS__", "__SPECFILE__", "__FOLDER__", "__HOME__", "__STATUS__", "__SCRIPTS__")
WORKERS = 4


def load():
    """Return the data file: {"commands": {group: [command, ...]}, "known_refusals": [{cell, command, refusal}]}."""
    with open(DATA, encoding="utf-8") as handle:
        return json.load(handle)


def commands(data=None):
    """Return every command of the data file, in order."""
    return [command for group in (data or load())["commands"].values() for command in group]


class Cells:
    """The sweep: each command asked of the hook in a lead, a loop-branch and an item session, in one layout."""

    layout = ""

    def fill(self, command):
        """Return the command with the cell's paths in place of the __NAME__ words."""
        for word, path in self.places().items():
            command = command.replace(word, bashed(path))  # bash reads an unquoted backslash as an escape
        return command

    def asked(self, command, env, kind_env):
        """Return the hook's refusal text for one command, or "" when it is silent."""
        return self.answer(self.fill(command), {**env, **kind_env})

    def timed(self, command, env, kind_env):
        """Return (the refusal text, the seconds the hook took) for one command."""
        began = time.monotonic()
        text = self.asked(command, env, kind_env)
        return text, time.monotonic() - began

    def sweep(self, project):
        """Return {(cell, command): refusal text} for each command the hook did not pass, in this layout and project."""
        found = {}
        self.took = {}
        env = self.cell_env()
        item = {gate_unread.ITEM_SESSION: "1"}
        kinds = (("lead", "main", {}), ("loop branch", BRANCH, {}), ("item session", BRANCH, item))
        for kind, branch, extra in kinds:
            self.git("checkout", "-q", branch)
            cell = f"{self.layout} / {project} / {kind}"
            with ThreadPoolExecutor(WORKERS) as pool:
                answers = list(pool.map(lambda command: self.timed(command, env, extra), commands()))
            found.update({(cell, command): text for command, (text, _) in zip(commands(), answers) if text})
            self.took.update({(cell, command): seconds for command, (_, seconds) in zip(commands(), answers)})
        return found

    def check(self, project):
        """Assert that the cells' refusals are exactly the known ones, and each has its recorded text."""
        found = self.sweep(project)
        known = {(item["cell"], item["command"]): item["refusal"] for item in load()["known_refusals"]
                 if item["cell"].startswith(f"{self.layout} / {project} /")}
        self.assertEqual(sorted(found), sorted(known), mismatch(found, known, self.took))
        for key, text in known.items():
            self.assertIn(text, found[key], key)

    def test_ordinary_commands_pass_with_a_project(self):
        self.activate()
        self.check("project")

    def test_ordinary_commands_pass_with_no_project(self):
        self.deactivate()
        self.check("no project")


class SpecsOutside(Cells, Round4):
    """The specs folder outside the loop's home: a project is the driver's record and the two files in the folder."""

    layout = "specs outside home"

    def cell_env(self):
        return self.env

    def places(self):
        return {"__SPECS__": self.specs, "__SPECFILE__": os.path.join(self.spec, "spec.md"), "__FOLDER__": self.folder,
                "__HOME__": self.home, "__STATUS__": self.status, "__SCRIPTS__": SCRIPTS}

    def activate(self):
        """Keep the project Round3 made."""
        self.assertTrue(os.path.lexists(self.record))

    def deactivate(self):
        """Take the project's record and folder away, as test_gate_project_active does for a repo with none."""
        helpers.rmtree(self.inner)
        os.unlink(self.record)


class SpecsInside(Cells, Round4):
    """The specs folder inside the loop's home, the setup skill's default: ~/.engineering-loop/specs, as
    test_gate_plain_work.SpecsInHome builds it."""

    layout = "specs inside home"

    def setUp(self):
        super().setUp()
        mine = tempfile.TemporaryDirectory()
        self.addCleanup(mine.cleanup)
        self.mine = os.path.realpath(mine.name)
        self.homed = {"HOME": self.mine, "USERPROFILE": self.mine}  # Windows reads ~ from USERPROFILE
        self.loop_home = os.path.join(self.mine, ".engineering-loop")
        self.inside = os.path.join(self.loop_home, "specs")
        write(self.mine, ".gitconfig", "[user]\n\tname = T\n\temail = t@example.com\n")
        code, out, err = run_script("loop_paths.py", "set", "--specs", "~/.engineering-loop/specs", "--init",
                                    "--repo", self.repo, env=self.environment(self.homed))
        self.assertEqual(code, 0, err)
        self.linked = os.path.join(self.inside, os.path.basename(out.strip().rsplit(" go to ", 1)[1]))
        self.item_spec = os.path.join(self.linked, "001-export", "spec.md")
        write(os.path.dirname(self.item_spec), "spec.md", "# spec\n")

    def cell_env(self):
        return self.homed

    def places(self):
        return {"__SPECS__": self.inside, "__SPECFILE__": self.item_spec, "__FOLDER__": self.linked,
                "__HOME__": self.loop_home, "__STATUS__": os.path.join(self.linked, "project", "status.json"),
                "__SCRIPTS__": SCRIPTS}

    def activate(self):
        for name in ("approval.json", "status.json"):
            write(os.path.join(self.linked, "project"), name, "{}\n")

    def deactivate(self):
        """Leave the project files unwritten."""


class Data(unittest.TestCase):
    """The data file itself."""

    def test_the_list_is_a_real_corpus(self):
        data = load()
        every = commands(data)
        self.assertGreaterEqual(len(every), 200)
        self.assertEqual(len(every), len(set(every)), "a command is listed twice")
        self.assertGreaterEqual(len(data["commands"]), 8)

    def test_no_machine_path_and_only_known_place_words(self):
        for command in commands():
            for path in ("/home", "/tmp", "/root", "/Users"):
                self.assertNotIn(path, command)
            stripped = command
            for word in PLACES:
                stripped = stripped.replace(word, "")
            self.assertNotRegex(stripped, r"__[A-Z]+__", command)

    def test_a_mismatch_message_carries_the_refusal_text_and_time(self):
        key = ("cell", "git status")
        text = "Engineering loop: refused. forced " + "x" * 1000
        message = mismatch({key: text}, {}, {key: 12.34})
        self.assertIn("cell | git status | hook took 12.3s", message)
        self.assertIn("Engineering loop: refused. forced", message)
        self.assertNotIn("x" * (SHOWN + 1), message)
        self.assertEqual(mismatch({key: text}, {key: text}, {}), mismatch({}, {}, {}))
        with self.assertRaises(AssertionError) as caught:
            self.assertEqual(sorted([key]), [], mismatch({key: text}, {}, {key: 1.0}))
        self.assertIn("forced", str(caught.exception))

    def test_known_refusals_are_whole_entries(self):
        for item in load()["known_refusals"]:
            self.assertEqual(sorted(item), ["cell", "command", "refusal"])
            self.assertIn(item["command"], commands())
            self.assertTrue(item["refusal"].strip())
            for path in ("/home", "/tmp", "/root", "/Users"):
                self.assertNotIn(path, item["refusal"])


if __name__ == "__main__":
    unittest.main()
