"""The attack round walked with stand-in agents on three sample projects, and each of its limits tried."""
import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS  # also sets the suite's own HOME and git config
from test_attack_box import why_no_box

sys.path.insert(0, SCRIPTS)
import attack_box  # noqa: E402
import attack_proof  # noqa: E402
import attack_round  # noqa: E402
import attack_state  # noqa: E402

SAMPLES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "attack_round")
NO_BOX = why_no_box()
# folder, card, stand-in, the attack test's name, faulty function, honest look-alike
LANGUAGES = {"python": ("path-traversal", "stand_in.py", "test_attack_card.py", "read_draft", "read_note", None),
             "javascript": ("others-item", "stand_in.js", "attack-card.test.js", "getReceipt", "getInvoice", "node"),
             "go": ("shell-command", "stand_in.go", "attack_card_test.go", "Footer", "Banner", "go")}


def read(*parts):
    """Return a file's text."""
    with open(os.path.join(*parts), encoding="utf-8") as handle:
        return handle.read()


def put(folder, name, text):
    """Write a file in folder."""
    with open(os.path.join(folder, name), "w", encoding="utf-8") as handle:
        handle.write(text)


class Project(unittest.TestCase):
    """A sample project as a repository: `before` committed, then `change` on top of it."""

    def make(self, language):
        """Make the project and go into it."""
        self.language = language
        base = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base, True)
        self.top = os.path.join(base, "project")
        shutil.copytree(os.path.join(SAMPLES, language, "before"), self.top)
        subprocess.run(["git", "init", "-q", self.top], check=True)
        self.commit("before")
        shutil.copytree(os.path.join(SAMPLES, language, "change"), self.top, dirs_exist_ok=True)
        self.commit("change")
        here = os.getcwd()
        os.chdir(self.top)
        self.addCleanup(os.chdir, here)
        picker = mock.patch.object(attack_state, "SELECTOR", os.path.join(SAMPLES, "select_attacks.py"))
        picker.start()
        self.addCleanup(picker.stop)
        self.addCleanup(self.drop_copy, self.top)

    def commit(self, message):
        """Commit everything."""
        for words in (["add", "-A"], ["commit", "-qm", message]):
            subprocess.run(["git", "-C", self.top, "-c", "user.name=t", "-c", "user.email=t@example.invalid", *words],
                           check=True)

    def drop_copy(self, top):
        """Remove the sealed copy of a round left open."""
        now = attack_state.load(top)["round"]
        if now:
            attack_box.drop(os.path.dirname(now["work"]))

    def run_round(self, *words):
        """Run one step; return (exit code, what it printed)."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = attack_round.main(list(words))
        return code, out.getvalue()

    def work(self):
        """Return the sealed copy the attacker writes in."""
        return attack_state.load(self.top)["round"]["work"]

    def attacker(self, target=None, name=None):
        """The stand-in attacker: write its test for target into the sealed copy; return the file's name."""
        _, template, default, faulty, _, _ = LANGUAGES[self.language]
        put(self.work(), name or default, read(SAMPLES, self.language, template).replace("__TARGET__", target or faulty))
        return name or default

    def coder(self):
        """The stand-in coder: the fixed product code."""
        shutil.copytree(os.path.join(SAMPLES, self.language, "fixed"), self.top, dirs_exist_ok=True)


@unittest.skipIf(NO_BOX, f"the attack box cannot run here: {NO_BOX}")
class Walk(Project):
    """pick, record, fix, prove, finish on each sample."""

    def walk(self, language):
        """The hole is proven, closed and its test stays."""
        card, _, test, _, _, needs = LANGUAGES[language]
        if needs and not shutil.which(needs):
            self.skipTest(f"no {needs} here")
        self.make(language)
        code, said = self.run_round("pick", "--base", "HEAD~1")
        self.assertEqual(code, 0, said)
        self.assertIn(f"Next: start a fresh attacker-agent for card `{card}`", said)
        self.assertFalse(os.path.exists(os.path.join(self.work(), ".git")))
        said = self.run_round("record", card, self.attacker())[1]
        self.assertIn("PROVEN", said)
        self.assertEqual(said.count("Next:"), 1)
        self.assertTrue(os.path.isfile(os.path.join(self.top, test)))
        self.assertIn("still open", self.run_round("prove")[1])  # nothing fixed yet
        self.coder()
        self.assertIn("closed", self.run_round("prove")[1])
        said = self.run_round("finish")[1]
        self.assertIn(f"- {card}: found, proven and closed ({test})", said)
        self.assertTrue(os.path.isfile(os.path.join(self.top, test)))

    def honest(self, language):
        """The same attack on the honest look-alike holds: no finding, nothing added to the project."""
        card, _, test, _, lookalike, needs = LANGUAGES[language]
        if needs and not shutil.which(needs):
            self.skipTest(f"no {needs} here")
        self.make(language)
        self.run_round("pick", "--base", "HEAD~1")
        said = self.run_round("record", card, self.attacker(lookalike))[1]
        self.assertIn("tried, held", said)
        self.assertNotIn("PROVEN", said)
        self.assertFalse(os.path.exists(os.path.join(self.top, test)))

    def test_python(self):
        self.walk("python")

    def test_python_honest_look_alike(self):
        self.honest("python")

    def test_javascript(self):
        self.walk("javascript")

    def test_javascript_honest_look_alike(self):
        self.honest("javascript")

    def test_go(self):
        self.walk("go")

    def test_go_honest_look_alike(self):
        self.honest("go")


class Limits(Project):
    """Ways round the limits, each refused by the program."""

    def setUp(self):
        """The Python sample with a round open."""
        self.make("python")
        self.assertEqual(self.run_round("pick", "--base", "HEAD~1")[0], 0)

    def refused(self, text, name="test_attack_card.py"):
        """Record a test of that text; it must not be taken as proof."""
        put(self.work(), name, text)
        said = self.run_round("record", "path-traversal", name)[1]
        self.assertNotIn("PROVEN", said)
        return said

    def stand_in(self, target="read_draft"):
        """Return the stand-in's text."""
        return read(SAMPLES, "python", "stand_in.py").replace("__TARGET__", target)

    def test_an_address_a_tool_a_system_file_or_a_destroying_command_is_refused(self):
        for bad in ("URL = 'http://attacker.net/x'", "IP = '8.8.8.8'", "META = 'http://169.254.169.254/'",
                    "C = 'curl -s x'", "D = 'rm -rf ~'", "F = '/etc/passwd'", "import base64; base64.b64decode('')"):
            self.run_round("finish")
            os.chdir(self.top)
            self.make("python")
            self.run_round("pick", "--base", "HEAD~1")
            self.assertIn("refused content", self.refused(f"{self.stand_in()}\n{bad}\n"), bad)

    def test_a_test_that_would_edit_or_replace_a_project_file_is_refused(self):
        self.assertIn("a new file", self.refused(self.stand_in(), "test_app.py"))
        self.assertIn("not a test file", self.refused(self.stand_in(), "app.py"))
        self.assertIn("inside the copy", self.run_round("record", "path-traversal", "../test_attack_x.py")[1])

    @unittest.skipUnless(os.name == "posix", "links")
    def test_a_link_out_of_the_copy_is_not_read_as_the_test(self):
        os.symlink(os.path.join(self.top, "app.py"), os.path.join(self.work(), "test_attack_card.py"))
        said = self.run_round("record", "path-traversal", "test_attack_card.py")[1]
        self.assertIn("not a plain file", said)

    @unittest.skipIf(NO_BOX, "needs the box")
    def test_product_code_changed_by_the_attacker_proves_nothing(self):
        put(self.work(), "app.py", read(self.work(), "app.py").replace("!= base", "== None"))  # opens a hole
        said = self.refused(self.stand_in("read_note"))
        self.assertIn("tried, held", said)

    @unittest.skipIf(NO_BOX, "needs the box")
    def test_a_quoted_mark_or_a_broken_test_is_not_proof(self):
        broken = "# ATTACK_MARK\ndef test_x():\n    raise NameError('ATTACK-GOT-IN: HONEST-OK:')\n"
        for _ in range(attack_state.LIMITS["tries"]):
            said = self.refused(broken)
        self.assertIn("try 3 of 3", said)
        self.assertIn("question for the security reader (not proven)", self.run_round("finish")[1])

    @unittest.skipIf(NO_BOX, "needs the box")
    def test_a_test_that_never_uses_the_project_is_not_proof(self):
        fake = ("import os\nimport unittest\n\nMARK = os.environ.get('ATTACK_MARK', '')\n\n\nclass Fake(unittest."
                "TestCase):\n    def test_fake(self):\n        for word in ('ATTACK-RAN', 'ATTACK-GOT-IN', 'HONEST-OK'):"
                "\n            print(f'{word}:{MARK}')\n        self.fail()\n")
        self.assertIn("does not use its code", self.refused(fake))

    def test_a_suspicion_is_a_question_and_never_a_vulnerability(self):
        self.run_round("record", "path-traversal", "--suspect", "Does read_draft resolve links before the check?")
        said = self.run_round("finish")[1]
        self.assertIn("question for the security reader (not proven)", said)
        self.assertNotIn("vulnerab", said.lower())

    def test_only_five_cards_are_taken(self):
        self.run_round("finish")
        self.commit_more()
        many = [{"id": f"card-{number}", "line": "x"} for number in range(9)]
        with mock.patch.object(attack_state, "select", return_value=[(c["id"], c["line"]) for c in many]):
            said = self.run_round("pick", "--base", "HEAD~1")[1]
        self.assertIn("picked 5 of at most 5 cards", said)
        self.assertEqual(len(attack_state.load(self.top)["round"]["cards"]), 5)

    def commit_more(self):
        """A further change, so that there is a base with no round yet."""
        put(self.top, "note.md", "more\n")
        self.commit("more")

    @unittest.skipIf(NO_BOX, "needs the box")
    def test_two_rounds_then_the_open_finding_is_named_and_no_third(self):
        self.run_round("record", "path-traversal", self.attacker())
        self.run_round("prove")
        self.assertIn("Next: run: finish", self.run_round("prove")[1])
        code, said = self.run_round("prove")
        self.assertEqual(code, 1)
        self.assertIn("2 rounds are done", said)
        self.assertIn("OPEN: proven, not closed", self.run_round("finish")[1])
        code, said = self.run_round("pick", "--base", "HEAD~1")
        self.assertEqual(code, 1, said)
        self.assertIn("has had its round", said)

    @unittest.skipIf(NO_BOX or not importlib.util.find_spec("pytest"), "needs the box and pytest's conftest.py")
    def test_a_fix_that_skips_the_attack_case_is_not_proven(self):
        self.run_round("record", "path-traversal", self.attacker())
        put(self.top, "conftest.py", "import pytest\n\ndef pytest_collection_modifyitems(items):\n"
                                     "    for item in items:\n        if item.name == 'test_attack':\n"
                                     "            item.add_marker(pytest.mark.skip)\n")
        said = self.run_round("prove")[1]
        self.assertIn("still open (unclear)", said)
        self.assertNotIn("closed;", said)

    def test_the_project_changed_during_the_attack_is_refused(self):
        name = self.attacker()
        put(self.top, "app.py", read(self.top, "app.py") + "\n# touched\n")
        code, said = self.run_round("record", "path-traversal", name)
        self.assertEqual(code, 1)
        self.assertIn("changed during the attack: app.py", said)

    def test_a_kept_test_may_not_reach_the_home_folder_or_remove_a_tree(self):
        for bad in ("H = os.path.expanduser('~')", "import shutil; shutil.rmtree"):
            self.assertIn("refused content", self.refused(f"{self.stand_in()}\n{bad}\n"), bad)

    @unittest.skipIf(NO_BOX, "needs the box")
    def test_a_fix_that_edits_a_test_is_not_proven(self):
        self.run_round("record", "path-traversal", self.attacker())
        for name in ("test_attack_card.py", "test_app.py"):
            before = read(self.top, name)
            put(self.top, name, before + "\n# looser\n")
            code, said = self.run_round("prove")
            self.assertEqual(code, 1)
            self.assertIn(f"a test was edited or removed: {name}", said)
            put(self.top, name, before)

    def test_another_folder_an_address_or_an_option_to_loosen_is_refused(self):
        self.run_round("finish")
        for words in (["pick", "--folder", os.path.dirname(self.top)], ["pick", "--folder", "/"],
                      ["pick", "--base", "https://example.com/pr/1"]):
            code, said = self.run_round(*words)
            self.assertEqual(code, 1, said)
        for words in (["pick", "--base", "HEAD~1", "--network"], ["record", "x", "y", "--no-box"],
                      ["prove", "--rounds", "9"], ["record", "x", "y", "--command", "curl"]):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                attack_round.main(words)

    def test_the_command_is_chosen_by_the_program(self):
        self.assertIsNone(attack_proof.command_for(self.top, "run.sh", "python3"))
        self.assertEqual(attack_proof.command_for(self.top, "a.test.js", "python3"), ["node", "--test", "a.test.js"])

    def test_where_the_network_cannot_be_cut_the_test_is_handed_over_and_not_run(self):
        name = self.attacker()
        with mock.patch.object(attack_box, "unavailable", return_value="the network cannot be cut on darwin"):
            said = self.run_round("record", "path-traversal", name)[1]
        self.assertIn("NOT RUN", said)
        self.assertIn("on a machine you trust it with, run: python3 -m", said)
        held = os.path.join(attack_state.record_folder(self.top), "hand", name)
        self.assertTrue(os.path.isfile(held))
        self.assertFalse(os.path.exists(os.path.join(self.top, name)))
        self.assertIn("not run", self.run_round("finish")[1])

    def test_no_card_picker_attacks_nothing(self):
        self.run_round("finish")
        self.commit_more()
        with mock.patch.object(attack_state, "SELECTOR", os.path.join(self.top, "absent.py")):
            code, said = self.run_round("pick", "--base", "HEAD~1")
        self.assertEqual(code, 1)
        self.assertIn("nothing is attacked", said)

    def test_the_picker_s_answer_may_be_a_list_or_under_cards(self):
        answer = subprocess.CompletedProcess([], 0, json.dumps({"cards": [{"id": "a", "build": "b", "n": 1}]}), "")
        with mock.patch.object(subprocess, "run", return_value=answer):
            self.assertEqual(attack_state.select(self.top, "HEAD", "coder"), [("a", "b")])
