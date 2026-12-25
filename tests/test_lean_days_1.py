"""Ordinary days of a lean run, area 1, the state of the repository: days that hold.

The days and what was expected of each were written before the first walk (30 days); walked again at 736f5a4.
26 of the 30 held then. Asserted here: 6, 7, 8, 10, 14, 15, 16, 17, 20, 24, 25, 29 and 30. Not asserted here,
although they held: 1-5, 9, 11-13, 19, 21 and 26-28.
Did not hold, and are asserted since each was repaired: 18 (a step's words after a formatter hook), 22 and 23 (a
repository with a submodule) and 24 (a `$` in single quotes).
"""
import os
import shutil
import subprocess
import unittest

from helpers import write
from lean_walk import CODE, TEST, LeanWalk, commands, named, next_line

OVER = "The run is over."
MADE = "The commit was made"
NO_NT = unittest.skipIf(os.name == "nt", "needs file modes or paths past 260 characters")


class Day(LeanWalk):
    """One day: a repository in some state, then a small task from the first line to the end."""

    def to_commit(self, folder=None, build=None):
        """Walk to the step that orders the commit."""
        out = self.step(self.first(), folder=folder)
        self.points(out)
        out = self.step(next_line(out), folder=folder)
        (build or self.default_build)(out, folder)
        out = self.step(next_line(out), folder=folder)
        return out if "Left out, because" in out else self.read_step(out, folder=folder)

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
        os.chmod(os.path.join(self.repo, ".git", "hooks", "pre-commit"), 0o700)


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
            os.chmod(os.path.join(self.repo, "run.sh"), 0o700)
            said = "P1: no test: by reading\nAlso: run.sh\n"
            self.put(named(out, "shown.md"), said)

        self.assertIn("not shown", self.day(build=build))
        self.assertTrue(self.git("ls-tree", "origin/loop/slug", "run.sh").startswith("100755 "))

    @NO_NT
    def test_days_15_24_25_a_picture_names_in_other_scripts_and_a_very_long_path(self):
        picture = b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 40
        long = "/".join(f"a_rather_long_folder_name_for_a_package_{n}" for n in range(7)) + "/module.py"
        names = ("docs/my résumé notes.txt", "données/über $x 'q'.py", "app/routes/$postId.tsx", "データ/メモ.md",
                 long)

        def build(out, folder):
            self.build(out, shown=f"P1: tests/test_slug.py::test_words\nAlso: logo.png, {', '.join(names)}\n")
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

    def test_day_20_a_hook_that_rewrites_and_refuses_once(self):
        self.hook_file("grep -q formatted slug.py && exit 0\necho '# formatted' >> slug.py\nexit 1\n")
        out = self.to_commit()
        (line,) = commands(out)
        self.shell(line, code=1)
        again = self.step(next_line(out))
        self.assertNotIn(MADE, again)
        self.assertIn(OVER, self.finish(again))
        self.assertIn(b"# formatted", self.blob("slug.py"))
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_day_18_a_hook_that_formats_after_the_commit_took_the_files(self):
        self.hook_file("grep -q formatted slug.py || echo '# formatted' >> slug.py\n")
        out = self.to_commit()
        self.assertNotIn(MADE, out)
        (line,) = commands(out)
        self.shell(line)
        out = self.read_step(self.step(next_line(out)))  # the hook changed the code after the look
        self.assertIn(MADE, out)
        self.assertIn("slug.py", out)
        self.assertNotIn("The change is checked and not committed yet.", out)
        self.assertEqual(self.step(next_line(out)), out)  # said the same while the line is not run
        self.assertIn(OVER, self.finish(out))
        self.assertIn(b"# formatted", self.blob("slug.py"))
        self.assertEqual(self.git("status", "--porcelain"), "")

    def submodule(self):
        """Give the project a submodule lib/ that an old test imports, committed and pushed."""
        other = self.repo + "-lib"
        os.makedirs(other)
        self.addCleanup(shutil.rmtree, other, True)
        self.git("init", "-q", "-b", "main", repo=other)
        write(other, "__init__.py", "")
        write(other, "kit.py", "SEP = '-'\n")
        self.git("add", "-A", repo=other)
        self.git("commit", "-q", "-m", "kit", repo=other)
        self.git("-c", "protocol.file.allow=always", "submodule", "add", "-q", other, "lib")
        write(self.repo, "tests/test_kit.py", "import unittest\n\nfrom lib import kit\n\n\nclass Kit(unittest.TestCase):\n"
              "    def test_sep(self):\n        self.assertEqual(kit.SEP, '-')\n")
        self.commit("a submodule")
        self.git("push", "-q", "origin", "main")

    def test_day_22_a_submodule_the_task_does_not_touch(self):
        self.submodule()
        last = self.day()
        self.assertIn("every one that passed before still passes", last)
        self.assertIn("Tested with the submodules as they are on this computer", last)
        self.assertNotIn("Already failing", last)
        self.assertEqual(self.pushed(), {"slug.py", "tests/test_slug.py"})

    def test_day_23_a_submodule_the_person_has_moved_on(self):
        self.submodule()
        lib = os.path.join(self.repo, "lib")
        write(lib, "more.py", "X = 1\n")
        self.git("add", "-A", repo=lib)
        self.git("commit", "-q", "-m", "more", repo=lib)
        last = self.day()
        self.assertIn("nobody named", last)
        self.assertIn("lib", last)
        self.assertEqual(self.pushed(), {"slug.py", "tests/test_slug.py"})
        self.assertEqual(self.git("status", "--porcelain").split(), ["M", "lib"])

    def test_a_builder_that_writes_inside_a_submodule_stops_the_run(self):
        self.submodule()

        def build(out, folder):
            self.build(out)
            write(self.repo, "lib/kit.py", "SEP = '-'\nMORE = 1\n")

        out = self.step(self.first())
        self.points(out)
        out = self.step(next_line(out))
        build(out, None)
        said = self.step(next_line(out), code=1)
        self.assertIn("inside the submodule lib", said)
        write(self.repo, "lib/kit.py", "SEP = '-'\n")
        self.assertIn(OVER, self.finish(self.step(next_line(said))))

    def test_a_submodule_that_was_never_checked_out_is_said_before_anything_starts(self):
        self.submodule()
        self.git("submodule", "deinit", "-q", "-f", "lib")
        out = self.step(self.first(), code=1)
        self.assertIn("lib has none", out)
        self.assertIn("git submodule update --init", out)


def load_tests(loader, tests, pattern):
    """Run this module's days, not the fixtures they stand on."""
    return loader.loadTestsFromTestCase(Days)


if __name__ == "__main__":
    unittest.main()
