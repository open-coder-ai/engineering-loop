"""Nothing of the work stands in a message between agents: not in a helper call, a message to a running helper, or
the answer a helper is ordered to give. The reader's answer, which holds its findings, is the one exception."""
import json
import os
import re
import sys
import unittest

from helpers import SCRIPTS, write
from lean_walk import CODE, LeanWalk, named, next_line

sys.path.insert(0, SCRIPTS)
import lean_place  # noqa: E402

# one made-up word for each place text comes from
MARKS = ("zorvex", "qilvat", "blorpt", "vexim", "grobnak", "gorvale", "hibbert", "snoffle", "drazzle", "wubbet",
         "flumox")
(REQUEST_MARK, FILE, FUNCTION, TEST_FILE, TEST_NAME, BRANCH, SUBJECT, OUTPUT, FINDING, SETTING, FOLDER) = MARKS
FEATURE = f"account-number-{REQUEST_MARK}"
REQUEST = f"Reject an account number whose check digit is wrong {REQUEST_MARK}."
# words a strict workplace filter looks for: none may stand in the program's own fixed sentences either
FILTERED = ("account number", "routing number", "card number", "iban", "social security", "customer", "balance",
            "password", "secret", "token", "credential", "private key", "attack", "exploit", "inject", "malicious",
            "confidential", "ssn", "payment", "salary", "medical", "patient", "passport", "pin", "breach", "bypass",
            "leak", "phishing", "ransom", "backdoor")
POINTS = ("Request:\n{request}\nP1: {request}\nFiles: slug.py, {file}.py, tests/test_{test}.py\n"
          "Touches: security\nAssumed: none\n")
WORK = f"def {FUNCTION}(number):\n    return number\n"
TEST = (f"import unittest\n\nfrom {FILE} import {FUNCTION}\n\n\nclass Check(unittest.TestCase):\n"
        f"    def test_{TEST_NAME}(self):\n        self.assertEqual({FUNCTION}(1), 1, '{OUTPUT}')\n")
CALL = re.compile(r"(?ms)^RUN-LOG: .*?(?=^NEXT: |^Without |\Z)")
ANSWER = "Reply with these words and no others: "


def plain(text):
    """Return a text in lower case with what joins words taken out."""
    return re.sub(r"[\s_./\\-]+", "", text.lower())


class Messages(LeanWalk):
    """A run with a builder helper, a fix, a reader and its second look, all marked."""

    def setUp(self):
        super().setUp()
        moved = f"{self.repo}-{FOLDER}"
        os.rename(self.repo, moved)
        self.repo = moved
        write(self.repo, f"notes-{SUBJECT}.txt", "x\n")
        self.commit(f"add {SUBJECT}")
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "-b", f"{BRANCH}/work")

    def calls(self, out):
        """Return every message a step has the lead send to a helper."""
        found = [block.strip() for block in CALL.findall(out)]
        if "SendMessage" in out:
            found += [line for line in out.splitlines() if line.startswith('Read "')][:1]
        return found

    def answers(self, message):
        """Return the answer the file a message names orders."""
        path = re.search(r'Read "?([^"\n]+?\.md)"?', message).group(1)
        with open(path, encoding="utf-8") as handle:
            return [line[len(ANSWER):] for line in handle.read().splitlines() if line.startswith(ANSWER)]

    def build_marked(self, out, bug):
        """Do the builder's work: marked names everywhere, and a lint failure when asked."""
        write(self.repo, f"{FILE}.py", WORK)
        write(self.repo, "slug.py", CODE + ("# BUG\n" if bug else ""))
        write(self.repo, f"tests/test_{TEST_FILE}.py", TEST)
        self.put(named(out, "shown.md"), f"P1: tests/test_{TEST_FILE}.py::test_{TEST_NAME}\n")

    def walked(self):
        """Take the run past a fix, the reader and its second look; return the messages and the answers ordered."""
        with open(os.path.join(self.project, "engineering-loop.md"), "a", encoding="utf-8") as handle:
            handle.write(f"- CI: {SETTING}\n")
        out = self.step(self.first(name=FEATURE))
        self.put(named(out, "points.md"), POINTS.format(request=REQUEST, file=FILE, test=TEST_FILE))
        out = self.step(next_line(out))
        sent, ordered = self.calls(out), []
        ordered += self.answers(sent[-1])
        self.build_marked(out, bug=True)
        out = self.step(next_line(out))
        self.assertIn("SendMessage", out)
        sent += self.calls(out)
        ordered += self.answers(sent[-1])
        self.build_marked(out, bug=False)
        out = self.step(next_line(out))
        sent += self.calls(out)
        row = f"ROW | BLOCK | {FILE}.py | 2 | n=0 {FINDING} | the {FINDING} digit is taken\nEND\n"
        self.reply(out, row)
        out = self.step(next_line(out))
        sent += self.calls(out)
        self.build_marked(out, bug=False)
        write(self.repo, f"{FILE}.py", WORK + "# handled\n")
        out = self.step(next_line(out))
        sent += self.calls(out)
        return sent, ordered

    def test_no_word_of_the_work_stands_in_a_message_between_agents(self):
        sent, ordered = self.walked()
        self.assertGreaterEqual(len(sent), 5, sent)  # build, to the running builder, reader, repair, second look
        self.assertEqual(set(ordered), {"Done, see shown.md."})
        place = lean_place.folder(self.spec(FEATURE))
        for message in [*sent, *ordered]:
            for mark in (*MARKS, "account number", "check digit"):
                self.assertNotIn(plain(mark), plain(message), f"{mark} in: {message}")
            fixed = message.replace(place, "").lower()
            for word in FILTERED:
                self.assertNotRegex(fixed, rf"\b{word}\b", message)

    def test_the_marks_are_seen_where_they_do_stand(self):
        self.assertIn(plain("account number"), plain(f"RUN-LOG: spec=/specs/{FEATURE} stage=build"))
        self.assertIn(plain(TEST_NAME), plain(f"Read the Test_{TEST_NAME.upper()} case"))

    def test_the_hook_finds_the_run_by_its_neutral_place(self):
        out = self.step(self.first(name=FEATURE))
        self.put(named(out, "points.md"), POINTS.format(request=REQUEST, file=FILE, test=TEST_FILE))
        out = self.step(next_line(out))
        (message,) = self.calls(out)
        model = re.search(r"coder-agent, model (\S+),", out).group(1)
        call = {"tool_name": "Agent", "tool_use_id": "c1", "tool_input": {
            "subagent_type": "engineering-loop:coder-agent", "model": model, "prompt": message}}
        self.hook("run_log_hook.py", call, "pre")
        with open(os.path.join(self.spec(FEATURE), ".run", "run-log.jsonl"), encoding="utf-8") as handle:
            self.assertIn("coder-agent", [json.loads(line).get("agent") for line in handle])


def load_tests(loader, tests, pattern):
    """Run this module's cases only, not the fixture they stand on."""
    return unittest.TestSuite([loader.loadTestsFromTestCase(Messages)])


if __name__ == "__main__":
    unittest.main()
