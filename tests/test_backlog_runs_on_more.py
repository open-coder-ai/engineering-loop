"""Review-round tests for the '## Runs on' check: valid shapes, forms of nobody, the placeholder rule, speed."""
import time
import unittest

from test_backlog_runs_on import CI_ROW, HEAD, NO_SECTION, PROD, RunsOn, runs_on, table
from test_check_backlog import HUMAN

HEAD_OF_SECTION = "\n## Runs on\n"


class Revisions(RunsOn):
    """Review round: shapes that are valid, forms of nobody, one placeholder rule, and the mutants."""

    def test_a_short_alignment_row_passes(self):
        self.passes(runs_on(HEAD.replace("| --- | --- | --- | --- | --- | --- |", "|:--|--|--:|-|:-:|--|") + PROD))

    def test_a_second_table_of_another_shape_is_ignored_before_or_after(self):
        other = "| Note | Owner |\n| --- | --- |\n| x | y |\n\n"
        self.passes(runs_on(other + HEAD + PROD + "\n" + other))
        self.refused(runs_on(other + HEAD + PROD.replace("Fly.io", "")), "row 'production': 'Hosting' is empty")

    def test_a_table_with_no_environment_columns_is_still_named(self):
        self.refused(runs_on("| Note | Owner |\n| --- | --- |\n| x | y |\n"), "table has no column named")

    def test_a_person_in_any_case_and_a_comment_line_before_the_first_row_pass(self):
        self.passes(table(PROD.replace("person (H1)", "person (h1)")))
        self.passes(runs_on(HEAD + "<!-- the live one -->\n" + PROD))
        self.passes(runs_on(HEAD.replace("|\n| ---", "|\n<!-- a\n b -->\n| ---", 1) + PROD))

    def test_an_environment_nobody_deploys_to_takes_none_with_a_reason(self):
        local = "| local | the developer's machine | none | not deployed | delete the folder | none (runs on the developer's machine) |\n"
        self.passes(table(local, PROD))
        for who in ("none", "n/a", "none ([reason])", "none ()", "nobody"):
            self.refused(table(local.replace("none (runs on the developer's machine)", who)), "'Who deploys'")
        self.refused(table(local.replace("none (runs on the developer's machine)", "n/a")),
                     "not 'person (H1)', 'CI on merge (workflow name)' or 'none (reason)'")

    def test_tbd_todo_question_mark_and_dash_are_placeholders_but_n_a_elsewhere_is_not(self):
        for word in ("TBD", "todo", "?", "-", "Tbd"):
            self.refused(table(PROD.replace("Postgres", word)), "'Stored data there' is empty, wholly a [bracketed")
        self.passes(table(PROD.replace("Postgres", "n/a")))
        self.passes(table(PROD.replace("Postgres", "TBD soon-ish db").replace("Fly.io", "to-do app host")))

    def test_the_person_form_must_be_the_whole_cell(self):
        self.refused(table(PROD.replace("person (H1)", "person (H1) extra")), "'Who deploys' is 'person (H1) extra'")
        self.refused(table(PROD.replace("person (H1)", "by person (H1)")), "'Who deploys' is 'by person (H1)'")
        self.refused(table(CI_ROW.replace("(deploy-staging.yml)", "(deploy.yml) then more")), "'Who deploys' is")

    def test_an_h_is_matched_whole_not_as_a_prefix(self):
        code, out = self.check(self.build(decisions_md=table(PROD), human_checks_md=HUMAN.replace("| H1 |", "| H10 |")))
        self.assertIn("names H1, which is not in human-checks.md", out)
        self.refused(table(PROD.replace("H1", "H10")), "names H10, which is not in human-checks.md")


class Speed(RunsOn):
    """A hostile decisions.md is read in linear time, with or without the section."""

    def timed(self, text):
        """Return the seconds one check takes on the decisions text."""
        folder = self.build(decisions_md=text)
        start = time.monotonic()
        self.check(folder)
        return time.monotonic() - start

    def test_repeated_unclosed_comment_openers_are_fast_with_and_without_the_section(self):
        junk = "<!-- x\n" * 30000
        self.assertGreater(len(junk), 200000)
        self.assertLess(self.timed(NO_SECTION + junk), 1)
        self.assertLess(self.timed(junk + HEAD_OF_SECTION + HEAD + PROD + junk), 1)
        self.assertLess(self.timed(NO_SECTION + "<!--" * 50000), 1)


if __name__ == "__main__":
    unittest.main()
