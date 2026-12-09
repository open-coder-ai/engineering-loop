"""Tests for the '## Runs on' section of decisions.md: each refusal fires on its fault and stays silent on good work."""
import re
import unittest

from test_check_backlog import DECISIONS, Folder, edit, read_template

HEAD = ("| Environment | Hosting | Stored data there | How it is deployed | How it is rolled back | Who deploys |\n"
        "| --- | --- | --- | --- | --- | --- |\n")
PROD = "| production | Fly.io | Postgres | `fly deploy` | `fly releases rollback` | person (H1) |\n"
CI_ROW = "| staging | Fly.io | none | CI | redeploy the last tag | CI on merge (deploy-staging.yml) |\n"
NO_SECTION = DECISIONS


def runs_on(body):
    """Return decisions.md with a '## Runs on' section holding the body, before the allowed dependencies."""
    return edit(DECISIONS, "## Allowed dependencies", "## Runs on\n" + body + "\n## Allowed dependencies")


def table(*rows):
    """Return a '## Runs on' decisions.md with the standard header and the rows."""
    return runs_on(HEAD + "".join(rows))


class RunsOn(Folder):
    """Check output for decisions.md with a '## Runs on' section."""

    def refused(self, text, line):
        """Assert check exits 1 with a finding line holding the text, and no other finding about '## Runs on'."""
        code, out = self.check(self.build(decisions_md=text))
        self.assertEqual(code, 1, out)
        mine = [each for each in out.splitlines() if "## Runs on" in each]
        self.assertEqual(len(mine), 1, out)
        self.assertIn(line, mine[0])

    def passes(self, text):
        """Assert check passes on the decisions text."""
        code, out = self.check(self.build(decisions_md=text))
        self.assertEqual((code, out.startswith("check_backlog: ok")), (0, True), out)


class SeparatorOnly(RunsOn):
    """A table that is only a separator line is a finding, not a crash."""

    def test_a_separator_only_table_is_refused_with_a_message(self):
        self.refused(runs_on("|---|\n"), "has neither an environment row nor a 'none: [reason]' line")


class EmptyOrPlaceholderCell(RunsOn):
    """A row with an empty or [placeholder] cell is refused, naming the row and the column."""

    def test_each_column_empty_is_refused_by_name(self):
        cells = ["production", "Fly.io", "Postgres", "fly deploy", "fly rollback", "person (H1)"]
        names = ("Environment", "Hosting", "Stored data there", "How it is deployed", "How it is rolled back",
                 "Who deploys")
        for number, name in enumerate(names):
            row = "| " + " | ".join("" if at == number else cell for at, cell in enumerate(cells)) + " |\n"
            label = "row 1" if number == 0 else "row 'production'"
            self.refused(table(row), f"{label}: '{name}' is empty, wholly a [bracketed placeholder], or exactly TBD, TODO, ? or -")

    def test_a_placeholder_cell_is_refused(self):
        self.refused(table(PROD.replace("Fly.io", "[hosting]")), "row 'production': 'Hosting' is empty")

    def test_the_template_row_as_it_ships_is_refused_for_every_cell(self):
        text = edit(DECISIONS, "## Allowed dependencies", "## Runs on\n" + read_template("decisions").split(
            "## Runs on\n")[1].split("## Allowed")[0] + "## Allowed dependencies")
        code, out = self.check(self.build(decisions_md=text))
        self.assertEqual(code, 1, out)
        self.assertEqual(len([line for line in out.splitlines() if "row 1" in line]), 6, out)

    def test_a_filled_row_passes_and_so_does_none_as_a_value(self):
        self.passes(table(PROD, CI_ROW))

    def test_a_link_or_a_bracketed_word_inside_text_is_not_a_placeholder(self):
        self.passes(table(PROD.replace("Fly.io", "[Fly.io](https://fly.io)").replace("Postgres", "[beta] Postgres")))


class WhoDeploys(RunsOn):
    """Who deploys is person (H..) naming a human check, or CI on merge (workflow); nothing else."""

    def test_neither_form_is_refused(self):
        self.refused(table(PROD.replace("person (H1)", "the team")),
                     "'Who deploys' is 'the team', not 'person (H1)', 'CI on merge (workflow name)' or 'none (reason)'")
        self.refused(table(PROD.replace("person (H1)", "person")), "'Who deploys' is 'person'")
        self.refused(table(PROD.replace("person (H1)", "CI on merge")), "'Who deploys' is 'CI on merge'")
        self.refused(table(PROD.replace("person (H1)", "CI on merge ([workflow name])")), "'Who deploys' is 'CI on")

    def test_an_h_that_is_not_in_human_checks_is_refused(self):
        self.refused(table(PROD.replace("H1", "H9")), "row 'production': 'Who deploys' names H9, which is not in")
        self.refused(table(PROD.replace("H1", "H1, H9")), "names H9, which is not in")

    def test_both_forms_and_a_list_of_known_checks_pass(self):
        self.passes(table(PROD, CI_ROW))
        self.passes(table(PROD.replace("H1", "H1, H1")))

    def test_case_and_code_marks_around_the_form_pass(self):
        self.passes(table(PROD.replace("person (H1)", "`Person (H1)`"), CI_ROW.replace("CI on", "ci on")))
        self.passes(table(PROD.replace("person (H1)", "**person (H1)**")))


class TableAndNone(RunsOn):
    """A table or one none: line with a reason; both, or neither, is refused."""

    def test_both_a_table_and_a_none_line_is_refused(self):
        self.refused(runs_on("none: a library\n" + HEAD + PROD), "has both a table and a 'none:' line")

    def test_a_table_alone_and_a_none_line_alone_pass(self):
        self.passes(table(PROD))
        self.passes(runs_on("none: a command-line tool that is never deployed\n"))

    def test_a_none_line_in_other_dress_passes(self):
        self.passes(runs_on("- `none`: a library\n"))
        self.passes(runs_on("**none:** a library\n"))
        self.passes(runs_on("None: a library\n"))

    def test_a_none_line_with_no_reason_or_a_placeholder_reason_is_refused(self):
        for line in ("none:\n", "none: \n"):
            self.refused(runs_on(line), "'none:' line gives no reason")
        for line in ("none: [reason]\n", "none: [a library, never deployed]\n"):
            self.refused(runs_on(line), "replace the bracketed placeholder with the reason")
        self.refused(runs_on("none: TBD\n"), "replace the placeholder with the reason")

    def test_an_empty_section_or_prose_alone_is_refused(self):
        self.refused(runs_on(""), "has neither an environment row nor a 'none: [reason]' line")
        self.refused(runs_on("Not decided yet.\n"), "has neither an environment row")
        self.refused(runs_on("none, it is a library\n"), "has neither an environment row")

    def test_a_header_with_no_rows_is_neither_so_a_none_line_beside_it_passes(self):
        self.refused(runs_on(HEAD), "has neither an environment row")
        self.passes(runs_on("none: a library\n" + HEAD))


class FalseRefusals(RunsOn):
    """Good work in other shapes is not refused."""

    def test_extra_columns_and_another_order_pass(self):
        text = runs_on("| Who deploys | Environment | Notes | Hosting | How it is rolled back | How it is deployed "
                       "| Stored data there |\n| --- | --- | --- | --- | --- | --- | --- |\n"
                       "| person (H1) | prod | anything | a VM | restore the image | scp | none |\n")
        self.passes(text)

    def test_environments_may_be_named_anything_and_may_repeat_no_name(self):
        self.passes(table(PROD.replace("production", "prod"), CI_ROW.replace("staging", "Staging (EU)")))

    def test_a_header_with_a_note_after_the_name_and_markup_passes(self):
        text = runs_on("| **Environment** | Hosting | Stored data there | How it is deployed | How it is rolled back "
                       "| Who deploys (person or CI) |\n| :--- | --- | --- | --- | --- | --- |\n" + PROD)
        self.passes(text)

    def test_a_pipe_written_as_an_escaped_pipe_passes_and_an_unescaped_one_is_named(self):
        self.passes(table(PROD.replace("fly deploy", "`a \\| b`")))
        self.refused(table(PROD.replace("fly deploy", "`a | b`")), "row 1: has 7 cells but the header has 6")

    def test_a_row_with_too_few_cells_is_named(self):
        self.refused(table("| production | Fly.io |\n"), "row 1: has 2 cells but the header has 6")

    def test_a_missing_column_is_named_once(self):
        text = runs_on("| Environment | Hosting | Stored data there | How it is deployed | How it is rolled back |\n"
                       "| --- | --- | --- | --- | --- |\n| production | Fly.io | Postgres | fly deploy | fly rollback |\n")
        code, out = self.check(self.build(decisions_md=text))
        self.assertEqual(code, 1, out)
        mine = [each for each in out.splitlines() if "## Runs on" in each]
        self.assertEqual(len(mine), 1, out)
        self.assertIn("table has no column named 'Who deploys'", mine[0])

    def test_the_heading_inside_a_comment_or_a_fence_is_not_a_section(self):
        self.passes(edit(DECISIONS, "## Stack", "<!-- ## Runs on\nnone:\n-->\n## Stack"))
        self.passes(edit(DECISIONS, "## Stack", "```\n## Runs on\n```\n## Stack"))

    def test_a_comment_with_a_none_example_inside_a_filled_section_is_ignored(self):
        self.passes(runs_on("<!-- or write: none: [reason] -->\n" + HEAD + PROD))


class NoSection(RunsOn):
    """A folder without the section checks exactly as before."""

    def test_the_output_is_the_one_a_folder_without_the_section_always_had(self):
        folder = self.build(decisions_md=NO_SECTION)
        code, out = self.check(folder)
        self.assertEqual(code, 0)
        self.assertEqual(out, f"check_backlog: ok (2 item(s), every goal covered, every rule enforced) in {folder}\n")

    def test_a_folder_with_other_faults_lists_none_about_runs_on(self):
        code, out = self.check(self.build(decisions_md=edit(NO_SECTION, "## Stack", "## Other")))
        self.assertEqual(code, 1)
        self.assertIsNone(re.search("Runs on", out), out)

    def test_the_shipped_template_still_passes_every_old_check(self):
        code, out = self.check(self.build(decisions_md=read_template("decisions")))
        self.assertNotIn("section '## Stack' is missing", out)
        self.assertNotIn("section '## Allowed dependencies' is missing", out)


if __name__ == "__main__":
    unittest.main()
