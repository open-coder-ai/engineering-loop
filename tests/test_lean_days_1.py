"""Ordinary days of a lean run, area 1, the state of the repository: the days that hold.

The days and what was expected of each were written before the first walk (30 days). Walked at 080eaae.
Days 1-5, 9, 11-13, 19, 21-23 and 26-28 did not hold or did not say enough, and are not asserted here:
- 1-4: the person's own uncommitted edits (unstaged, staged, partly staged, or inside a file of the task) are
  committed, pushed and put in the pull request. So is an untracked file of theirs (walked besides the list).
- 5, 12, 13: a staged deletion or rename (theirs, or the builder's `git mv` / `git rm`) makes the printed
  `git add` fail ("pathspec did not match"); the same step is printed for ever. A plain `rm` holds.
- 11: started in a subfolder, the printed `git add` names paths from the top and fails the same way.
- 19: a pre-commit hook that refuses: the same commit line is printed for ever, with no word of why.
- 21: a shallow clone cannot be checked ("reference is not a tree").
- 22, 23: a repository with a submodule is refused at the start (said so).
- 26: a branch loop/<name> already there is taken over, and its earlier commit goes into the pull request.
- 9, 27: from a feature branch or a detached HEAD the run starts at the default branch without saying so.
- 28: in a conflicted merge the run stops with git's own words and no next step (the merge is left alone).
"""
import json
import os
import subprocess
import unittest

from helpers import write
from lean_walk import CODE, TEST, LeanWalk, named, next_line

OVER = "The run is over."
NO_NT = unittest.skipIf(os.name == "nt", "needs file modes or paths past 260 characters")


class Day(LeanWalk):
    """One day: a repository in some state, then a small task from the first line to the end."""

    def to_commit(self, folder=None, build=None):
        """Walk to the step that orders the commit."""
        out = self.step(self.first(), folder=folder)
        self.points(out)
        out = self.step(next_line(out), folder=folder)
        (build or self.default_build)(out, folder)
        return self.step(next_line(out), folder=folder)

    def default_build(self, out, folder):
        """Build the task as the walk's builder does."""
        self.build(out, folder=folder)

    def day(self, folder=None, build=None):
        """Walk the whole day; assert it reached a pull request; return the last step."""
        out = self.finish(self.to_commit(folder, build), folder=folder)
        self.assertIn(OVER, out)
        self.assertIn("/pull/7", out)
        return out

    def pushed(self, base="main"):
        """Return the files the pushed branch changes against the pushed default branch."""
        names = self.git("-c", "core.quotepath=off", "diff", "--name-only", "-z", f"origin/{base}",
                         "origin/loop/slug")
        return set(names.split("\0")) - {""}

    def blob(self, path):
        """Return a committed file's bytes."""
        return subprocess.run(["git", "cat-file", "blob", f"loop/slug:{path}"], cwd=self.repo, capture_output=True,
                              check=True).stdout

    def hook_file(self, text):
        """Give the repository a pre-commit hook of the person's."""
        write(self.repo, ".git/hooks/pre-commit", "#!/bin/sh\n" + text)
        os.chmod(os.path.join(self.repo, ".git", "hooks", "pre-commit"), 0o755)


class Days(Day):
    """The days that hold."""

    def default_is(self, name):
        """Rename the default branch, at the remote and in the settings."""
        bare = self.git("remote", "get-url", "origin").strip()
        self.git("branch", "-m", "main", name)
        self.git("push", "-q", "origin", name)
        self.git("symbolic-ref", "HEAD", f"refs/heads/{name}", repo=bare)
        self.git("branch", "-q", "-D", "main", repo=bare)
        self.git("fetch", "-q", "--prune", "origin")
        path = os.path.join(self.project, "engineering-loop.md")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        write(self.project, "engineering-loop.md", text.replace("Default branch: main", f"Default branch: {name}"))

    def test_day_6_the_default_branch_is_master(self):
        self.default_is("master")
        self.day()
        self.assertEqual(self.pushed("master"), {"slug.py", "tests/test_slug.py"})

    def test_day_7_the_default_branch_is_develop(self):
        self.default_is("develop")
        self.day()
        self.assertEqual(self.pushed("develop"), {"slug.py", "tests/test_slug.py"})

    def test_days_8_29_30_unpushed_commits_a_stash_and_a_kept_back_file_are_left_where_they_are(self):
        write(self.repo, "local.cfg", "debug = false\n")
        write(self.repo, "notes.md", "a\n")
        self.commit("files")
        self.git("push", "-q", "origin", "main")
        write(self.repo, "local-only.md", "not pushed\n")
        self.commit("not pushed")
        mine = self.git("rev-parse", "main")
        write(self.repo, "notes.md", "a\nstashed\n")
        self.git("stash", "-q")
        self.git("update-index", "--skip-worktree", "local.cfg")
        write(self.repo, "local.cfg", "debug = true\n")
        self.day()
        self.assertEqual(self.pushed(), {"slug.py", "tests/test_slug.py"})
        self.assertEqual(self.git("rev-parse", "main"), mine)
        self.assertIn("+stashed", self.git("stash", "show", "-p"))
        with open(os.path.join(self.repo, "local.cfg"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "debug = true\n")

    def test_day_10_from_a_linked_worktree(self):
        other = self.repo + "-linked"
        self.git("worktree", "add", "-q", "-b", "scratch", other, "main")
        self.addCleanup(self.git, "worktree", "remove", "--force", other)
        self.day(folder=other)
        self.assertEqual(self.git("rev-parse", "--abbrev-ref", "HEAD").strip(), "main")
        self.assertEqual(self.git("status", "--porcelain"), "")

    @NO_NT
    def test_day_14_only_a_file_mode_changes(self):
        write(self.repo, "run.sh", "#!/bin/sh\necho hi\n")
        self.commit("script")
        self.git("push", "-q", "origin", "main")

        def build(out, folder):
            os.chmod(os.path.join(self.repo, "run.sh"), 0o755)
            self.put(named(out, "shown.md"), "P1: no test: by reading\n")

        self.assertIn("not shown", self.day(build=build))
        self.assertTrue(self.git("ls-tree", "origin/loop/slug", "run.sh").startswith("100755 "))

    @NO_NT
    def test_days_15_24_25_a_picture_names_in_other_scripts_and_a_very_long_path(self):
        picture = b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 40
        long = "/".join(f"a_rather_long_folder_name_for_a_package_{n}" for n in range(7)) + "/module.py"
        names = ("docs/my résumé notes.txt", "données/über $x 'q'.py", "データ/メモ.md", long)

        def build(out, folder):
            self.build(out)
            for name in names:
                write(self.repo, name, "x = 1\n")
            with open(os.path.join(self.repo, "logo.png"), "wb") as handle:
                handle.write(picture)

        self.day(build=build)
        self.assertEqual(self.pushed(), {"slug.py", "tests/test_slug.py", "logo.png", *names})
        self.assertEqual(self.blob("logo.png"), picture)

    def crlf_day(self):
        """Walk a day whose builder writes Windows line ends."""
        def build(out, folder):
            self.build(out)
            for path, text in (("slug.py", CODE), ("tests/test_slug.py", TEST)):
                with open(os.path.join(self.repo, path), "wb") as handle:
                    handle.write(text.replace("\n", "\r\n").encode())

        last = self.day(build=build)
        self.assertIn("every one that passed before still passes", last)
        self.assertEqual(self.pushed(), {"slug.py", "tests/test_slug.py"})

    def test_day_16_windows_line_ends_kept_as_they_are(self):
        self.git("config", "core.autocrlf", "false")
        for name in ("slug.py", "tests/test_old.py"):
            path = os.path.join(self.repo, name)
            with open(path, "rb") as handle:
                data = handle.read().replace(b"\r\n", b"\n")
            with open(path, "wb") as handle:
                handle.write(data.replace(b"\n", b"\r\n"))
        self.commit("windows line ends")
        self.git("push", "-q", "origin", "main")
        self.crlf_day()
        self.assertIn(b"\r\n", self.blob("slug.py"))

    def test_day_17_windows_line_ends_by_attribute(self):
        write(self.repo, ".gitattributes", "*.py text eol=crlf\n")
        self.git("config", "core.autocrlf", "true")
        self.commit("attributes")
        self.git("push", "-q", "origin", "main")
        for name in ("slug.py", "tests/test_old.py"):
            os.remove(os.path.join(self.repo, name))
        self.git("checkout", "-q", "--", ".")
        self.crlf_day()

    def test_day_18_what_a_hook_rewrote_into_the_commit_is_checked_and_said(self):
        self.hook_file("printf 'def slugify(text):\\n    return text\\n' > slug.py\ngit add slug.py\n")
        last = self.day()
        self.assertIn("it does not pass now", last)
        held = os.path.join(self.env["ENGINEERING_LOOP_HOME"], f"pr-{os.path.basename(self.repo)}.json")
        with open(held, encoding="utf-8") as handle:
            self.assertIn("it does not pass now", json.load(handle)["body"])

    def test_day_20_a_hook_that_rewrites_and_refuses_once(self):
        self.hook_file("grep -q formatted slug.py && exit 0\necho '# formatted' >> slug.py\nexit 1\n")
        out = self.to_commit()
        (line,) = [row[4:] for row in out.splitlines() if row.startswith("DO: git add ")]
        self.shell(line, code=1)
        self.assertIn(OVER, self.finish(self.step(next_line(out))))
        self.assertIn(b"# formatted", self.blob("slug.py"))
        self.assertEqual(self.git("status", "--porcelain"), "")


def load_tests(loader, tests, pattern):
    """Run this module's days, not the fixtures they stand on."""
    return loader.loadTestsFromTestCase(Days)


if __name__ == "__main__":
    unittest.main()
