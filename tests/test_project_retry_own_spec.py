"""REPAIR-FIX (cloud S6, B3): a retry after a session wrote its own spec.md needs no person; an edit of what was
approved still stops."""
import os

from step_layout2 import StepLayout2


class RetryKeepsOwnSpec(StepLayout2):
    """A feature approved without a spec.md whose first session writes one and ends."""

    def failed_with_its_spec(self):
        """Start, check the tip, and run alpha: its session writes spec.md and fails; return the feature folder."""
        self.started()
        self.plan(alpha="spec_crash")
        self.ok("run", "--feature", "alpha", code=1)
        folder = os.path.join(self.project, self.SPLIT, "alpha")
        self.assertTrue(os.path.isfile(os.path.join(folder, "spec.md")))
        self.assertTrue(self.status()["items"]["alpha"]["own_spec"])
        return folder

    def test_a_retry_and_the_next_run_need_no_person_though_the_session_wrote_spec_md(self):
        self.failed_with_its_spec()
        self.ok("retry", "--feature", "alpha")
        self.assertTrue(self.status()["items"]["alpha"]["own_spec"])  # a property of the approval, not of the attempt
        self.plan(alpha="merge")
        out = self.ok("run", "--feature", "alpha")
        self.assertNotIn("no longer stands", out)
        self.assertEqual(self.status()["items"]["alpha"]["state"], "merged")

    def test_an_approved_file_edited_after_the_retry_still_stops_the_run(self):
        folder = self.failed_with_its_spec()
        self.ok("retry", "--feature", "alpha")
        with open(os.path.join(folder, "feature.md"), "a", encoding="utf-8") as handle:
            handle.write("\nAn edit nobody approved.\n")
        self.plan(alpha="merge")
        got, out, err = self.step("run", "--feature", "alpha")
        self.assertEqual(got, 1, out + err)
        self.assertIn("feature.md was changed after approval", out + err)
        self.assertNotEqual(self.status()["items"]["alpha"]["state"], "merged")

    def test_another_file_added_beside_the_spec_still_stops_the_run(self):
        folder = self.failed_with_its_spec()
        self.ok("retry", "--feature", "alpha")
        os.makedirs(os.path.join(folder, "ref"), exist_ok=True)
        with open(os.path.join(folder, "ref", "notes.md"), "w", encoding="utf-8") as handle:
            handle.write("not approved\n")
        self.plan(alpha="merge")
        got, out, err = self.step("run", "--feature", "alpha")
        self.assertEqual(got, 1, out + err)
        self.assertIn("ref/notes.md was added after approval", out + err)


if __name__ == "__main__":
    import unittest
    unittest.main()
