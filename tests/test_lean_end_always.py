"""The end of a small run when GitHub cannot be asked, the push is refused or a finding stays open: the checked
result comes first and whole, then one sentence on the pull request."""
import os
import subprocess
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS, write
from lean_end_case import LeanCase
from lean_walk import CODE, ROW, commands, next_line
from test_lean_walk import OVER, Walking

sys.path.insert(0, SCRIPTS)
import lean_end_git  # noqa: E402
from lean_end_facts import fill  # noqa: E402
import lean_next  # noqa: E402
import lean_ship  # noqa: E402

POINT = "P1 slugify joins the words with a hyphen: done, shown by"
FINDING = "an empty text is not handled"


class Ends(Walking):
    """Walks to the pull request's time."""

    def pushed_step(self):
        """Take a run to the step that asks for the push."""
        out = self.follow(self.to_end())
        self.assertIn("git push -u origin loop/slug", out)
        return out

    def gh_says(self, code, words):
        write(self.env["ENGINEERING_LOOP_HOME"], "gh-says", f"{code} {words}\n")

    def whole(self, out, *sentences):
        """Assert the last step gives the checked result first, then these words, and nothing says it was not
        checked."""
        self.assertIn(OVER, out)
        self.assertNotIn("Could not check", out)
        self.assertNotIn("..\n", out)
        at = out.index(POINT)
        for words in sentences:
            self.assertIn(words, out)
            self.assertGreater(out.index(words), at, "the result comes first")
        self.assertIn("loop/slug", out)

    def ends_with(self, code, words, why):
        out = self.pushed_step()
        self.gh_says(code, words)
        out = self.follow(out)
        self.whole(out, "pushed to origin", f"No pull request was opened, because {why}", "gh pr create --head loop/slug")
        return out


class GitHub(Ends):
    """gh cannot be asked."""

    def test_gh_not_signed_in(self):
        self.ends_with(4, "To get started with GitHub CLI, please run:  gh auth login", "gh is not signed in")

    def test_origin_on_a_host_gh_does_not_know_or_a_local_path(self):
        self.ends_with(1, "none of the git remotes configured for this repository point to a known GitHub host.",
                       "gh knows no GitHub host among this project's remotes")

    def test_gh_answers_with_an_error_and_is_asked_again_later(self):
        out = self.ends_with(1, "HTTP 502: Bad Gateway", "gh answered with an error (HTTP 502: Bad Gateway)")
        os.remove(os.path.join(self.env["ENGINEERING_LOOP_HOME"], "gh-says"))
        self.assertIn("gh pr create", self.step(self.first()), out)

    def test_checks_that_cannot_be_read_leave_the_pull_request_said(self):
        out = self.follow(self.pushed_step())
        os.makedirs(os.path.join(self.repo, ".github"))
        write(self.env["ENGINEERING_LOOP_HOME"], "checks", "not a list")
        out = self.follow(out)
        self.whole(out, "https://github.com/acme/tool/pull/7", "Its checks could not be read, because gh's answer")

    def test_the_line_that_opens_the_pull_request_does_not_go_through(self):
        out = self.follow(self.pushed_step())
        self.assertIn("gh pr create", out)
        out = self.step(next_line(out) + " --refused")
        self.whole(out, "pushed to origin", "No pull request was opened, because the line to open it did not go")


class Git(Ends):
    """origin refuses."""

    def test_the_push_is_refused(self):
        out = self.pushed_step()
        bare = self.git("remote", "get-url", "origin").strip()
        hook = os.path.join(bare, "hooks", "pre-receive")
        write(bare, "hooks/pre-receive", "#!/bin/sh\nexit 1\n")
        os.chmod(hook, 0o700)  # only this user runs it
        self.assertIn("--refused", out)
        self.shell(commands(out)[0], code=1)
        out = self.step(next_line(out) + " --refused")
        self.whole(out, "not pushed", "No pull request was opened, because the push did not go through",
                   "git push -u origin loop/slug")

class NoOrigin(Ends):
    """A project whose only remote has another name."""

    remote = False

    def test_there_is_no_origin(self):
        self.git("remote", "add", "elsewhere", "https://example.com/acme/tool.git")
        out = self.follow(self.to_end())
        self.whole(out, "no remote named origin", "there is no pull request")


class Finding(Ends):
    """A finding still open after the second look."""

    def test_it_stands_at_the_end_when_gh_cannot_be_asked_and_the_stop_hook_holds_to_it(self):
        out = self.follow(self.open_finding())
        self.gh_says(4, "gh auth login")
        out = self.follow(out)
        self.whole(out, "pushed to origin", "No pull request was opened: a second reader's finding is still open")
        self.assertIn(FINDING, out)
        held = self.says("All is fine.")
        self.assertIn("second reader", held)
        self.assertIn("accept-row", held, "the program's own words are handed over")

    def open_finding(self):
        out = self.reader_step()
        self.reply(out, ROW)
        out = self.step(next_line(out))
        self.build(out, code=CODE + "# handled\n")
        out = self.step(next_line(out))
        self.reply(out, "STILL | 1\nEND\n")
        return self.step(next_line(out))

    def test_it_stands_before_the_commit_at_the_end_and_says_how_to_accept_it(self):
        out = self.open_finding()
        self.assertIn(FINDING, out, "said before the commit")
        self.assertIn("still open", out)
        out = self.finish(out)
        self.whole(out, "pushed to origin", "No pull request was opened: a second reader's finding is still open",
                   "lean_record.py", "accept-row", "--row ")
        self.assertIn(FINDING, out)
        self.assertIn("second reader", self.says("P1 is done."))


class NoGh(LeanCase):
    """gh is not on the computer, or does not answer."""

    def end(self, error):
        self.origin()
        self.change()
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "work")
        self.git("push", "-q", "origin", "loop/since-date")
        real = lean_end_git.loop_run_ended.run_ended

        def run(argv, **options):
            if os.path.basename(argv[0]).startswith("gh"):
                raise error
            return real(argv, **options)

        with mock.patch.object(lean_end_git.loop_run_ended, "run_ended", run), \
                mock.patch.object(lean_end_git, "process", self.real_process):
            return lean_ship.ship(self.ctx)

    def setUp(self):
        self.real_process = lean_end_git.process
        super().setUp()

    def test_gh_is_not_installed(self):
        said, following = self.end(FileNotFoundError("gh"))
        self.assertEqual(following, "")
        self.assertIn("No pull request was opened, because gh is not installed", said)
        self.assertIn("pushed to origin", said)

    def test_could_not_check_is_said_once_after_the_checked_result(self):
        with mock.patch.object(lean_ship, "ship", side_effect=lean_ship.CannotShip(fill("no_facts"))):
            code, said = lean_next.ship(self.ctx)
        self.assertEqual((code, said.count("Could not check")), (2, 1), said)
        self.assertNotIn("..", said)
        self.assertLess(said.index("Each point of the request:"), said.index("Could not check"))

    def test_gh_does_not_answer(self):
        said, _ = self.end(subprocess.TimeoutExpired("gh", 60))
        self.assertIn("because gh did not answer within 60 s", said)


if __name__ == "__main__":
    unittest.main()
