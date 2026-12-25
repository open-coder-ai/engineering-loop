"""points.md and shown.md are read strictly, and no sentence of the request may stand in no point."""
import sys
import tempfile
import unittest

from helpers import SCRIPTS, write

sys.path.insert(0, SCRIPTS)
import lean_facts_sheet as sheet  # noqa: E402
import lean_points  # noqa: E402
import lean_points_text  # noqa: E402


def points(*texts):
    """Return points as the parser gives them."""
    return [{"id": f"P{number}", "text": text} for number, text in enumerate(texts, 1)]


def document(request="Add a --json flag to the list command.", body="P1: list takes a --json flag",
             files="cli.py", touches="public", assumed="none"):
    """Return a points.md."""
    return f"Request:\n{request}\n{body}\nFiles: {files}\nTouches: {touches}\nAssumed: {assumed}\n"


LONG = """Hi team!

## Export

The report command should write CSV when I pass --format csv. It must keep the column order of the table,
and also print the number of rows to stderr.

- Refuse an unknown format with exit status 2
- Do not change the default output

```
report --format csv
```

Thanks!
"""
SUMMARY = ("the report command writes CSV with --format csv", "CSV columns keep the table's order",
           "the number of rows is printed on stderr", "an unknown format is refused, exit status 2",
           "the default output does not change")


class Missing(unittest.TestCase):
    """A sentence left out is named; an honest summary is not refused."""

    def test_every_demand_of_a_long_request_is_found(self):
        self.assertEqual(len(lean_points.demands(LONG)), 5, lean_points.demands(LONG))

    def test_an_honest_summary_passes_filler_and_rewording(self):
        self.assertEqual(lean_points.missing(LONG, points(*SUMMARY)), [])

    def test_each_point_left_out_is_named(self):
        for left in range(len(SUMMARY)):
            kept = [text for index, text in enumerate(SUMMARY) if index != left]
            self.assertEqual(len(lean_points.missing(LONG, points(*kept))), 1, SUMMARY[left])

    def test_a_request_in_another_script_is_not_waved_through(self):
        request = "Сортируй имена. Удали старый кэш."
        self.assertEqual(lean_points.missing(request, points("сортируй имена")), ["Удали старый кэш."])
        self.assertEqual(lean_points.missing(request, points("сортируй имена", "удали старый кэш")), [])

    def test_everyday_requests_and_their_honest_points_pass(self):
        for request, said in (
                ("When the file is missing, print a helpful message instead of a traceback. Let me know if you have "
                 "any questions!", ["a missing file prints a message, not a traceback"]),
                ("Could you take a look? The login page crashes on an empty password, e.g. after a reset.",
                 ["the login page no longer crashes on an empty password, e.g. after a reset"]),
                ("Please do the following:\n1. Add `--dry-run` to deploy.py.\n2. Document it in the README.",
                 ["deploy.py takes --dry-run", "the README documents --dry-run"])):
            self.assertEqual(lean_points.missing(request, points(*said)), [], request)

    def test_the_scrubbers_marker_is_no_demand(self):
        self.assertEqual(lean_points.missing("Sort the names. [hidden text removed]", points("sort the names")), [])

    def test_an_and_also_demand_is_its_own(self):
        request = "Rename the flag to --quiet and also drop the colour output."
        self.assertEqual(lean_points.missing(request, points("rename the flag to --quiet")),
                         ["drop the colour output."])

    def test_a_changed_number_is_not_the_same_demand(self):
        request = "Keep at most 10 entries in the history file."
        self.assertEqual(lean_points.missing(request, points("the history file keeps at most 10 entries")), [])
        self.assertEqual(len(lean_points.missing(request, points("the history file keeps at most 5 entries"))), 1)

    def test_a_point_that_drops_the_not_does_not_hold_it(self):
        request = "Do not log the password."
        self.assertEqual(lean_points.missing(request, points("the password is never logged")), [])
        self.assertEqual(len(lean_points.missing(request, points("log the password"))), 1)

    def test_a_point_about_something_else_holds_nothing(self):
        request = "Sort the names by age. Delete the old cache file."
        self.assertEqual(lean_points.missing(request, points("sort names by age")), ["Delete the old cache file."])


class Parse(unittest.TestCase):
    """points.md reads one way only."""

    def test_the_form_reads(self):
        held = lean_points.parse_points(document(assumed="UTF-8 output\nsorted keys"))
        self.assertEqual(held["files"], ["cli.py"])
        self.assertEqual(held["touches"], ["public"])
        self.assertEqual(held["assumed"], ["UTF-8 output", "sorted keys"])
        self.assertEqual(held["points"], [{"id": "P1", "text": "list takes a --json flag"}])

    def test_a_request_of_several_lines_that_holds_a_P_line_stays_whole(self):
        held = lean_points.parse_points(document(request="Label it:\nP1: urgent\nplease."))
        self.assertIn("P1: urgent", held["request"])

    def test_a_requests_own_priority_lines_are_no_points(self):
        wish = "P0: slug crashes on None.\nP1: slug must join words with a hyphen.\nP2: Fix logout."
        body = "P1: slug crashes on None.\nP2: slug must join words with a hyphen.\nP3: Fix logout."
        texts = ["slug crashes on None.", "slug must join words with a hyphen.", "Fix logout."]
        for request in (wish, wish + "\nThanks a lot!", "Please:\n\n" + wish + "\n"):
            with self.subTest(request):
                held = lean_points.parse_points(document(request=request, body=body))
                self.assertEqual(held["request"], request.strip())
                self.assertEqual([point["text"] for point in held["points"]], texts)
                self.assertEqual(lean_points.missing(held["request"], held["points"]), [])
                with tempfile.TemporaryDirectory() as run:
                    write(run, "points.md", document(request=request, body=body, files="slug.py"))
                    listed, files, _ = sheet.read_points(run)
                self.assertEqual((listed, files), (list(zip(("P1", "P2", "P3"), texts)), "slug.py"))
        self.assertEqual(lean_points.missing(wish, points(*texts[:2])), ["Fix logout."])
        self.assertEqual(lean_points_text.request_part(document(request=wish, body=body)), wish)

    def test_only_the_requests_lines_are_no_points_yet(self):
        with self.assertRaisesRegex(lean_points.Wrong, "nothing stands under"):
            lean_points.parse_points(document(request="P1: a crash", body="P2: a hyphen"))

    def test_what_does_not_read_is_refused(self):
        for bad in (document().replace("Request:\n", ""), document(body="P2: a"), document(body="- a"),
                    document(files=""), document(touches="nothing"), document(touches="none, data"),
                    document(assumed=""), document().replace("Touches: public\n", ""), document(request="")):
            with self.assertRaises(lean_points.Wrong, msg=bad):
                lean_points.parse_points(bad)

    def test_touches_none_is_empty(self):
        self.assertEqual(lean_points.parse_points(document(touches="none"))["touches"], [])

    def test_an_issue_keeps_the_programs_words(self):
        issue = "Issue #7\n\n# List\n\nAdd a --json flag.\n"
        self.assertEqual(lean_points.parse_points(document(request=""), issue)["request"], issue)
        with self.assertRaises(lean_points.Wrong):
            lean_points.parse_points(document(request="Add nothing."), issue)


class Shown(unittest.TestCase):
    """shown.md says for every point what shows it, or why nothing does."""

    def test_the_three_forms_read(self):
        found = lean_points.parse_shown("P1: tests/t.py::a, tests/t.py::b[x,y]\nP2: not done: no network\n"
                                        "P3: no test: a comment\n", points("a", "b", "c"))
        self.assertEqual(found["P1"], {"tests": ["tests/t.py::a", "tests/t.py::b[x,y]"]})
        self.assertEqual(found["P2"], {"not_done": "no network"})
        self.assertEqual(found["P3"], {"no_test": "a comment"})

    def test_a_title_in_words_may_hold_a_comma_or_a_semicolon(self):
        line = "P1: t/a.test.js::joins words, in lower case; always, t/b.test.js::b; changes: t/o.test.js::one, two"
        self.assertEqual(lean_points.parse_shown(line, points("a"))["P1"], {
            "tests": ["t/a.test.js::joins words, in lower case; always", "t/b.test.js::b"],
            "changes": ["t/o.test.js::one, two"]})
        for bad in ("P1: t.py::a, b", "P1: t.py::a; b", "P1: t.rs::a, b", "P1: a.js::x; drops: b.js::y", "P1: a, b"):
            with self.assertRaises(lean_points.Wrong, msg=bad):
                lean_points.parse_shown(bad, points("a"))

    def test_old_tests_a_point_changes_or_removes_are_handed_on(self):
        found = lean_points.parse_shown("P1: t.py::a; changes: old.py::b; removes: old.py::c, old.py::d",
                                        points("a"))
        self.assertEqual(found["P1"], {"tests": ["t.py::a"], "changes": ["old.py::b"],
                                       "removes": ["old.py::c", "old.py::d"]})
        for bad in ("P1: t.py::a; drops: old.py::b", "P1: t.py::a; changes:", "P1: t.py::a; changes: old",
                    "P1: t.py::a; removes: o.py::b; removes: o.py::c"):
            with self.assertRaises(lean_points.Wrong, msg=bad):
                lean_points.parse_shown(bad, points("a"))

    def test_what_does_not_read_is_refused(self):
        for bad in ("", "P1: done", "P1: not done:", "P2: tests/t.py::a", "P1: t.py::a\nP1: t.py::b", "all done"):
            with self.assertRaises(lean_points.Wrong, msg=bad):
                lean_points.parse_shown(bad, points("a"))


if __name__ == "__main__":
    unittest.main()
