"""project_verify.py: the human-check table is the approved one, and delivered commits are ordered in one pass."""
import os
import subprocess
import sys
from unittest import mock

from helpers import SCRIPTS, write
from test_project_final import BASE, HUMAN, FinalRepo

sys.path.insert(0, SCRIPTS)
import project_verify  # noqa: E402

TABLE = "| ID | Check | Items |\n| --- | --- | --- |\n"
ROW = "| H1 | Open the export | W001 |\n"
NO_HUMANS = "# Human checks\n| ID | Check | Why only a person | Items | When |\n| --- | --- | --- | --- | --- |\n"
TWO_HUMANS = HUMAN + "| H2 | Read the CSV in a spreadsheet | taste | W001 | before the final merge |\n"


class HumanChecks(FinalRepo):
    """The record's 'Human checks still to do' table must equal the approved human-checks.md: IDs, text, items."""

    def approve_humans(self, text):
        """Approve the project with this human-checks.md and draft the record again."""
        write(self.project_dir, "human-checks.md", text)
        self.approval_hash = self.approve_all()
        self.set_status()
        self.draft()

    def edit(self, old, new):
        """Replace text in the record and commit it."""
        self.assertIn(old, self.record())
        write(self.folder, project_verify.RECORD, self.record().replace(old, new))
        self.save()

    def assert_ok(self):
        """Assert the check passes and says nothing else."""
        code, out = self.check()
        self.assertEqual((code, out.strip()), (0, "project verify: pass"))

    def test_a_table_equal_to_the_approved_checks_passes_silently(self):
        self.assertIn(TABLE + ROW, self.record())
        self.assert_ok()
        self.approve_humans(TWO_HUMANS)
        self.assertIn("| H2 | Read the CSV in a spreadsheet | W001 |", self.record())
        self.assert_ok()

    def test_a_project_with_no_human_checks_passes_with_an_empty_table(self):
        self.approve_humans(NO_HUMANS)
        self.assertNotIn("| H1 |", self.record())
        self.assert_ok()

    def test_a_deleted_row_is_refused(self):
        self.edit(ROW, "")
        self.refused("human checks still to do: H1 is an approved human check but has no row.")

    def test_a_table_cut_to_its_heading_is_refused(self):
        self.edit(TABLE + ROW, "")
        self.refused("human checks still to do: H1 is an approved human check but has no row.")

    def test_a_duplicate_row_is_refused(self):
        self.edit(ROW, ROW + ROW)
        self.refused("human checks still to do: H1 has more than one row.")

    def test_a_changed_text_or_item_is_refused(self):
        original = self.record()
        for old, new in ((ROW, "| H1 | Glance at it | W001 |\n"), (ROW, "| H1 | Open the export | W002 |\n")):
            write(self.folder, project_verify.RECORD, original.replace(old, new))
            self.save()
            self.refused("human checks still to do: the row of H1 differs from human-checks.md (Open the export; "
                         "W001).")

    def test_a_row_with_an_extra_cell_is_refused(self):
        self.edit(ROW, "| H1 | Open the export | W001 | done |\n")
        self.refused("human checks still to do: the row of H1 has 4 cells; it must have 3 (ID, check, items).")

    def test_a_table_inside_a_code_fence_is_refused(self):
        original = self.record()
        for fence in ("```", "~~~", "    ```text"):
            write(self.folder, project_verify.RECORD, original.replace(TABLE + ROW, f"{fence}\n{TABLE}{ROW}{fence}\n"))
            self.save()
            self.refused("human checks still to do: the section holds a code fence; write the table as a table, "
                         "so a person sees the checks.")

    def test_a_table_inside_details_or_pre_or_indented_as_code_is_refused(self):
        original = self.record()
        indented = "".join("    " + line + "\n" for line in (TABLE + ROW).splitlines())
        for wrapped, says in ((f"<details>\n\n{TABLE}{ROW}\n</details>\n", "<details>"),
                              (f"<PRE>\n{TABLE}{ROW}</PRE>\n", "<pre>"), (indented, "indented"),
                              ("\t" + TABLE + ROW, "indented")):
            write(self.folder, project_verify.RECORD, original.replace(TABLE + ROW, wrapped))
            self.save()
            self.refused("human checks still to do: the section holds")
            self.refused(says)

    def test_a_row_the_project_never_approved_is_refused(self):
        self.edit(ROW, ROW + "| H9 | Something else | W001 |\n")
        self.refused("human checks still to do: H9 is not in the approved human-checks.md.")
        self.approve_humans(NO_HUMANS)
        self.edit(TABLE, TABLE + ROW)
        self.refused("human checks still to do: H1 is not in the approved human-checks.md.")


class DeliveryOrder(FinalRepo):
    """delivery_problems checks the delivered commits with a number of git calls linear in the items."""

    def line_of(self, count):
        """Commit count more items in one line on the project branch, push it; return the status naming each."""
        commits = {"W001": self.tip}
        for number in range(2, count + 1):
            write(self.repo, f"src/w{number}.py", f"x = {number}\n")
            commits[f"W{number:03d}"] = self.commit(f"W{number:03d}")
        self.git("push", "-q", "origin", BASE)
        names = sorted(commits, reverse=True)  # out of delivery order: the check must not lean on the listing
        return {"branch": BASE, "items": {name: {"state": "merged", "commit": commits[name]} for name in names}}

    def counted(self, status):
        """Return (the findings, the number of git processes delivery_problems started)."""
        real, calls = subprocess.run, []

        def run(command, *args, **kwargs):
            """Count each git process, then run it."""
            calls.append(command)
            return real(command, *args, **kwargs)

        with mock.patch("subprocess.run", run):
            found = project_verify.delivery_problems(status, self.repo)
        return found, sum(1 for command in calls if command[0] == "git")

    def test_a_line_of_items_is_checked_with_git_calls_linear_in_the_items(self):
        found, calls = self.counted(self.line_of(30))
        self.assertEqual(found, [])
        self.assertLessEqual(calls, 30 + 3)

    def test_a_commit_off_the_line_is_still_named_with_its_neighbour(self):
        status = self.line_of(4)
        self.git("checkout", "-q", "-b", "side", f"{status['items']['W002']['commit']}")
        write(self.repo, "src/side.py", "x = 0\n")
        side = self.commit("side")
        self.git("checkout", "-q", BASE)
        self.git("merge", "-q", "--no-edit", "side")
        self.git("push", "-q", "origin", BASE)
        status["items"]["W009"] = {"state": "merged", "commit": side}
        found, _ = self.counted(status)
        self.assertTrue(found)
        self.assertTrue(all("W009" in line and "are not in one line" in line for line in found), found)

    def test_a_commit_not_on_the_branch_is_named_and_left_out_of_the_line(self):
        status = self.line_of(3)
        self.git("checkout", "-q", "-b", "gone", self.tip)
        write(self.repo, "src/gone.py", "x = 0\n")
        status["items"]["W008"] = {"state": "merged", "commit": self.commit("gone")}
        found, _ = self.counted(status)
        self.assertEqual(found, [f"item table: W008 says merged, but its commit is not on {BASE} in git."])
        self.assertTrue(os.path.isdir(self.repo))
