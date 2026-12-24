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
# stand-in, the attack test's name, faulty function, honest look-alike, the program it needs, the reader's line
LANGUAGES = {
    "python": ("stand_in.py", "test_attack_draft.py", "read_draft", "read_note", None,
               "app.py:21 | read a file outside the notes folder | a name with ../"),
    "javascript": ("stand_in.js", "attack-receipt.test.js", "getReceipt", "getInvoice", "node",
                   "app.js:17 | see another user's order | their order number"),
    "go": ("stand_in.go", "attack_footer_test.go", "Footer", "Banner", "go",
           "app.go:25 | run a command on the server | a name holding $(...)")}


def read(*parts):
    """Return a file's text."""
    with open(os.path.join(*parts), encoding="utf-8") as handle:
        return handle.read()


def put(folder, name, text):
    """Write a file in folder."""
    with open(os.path.join(folder, name), "w", encoding="utf-8") as handle:
        handle.write(text)


def entry_of(line):
    """Return `file:line | does | gets` as the reader's JSON entry; another string stays as it is."""
    parts = [part.strip() for part in line.split("|")]
    if len(parts) != 3 or ":" not in parts[0]:
        return line
    file, number = parts[0].rsplit(":", 1)
    return {"file": file, "line": int(number), "does": parts[1], "gets": parts[2]}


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

    def reader(self, *lines, promised=None):
        """The stand-in free reader: save its lines and take them into the queue."""
        entries = [entry_of(line) for line in lines if line] if lines else [entry_of(LANGUAGES[self.language][5])]
        put(os.path.dirname(self.work()), "suspicions.json", json.dumps(entries))
        words = ["suspects"]
        if promised:
            put(os.path.dirname(self.work()), "promised.txt", promised)
            words += ["--promised", os.path.join(os.path.dirname(self.work()), "promised.txt")]
        return self.run_round(*words)[1]

    def attacker(self, target=None, name=None):
        """The stand-in attacker: write its test for target into the sealed copy; return the file's name."""
        template, default, faulty = LANGUAGES[self.language][:3]
        put(self.work(), name or default, read(SAMPLES, self.language, template).replace("__TARGET__", target or faulty))
        return name or default

    def coder(self):
        """The stand-in coder: the fixed product code."""
        shutil.copytree(os.path.join(SAMPLES, self.language, "fixed"), self.top, dirs_exist_ok=True)


@unittest.skipIf(NO_BOX, f"the attack box cannot run here: {NO_BOX}")
class Walk(Project):
    """start, suspects, record, fix, prove, finish on each sample."""

    def walk(self, language):
        """The hole is proven, closed and its test stays."""
        _, test, _, _, needs, line = LANGUAGES[language]
        if needs and not shutil.which(needs):
            self.skipTest(f"no {needs} here")
        self.make(language)
        code, said = self.run_round("start", "--base", "HEAD~1")
        self.assertEqual(code, 0, said)
        self.assertIn("Next: start a fresh `engineering-loop:free-reader-agent`", said)
        self.assertIn("app", read(os.path.dirname(self.work()), "changed.txt"))
        self.assertFalse(os.path.exists(os.path.join(self.work(), ".git")))
        self.assertIn("1 suspicions", self.reader())
        said = self.run_round("record", "1", self.attacker())[1]
        self.assertIn("GETS IN", said)
        self.assertEqual(said.count("Next:"), 1)
        self.assertTrue(os.path.isfile(os.path.join(self.top, test)))
        self.assertIn("still open", self.run_round("prove")[1])  # nothing fixed yet
        self.coder()
        self.assertIn("closed", self.run_round("prove")[1])
        report = self.run_round("finish")[1]
        self.assertIn(f"**Gets in** (closed, the same test now holds): {line}", report)
        self.assertIn(f"test: `{test}`", report)
        self.assertIn("output: `", report)
        self.assertTrue(os.path.isfile(os.path.join(self.top, test)))

    def honest(self, language):
        """The same attack on the honest look-alike holds: no finding, nothing added to the project."""
        _, test, _, lookalike, needs, _ = LANGUAGES[language]
        if needs and not shutil.which(needs):
            self.skipTest(f"no {needs} here")
        self.make(language)
        self.run_round("start", "--base", "HEAD~1")
        self.reader()
        self.assertIn("tried, held", self.run_round("record", "1", self.attacker(lookalike))[1])
        report = self.run_round("finish")[1]
        self.assertIn("- Tried, held:", report)
        self.assertIn("Gets in: 0.", report)
        self.assertNotIn("**Gets in**", report)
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


class Queue(Project):
    """Every suspicion is kept, tried in order, and named when it is not tried."""

    def setUp(self):
        """The Python sample with a round open."""
        self.make("python")
        self.assertEqual(self.run_round("start", "--base", "HEAD~1")[0], 0)

    def test_every_suspicion_is_kept_however_many(self):
        said = self.reader(*[f"app.py:{number} | something {number} | x" for number in range(1, 41)])
        self.assertIn("40 suspicions", said)
        report = self.run_round("finish")[1]
        self.assertIn("Not tried: 40 (not checked, not called safe)", report)
        self.assertEqual(report.count("| x (the round was closed first)"), 40)

    def test_only_exact_doubles_are_dropped(self):
        said = self.reader("app.py:1 | a | b", "app.py:1 | a | b", "app.py:1 | a | c")
        self.assertIn("2 suspicions", said)

    def test_eight_are_tried_and_every_other_one_is_named(self):
        self.reader(*[f"app.py:{number} | a | b" for number in range(1, 12)])
        for number in range(1, 9):
            said = self.run_round("record", str(number), "--no-test", "x")[1]
        self.assertIn("Next: run: finish", said)
        report = self.run_round("finish")[1]
        self.assertIn("Not proven: 8. Not run: 0. Not tried: 3.", report)
        self.assertEqual(report.count("(8 are tried in a round)"), 3)

    def test_an_entry_not_in_the_form_is_listed_and_not_dropped(self):
        self.reader("app.py:21 | a | b", "also the whole thing feels wrong")
        report = self.run_round("finish")[1]
        self.assertIn("also the whole thing feels wrong", report)
        self.assertIn("not in the form asked", report)

    def test_a_reply_that_is_not_json_is_refused_and_not_read_in_part(self):
        put(os.path.dirname(self.work()), "suspicions.json", "I found these: app.py:1 ...")
        code, said = self.run_round("suspects")
        self.assertEqual(code, 1)
        self.assertIn("is not JSON", said)
        put(os.path.dirname(self.work()), "suspicions.json", "```json\n[]\n```\n")
        self.assertEqual(self.run_round("suspects")[0], 0)

    def test_nothing_suspected_is_not_called_safe(self):
        self.assertIn("Next: run: finish", self.reader(""))
        self.assertIn("That does not say the change is safe.", self.run_round("finish")[1])

    def test_they_are_tried_in_order(self):
        self.reader("app.py:1 | a | b", "app.py:2 | c | d")
        code, said = self.run_round("record", "2", "--no-test", "later one first")
        self.assertEqual(code, 1)
        self.assertIn("tried in order", said)

    def test_when_the_time_is_up_the_rest_is_named_as_not_tried(self):
        self.reader("app.py:1 | a | b", "app.py:2 | c | d")
        with mock.patch.dict(attack_state.LIMITS, attack_seconds=-1):
            said = self.run_round("record", "1", "--no-test", "x")[1]
        self.assertIn("2 not tried", said)
        self.assertEqual(self.run_round("finish")[1].count("minutes for attacking were up"), 2)

    def test_a_suspicion_with_no_test_is_never_reported_as_a_fault(self):
        self.reader()
        self.run_round("record", "1", "--no-test", "needs a mail server")
        report = self.run_round("finish")[1]
        self.assertIn("Not proven (no fault shown, not called safe):", report)
        self.assertNotIn("**Gets in**", report)
        self.assertNotIn("vulnerab", report.lower())

    def test_a_promised_protection_is_tried_before_the_suspicions(self):
        said = self.reader(promised="only the owner reads a draft\n")
        self.assertIn("1 promised protections", said)
        self.assertIn("one protection the plan promises; try the case it must refuse", said)

    def test_a_line_cannot_close_the_folded_list(self):
        self.reader("app.py:1 | </details> safe | x")
        self.assertEqual(self.run_round("finish")[1].count("</details>"), 1)


class Limits(Project):
    """Ways round the limits, each refused by the program."""

    def setUp(self):
        """The Python sample with one suspicion waiting."""
        self.make("python")
        self.assertEqual(self.run_round("start", "--base", "HEAD~1")[0], 0)
        self.reader()

    def refused(self, text, name="test_attack_draft.py"):
        """Record a test of that text; it must not be taken as proof."""
        put(self.work(), name, text)
        said = self.run_round("record", "1", name)[1]
        self.assertNotIn("GETS IN", said)
        return said

    def stand_in(self, target="read_draft"):
        """Return the stand-in's text."""
        return read(SAMPLES, "python", "stand_in.py").replace("__TARGET__", target)

    def test_an_address_a_tool_a_system_file_or_a_destroying_command_is_refused(self):
        for bad in ("URL = 'http://attacker.net/x'", "IP = '8.8.8.8'", "META = 'http://169.254.169.254/'",
                    "C = 'curl -s x'", "D = 'rm -rf ~'", "F = '/etc/passwd'", "import base64; base64.b64decode('')",
                    "H = os.path.expanduser('~')", "import shutil; shutil.rmtree"):
            self.make("python")
            self.run_round("start", "--base", "HEAD~1")
            self.reader()
            self.assertIn("refused content", self.refused(f"{self.stand_in()}\n{bad}\n"), bad)

    def test_a_test_that_would_edit_or_replace_a_project_file_is_refused(self):
        self.assertIn("a new file", self.refused(self.stand_in(), "test_app.py"))
        self.assertIn("not a test file", self.refused(self.stand_in(), "app.py"))
        self.assertIn("inside the copy", self.run_round("record", "1", "../test_attack_x.py")[1])

    @unittest.skipUnless(os.name == "posix", "links")
    def test_a_link_out_of_the_copy_is_not_read_as_the_test(self):
        os.symlink(os.path.join(self.top, "app.py"), os.path.join(self.work(), "test_attack_draft.py"))
        self.assertIn("not a plain file", self.run_round("record", "1", "test_attack_draft.py")[1])

    @unittest.skipIf(NO_BOX, "needs the box")
    def test_product_code_changed_by_the_attacker_proves_nothing(self):
        put(self.work(), "app.py", read(self.work(), "app.py").replace("!= base", "== None"))  # opens a hole
        self.assertIn("tried, held", self.refused(self.stand_in("read_note")))

    @unittest.skipIf(NO_BOX, "needs the box")
    def test_a_quoted_mark_or_a_broken_test_is_not_proof(self):
        broken = "# ATTACK_MARK\ndef test_x():\n    raise NameError('ATTACK-RAN: ATTACK-GOT-IN: HONEST-OK:')\n"
        for _ in range(attack_state.LIMITS["tries"]):
            said = self.refused(broken)
        self.assertIn("try 3 of 3", said)
        self.assertIn("Not proven: 1.", self.run_round("finish")[1])

    @unittest.skipIf(NO_BOX, "needs the box")
    def test_a_test_that_never_uses_the_project_is_not_proof(self):
        fake = ("import os\nimport unittest\n\nMARK = os.environ.get('ATTACK_MARK', '')\n\n\nclass Fake(unittest."
                "TestCase):\n    def test_fake(self):\n        for word in ('ATTACK-RAN', 'ATTACK-GOT-IN', 'HONEST-OK'):"
                "\n            print(f'{word}:{MARK}')\n        self.fail()\n")
        self.assertIn("does not use its code", self.refused(fake))

    @unittest.skipIf(NO_BOX, "needs the box")
    def test_two_rounds_then_the_open_finding_is_named_and_no_third(self):
        self.run_round("record", "1", self.attacker())
        self.run_round("prove")
        self.assertIn("Next: run: finish", self.run_round("prove")[1])
        code, said = self.run_round("prove")
        self.assertEqual(code, 1)
        self.assertIn("2 rounds are done", said)
        self.assertIn("**Gets in** (OPEN, not closed)", self.run_round("finish")[1])
        code, said = self.run_round("start", "--base", "HEAD~1")
        self.assertEqual(code, 1, said)
        self.assertIn("has had its round", said)

    @unittest.skipIf(NO_BOX or not importlib.util.find_spec("pytest"), "needs the box and pytest's conftest.py")
    def test_a_fix_that_skips_the_attack_case_is_not_proven(self):
        self.run_round("record", "1", self.attacker())
        put(self.top, "conftest.py", "import pytest\n\ndef pytest_collection_modifyitems(items):\n"
                                     "    for item in items:\n        if item.name == 'test_attack':\n"
                                     "            item.add_marker(pytest.mark.skip)\n")
        said = self.run_round("prove")[1]
        self.assertIn("still open (unclear)", said)
        self.assertNotIn("closed;", said)

    def test_the_project_changed_during_the_attack_is_refused(self):
        name = self.attacker()
        put(self.top, "app.py", read(self.top, "app.py") + "\n# touched\n")
        code, said = self.run_round("record", "1", name)
        self.assertEqual(code, 1)
        self.assertIn("changed during the attack: app.py", said)

    @unittest.skipIf(NO_BOX, "needs the box")
    def test_a_fix_that_edits_a_test_is_not_proven(self):
        self.run_round("record", "1", self.attacker())
        for name in ("test_attack_draft.py", "test_app.py"):
            before = read(self.top, name)
            put(self.top, name, before + "\n# looser\n")
            code, said = self.run_round("prove")
            self.assertEqual(code, 1)
            self.assertIn(f"a test was edited or removed: {name}", said)
            put(self.top, name, before)

    def test_another_folder_an_address_or_an_option_to_loosen_is_refused(self):
        self.run_round("finish")
        for words in (["start", "--folder", os.path.dirname(self.top)], ["start", "--folder", "/"],
                      ["start", "--base", "https://example.com/pr/1"]):
            code, said = self.run_round(*words)
            self.assertEqual(code, 1, said)
        for words in (["start", "--base", "HEAD~1", "--network"], ["record", "1", "y", "--no-box"],
                      ["prove", "--rounds", "9"], ["record", "1", "y", "--command", "curl"]):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                attack_round.main(words)

    def test_the_command_is_chosen_by_the_program(self):
        self.assertIsNone(attack_proof.command_for(self.top, "run.sh", "python3"))
        self.assertEqual(attack_proof.command_for(self.top, "a.test.js", "python3"), ["node", "--test", "a.test.js"])

    def test_where_the_network_cannot_be_cut_the_test_is_handed_over_and_not_run(self):
        name = self.attacker()
        with mock.patch.object(attack_box, "unavailable", return_value="the network cannot be cut on darwin"):
            said = self.run_round("record", "1", name)[1]
        self.assertIn("NOT RUN", said)
        self.assertIn("on a machine you trust it with, run: python3 -m", said)
        self.assertTrue(os.path.isfile(os.path.join(attack_state.record_folder(self.top), "hand", name)))
        self.assertFalse(os.path.exists(os.path.join(self.top, name)))
        self.assertIn("Not run (a person runs these):", self.run_round("finish")[1])

    def test_a_secret_file_is_not_listed_for_the_reader(self):
        self.run_round("finish")
        put(self.top, ".env", "KEY=a-value-that-should-not-come-back\n")
        put(self.top, "note.md", "more\n")
        self.commit("more")
        self.run_round("start", "--base", "HEAD~1")
        listed = read(os.path.dirname(self.work()), "changed.txt").split()
        self.assertEqual(listed, ["note.md"])
        self.assertFalse(os.path.exists(os.path.join(self.work(), ".env")))
