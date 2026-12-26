"""The records lie inside the project by default: the place, its link, worktrees, second clones, names taken."""
import contextlib
import io
import json
import ntpath
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, can_symlink, run_script, write

sys.path.insert(0, SCRIPTS)
import gate_trust  # noqa: E402
import lean_facts_origin  # noqa: E402
import loop_features  # noqa: E402
import loop_paths  # noqa: E402
import onboard  # noqa: E402
import records_place as place  # noqa: E402
import records_setup  # noqa: E402

ORIGIN = "https://github.com/acme/tool.git"
SHORT = ("run", "--short", "--no-models", "--runs", "80", "--tokens", "5000000", "--git-hooks", "yes")


# a card a test prints is marked under this id, never under that of the session the tests are run in
CARD_SESSION = "placed"


class Words(unittest.TestCase):
    """Paths read as text, by the rules of Windows."""

    ROOT = "C:\\Users\\Pat\\Tool"

    def test_the_folder_inside_is_known_in_any_spelling(self):
        for path in ("C:\\Users\\Pat\\Tool\\.engineering-loop", "c:/users/pat/tool/.engineering-loop",
                     "C:\\Users\\Pat\\Tool\\.engineering-loop\\"):
            self.assertTrue(place.own_place(path, self.ROOT, ntpath), path)
            self.assertFalse(place.inside(path, self.ROOT, ntpath), path)

    def test_every_other_folder_of_the_project_is_inside_and_a_neighbour_is_not(self):
        for path in ("C:\\Users\\Pat\\Tool", "c:\\users\\pat\\tool\\specs", "C:/Users/Pat/Tool/.engineering-loop/x",
                     "C:\\Users\\Pat\\Tool\\src\\.engineering-loop"):
            self.assertTrue(place.inside(path, self.ROOT, ntpath), path)
            self.assertFalse(place.own_place(path, self.ROOT, ntpath), path)
        for path in ("C:\\Users\\Pat\\Tool-specs", "D:\\Users\\Pat\\Tool", "C:\\Users\\Pat"):
            self.assertFalse(place.inside(path, self.ROOT, ntpath), path)


class Placed(RepoCase):
    """A project, and a loop home of the test's own."""

    def setUp(self):
        super().setUp()
        self.home, self.side = self.folder(), self.folder()
        person = self.folder()
        write(person, ".gitconfig", "[user]\n\tname = Pat\n\temail = test@example.com\n")
        self.env = {"ENGINEERING_LOOP_HOME": self.home, "HOME": person, "USERPROFILE": person,
                    "GIT_CONFIG_GLOBAL": os.path.join(person, ".gitconfig"), "CLAUDE_CODE_SESSION_ID": CARD_SESSION}
        patched = mock.patch.dict(os.environ, self.env)
        patched.start()
        self.addCleanup(patched.stop)
        os.environ.pop("ENGINEERING_LOOP_SPECS", None)
        write(self.repo, "tests/test_a.py", "import unittest\n\n\nclass A(unittest.TestCase):\n"
              "    def test_a(self):\n        self.assertTrue(True)\n")
        write(self.repo, ".gitignore", "__pycache__/\n")
        self.commit("tests")
        self.own = os.path.join(self.repo, place.FOLDER)

    def folder(self):
        """Return a new folder that goes with the test."""
        made = tempfile.TemporaryDirectory()
        self.addCleanup(made.cleanup)
        return os.path.realpath(made.name)

    def onboard(self, *args, cwd=None):
        """Run onboard.py; return (exit code, output)."""
        code, out, err = run_script("onboard.py", *args, env=self.env, cwd=cwd or self.repo)
        return code, out + err

    def link(self, folder, *args, repo=None):
        """Save a records folder for a project; return (exit code, output)."""
        code, out, err = run_script("loop_paths.py", "set", "--init", "--specs", folder, *args, env=self.env,
                                    cwd=repo or self.repo)
        return code, out + err

    def clone(self, name="clone"):
        """Return a second clone with the same origin."""
        other = os.path.join(self.side, name)
        self.git("clone", "-q", self.repo, other)
        self.git("remote", "set-url", "origin", ORIGIN, repo=other)
        return other

    def worktree(self):
        """Return a linked worktree of the project."""
        tree = os.path.join(self.side, "tree")
        self.git("worktree", "add", "-q", tree, "-b", "side")
        return tree


class Setup(Placed):
    """What a new setup makes."""

    def test_a_new_setup_puts_the_records_inside_and_git_sees_nothing(self):
        before = self.git("rev-parse", "HEAD")
        code, out = self.onboard(*SHORT)
        self.assertEqual(code, 0, out)
        self.assertEqual(loop_paths.locate(self.repo)["specs"], self.own)
        self.assertTrue(os.path.isdir(os.path.join(self.own, ".git")))
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=all"), "")
        self.git("add", "-A")
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "")
        self.assertEqual(self.git("rev-parse", "HEAD"), before)

    def test_a_setup_that_fails_takes_the_folder_and_the_line_back(self):
        exclude = records_setup.exclude_file(self.repo)
        with open(exclude, "rb") as handle:
            before = handle.read()
        with mock.patch.object(onboard.make, "settings_file", side_effect=onboard.make.StepFailed("no")):
            self.assertEqual(onboard.main([*SHORT, "--repo", self.repo]), 1)
        self.assertFalse(os.path.exists(self.own))
        with open(exclude, "rb") as handle:
            self.assertEqual(handle.read(), before)

    def test_a_named_folder_wins(self):
        named = os.path.join(self.side, "notes")
        code, out = self.onboard(*SHORT, "--specs", named)
        self.assertEqual(code, 0, out)
        self.assertEqual(loop_paths.locate(self.repo)["specs"], named)
        self.assertFalse(os.path.exists(self.own))

    def test_no_other_folder_of_the_project_is_taken(self):
        for name in ("specs", ".", "src/.engineering-loop", ".engineering-loop/deep"):
            code, out = self.link(os.path.join(self.repo, name))
            self.assertEqual(code, 2, out)
            self.assertIn("outside", out)

    def test_a_github_repository_for_the_records_stays_beside_the_project(self):
        self.assertEqual(onboard.project(self.repo, remote="github")["specs"], self.repo + "-specs")
        self.assertEqual(onboard.project(self.repo, full=False)["specs"], self.own)

    def test_the_line_is_written_once_and_after_a_last_line_without_its_end(self):
        write(self.repo, ".git/info/exclude", "mine")
        self.assertTrue(records_setup.keep_out(self.repo))
        self.assertIsNone(records_setup.keep_out(self.repo))
        with open(records_setup.exclude_file(self.repo), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "mine\n/.engineering-loop/\n")

    def test_a_reservation_writes_a_lost_line_again(self):
        self.assertEqual(self.onboard(*SHORT)[0], 0)
        write(self.repo, ".git/info/exclude", "")
        for words in (("split", "add", "--single"), ("add", "--name", "slug-words", "--split", "single")):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(loop_features.main([*words, "--repo", self.repo], light=True), 0)
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=all"), "")


class Copies(Placed):
    """What a clean copy lacks is counted without the records."""

    def test_the_records_are_not_among_the_ignored_files_a_copy_lacks(self):
        write(self.repo, ".gitignore", "__pycache__/\nlocal.json\n")
        write(self.repo, "local.json", "{}\n")
        self.assertEqual(self.link(self.own)[0], 0)
        self.assertEqual(lean_facts_origin.ignored(self.repo), ["local.json"])


class Spelled(Placed):
    """The light setup from the card to the first step, the project's path spelled in every way a shell or git does."""

    def ways(self):
        """Return the spellings of the project's path; on Windows with either slash and in other letter cases."""
        if os.name != "nt":
            return [self.repo, self.repo + "/", self.repo + "/tests/..", self.repo + "//"]
        return [self.repo, self.repo.replace("\\", "/"), self.repo[0].lower() + self.repo[1:], self.repo.upper(),
                self.repo.lower().replace("\\", "/")]

    def step(self, repo, *words):
        """Return (exit code, output) of the run's own line for a project spelled so, from the folder spelled so."""
        code, out, err = run_script("lean_step.py", *(words or ("next", "slug-words")), "--repo", repo, env=self.env,
                                    cwd=repo)
        return code, out + err

    def denied(self, repo, line):
        """Return the hook's answer to a command in the folder spelled so."""
        event = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": repo, "session_id": "s-1",
                 "tool_input": {"command": line}}
        return run_script("loop_gate.py", "hook", env=self.env, cwd=repo, stdin=json.dumps(event))[1]

    def walk(self, first, then):
        """Set the project up by one spelling and go on by another."""
        code, out = self.step(first)
        self.assertEqual(code, 1, out)
        self.assertIn("`.engineering-loop/` in this project, never in your commits", out)
        code, out, err = run_script("onboard.py", *SHORT, "--repo", first, env=self.env, cwd=first)
        self.assertEqual(code, 0, out + err)
        for repo in (first, then, first):
            code, out = self.step(repo)
            self.assertEqual(code, 0, out)
            self.assertIn("/.engineering-loop/", out)
            self.assertIn("points.md", out)
            for word in ("Not set up", "lay elsewhere", "moved or copied", "same notes as", "changed since"):
                self.assertNotIn(word, out)
            self.assertIn("slug-words", self.step(repo, "status")[1])
            self.assertIn('"deny"', self.denied(repo, "rm -rf .engineering-loop"))
            self.assertNotIn('"deny"', self.denied(repo, "git status"))
        saved = loop_paths.load()["projects"]
        self.assertEqual([entry["root"] for entry in saved.values()], [self.repo])
        self.assertTrue(place.held_here(loop_paths, then))
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=all"), "")

    def test_from_the_card_to_the_first_step(self):
        for index in range(len(self.ways())):
            with self.subTest(way=index):
                case = Spelled("walk")
                try:
                    case.setUp()
                    ways = case.ways()
                    case.walk(ways[index], ways[(index + 1) % len(ways)])
                finally:
                    case.doCleanups()


class Taken(Placed):
    """Where the folder inside cannot be: the sibling folder, and why."""

    def beside(self, why):
        """Assert the sibling folder is offered, for this reason."""
        plan = onboard.project(self.repo, full=False)
        self.assertEqual((plan["specs"], plan["why"]), (self.repo + "-specs", why))
        code, out = self.onboard("status")
        self.assertEqual(code, 1, out)
        self.assertIn(self.repo + "-specs", out)

    def test_a_file_of_that_name(self):
        write(self.repo, place.FOLDER, "theirs\n")
        self.beside("taken")

    def test_a_foreign_folder_of_that_name(self):
        write(self.repo, f"{place.FOLDER}/notes.txt", "theirs\n")
        self.beside("taken")

    def test_a_foreign_repository_of_that_name(self):
        write(self.repo, f"{place.FOLDER}/notes.txt", "theirs\n")
        self.git("init", "-q", repo=self.own)
        self.beside("taken")

    def test_a_folder_the_project_tracks(self):
        write(self.repo, f"{place.FOLDER}/tool/.production-key", "github.com/acme/tool\n")
        self.commit("a folder of that name")
        self.git("init", "-q", repo=self.own)
        self.beside("taken")

    @unittest.skipUnless(can_symlink(), "no symbolic links here")
    def test_a_link_of_that_name(self):
        os.symlink(self.side, self.own)
        self.beside("taken")

    def test_the_home_folder_itself_and_a_loop_home_in_the_project(self):
        with mock.patch.dict(os.environ, {"HOME": self.repo, "USERPROFILE": self.repo}):
            self.assertEqual(onboard.project(self.repo, full=False)["why"], "home")
        for home in (self.own, os.path.join(self.own, "deep")):
            with mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": home}):
                self.assertEqual(onboard.project(self.repo, full=False)["why"], "home")


class Clones(Placed):
    """The folder belongs to the clone, not to the origin."""

    def setUp(self):
        super().setUp()
        self.git("remote", "add", "origin", ORIGIN)
        self.assertEqual(self.link(self.own)[0], 0)

    def test_a_second_clone_has_no_setup_and_is_offered_its_own_folder(self):
        other = self.clone()
        self.assertFalse(loop_paths.configured(other))
        with self.assertRaises(loop_paths.NoSpecs):
            loop_paths.locate(other)
        self.assertEqual(onboard.project(other, full=False)["specs"], os.path.join(other, place.FOLDER))

    def test_two_clones_keep_two_folders(self):
        other = self.clone()
        self.assertEqual(self.link(os.path.join(other, place.FOLDER), repo=other)[0], 0)
        self.assertEqual(loop_paths.locate(self.repo)["specs"], self.own)
        self.assertEqual(loop_paths.locate(other)["specs"], os.path.join(other, place.FOLDER))

    def test_a_second_clone_is_refused_the_first_ones_folder(self):
        other = self.clone()
        code, out = self.link(self.own, repo=other)
        self.assertEqual(code, 2, out)
        self.assertIn("another clone", out)

    def test_a_project_is_found_however_its_path_is_spelled(self):
        for spelled in (self.repo + os.sep, os.path.join(self.repo, "tests", ".."), self.repo.replace("\\", "/")):
            self.assertEqual(place.standing(loop_paths.load()["projects"], place.main_root(spelled))[0], place.OURS)
            self.assertTrue(place.held_here(loop_paths, spelled))

    def test_a_linked_worktree_uses_its_main_checkouts_folder(self):
        tree = self.worktree()
        self.assertEqual(loop_paths.locate(tree)["specs"], self.own)
        self.assertTrue(loop_paths.configured(tree))
        self.assertEqual(onboard.project(tree, full=False)["specs"], self.own)
        write(tree, f"{place.FOLDER}/x", "x\n")
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=all", repo=tree), "")

    def test_a_worktree_without_an_origin_finds_it_too(self):
        self.git("remote", "remove", "origin")
        self.assertEqual(self.link(self.own)[0], 0)
        self.assertEqual(loop_paths.locate(self.worktree())["specs"], self.own)

    def test_a_setup_from_a_worktree_goes_to_the_main_checkout(self):
        tree = self.worktree()
        self.assertEqual(self.link(os.path.join(self.side, "elsewhere"))[0], 0)
        self.assertEqual(self.link(self.own, repo=tree)[0], 0)
        self.assertEqual(loop_paths.locate(self.repo)["specs"], self.own)

    def test_a_folder_outside_serves_every_clone_until_one_has_its_own(self):
        outside, other = os.path.join(self.side, "tool-specs"), self.clone()
        self.assertEqual(self.link(outside)[0], 0)
        self.assertEqual(loop_paths.locate(self.repo)["specs"], outside)
        self.assertEqual(loop_paths.locate(other)["specs"], outside)
        self.assertEqual(self.link(os.path.join(other, place.FOLDER), repo=other)[0], 0)
        self.assertEqual(loop_paths.locate(self.repo)["specs"], outside)
        self.assertEqual(loop_paths.locate(other)["specs"], os.path.join(other, place.FOLDER))

    def test_the_gate_knows_the_project_by_the_folder_its_git_lies_in(self):
        self.assertTrue(gate_trust.saved_link(self.repo))
        with open(os.path.join(self.home, "repos.json"), "w", encoding="utf-8") as handle:
            json.dump({"projects": {}}, handle)
        self.assertFalse(gate_trust.saved_link(self.repo))
        with mock.patch.dict(os.environ, {"ENGINEERING_LOOP_SPECS": self.own}):
            self.assertTrue(gate_trust.saved_link(self.repo))


if __name__ == "__main__":
    unittest.main()
