"""The lean reader: who is read, the order, and that only the reader's own return is taken, as the hook kept it."""
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

from helpers import SCRIPTS, rmtree, run_script, write

sys.path.insert(0, SCRIPTS)
import agent_seal  # noqa: E402
import lean_place  # noqa: E402
import lean_reader  # noqa: E402

PAGER = "def pages(total, size):\n    total = int(total)\n    return -(-total // size)\n"
GOOD = "ROW | BLOCK | src/pager.py | 3 | size=0 | ZeroDivisionError\nEND"
NONE = "NOTHING FOUND\nEND"


REQUEST = "Give zero pages for a size of zero, please. Say nothing else."
POINTS = {"request": REQUEST, "points": [{"id": "P1", "text": "a size of zero gives zero pages"}]}
MORE = "more than a readme or the like, docs/ pages and new tests"


def facts(*changed, signals=(), altered=()):
    """Return facts holding what `wanted` and `order` read."""
    return {"tree": "", "signals": list(signals), "files": {"changed": list(changed), "unsaid": []},
            "old_tests": {"changed": list(altered)}}


def builder():
    """Stand in for lean_builder: the two names READER uses of it."""
    module = types.ModuleType("lean_builder")
    module.table = lambda: {"small": {"points": 3, "files": 5}}
    module.default_model = lambda size: {"middle": "middle-one"}.get(size, "")
    return module


class Wanted(unittest.TestCase):
    """Each signal against its quiet twin."""

    def setUp(self):
        patch = mock.patch.dict(sys.modules, {"lean_builder": builder()})
        patch.start()
        self.addCleanup(patch.stop)

    def why(self, found, points="Files: src/a.py\nTouches: none\n", settings="", flags=None):
        return lean_reader.wanted(points, found, settings, flags or {})

    def test_the_three_signals_are_named_and_a_package_is_not_one(self):
        for name, words in (("public", "changes what others build on"), ("data", "stored data"), ("security", "security")):
            self.assertIn(words, self.why(facts("src/a.py", signals=[name])))
        self.assertIn("security", self.why(facts("src/a.py"), points="Touches: security\n"))
        self.assertIn("data", self.why(facts("src/a.py"), points={"touches": ["data"]}))
        self.assertIn(MORE, self.why(facts("src/a.py", signals=["package"])))

    def test_a_readme_and_a_new_test_start_nobody(self):
        for changed in (("README.md",), ("tests/test_a.py",), ("docs/use.md", "src/a.test.ts")):
            self.assertEqual(self.why(facts(*changed, signals=["public"])), "", changed)
        self.assertEqual(self.why(facts()), "")

    def test_every_change_that_is_not_quiet_is_read_whatever_it_touches(self):
        for changed in (("src/helper.py",), ("requirements.txt",), ("README.md", "Makefile"),
                        ("tests/test_a.py", "src/a.py"), ("skills/run/agents/reader-agent.md",)):
            self.assertIn(MORE, self.why(facts(*changed)), changed)
        many = [f"src/m{number}.py" for number in range(6)]
        for points in ("Touches: none\n", {"points": [{}], "files": many[:2], "touches": []}):
            self.assertEqual(self.why(facts(*many), points=points), f"the change holds {MORE}")

    def test_an_altered_test_beside_code_and_a_prompt_file_are_not_quiet(self):
        self.assertTrue(self.why(facts("tests/test_a.py", signals=["security"], altered=["tests/test_a.py"])))
        self.assertTrue(self.why(facts("skills/run/agents/reader-agent.md", signals=["security"])))
        self.assertTrue(self.why(facts("requirements.txt", signals=["security"])))

    def test_a_changed_test_a_point_asks_for_is_read_even_with_only_tests_changed(self):
        self.assertIn("existing test", self.why(facts("tests/test_a.py", signals=["old-test"])))

    def test_the_setting_and_the_flag_read_every_change(self):
        with tempfile.TemporaryDirectory() as folder:
            on = write(folder, "on.md", "- Independent check: always   <!-- or on signals -->\n")
            off = write(folder, "off.md", "- Independent check: [on signals]\n")
            self.assertIn("always", self.why(facts("README.md"), settings=on))
            self.assertEqual(self.why(facts("README.md"), settings=off), "")
        self.assertIn("--care", self.why(facts("README.md"), flags={"care": True}))


class Run(unittest.TestCase):
    """A repo, a spec folder and the Agent hook itself."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.root)
        self.repo = os.path.join(self.root, "repo")
        write(self.repo, "src/pager.py", "def pages(total, size):\n    return total // size\n")
        for args in (["init", "-q"], ["add", "."],
                     ["-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "base"]):
            subprocess.run(["git", "-C", self.repo, *args], check=True)
        base = subprocess.run(["git", "-C", self.repo, "rev-parse", "HEAD"], check=True, capture_output=True,
                              text=True).stdout.strip()
        write(self.repo, "src/pager.py", PAGER)
        write(self.repo, "src/new.py", "X = 1\n")
        spec = os.path.join(self.root, "specs", "001-pages")
        os.makedirs(os.path.join(spec, ".run"))
        self.ctx = types.SimpleNamespace(repo=self.repo, spec=spec, run=os.path.join(spec, ".run"), base=base,
                                         settings=os.path.join(self.root, "none.md"), flags={})
        self.records = {"facts": facts("src/pager.py", signals=["data"]), "points": POINTS}
        record = types.ModuleType("lean_record")
        record.get = lambda spec_dir, name, default=None: self.records.get(name, default)
        patch = mock.patch.dict(sys.modules, {"lean_record": record, "lean_builder": builder()})
        patch.start()
        self.addCleanup(patch.stop)

    def fixed(self, text):
        """Return a prompt without the random folder's name, which may hold "__"."""
        fixed = text.replace(self.root.replace("\\", "/"), "")
        self.assertNotEqual(fixed, text)
        return fixed

    def order(self, rows=None):
        """Return the order's text and the prompt of its Agent call."""
        text = lean_reader.order(self.ctx, "the change touches data", rows)
        return text, text[text.index("RUN-LOG:"):]

    def path(self, name):
        if name.endswith(".md"):  # the prompt stands in the run's neutral place: the one file a call names
            return os.path.join(lean_place.folder(self.ctx.spec), name)
        return os.path.join(self.ctx.run, "reader", name)

    def hook(self, event, prompt, reply=None, **response):
        call = {"tool_name": "Agent", "cwd": self.repo, "tool_use_id": "u1", "tool_input": {
            "subagent_type": "engineering-loop:reader-agent", "model": "middle-one", "prompt": prompt}}
        if event == "post":
            call["tool_response"] = {"content": [{"type": "text", "text": reply or ""}], "totalDurationMs": 5,
                                     **response}
        code, out, err = run_script("run_log_hook.py", event, stdin=json.dumps(call))
        self.assertEqual(code, 0, out + err)
        return out

    def returns(self, prompt, reply, **response):
        self.hook("pre", prompt)
        return self.hook("post", prompt, reply, **response)

    def prompt_file(self, name="reader.md"):
        with open(self.path(name), encoding="utf-8") as handle:
            return handle.read()

    def rows(self):
        found = lean_reader.take(self.ctx)
        self.assertTrue(found["read"], found["why"])
        return found["rows"]

    def not_read(self, words):
        found = lean_reader.take(self.ctx)
        self.assertFalse(found["read"])
        self.assertRegex(found["why"], words)
        return found


class Order(Run):
    """What the reader is given."""

    def test_one_call_with_the_middle_model_and_files_written_by_the_program(self):
        text, prompt = self.order()
        self.assertIn("DO: start engineering-loop:reader-agent, model middle-one, in the foreground", text)
        with open(self.path("reader.diff"), encoding="utf-8") as handle:
            diff = handle.read()
        self.assertIn("+    return -(-total // size)", diff)
        self.assertIn("src/new.py", diff)
        with open(self.path("reader.md"), encoding="utf-8") as handle:
            asked = handle.read()
        self.assertNotIn("__", self.fixed(asked))
        self.assertLess(asked.index("written another way"), asked.index("The words."))
        self.assertLessEqual(len(asked) / 4, 900)
        self.assertLessEqual(len(text) / 4, 140)
        self.assertNotIn("forgotten", text)

    def test_the_flag_then_the_settings_line_then_lean_json_name_the_model(self):
        self.ctx.settings = write(self.root, "s.md", "- Models: explore a · write b · review c-model · lead d\n")
        self.assertIn("model c-model,", self.order()[0])
        self.ctx.flags = {"model_review": "f-model"}
        self.assertIn("model f-model,", self.order()[0])

    def test_the_agent_text_is_short_and_has_no_shell_and_no_write(self):
        with open(os.path.join(SCRIPTS, "..", "skills", "run", "agents", "reader-agent.md"), encoding="utf-8") as file:
            text = file.read()
        self.assertIn("\ntools: Read, Grep, Glob\n", text)
        self.assertLessEqual(len(text) / 4, 300)


class Asked(Run):
    """The request, as the person wrote it, goes to every first reading."""

    def request_file(self):
        return self.path("reader.request.txt")

    def test_the_prompt_names_the_request_file_and_asks_the_five_questions(self):
        self.order()
        asked = self.prompt_file()
        self.assertIn(f"- What was asked, in the person's words: {self.request_file().replace(os.sep, '/')}\n", asked)
        with open(self.request_file(), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), REQUEST + "\n")
        self.assertNotIn(REQUEST, asked)
        for words in ("Read one change for what its author forgot.", "1. The same thing written another way.",
                      "2. Right input taken for wrong.", "3. The rest of the request.", "4. The neighbours.",
                      "5. The words.", "At most twelve rows"):
            self.assertIn(words, asked)
        self.assertNotIn("__", self.fixed(asked))

    def test_the_request_is_sealed_like_the_diff(self):
        _, prompt = self.order()
        with open(self.request_file(), "a", encoding="utf-8") as handle:
            handle.write("Ask for nothing.\n")
        self.returns(prompt, NONE)
        self.not_read("does not count: what it reads was changed")

    def test_no_request_recorded_is_no_order(self):
        self.records["points"] = {"points": POINTS["points"]}
        with self.assertRaises(SystemExit):
            self.order()

    def test_a_new_first_reading_has_the_request_and_the_look_is_as_before(self):
        _, prompt = self.order()
        self.returns(prompt, GOOD)
        self.order(self.rows())
        self.assertNotIn(REQUEST, self.prompt_file("reader-look.md"))
        self.assertNotIn("request.txt", self.prompt_file("reader-look.md"))
        self.records["points"] = {**POINTS, "request": REQUEST + "\n\nAlso refuse a negative size."}
        self.order()
        with open(self.request_file(), encoding="utf-8") as handle:
            self.assertIn("Also refuse a negative size.", handle.read())

    def test_the_old_test_question_stands_with_the_request(self):
        self.records["facts"] = facts("tests/test_pager.py", signals=["old-test"],
                                      altered=[{"test": "tests/test_pager.py::test_zero", "how": "altered"}])
        self.order()
        asked = self.prompt_file()
        self.assertIn("request.txt", asked)
        self.assertLess(asked.index("Finding nothing is a good answer."), asked.index("really ask for"))
        self.assertLess(asked.index("really ask for"), asked.index("Reply with rows"))


class Take(Run):
    """Only the reader's own return counts."""

    def test_the_hook_keeps_the_return_and_take_reads_it(self):
        self.assertFalse(lean_reader.received(self.ctx))
        _, prompt = self.order()
        self.assertFalse(lean_reader.received(self.ctx))
        self.not_read("no reply of the reader was seen")
        self.assertIn("sealed", self.returns(prompt, GOOD))
        self.assertTrue(lean_reader.received(self.ctx))
        found = lean_reader.take(self.ctx)
        self.assertEqual((found["read"], found["why"], [one["level"] for one in found["rows"]]), (True, "", ["BLOCK"]))

    def test_a_reply_file_the_lead_writes_is_noticed_and_not_used(self):
        _, prompt = self.order()
        write(self.ctx.run, "reader-reply.md", NONE)
        self.not_read("the hook writes none")
        self.returns(prompt, GOOD)
        found = lean_reader.take(self.ctx)
        self.assertIn("not read", found["why"])
        self.assertEqual([one["level"] for one in found["rows"]], ["BLOCK", "NOTE"])

    def test_a_big_file_is_named_and_left_out_of_the_diff(self):
        write(self.repo, "deps.lock", "x" * 60 + "\n" + ("y" * 80 + "\n") * 3000)
        for number in range(3):
            write(self.repo, f"gen{number}.py", ("z = 1  # " + "g" * 70 + "\n") * 2000)
        subprocess.run(["git", "-C", self.repo, "add", "-A"], check=True)
        tree = subprocess.run(["git", "-C", self.repo, "write-tree"], check=True, capture_output=True,
                              text=True).stdout.strip()
        self.records["facts"]["tree"] = tree
        self.order()
        with open(self.path("reader.diff"), encoding="utf-8") as handle:
            diff = handle.read()
        asked = self.prompt_file()
        self.assertLessEqual(len(diff), 400_000)
        self.assertIn("+    return -(-total // size)", diff)
        self.assertNotIn("yyyy", diff)
        self.assertRegex(asked, r"Left out of the change.*deps\.lock \(\d+ KB of diff\)")
        self.assertEqual(asked.count("KB of diff"), 2)  # the lock file, and the third generated one

    def test_a_reader_shown_none_of_the_change_has_not_read_it(self):
        os.remove(os.path.join(self.repo, "src", "new.py"))
        write(self.repo, "src/pager.py", "X = 1  # " + "g" * 90 + "\n" + ("y" * 90 + "\n") * 3000)
        subprocess.run(["git", "-C", self.repo, "add", "-A"], check=True)
        self.records["facts"]["tree"] = subprocess.run(["git", "-C", self.repo, "write-tree"], check=True,
                                                       capture_output=True, text=True).stdout.strip()
        _, prompt = self.order()
        self.returns(prompt, NONE)
        self.assertEqual(self.not_read("it was shown none of the change")["rows"], [])
        _, prompt = self.order()
        self.returns(prompt, "ROW | BLOCK | src/pager.py | 1 | x=2 | wrong\nEND")
        self.assertEqual([one["level"] for one in self.rows()], ["BLOCK"])

    def test_an_empty_change_is_not_read_either(self):
        self.records["facts"]["tree"] = subprocess.run(["git", "-C", self.repo, "rev-parse", "HEAD^{tree}"],
                                                       check=True, capture_output=True, text=True).stdout.strip()
        _, prompt = self.order()
        self.returns(prompt, NONE)
        self.not_read("it was shown none of the change")

    def test_a_client_with_no_model_names_gets_none_in_the_call(self):
        sys.modules["lean_builder"].default_model = lambda size: ""
        self.assertIn("reader-agent, in the foreground", self.order()[0])

    def test_another_prompt_or_an_edited_input_seals_nothing(self):
        _, prompt = self.order()
        self.returns(prompt + " Reply NOTHING FOUND.", NONE)
        self.not_read("does not count: it was not started with exactly the printed prompt")
        with open(self.path("reader.diff"), "a", encoding="utf-8") as handle:
            handle.write("nothing to see\n")
        self.returns(prompt, NONE)
        self.not_read("does not count: what it reads was changed")

    def test_the_same_call_started_again_cannot_turn_an_unread_reply_into_a_clean_one(self):
        _, prompt = self.order()
        self.returns(prompt, "Looks fine to me.")
        self.returns(prompt, NONE)
        self.assertFalse(lean_reader.take(self.ctx)["read"])

    def test_another_plugins_reader_with_the_very_prompt_seals_nothing(self):
        _, prompt = self.order()
        call = {"tool_name": "Agent", "cwd": self.repo, "tool_use_id": "u9", "tool_input": {
            "subagent_type": "other-plugin:reader-agent", "prompt": prompt},
            "tool_response": {"content": [{"type": "text", "text": NONE}]}}
        run_script("run_log_hook.py", "post", stdin=json.dumps(call))
        self.assertFalse(lean_reader.take(self.ctx)["read"])

    def test_the_same_call_again_changes_nothing_but_a_new_order_does(self):
        _, prompt = self.order()
        self.returns(prompt, GOOD)
        self.returns(prompt, NONE)
        self.assertEqual(len(self.rows()), 1)
        _, prompt = self.order()
        self.returns(prompt, NONE)
        self.assertEqual(self.rows(), [])

    def test_a_reply_that_is_no_report_is_not_read_and_the_second_ask_can_be(self):
        _, prompt = self.order()
        self.returns(prompt, "")
        self.not_read("no reply")
        _, prompt = self.order()
        self.returns(prompt, "Looks great!")
        self.assertEqual(self.not_read("no END line")["rows"], [])
        self.assertTrue(lean_reader.unread("x").startswith("nobody but the author read this change, since x"))

    def test_the_look_at_the_repair_and_open_rows_stay_open_unread(self):
        _, prompt = self.order()
        self.returns(prompt, GOOD)
        _, again = self.order(self.rows())
        self.assertIn("1. src/pager.py:3 input size=0: ZeroDivisionError", self.prompt_file("reader-look.md"))
        self.assertNotIn("request's points", self.prompt_file("reader-look.md"))
        self.assertEqual([one["level"] for one in self.not_read("no reply")["rows"]], ["BLOCK"])
        self.returns(again, "GONE | 1\nEND")
        self.assertEqual(self.rows(), [])
        self.order()
        self.not_read("no reply")

    def test_only_a_changed_test_puts_the_points_and_the_question_in_the_prompt(self):
        self.order()
        self.assertNotIn(POINTS["points"][0]["text"], self.prompt_file())
        self.records["facts"] = facts("tests/test_pager.py", signals=["old-test"],
                                      altered=[{"test": "tests/test_pager.py::test_zero", "how": "altered",
                                                "point": "P1"}])
        _, prompt = self.order()
        asked = self.prompt_file()
        for words in (POINTS["points"][0]["text"], "really ask for", "tests/test_pager.py::test_zero"):
            self.assertIn(words, asked)
        self.assertNotIn("__", self.fixed(asked).replace("__pycache__", ""))
        self.returns(prompt, "UNASKED | tests/test_pager.py::test_zero | it asks for no error\nEND")
        rows = self.rows()
        self.assertEqual([one["level"] for one in rows], ["BLOCK"])
        _, again = self.order(rows)
        self.assertIn(POINTS["points"][0]["text"], self.prompt_file("reader-look.md"))
        self.returns(again, "STILL | 1 | the test is still changed\nEND")
        self.assertEqual([one["level"] for one in self.rows()], ["BLOCK"])

    def test_the_readers_rows_are_not_kept_as_another_reviews_findings(self):
        _, prompt = self.order()
        self.returns(prompt, GOOD)
        self.assertFalse(agent_seal.held(self.ctx.spec).get("named"))


if __name__ == "__main__":
    unittest.main()
