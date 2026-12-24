"""Tests that the hook answers, and answers right, when judging cannot finish: the cheap checks still run, a glob is
listed within bounds, the last net writes one refusal in time, and the answer does not change from run to run."""
import glob
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, write

sys.path.insert(0, SCRIPTS)
import gate_folders  # noqa: E402
import gate_layout2  # noqa: E402
import gate_listing  # noqa: E402
import loop_gate  # noqa: E402
import loop_gate_hook  # noqa: E402
from gate_base import CLOCK, OutOfTime  # noqa: E402

NET = """import sys, time
sys.path.insert(0, {scripts!r})
import gate_net, loop_gate, loop_gate_hook
gate_net.SECONDS = {seconds}
def slow(command, repo):
    {before}
    time.sleep(60)
loop_gate_hook.judged = slow
sys.exit(loop_gate.main(["hook"]))
"""


class Unjudged(RepoCase):
    """A repository the loop does not judge, and a judging that runs out of time at once."""

    def setUp(self):
        """Give the loop an empty home, so no repository is linked."""
        super().setUp()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.env = {"ENGINEERING_LOOP_HOME": home.name}

    def answer(self, command):
        """Run the hook's entry point with a judging that raises OutOfTime, and return its parsed answer or None."""
        def spent(command_, repo):
            CLOCK["expired"] = True
            raise OutOfTime("the hook's time is used up")
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": self.repo})
        said = []
        loop_gate.known.cache_clear()
        with mock.patch.dict(os.environ, self.env), mock.patch.object(loop_gate_hook, "stdin_text", lambda: payload), \
                mock.patch.object(loop_gate_hook, "judged", spent), \
                mock.patch("builtins.print", lambda *words, **_: said.append(words[0])):
            loop_gate_hook.hook()
        return json.loads(said[0])["hookSpecificOutput"] if said else None

    def test_an_unlinked_loop_branch_still_refuses_git_after_a_judging_that_failed(self):
        self.git("checkout", "-q", "-b", "loop/x")
        for command in ("git push --force origin main", ". ./large.sh && git push --force origin main"):
            with self.subTest(command=command):
                said = self.answer(command)
                self.assertEqual(said["permissionDecision"], "deny")
                self.assertIn("no link record", said["permissionDecisionReason"])

    def test_what_those_checks_leave_alone_still_passes(self):
        self.git("checkout", "-q", "-b", "loop/x")
        self.assertIsNone(self.answer("npm test"))
        self.git("checkout", "-q", "-b", "feature/x")
        self.assertIsNone(self.answer("git push --force origin main"))


class Listing(unittest.TestCase):
    """A glob word is listed as glob lists it, or said to be unread."""

    def setUp(self):
        """Make a small tree with hidden names, a file among folders and a folder with many names."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.top = os.path.realpath(folder.name)
        for name in ("a/one/x.txt", "a/two/x.txt", "a/.hid/x.txt", "b/one/y.md", "plain.txt",
                     *(f"many/d{n:02d}/f" for n in range(12))):
            write(self.top, name, "x\n")

    def test_it_names_what_glob_names(self):
        for word in ("*", "a/*", "*/*", "*/*/x.txt", "a/*/", "a/.*", "a/.*/x.txt", "*/one", "a/t?o/*", "[ab]/*/*",
                     "no/*", "plain.txt/*", "a/*/../one/x.txt", "**/x.txt", "many/*/f", "a//*", "*.txt"):
            with self.subTest(word=word):
                pattern = os.path.join(self.top, word)
                self.assertEqual(sorted(gate_listing.listed(pattern, 100)), sorted(glob.glob(pattern)))

    def test_past_the_limit_at_any_level_it_is_unread(self):
        for word in ("many/*", "many/*/f", "many/*/nothing", "*/*/*"):
            with self.subTest(word=word):
                self.assertIsNone(gate_listing.listed(os.path.join(self.top, word), 8))

    def test_an_unread_word_is_the_folder_in_front_of_its_first_star(self):
        word = os.path.join("many", "*", "f")
        with mock.patch.object(gate_folders, "GLOB_LIMIT", 8):
            self.assertEqual(gate_folders.named(word, self.top)[1], os.path.join(self.top, "many"))
        over = []
        with mock.patch.object(gate_layout2, "GLOB_LIMIT", 8):
            gate_layout2.names_of(word, self.top, over)
        self.assertEqual(over, [os.path.join(self.top, "many")])

    def test_a_listing_that_takes_too_long_is_unread_and_the_hooks_clock_stops_it(self):
        with mock.patch.object(gate_listing, "SECONDS", -1):
            self.assertIsNone(gate_listing.listed(os.path.join(self.top, "*"), 100))
        with mock.patch.dict(CLOCK, {"deadline": 0, "expired": False}), self.assertRaises(OutOfTime):
            gate_listing.listed(os.path.join(self.top, "*"), 100)


class LastNet(unittest.TestCase):
    """The hook writes one refusal and ends when judging will not."""

    def run_hook(self, seconds, before="pass"):
        """Run the hook in its own process with a judging that sleeps; return the finished process."""
        with tempfile.TemporaryDirectory() as folder:
            payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "true"}, "cwd": folder})
            return subprocess.run(
                [sys.executable, "-c", NET.format(scripts=SCRIPTS, seconds=seconds, before=before)], input=payload,
                capture_output=True, text=True, timeout=50, check=False,
                env={**os.environ, "ENGINEERING_LOOP_HOME": folder})

    def test_a_judging_that_does_not_end_is_refused_once(self):
        done = self.run_hook(1)
        self.assertEqual(done.returncode, 0, done.stderr)
        said = json.loads(done.stdout)["hookSpecificOutput"]  # one JSON object, nothing behind it
        self.assertEqual(said["permissionDecision"], "deny")
        self.assertIn("could not finish in 1 s", said["permissionDecisionReason"])

    def test_nothing_is_written_behind_an_answer_already_given(self):
        done = self.run_hook(1, "import gate_net; gate_net.say('{\"first\": 1}')")
        self.assertEqual(done.stdout.splitlines(), ['{"first": 1}'])


class SameAnswerEveryRun(RepoCase):
    """A large sourced script gets one answer whatever the order of a set."""

    def test_fixed_hash_seeds_agree_and_answer(self):
        forms = ("nvm_{n}() {{ cat \"$1\" ; }}", "ls src/d{n}/file_{n}",
                 "cat list_{n} | while read line; do mkdir -p out_{n}; done")
        write(self.repo, "lib.sh", "".join(forms[n % len(forms)].format(n=n) + "\n" for n in range(4000)))
        payload = json.dumps({"tool_name": "Bash", "cwd": self.repo,
                              "tool_input": {"command": "source ./lib.sh && rm ~/.engineering-loop/repos.json"}})
        with tempfile.TemporaryDirectory() as home:
            said = {subprocess.run(
                [sys.executable, os.path.join(SCRIPTS, "loop_gate.py"), "hook"], input=payload, capture_output=True,
                text=True, timeout=55, check=True,
                env={**os.environ, "HOME": home, "ENGINEERING_LOOP_HOME": os.path.join(home, ".engineering-loop"),
                     "PYTHONHASHSEED": seed}).stdout for seed in ("0", "1", "4242")}
        self.assertEqual(len(said), 1, said)
        reason = json.loads(said.pop())["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("repos.json", reason)  # judged to the end, not refused for running out of time


if __name__ == "__main__":
    unittest.main()
