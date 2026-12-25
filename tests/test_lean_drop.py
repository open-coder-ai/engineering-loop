"""`drop`, the list of open runs, and the same words under another name."""
import json
import os
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS, write
from lean_walk import CODE, POINTS, REQUEST, LeanWalk, commands, named, next_line

sys.path.insert(0, SCRIPTS)
import close_witness  # noqa: E402
import lean_kept  # noqa: E402
import lean_runs  # noqa: E402

AT_HEAD = "def slugify(text):\n    return text\n"
OTHER = "Make slugify drop every digit."


class Dropping(LeanWalk):
    """A run, and the person who stops it or asks again."""

    def read(self, name):
        with open(os.path.join(self.repo, name), encoding="utf-8") as handle:
            return handle.read()

    def there(self, name):
        return os.path.exists(os.path.join(self.repo, name))

    def on(self):
        return self.git("rev-parse", "--abbrev-ref", "HEAD").strip()

    def command(self, *words):
        return " ".join([*self.first().split()[:-2], *words])

    def to_build(self, name="slug", request=REQUEST, asks=False):
        out = self.step(self.first(name=name))
        points = POINTS.format(request=request, touches="none")
        if request != REQUEST:
            points = points.replace("slugify joins the words with a hyphen", "slugify drops every digit")
        self.put(named(out, "points.md"), points)
        return self.yes(named(out, "points.md"), next_line(out)) if asks else self.step(next_line(out))

    def patch(self, name="slug", file="dropped.patch"):
        return os.path.join(self.spec(name), ".run", file)

    def test_drop_saves_the_runs_files_puts_them_back_and_goes_where_it_came_from(self):
        write(self.repo, "ideas.txt", "theirs, from before\n")
        self.to_build()
        write(self.repo, "slug.py", CODE)
        write(self.repo, "tests/test_slug.py", "new\n")
        write(self.repo, "todo.txt", "theirs, written meanwhile\n")
        out = self.shell(self.command("drop", "slug"))
        self.assertEqual(self.on(), "main")
        self.assertEqual(self.read("slug.py"), AT_HEAD)
        self.assertFalse(self.there("tests/test_slug.py"))
        self.assertEqual(self.read("ideas.txt"), "theirs, from before\n")
        self.assertEqual(self.read("todo.txt"), "theirs, written meanwhile\n")
        self.assertIn("todo.txt", out)
        self.assertIn(self.patch().replace("\\", "/"), out)
        self.assertIn("loop/slug", self.git("branch", "--list", "loop/slug"))
        self.git("apply", self.patch())
        self.assertEqual(self.read("slug.py"), CODE)
        self.assertEqual(self.read("tests/test_slug.py"), "new\n")

    def built_beside_the_points(self, shown):
        """The points name slug.py alone; the builder writes it and a test, and shown.md when it gets that far."""
        out = self.step(self.first())
        points = POINTS.format(request=REQUEST, touches="none").replace("slug.py, tests/test_slug.py", "slug.py")
        self.put(named(out, "points.md"), points)
        out = self.step(next_line(out))
        write(self.repo, "slug.py", CODE)
        write(self.repo, "tests/test_slug.py", "new\n")
        if shown:
            self.put(named(out, "shown.md"), shown)
        return self.shell(self.command("drop", "slug"))

    def test_a_test_that_shown_md_names_goes_with_the_code_it_tests(self):
        out = self.built_beside_the_points("P1: tests/test_slug.py::test_words\n")
        self.assertFalse(self.there("tests/test_slug.py"), out)
        self.assertEqual(self.read("slug.py"), AT_HEAD)
        self.git("apply", self.patch())
        self.assertEqual((self.read("slug.py"), self.read("tests/test_slug.py")), (CODE, "new\n"))

    def test_before_shown_md_a_file_nobody_named_is_left_and_said_as_that(self):
        out = self.built_beside_the_points("")
        self.assertEqual(self.read("tests/test_slug.py"), "new\n")
        self.assertIn("nobody named them as the run's: tests/test_slug.py", out)
        self.assertNotIn("not the run's", out)

    def test_a_file_changed_before_the_run_is_left_as_it_is_even_when_the_points_name_it(self):
        write(self.repo, "slug.py", AT_HEAD + "# theirs\n")
        self.to_build(asks=True)
        self.shell(self.command("drop", "slug"))
        self.assertEqual(self.read("slug.py"), AT_HEAD + "# theirs\n")
        self.assertFalse(os.path.exists(self.patch()))

    def test_a_file_the_builder_named_under_also_is_the_runs(self):
        write(self.repo, "other.py", "X = 1\n")
        self.commit("other")
        self.git("push", "-q", "origin", "main")
        out = self.to_build()
        write(self.repo, "other.py", "X = 2\n")
        os.remove(os.path.join(self.repo, "slug.py"))
        self.put(named(out, "shown.md"), "P1: no test: not yet\nAlso: other.py\n")
        self.shell(self.command("drop", "slug"))
        self.assertEqual((self.read("other.py"), self.read("slug.py")), ("X = 1\n", AT_HEAD))
        self.git("apply", self.patch())
        self.assertEqual(self.read("other.py"), "X = 2\n")
        self.assertFalse(self.there("slug.py"))

    def test_what_was_staged_and_then_changed_again_is_saved_too(self):
        self.to_build()
        write(self.repo, "slug.py", "staged = 1\n")
        self.git("add", "slug.py")
        write(self.repo, "slug.py", "later = 2\n")
        self.shell(self.command("drop", "slug"))
        self.assertEqual(self.read("slug.py"), AT_HEAD)
        self.git("apply", self.patch(file="dropped-staged.patch"))
        self.assertEqual(self.read("slug.py"), "staged = 1\n")

    def test_off_the_runs_branch_with_its_files_changed_nothing_is_touched(self):
        self.to_build()
        write(self.repo, "slug.py", CODE)
        self.git("checkout", "-q", "main")
        out = self.shell(self.command("drop", "slug"), code=1)
        self.assertIn("git checkout loop/slug", out)
        self.assertEqual(self.read("slug.py"), CODE)
        self.git("checkout", "-q", "loop/slug")
        self.shell(self.command("drop", "slug"))
        self.assertEqual((self.on(), self.read("slug.py")), ("main", AT_HEAD))

    def test_a_dropped_run_is_over_and_is_not_dropped_twice(self):
        self.to_build()
        self.shell(self.command("drop", "slug"))
        self.assertIn("was dropped", self.shell(self.command("drop", "slug")))
        self.assertIn("was dropped", self.shell(self.first(), code=1))
        self.assertEqual(self.on(), "main")
        self.assertIn("no run named nothing-here", self.shell(self.command("drop", "nothing-here"), code=1))

    def test_the_record_holds_no_file_name_and_the_opening_is_forgotten_at_the_drop(self):
        write(self.repo, "my-notes.txt", "theirs\n")
        self.to_build()
        record = os.path.join(self.env["ENGINEERING_LOOP_HOME"], "project-run")
        self.assertTrue([name for name in os.listdir(record) if name.startswith("lean-from-")])
        with mock.patch.dict(os.environ, self.env):
            self.assertNotIn("my-notes", json.dumps(close_witness.held()))
        self.shell(self.command("drop", "slug"))
        self.assertFalse([name for name in os.listdir(record) if name.startswith(("lean-from-", "lean-open-"))])

    def drop_without_the_opening(self, spoil, which=lean_runs.from_file, next_says=""):
        """Build a little, spoil a file of the run's opening, drop: nothing is touched and the run is dropped."""
        write(self.repo, "slug.py", AT_HEAD + "# theirs\n")
        self.to_build(asks=True)
        write(self.repo, "tests/test_slug.py", "new\n")
        with mock.patch.dict(os.environ, self.env):
            spoil(which(self.spec()))
        if next_says:
            self.assertIn(next_says, self.shell(self.first(), code=2))
        out = self.shell(self.command("drop", "slug"))
        self.assertIn("isn't known which of these were yours before the run", out)
        for left in ("slug.py", "tests/test_slug.py"):
            self.assertIn(left, out)
        self.assertEqual(self.on(), "loop/slug")
        self.assertEqual((self.read("slug.py"), self.read("tests/test_slug.py")), (AT_HEAD + "# theirs\n", "new\n"))
        self.assertFalse(os.path.exists(self.patch()))
        self.assertIn("was dropped", self.shell(self.command("drop", "slug")))

    def test_drop_goes_on_when_the_file_of_the_opening_is_gone(self):
        self.drop_without_the_opening(os.remove)

    def test_drop_goes_on_when_the_file_of_the_opening_was_changed(self):
        changed = '{"branch": "main", "changed": []}'
        self.drop_without_the_opening(lambda path: write(*os.path.split(path), changed))

    def test_next_names_the_way_out_and_drop_takes_it_when_the_list_of_the_untracked_is_gone(self):
        self.drop_without_the_opening(os.remove, lean_kept.store, " drop slug")

    def test_next_names_the_way_out_and_drop_takes_it_when_the_list_of_the_untracked_was_changed(self):
        changed = '{"listed": "", "files": {"never-there": ""}}'
        self.drop_without_the_opening(lambda path: write(*os.path.split(path), changed), lean_kept.store, " drop slug")

    def test_an_open_pull_request_is_not_closed_and_the_person_is_told(self):
        out = self.to_build()
        self.build(out)
        self.finish(self.step(next_line(out)))
        said = self.shell(self.command("drop", "slug"))
        self.assertIn("pull/7", said)
        self.assertIn("not closed", said)
        self.assertFalse([line for line in self.typed if line.startswith("gh pr close")])

    def test_status_and_next_without_a_name_list_the_open_runs_newest_first(self):
        self.to_build()
        self.shell(self.command("drop", "slug"))
        self.to_build("first-run")
        self.to_build("second-run", OTHER)
        self.git("checkout", "-q", "main")
        for line, code in ((self.command("status"), 0), (self.command("next"), 1)):
            out = self.shell(line, code=code)
            self.assertLess(out.index("second-run"), out.index("first-run"), out)
            self.assertNotIn("- slug", out)
            self.assertIn("drop", out)
            self.assertIn("next second-run", next_line(out))
        self.assertEqual(self.on(), "main")

    def test_the_same_words_under_another_name_stop_with_the_run_and_its_pull_request(self):
        out = self.to_build()
        self.build(out)
        self.finish(self.step(next_line(out)))
        self.git("checkout", "-q", "main")
        out = self.step(self.first(name="slug-hyphen"))
        self.put(named(out, "points.md"), POINTS.format(request=REQUEST, touches="none"))
        said = self.shell(next_line(out), code=1)
        self.assertIn("run slug", said)
        self.assertIn("pull/7", said)
        self.assertNotIn("choice", self.record("slug-hyphen"))
        self.shell(self.command("drop", "slug"))
        self.assertIn("1 point(s) read", self.step(self.first(name="slug-hyphen")))

    def test_other_words_and_a_run_that_is_only_built_are_judged_apart(self):
        self.to_build()
        self.git("checkout", "-q", "main")
        self.assertIn("1 point(s) read", self.to_build("digits", OTHER))
        self.git("checkout", "-q", "main")
        out = self.step(self.first(name="slug-again"))
        self.put(named(out, "points.md"), POINTS.format(request=REQUEST, touches="none"))
        said = self.shell(next_line(out), code=1)
        self.assertIn("run slug", said)
        self.assertFalse(commands(said))


if __name__ == "__main__":
    unittest.main()
