"""RUN2-B: a direct run records its models in its own state, never in the person's settings file."""
import json
import os
import tempfile
import unittest

from helpers import run_script

ALL = ("--model-explore", "a", "--model-write", "b", "--model-review", "c", "--model-lead", "d")


class RunModels(unittest.TestCase):
    """record writes .run/models.json; show prints it back; neither touches a settings file."""

    def setUp(self):
        """A spec folder with a settings file beside it, to prove the settings file is left alone."""
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.spec = os.path.join(self.dir.name, "001-x")
        os.makedirs(self.spec)
        self.settings = os.path.join(self.dir.name, "engineering-loop.md")
        with open(self.settings, "w", encoding="utf-8") as handle:
            handle.write("- Models: explore [unset] · write [unset] · review [unset] · lead [unset]\n")

    def test_record_then_show_round_trips_and_leaves_the_settings_file_unchanged(self):
        code, out, err = run_script("run_models.py", "record", self.spec, *ALL)
        self.assertEqual(code, 0, out + err)
        with open(os.path.join(self.spec, ".run", "models.json"), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle), {"explore": "a", "write": "b", "review": "c", "lead": "d"})
        code, out, _ = run_script("run_models.py", "show", self.spec)
        self.assertEqual((code, out.strip()), (0, "--model-explore a --model-write b --model-review c --model-lead d"))
        with open(self.settings, encoding="utf-8") as handle:
            self.assertIn("explore [unset]", handle.read())

    def test_a_missing_group_is_refused_and_nothing_is_written(self):
        code, out, _ = run_script("run_models.py", "record", self.spec, "--model-agents", "a")
        self.assertEqual(code, 1)
        self.assertIn("lead", out)
        self.assertFalse(os.path.exists(os.path.join(self.spec, ".run", "models.json")))

    def test_inherit_and_unset_are_no_answer(self):
        code, out, _ = run_script("run_models.py", "record", self.spec, "--model-agents", "inherit",
                                    "--model-lead", "d")
        self.assertEqual(code, 1)
        self.assertIn("REFUSED", out)

    def test_a_flag_given_later_replaces_that_group_and_keeps_the_rest(self):
        run_script("run_models.py", "record", self.spec, *ALL)
        code, _, _ = run_script("run_models.py", "record", self.spec, "--model-lead", "e")
        self.assertEqual(code, 0)
        self.assertEqual(run_script("run_models.py", "show", self.spec)[1].strip(),
                         "--model-explore a --model-write b --model-review c --model-lead e")

    def test_show_with_nothing_recorded_says_so(self):
        code, out, _ = run_script("run_models.py", "show", self.spec)
        self.assertEqual(code, 1)
        self.assertIn("none recorded", out)

    def test_an_edited_file_that_is_not_a_mapping_reads_as_nothing_recorded(self):
        os.makedirs(os.path.join(self.spec, ".run"))
        with open(os.path.join(self.spec, ".run", "models.json"), "w", encoding="utf-8") as handle:
            handle.write("[1]")
        self.assertEqual(run_script("run_models.py", "show", self.spec)[0], 1)


if __name__ == "__main__":
    unittest.main()
