"""What the old small path's end tests protect, held on the lean path: texts, printed lines, pushes and CI rounds."""
import os
import shlex
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, write
from lean_end_case import LeanCase
import lean_end_data as data

sys.path.insert(0, SCRIPTS)
import lean_end  # noqa: E402
import lean_end_facts  # noqa: E402
import lean_ship  # noqa: E402

LINK = "https://claude." + "ai/code/" + "session_" + "0123456789ABCDEFGHJKLMNP"


class Kept(LeanCase):
    """A run that has been checked."""

    def pushed(self):
        """Commit the change and push it."""
        self.origin()
        self.change()
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "work")
        self.git("push", "-q", "origin", "loop/since-date")

    def step(self):
        """Return (the step's text, the next call)."""
        return lean_ship.ship(self.ctx)

    def do(self, text):
        return [line[4:] for line in text.splitlines() if line.startswith("DO: ")]

    def texts(self):
        """Return everything the end writes for GitHub or the person."""
        return "\n".join([lean_end.title(self.ctx), lean_end.body(self.ctx), lean_end.last_words(self.ctx, "passed")])

    def test_a_pull_request_text_that_links_a_session_is_refused(self):
        self.pushed()
        self.record["facts"]["assumed"] = [f"the footer is {LINK}"]
        said, _ = self.step()
        self.assertIn("pull request text line", said)
        self.assertNotIn("gh pr create --title", said)

    def test_every_printed_line_splits_with_spaces_in_the_folders(self):
        self.origin()
        self.change()
        write(self.repo, "my notes.py", "x = 1\n")
        self.record["facts"]["files"]["changed"].append("my notes.py")
        plugin = os.path.join(tempfile.gettempdir(), "my plugin", "scripts")
        with mock.patch.object(lean_ship, "HERE", plugin):
            said, following = self.step()
            words = shlex.split(following)
            self.assertEqual(words[-2:], ["next", "since-date"])
            self.assertIn(os.path.join(plugin, "lean_step.py").replace("\\", "/"), words)
        line = shlex.split(self.do(said)[0])
        self.assertIn("my notes.py", line[:line.index("&&")])
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "work")
        self.git("push", "-q", "origin", "loop/since-date")
        spaced = os.path.join(self.spec, "a run")
        os.makedirs(spaced)
        self.ctx.run = spaced
        words = shlex.split(self.do(self.step()[0])[0])
        self.assertEqual(words[words.index("--body-file") + 1], os.path.join(spaced, "pr-body.md").replace("\\", "/"))

    def test_no_path_of_this_computer_is_left_in_a_text(self):
        notes = os.path.join(os.path.expanduser("~"), "notes")
        leaks = (notes, "/home/somebody/x", "/Users/somebody/x", "C:\\Users\\somebody\\x",
                 "me@box:/home/me/specs.git", "me@box.lan:~/specs.git", self.spec, self.repo)
        for leak in leaks:
            with self.subTest(leak):
                self.points(assumed=f"see {leak} now")
                self.record["facts"] = data.facts(("not-done",))
                self.record["facts"]["points"][0]["why"] = f"see {leak} now"
                said = self.texts()
                for word in ("somebody", "me@box", self.spec, self.repo, notes, "/home/me"):
                    self.assertNotIn(word, said)

    def test_a_home_folder_in_an_unusual_place_is_not_published(self):
        for home in ("/data/people/somebody", "D:\\data\\people\\somebody"):
            both = {"HOME": home, "USERPROFILE": home}  # Windows reads the second
            with self.subTest(home), mock.patch.dict(os.environ, both):
                said = lean_end_facts.safe(f"see {home}/notes/a.md and {home} now")
                self.assertNotIn("somebody", said)
                self.assertIn("a.md", said)

    def test_a_hosted_address_loses_what_signs_in_to_it(self):
        for address, kept in (("https://user:secret@github.com/o/specs.git", "github.com/o/specs.git"),
                              ("ssh://git:secret@host.example:22/o/specs.git", "host.example:22/o/specs.git")):
            said = lean_end_facts.safe(f"pushed to {address} today")
            self.assertNotIn("secret", said)
            self.assertIn(kept, said)

    def test_the_specs_repos_address_is_in_no_text_wherever_it_is(self):
        self.origin()
        for address in ("https://user:secret@github.com/o/specs.git", "git@github.com:o/specs.git",
                        "me@box:/home/me/specs.git", "me@box:specs.git", "/srv/specs.git", "../specs"):
            with self.subTest(address):
                self.git("remote", "add", "origin", address, repo=self.specs)
                said = self.texts()
                for word in ("specs.git", "secret", "me@box", "../specs"):
                    self.assertNotIn(word, said)
                self.git("remote", "remove", "origin", repo=self.specs)

    def test_a_branch_pushed_without_u_is_pushed_and_a_commit_origin_lacks_is_not(self):
        self.pushed()
        self.assertIn("gh pr create", self.step()[0])
        self.git("commit", "-q", "--allow-empty", "-m", "later")
        self.assertIn("git push -u origin loop/since-date", self.step()[0])

    def test_three_ci_rounds_then_the_run_stops(self):
        self.pushed()
        os.makedirs(os.path.join(self.repo, ".github"))
        self.pull = {"number": 7, "url": "u", "body": lean_end.body(self.ctx)}
        self.check_rows = ["fail"]
        for attempt in (1, 2, 3):
            said, following = self.step()
            self.assertIn(f"repair {attempt} of 3", said)
            self.assertTrue(following)
            self.git("commit", "-q", "--allow-empty", "-m", f"repair {attempt}")
            self.git("push", "-q", "origin", "loop/since-date")
        said, following = self.step()
        self.assertEqual(following, "")
        self.assertNotIn("repair", said.split("DO:")[0])
        self.assertIn("still fail", said)


class PersonsFiles(LeanCase):
    """A file the person had there before the run is never committed by the run, whatever the facts name."""

    def setUp(self):
        super().setUp()
        self.origin()
        write(self.repo, "notes.txt", "mine\n")
        write(self.run, "untracked-at-open", "notes.txt")
        self.change()
        self.record["facts"]["files"]["changed"].append("notes.txt")

    def line(self):
        said, _ = lean_ship.ship(self.ctx)
        return shlex.split(next(line[4:] for line in said.splitlines() if line.startswith("DO: ")))

    def test_it_is_not_among_the_files_added(self):
        words = self.line()
        self.assertIn("export.py", words)
        self.assertNotIn("notes.txt", words)

    def test_changed_during_the_run_it_is_still_not(self):
        write(self.repo, "notes.txt", "mine, edited while the run went on\n")
        self.assertNotIn("notes.txt", self.line())

    def test_alone_it_asks_for_no_commit(self):
        self.git("add", "export.py", "tests/test_export.py")
        self.git("commit", "-q", "-m", "work")
        said, _ = lean_ship.ship(self.ctx)
        self.assertNotIn("git commit", said)



class LeftOut(unittest.TestCase):
    """New files left out of the change because their names say they hold a secret."""

    def said(self, **more):
        return lean_end.block(data.facts(**more), data.SMALL, None).splitlines()

    def test_they_are_named_once_right_after_the_first_line(self):
        lines = self.said(left_out=[".env.local", "a.pem", "b.key", "c.key", "d.key"])
        self.assertEqual(lines[2], "Not part of the change: .env.local, a.pem, b.key and 2 more "
                                   "(each name says it holds a secret).")
        self.assertEqual("\n".join(lines).count(".env.local"), 1)
        self.assertEqual(lines[1], "All 5 points done and shown.")

    def test_one_is_said_in_the_singular(self):
        self.assertEqual(self.said(left_out=[".env.local"])[2],
                         "Not part of the change: .env.local (its name says it holds a secret).")

    def test_none_says_nothing_and_refuses_nothing(self):
        for held in (self.said(), self.said(left_out=[])):
            self.assertNotIn("Not part of the change", "\n".join(held))
        self.assertFalse(lean_end_facts.no_pull_request(data.facts(left_out=[".env"])))

if __name__ == "__main__":
    unittest.main()
