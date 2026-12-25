"""Two ordinary days: a second run beside an unfinished one, and a person who says what the run must not do."""
import os
import shlex
import sys
import unittest

from helpers import SCRIPTS, write
from lean_walk import REQUEST, LeanWalk, commands, named, next_line

sys.path.insert(0, SCRIPTS)
import lean_end_title  # noqa: E402
import lean_limits  # noqa: E402
import lean_points  # noqa: E402

OVER = "The run is over."
POINTS = ("Request:\n{request}\nP1: slugify joins the words with a hyphen\nFiles: slug.py, tests/test_slug.py\n"
          "Touches: none\nLimits: {limits}\nAssumed: none\n")


class Beside(LeanWalk):
    """A second run started in the folder of an unfinished one."""

    def half_built(self):
        out = self.step(self.first())
        self.points(out)
        out = self.step(next_line(out))
        self.build(out)
        return next_line(out)

    def branch(self, repo=None):
        return self.git("rev-parse", "--abbrev-ref", "HEAD", repo=repo)

    def test_the_second_run_stops_before_it_takes_the_first_ones_files(self):
        go_on = self.half_built()
        out = self.step(self.first(name="other"), code=1)
        self.assertIn("Run slug is not finished and its files are not committed", out)
        self.assertEqual((self.branch(), next_line(out)), ("loop/slug", go_on))
        self.assertEqual(self.git("branch", "--list", "loop/other"), "")
        line = next(row for row in out.splitlines() if "git worktree add" in row)
        line = line[line.index("git worktree add"):]
        folder = shlex.split(line)[4]
        self.addCleanup(self.git, "worktree", "remove", "--force", folder)
        opened = self.step(line)
        self.assertIn("Run open on loop/other", opened)
        self.assertEqual((self.branch(), self.branch(folder)), ("loop/slug", "loop/other"))
        self.assertFalse(os.path.exists(os.path.join(folder, "tests", "test_slug.py")))

    def test_a_run_resumed_by_name_from_the_unfinished_one_stops_too(self):
        self.step(self.first(name="other"))
        go_on = self.half_built()
        out = self.step(self.first(name="other"), code=1)
        self.assertIn("Run slug is not finished", out)
        self.assertEqual((self.branch(), next_line(out)), ("loop/slug", go_on))

    def test_the_unfinished_run_itself_goes_on(self):
        go_on = self.half_built()
        self.assertIn("not committed yet", self.read_step(self.step(go_on)))

    def test_a_finished_run_stops_nothing(self):
        self.small_task()
        write(self.repo, "notes.txt", "mine\n")
        self.assertIn("Run open on loop/other", self.step(self.first(name="other")))

    def test_an_opened_run_with_nothing_changed_stops_nothing_and_a_file_from_before_it_does_not_count(self):
        write(self.repo, "todo.txt", "mine, from before\n")
        self.step(self.first())
        self.assertIn("Run open on loop/other", self.step(self.first(name="other")))


class Taken(Beside):
    """A branch of the run's name that is there already."""

    def theirs(self, name="loop/slug", push=False):
        """Make a commit of somebody else's on a branch of that name, and go back to main."""
        self.git("checkout", "-q", "-b", name)
        write(self.repo, "rate.py", "RATE = 2\n")
        self.commit("wip: my own rate experiment")
        if push:
            self.git("push", "-q", "origin", name)
        self.git("checkout", "-q", "main")
        if push:
            self.git("branch", "-q", "-D", name)

    def test_a_branch_with_somebodys_commits_is_not_taken(self):
        self.theirs()
        out = self.step(self.first(), code=1)
        self.assertIn("Branch loop/slug is there already, with 1 commit that is not on origin/main", out)
        self.assertIn("wip: my own rate experiment", out)
        self.assertEqual((self.branch(), self.record_of("slug")), ("main", False))

    def test_one_that_is_only_on_the_remote_is_not_taken_either(self):
        self.theirs(push=True)
        self.assertIn("is there already", self.step(self.first(), code=1))
        self.assertEqual(self.git("branch", "--list", "loop/slug"), "")

    def test_one_without_commits_of_its_own_is_cut_anew(self):
        self.git("branch", "loop/slug")
        write(self.repo, "news.py", "NEWS = 1\n")
        self.commit("main went on")
        self.git("push", "-q", "origin", "main")
        self.assertIn("Run open on loop/slug, cut from", self.step(self.first()))
        self.assertEqual(self.git("rev-parse", "HEAD"), self.git("rev-parse", "origin/main"))

    def test_a_finished_run_called_again_from_main_is_said_to_be_over(self):
        self.small_task()
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--squash", "loop/slug")  # as a pull request is often merged
        self.git("commit", "-q", "-m", "squashed")
        self.git("push", "-q", "origin", "main")
        out = self.step(self.first())
        self.assertIn("Run slug is over", out)
        self.assertIn("https://github.com/acme/tool/pull/7", out)
        self.assertNotIn("is there already", out)
        self.assertEqual((self.branch(), next_line(out).split(":")[0]), ("main", "nothing"))

    def test_a_wish_from_main_gets_the_answer_it_gets_on_the_runs_own_branch(self):
        self.small_task()
        here = self.shell(self.first("--wish"), code=1)
        self.git("checkout", "-q", "main")
        there = self.shell(self.first("--wish"), code=1)
        self.assertEqual(there, here)

    def test_a_branch_that_only_ends_in_the_name_is_somebody_elses_business(self):
        self.theirs("me/loop/slug", push=True)
        self.assertIn("Run open on loop/slug", self.step(self.first()))

    def record_of(self, name):
        return any(name in folders for _, folders, _ in os.walk(self.project))


class CutFrom(LeanWalk):
    """The opening says where the branch is cut from, and what the person has that is not in it."""

    def test_from_the_default_branch_and_nothing_more(self):
        out = self.step(self.first())
        self.assertIn("Run open on loop/slug, cut from origin/main.", out)
        self.assertNotIn("not in it", out)

    def test_the_persons_commits_on_another_branch_are_said(self):
        self.git("checkout", "-q", "-b", "feature/x")
        for number in (1, 2):
            write(self.repo, f"f{number}.py", "F = 1\n")
            self.commit(f"feature {number}")
        out = self.step(self.first())
        self.assertIn("Your 2 commits on feature/x are not in it.", out)
        self.assertIn("ask the person", out)
        self.assertIn("bring that work into origin's main first (merge it, push it), or the run goes on without it", out)
        self.assertNotIn("name it as the base", out)  # `next` has no option for a base
        self.assertIn(self.step(self.first()), out)  # the same call twice says the same step

    def test_at_a_commit_and_no_branch(self):
        write(self.repo, "f.py", "F = 1\n")
        self.commit("ahead")
        self.git("checkout", "-q", "--detach")
        self.assertIn("Your 1 commit on the commit you stood on is not in it.", self.step(self.first()))


class Unfinished(LeanWalk):
    """A merge, rebase or cherry-pick that is not finished is said first, at every step."""

    def conflict(self):
        """Leave a conflict in slug.py on the branch the repo is on."""
        here = self.git("rev-parse", "--abbrev-ref", "HEAD")
        self.git("checkout", "-q", "-b", "other-work")
        write(self.repo, "slug.py", "def slugify(text):\n    return 'theirs'\n")
        self.git("commit", "-q", "-am", "theirs")
        self.git("checkout", "-q", here)
        write(self.repo, "slug.py", "def slugify(text):\n    return 'mine'\n")
        self.git("commit", "-q", "-am", "mine")
        with self.assertRaises(Exception):
            self.git("merge", "other-work")

    def test_the_opening_stops_before_anything_is_made(self):
        self.conflict()
        out = self.step(self.first(), code=1)
        self.assertIn("A merge is not finished in this project, with 1 file in conflict: slug.py.", out)
        self.assertEqual(self.git("branch", "--list", "loop/slug"), "")

    def test_status_says_it_too_in_one_line(self):
        self.step(self.first())
        self.git("add", "-A")
        self.conflict()
        out = self.shell(self.first().replace(" next slug", " status"))
        self.assertIn("A merge is not finished in this project, with 1 file in conflict: slug.py.", out)
        self.assertIn("Run slug on loop/slug: step points", out)

    def test_a_later_step_says_it_first_and_calls_nothing_broken(self):
        out = self.step(self.first())
        self.points(out)
        out = self.step(next_line(out))
        self.build(out)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "work")
        self.conflict()
        again = self.step(next_line(out), code=1)
        self.assertIn("A merge is not finished", again)
        self.assertNotIn("old test", again)
        self.git("merge", "--abort")
        self.assertIn("DO:", self.step(next_line(again)))


class NoRemote(LeanWalk):
    """Without a remote there is nothing to push: the work only has to be in the default branch."""

    remote = False

    def test_commits_on_another_branch_need_only_the_merge(self):
        self.git("checkout", "-q", "-b", "feature/x")
        write(self.repo, "f.py", "F = 1\n")
        self.commit("feature")
        out = self.step(self.first())
        self.assertIn("Your 1 commit on feature/x is not in it.", out)
        self.assertIn("they merge that work into main first, or the run goes on without it", out)
        self.assertNotIn("push it", out)


class Words(unittest.TestCase):
    """What a request forbids, and what only speaks of commits in the product."""

    def test_the_plain_forms_are_limits(self):
        for text, limit in (("Don't commit anything.", "no commit"), ("Do not commit, I want to look.", "no commit"),
                            ("Fix it without committing.", "no commit"), ("No commits please", "no commit"),
                            ("Leave the changes uncommitted.", "no commit"), ("Please don’t push.", "no push"),
                            ("Commit it but do not push to origin.", "no push"),
                            ("Do not open a pull request.", "no pull request"), ("No PR for now.", "no pull request"),
                            ("Change it, without creating a PR.", "no pull request"),
                            ("- don't raise a merge request yet", "no pull request")):
            self.assertEqual(lean_limits.said(text), lean_limits.expand([limit]), text)

    def test_words_about_the_product_are_no_limit(self):
        for text in ("Show the commit's author.", "The tool must not push when the queue is empty.",
                     "Do not push the item onto a full stack.", "Don't commit the API key to the file.",
                     "Users don't commit often, so save drafts.", "Do not open a pull request if the diff is empty.",
                     "Make the bot open no pull request for docs.", "Print `do not commit` in the header.",
                     'Rename the label "No PR" to "Draft".', "```\ngit commit # don't push\n```\nFix the parser.",
                     "Don't use a transaction without committing it first."):
            self.assertEqual(lean_limits.said(text), [], text)

    def test_a_sentence_that_is_only_a_limit_is_no_point_of_the_request(self):
        request = REQUEST + " Don't commit anything. Please do not open a pull request."
        points = [{"id": "P1", "text": "slugify joins the words with a hyphen"}]
        self.assertEqual(lean_points.missing(request, points), [])
        self.assertEqual(len(lean_points.missing(request + " Refuse an empty text.", points)), 1)
        said = "Please open no pull request. You may push now. Add a slug."  # a limit alone is never a title
        self.assertEqual(list(lean_end_title.sentences(said, [])), ["Add a slug."])

    def test_the_line_is_read_and_a_file_without_it_still_is(self):
        read = lean_points.parse_points(POINTS.format(request=REQUEST, limits="no push"))
        self.assertEqual((read["limits"], read["touches"]), (["no push", "no pull request"], []))
        old = POINTS.format(request=REQUEST, limits="none").replace("Limits: none\n", "")
        self.assertEqual(lean_points.parse_points(old)["limits"], [])
        for text in (POINTS.format(request=REQUEST, limits="later"),
                     POINTS.format(request=REQUEST, limits="none").replace(
                         "Files:", "P2: Don't commit anything.\nFiles:")):
            with self.assertRaises(lean_points.Wrong):
                lean_points.parse_points(text)


class Limited(LeanWalk):
    """Whole walks: the run stops where the person said."""

    def walk(self, request, limits):
        out = self.step(self.first())
        self.put(named(out, "points.md"), POINTS.format(request=request, limits=limits))
        out = self.step(next_line(out))
        self.build(out)
        out = self.step(next_line(out))
        for _ in range(8):
            if OVER in out:
                return out
            self.assertFalse([line for line in commands(out) if self.forbidden(line, limits)], out)
            out = self.follow(out)
        self.fail(out)

    def forbidden(self, line, limit):
        kinds = {"git commit": "no commit", "git push": "no push", "gh pr ": "no pull request"}
        return any(word in line and kind in lean_limits.expand([limit]) for word, kind in kinds.items())

    def commits(self):
        return int(self.git("rev-list", "--count", "origin/main..HEAD"))

    def pushed(self):
        return self.git("ls-remote", "origin", "refs/heads/loop/slug")

    def pull(self):
        return os.path.exists(os.path.join(self.env["ENGINEERING_LOOP_HOME"],
                                           f"pr-{os.path.basename(self.repo)}.json"))

    def test_no_commit_leaves_the_files_in_the_folder_and_says_how_to_go_on(self):
        out = self.walk(REQUEST + " Don't commit anything.", "no commit")
        self.assertIn("Not committed, as you asked: the files are in your folder", out)
        self.assertIn("git commit -s -m", out)
        self.assertEqual((self.commits(), self.pushed(), self.pull()), (0, "", False))
        self.assertIn("slug.py", self.git("status", "--porcelain"))

    def test_no_push_commits_and_stops(self):
        out = self.walk(REQUEST + " Do not push.", "no push")
        self.assertIn("Not pushed, as you asked", out)
        self.assertEqual((self.commits(), self.pushed(), self.pull()), (1, "", False))

    def test_no_pull_request_pushes_and_stops(self):
        out = self.walk(REQUEST + " Do not open a pull request.", "no pull request")
        self.assertIn("No pull request, as you asked", out)
        self.assertTrue(self.pushed())
        self.assertFalse(self.pull())

    def test_a_limit_the_request_plainly_says_stands_whatever_the_line_says(self):
        out = self.step(self.first())
        self.put(named(out, "points.md"), POINTS.format(request=REQUEST + " Don't commit anything.", limits="none"))
        self.assertIn("DO:", self.step(next_line(out)))
        self.assertEqual(self.record()["points"]["limits"], ["no commit", "no push", "no pull request"])

    def test_unsure_words_come_back_once_and_then_the_leads_reading_stands(self):
        request = REQUEST + " The export must run without committing."
        form = POINTS.format(request=request, limits="none").replace(
            "Files:", "P2: The export must run without committing\nFiles:")
        out = self.step(self.first())
        self.put(named(out, "points.md"), form)
        back = self.step(next_line(out), code=1)
        self.assertIn("The request says: no commit", back)
        self.step(next_line(back))
        self.assertEqual(self.record()["points"]["limits"], [])


class Left(Limited):
    """What a finished or an earlier run, or the person, leaves in the folder."""

    def ended_uncommitted(self):
        self.walk(REQUEST + " Don't commit anything.", "no commit")

    def test_a_run_ended_by_no_commit_keeps_the_next_one_off_its_files(self):
        self.ended_uncommitted()
        out = self.step(self.first(name="other"), code=1)
        self.assertIn("Run slug ended without a commit and its files are still uncommitted: slug.py", out)
        self.assertIn("git worktree add", out)
        self.assertEqual((self.git("rev-parse", "--abbrev-ref", "HEAD"), self.git("branch", "--list", "loop/other")),
                         ("loop/slug", ""))
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "mine now")
        self.assertIn("Run open on loop/other", self.step(self.first(name="other")))

    def test_status_of_a_finished_run_says_it_is_over(self):
        self.ended_uncommitted()
        out = self.shell(self.first().replace(" next slug", " status"))
        self.assertIn("Run slug is over.", out)
        self.assertNotIn("step end", out)
        self.assertTrue(next_line(out).startswith("nothing"), out)

    def test_commits_on_the_local_default_branch_that_are_not_pushed_are_said(self):
        for number in (1, 2):
            write(self.repo, f"f{number}.py", "F = 1\n")
            self.commit(f"local {number}")
        out = self.step(self.first())
        self.assertIn("Your 2 commits on main are not in it.", out)
        self.assertIn("bring that work into origin's main first (merge it, push it)", out)

    def test_an_edit_in_a_file_origin_changed_too_gets_a_step_and_not_gits_words(self):
        self.git("checkout", "-q", "-b", "elsewhere")
        write(self.repo, "slug.py", "def slugify(text):\n    return text.strip()\n")
        self.git("commit", "-q", "-am", "theirs")
        self.git("push", "-q", "origin", "elsewhere:main")
        self.git("checkout", "-q", "main")
        write(self.repo, "slug.py", "def slugify(text):\n    return text.title()\n")
        out = self.step(self.first(), code=1)
        self.assertIn("slug.py", out)
        self.assertIn("DO: ask the person", out)
        self.assertEqual(self.git("branch", "--list", "loop/slug"), "")
        self.assertIn("title()", self.git("diff"))
        self.git("stash", "-q")
        self.assertIn("Run open on loop/slug", self.step(next_line(out)))


if __name__ == "__main__":
    unittest.main()
