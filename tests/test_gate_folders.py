"""gate_folders: which paths are the loop's own files, how bash expands braces and sequences, which words may name a
file, and which of a project's files a path reaches. The module had no tests of its own."""
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, write

sys.path.insert(0, SCRIPTS)
import gate_folders  # noqa: E402
import loop_paths  # noqa: E402


class LoopFiles(unittest.TestCase):
    """loop_file: the loop's own files by name, case-blind and with trailing dots and spaces dropped."""

    def test_the_files_the_loop_writes_are_its_own_and_ordinary_files_are_not(self):
        for name in ("specs/001-export/spec.md", "engineering-loop.md", ".engineering-loop.md", ".production-key",
                     "tests-lock.json", "specs/001-export/tests-lock.json", "specs/project/approval.json",
                     "specs/001-x/.run/handoff/T01/x.json"):
            self.assertTrue(gate_folders.loop_file(name), name)
        for name in ("src/a.py", "README.md", "specs/api/status.json", "docs/001-export/spec.md", "tests/test_x.py"):
            self.assertFalse(gate_folders.loop_file(name), name)

    def test_a_spec_folder_of_another_tool_is_the_projects_own_apart_from_the_names_the_loop_writes(self):
        for name in ("specs/001-login/openapi.yaml", "specs/001-login/tasks.md", "specs/001-login/research.md",
                     "specs/001-login/data-model.md", "specs/001-login/contracts/auth.json",
                     "specs/001-login/checklists/requirements.md", "specs/001-login/notes/plan-b.txt"):
            self.assertFalse(gate_folders.loop_file(name), name)
        for name in ("spec.md", "plan.md", "verify.md", "run-summary.md", "tests-lock.json", "claim", "item.json",
                     "feature.md", "preflight.md", "approval.json", "result.json", "handoff/diff.patch",
                     ".run/run-log.jsonl", ".run/critic-review.json"):
            self.assertTrue(gate_folders.loop_file(f"specs/001-login/{name}"), name)

    def test_a_name_written_with_another_case_a_trailing_dot_or_a_backslash_is_the_same_file(self):
        for name in ("specs/001-x/PLAN.MD", "specs/001-x/plan.md.", "specs/001-x/plan.md ", "specs\\001-x\\plan.md",
                     "ENGINEERING-LOOP.md"):
            self.assertTrue(gate_folders.loop_file(name), name)

    def test_layout_2_files_count_only_under_the_names_of_the_projects_own_splits_and_features(self):
        names = (("proj",), ("rel-1",), ("csv",))
        self.assertTrue(gate_folders.loop_file("proj/rel-1/status.json", *names))
        self.assertTrue(gate_folders.loop_file("rel-1/csv/spec.md", *names))
        self.assertTrue(gate_folders.loop_file("specs/rel-1/csv/plan.md", *names))
        self.assertFalse(gate_folders.loop_file("rel-1/other/spec.md", *names))
        self.assertFalse(gate_folders.loop_file("rel-1/status.json"))
        self.assertIsNone(gate_folders.layout2_pattern(("proj",), (), ()))


class Braces(unittest.TestCase):
    """sequence and braces: the words bash writes for {a,b} and {1..5}."""

    def test_sequences_of_numbers_and_letters_with_a_step(self):
        self.assertEqual(gate_folders.sequence("1..5..2"), ["1", "3", "5"])
        self.assertEqual(gate_folders.sequence("5..1"), ["5", "4", "3", "2", "1"])
        self.assertEqual(gate_folders.sequence("a..e..2"), ["a", "c", "e"])
        self.assertEqual(gate_folders.sequence("1..3..0"), ["1", "2", "3"])
        self.assertIsNone(gate_folders.sequence("x"))

    def test_a_range_with_a_leading_zero_keeps_its_zeros(self):
        self.assertEqual(gate_folders.sequence("001..003"), ["001", "002", "003"])
        self.assertEqual(gate_folders.sequence("001..001"), ["001"])
        self.assertEqual(gate_folders.sequence("08..10"), ["08", "09", "10"])
        self.assertEqual(gate_folders.sequence("1..10")[-1], "10")

    def test_comma_lists_nest_and_a_word_with_no_complete_brace_is_itself(self):
        self.assertEqual(gate_folders.braces("a{b,c}d"), ["abd", "acd"])
        self.assertEqual(gate_folders.braces("{a,b}{1,2}"), ["a1", "a2", "b1", "b2"])
        self.assertEqual(gate_folders.braces("a{b,{c,d}}"), ["ab", "ac", "ad"])
        self.assertEqual(gate_folders.braces("${x}"), ["${x}"])
        self.assertEqual(gate_folders.braces("{a,b"), ["{a,b"])
        self.assertEqual(gate_folders.braces("{x}"), ["{x}"])
        self.assertEqual(gate_folders.braces("plain"), ["plain"])

    def test_an_expansion_stops_at_the_glob_limit(self):
        self.assertEqual(len(gate_folders.braces("{1..99999}")), gate_folders.GLOB_LIMIT)


class Words(unittest.TestCase):
    """words_of, named, glob_start and the glob pattern."""

    def test_words_of_gives_each_word_the_value_after_an_equals_and_the_tails_of_a_short_flag(self):
        self.assertEqual(gate_folders.words_of(["-vtDIR", "--target=x", "a", "--"]),
                         ["-vtDIR", "tDIR", "DIR", "IR", "R", "--target=x", "x", "a"])
        self.assertEqual(gate_folders.words_of(["a", "a", "b"]), ["a", "b"])

    def test_the_glob_pattern_reads_a_glob_and_an_extglob_and_the_built_pattern_a_substitution(self):
        for word in ("a*", "a?", "[ab]", "@(a|b)", "+(a)", "!(a)"):
            self.assertTrue(gate_folders.GLOB.search(word), word)
        for word in ("abc", "a.b", "a(b)"):
            self.assertIsNone(gate_folders.GLOB.search(word), word)
        self.assertTrue(gate_folders.BUILT.search("$x") and gate_folders.BUILT.search("`x`"))

    def test_named_gives_the_word_and_what_a_glob_matches_and_glob_start_its_literal_start(self):
        with tempfile.TemporaryDirectory() as folder:
            write(folder, "a.md", "x")
            write(folder, "b.md", "x")
            found = gate_folders.named("*.md", folder)
            self.assertEqual(found[0], os.path.join(folder, "*.md"))
            self.assertEqual(sorted(os.path.basename(path) for path in found[1:]), ["a.md", "b.md"])
            self.assertEqual(gate_folders.named("zzz", folder), [os.path.join(folder, "zzz")])
            start = gate_folders.glob_start("sub/c*", folder)
            self.assertEqual(os.path.basename(start), "c")
            self.assertIsNone(gate_folders.glob_start("plain", folder))


class ProjectFiles(unittest.TestCase):
    """run_files and reaches: the loop's files a project folder holds, and whether a path is or holds one."""

    def setUp(self):
        """Make a project folder with state, one spec folder and a settings file."""
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.project = os.path.realpath(scratch.name)
        write(self.project, "project/status.json", "{}")
        write(self.project, "001-export/item.json", "{}")
        write(self.project, "001-export/.run/run-log.jsonl", "")
        write(self.project, "engineering-loop.md", "x")
        write(self.project, "notes.txt", "x")

    def names(self, files):
        """Return the project-relative names of resolved paths."""
        return sorted(os.path.relpath(path, self.project).replace(os.sep, "/") for path in files)

    def test_the_project_state_and_each_spec_folders_files_are_listed_and_settings_only_during_a_run(self):
        idle = self.names(gate_folders.run_files(self.project, False))
        self.assertEqual(idle, ["001-export/.run/run-log.jsonl", "001-export/item.json", "project/status.json"])
        running = self.names(gate_folders.run_files(self.project, True))
        self.assertEqual(running, sorted([*idle, "engineering-loop.md"]))

    def test_a_path_reaches_a_file_it_is_or_a_folder_above_it_and_nothing_else(self):
        files = gate_folders.run_files(self.project, False)
        self.assertEqual(self.names(gate_folders.reaches(os.path.join(self.project, "project"), files)),
                         ["project/status.json"])
        self.assertEqual(len(gate_folders.reaches(self.project, files)), 3)
        self.assertEqual(gate_folders.reaches(os.path.join(self.project, "notes.txt"), files), [])
        self.assertEqual(gate_folders.reaches(os.path.join(self.project, "proj"), files), [])


class KnownSpecs(unittest.TestCase):
    """known_specs: the specs repos the environment names, as real paths."""

    def test_the_environment_variable_names_one_and_nothing_set_names_none(self):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as specs:
            with mock.patch.dict(os.environ, {loop_paths.ENV_HOME: home, loop_paths.ENV_SPECS: specs}):
                self.assertEqual(gate_folders.known_specs(), [os.path.realpath(specs)])
            env = {loop_paths.ENV_HOME: home}
            with mock.patch.dict(os.environ, env):
                os.environ.pop(loop_paths.ENV_SPECS, None)
                self.assertEqual(gate_folders.known_specs(), [])


if __name__ == "__main__":
    unittest.main()
