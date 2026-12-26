"""docs/runs.json, the README's measured-run text, the Supported agents table and dry_run.py report's witness line."""
import contextlib
import importlib.util
import io
import json
import os
import re
import stat
import tempfile
import unittest
from unittest import mock

from helpers import run_script
from test_dry_run import Sandbox

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("build_packaging", os.path.join(ROOT, "tools", "build_packaging.py"))
packaging = importlib.util.module_from_spec(spec)
spec.loader.exec_module(packaging)
UNMEASURED = "unmeasured"
FIELDS = ("id", "run", "led_by", "date", "tool", "tool_version", "platform", "case", "permission_mode",
          "items_merged", "items_total", "report", "checks_passed", "checks_total", "tokens", "cost_usd", "wall_clock",
          "calls_denied", "run_by", "source")
FIGURES = ("tokens", "cost_usd", "wall_clock")


def read(*path):
    """Return a repo file's text."""
    with open(os.path.join(ROOT, *path), encoding="utf-8") as handle:
        return handle.read()


def load_runs():
    """Return docs/runs.json's list of runs."""
    return json.loads(read("docs", "runs.json"))["runs"]


class RunsFile(unittest.TestCase):
    """Every measured run is one entry that says where it comes from."""

    def test_every_entry_has_every_field_and_says_unmeasured_where_it_has_no_number(self):
        runs = load_runs()
        self.assertEqual(len({run["id"] for run in runs}), len(runs))
        for run in runs:
            self.assertEqual(tuple(run)[:len(FIELDS)], FIELDS, run["id"])
            self.assertTrue(re.fullmatch(r"\d{4}-\d{2}-\d{2}", run["date"]), run["id"])
            for key in ("tokens", "cost_usd", "items_merged", "checks_passed", "calls_denied"):
                self.assertTrue(run[key] == UNMEASURED or type(run[key]) in (int, float), (run["id"], key))
            for key in FIELDS:
                self.assertNotEqual(run[key], "", (run["id"], key))
            self.assertLessEqual(run["checks_passed"] if run["checks_passed"] != UNMEASURED else 0,
                                 run["checks_total"] if run["checks_total"] != UNMEASURED else 99)

    def test_a_source_is_a_record_file_name_and_never_a_link_or_a_path(self):
        for run in load_runs():
            self.assertRegex(run["source"], r"^\d{4}-\d{2}-\d{2}-[a-z0-9-]+\.md$", run["id"])
        self.assertNotRegex(read("docs", "runs.json"), r"https?://|/home/|/tmp/")


class MeasuredText(unittest.TestCase):
    """The README's measured-run paragraph is generated from runs.json; nothing outside its markers is checked."""

    def check(self, readme):
        """Run build_packaging --check against this README text; return (exit status, what it printed)."""
        real = packaging.read
        out = io.StringIO()
        with mock.patch.object(packaging, "read", lambda path: readme if path.endswith("overview.md") else real(path)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            return packaging.main(["--check", "--base", "HEAD"]), out.getvalue()

    def test_the_paragraph_is_current_and_its_figures_are_counted_from_the_runs(self):
        runs = load_runs()
        text = packaging.runs_paragraph(runs)
        self.assertIn(packaging.runs_paragraph(runs), read("docs/overview.md"))
        passed = sum(run["report"] == "PASS" for run in runs)
        self.assertIn(f"{passed} of the {len(runs)} ended pass", text)
        self.assertIn(f"{len(runs)} live dry runs", text)
        fake = [dict(run, led_by="agent", date="2030-01-02") for run in runs[:2]] + \
            [dict(runs[0], led_by="driver", date="2030-01-01")]
        self.assertIn("1 led by the driver (2030-01-01) and 2 led by an agent (2030-01-02)",
                      packaging.runs_paragraph(fake))

    def test_each_number_of_runs_written_by_hand_is_the_number_in_runs_json(self):
        runs = load_runs()
        for path, said in (("docs/overview.md", r"live runs with Claude Code \((\d+), listed"),
                           ("docs/getting-started.md", r"lists (\d+) live dry runs"),
                           ("docs/dry-runs.md", r"of the (\d+) runs")):
            with self.subTest(path):
                self.assertEqual(re.findall(said, read(path)), [str(len(runs))])

    def test_one_figure_changed_by_hand_inside_the_markers_fails_check(self):
        readme = read("docs/overview.md")
        self.assertIn("8 of the 28 ended pass", readme)
        code, out = self.check(readme.replace("8 of the 28 ended pass", "9 of the 28 ended pass"))
        self.assertEqual(code, 1)
        self.assertIn("out of date: docs/overview.md", out)

    def test_numbers_outside_the_markers_are_never_refused(self):
        code, out = self.check(read("docs/overview.md") + "\nPort 8080, 500 lines, python 3.14, 99 runs on 2031-01-01.\n")
        self.assertEqual(code, 0, out)

    def test_a_run_added_to_runs_json_changes_the_paragraph_and_nothing_else_is_counted_by_hand(self):
        runs = load_runs()
        self.assertNotEqual(packaging.runs_paragraph(runs), packaging.runs_paragraph(runs + [dict(runs[0], id="x")]))


class SupportedAgents(unittest.TestCase):
    """vendors.json holds the last witnessed dry run or "not witnessed", and the README table is generated from it."""

    def test_a_witness_matches_the_run_it_names_and_every_other_tool_is_not_witnessed(self):
        runs = {run["id"]: run for run in load_runs()}
        vendors = json.loads(read("tools", "vendors.json"))
        for name in ("claude", "cursor", "codex", "devin", "droid", "kimi", "goose", "antigravity"):
            self.assertIn(name, vendors)
        witnessed = []
        for name, vendor in vendors.items():
            seen = vendor["witnessed"]
            if seen == "not witnessed":
                continue
            witnessed.append(name)
            run = runs[seen["run"]]
            self.assertEqual((seen["date"], seen["version"], seen["result"], seen["platform"], seen["by"]),
                             (run["date"], f"{run['tool']} {run['tool_version']}", run["report"], run["platform"],
                              run["run_by"]), name)
            self.assertEqual(set(seen), {"date", "version", "platform", "result", "by", "how", "run"})
            self.assertEqual(run["run_by"], "owner")
            self.assertEqual(vendor["display"], run["tool"], name)
        self.assertEqual(witnessed, ["claude"])

    def test_the_table_says_not_witnessed_for_a_tool_nobody_ran(self):
        table = packaging.agents_table({"a": {"display": "Alpha", "witnessed": "not witnessed"},
                                        "b": {"display": "Beta", "witnessed": {
                                            "date": "2026-01-02", "version": "Beta 1.0.0", "result": "PASS",
                                            "by": "someone", "platform": "Linux", "how": "by hand", "run": "r1"}},
                                        "c": {"manifest": "x.json"}})
        self.assertIn("| Alpha | not witnessed | none |", table)
        self.assertIn("| Beta | PASS on 2026-01-02, Beta 1.0.0, Linux, by someone (by hand) |", table)
        self.assertNotIn("manifest", table)

    def test_a_witness_with_no_how_is_refused_by_build_packaging(self):
        vendors = json.loads(read("tools", "vendors.json"))
        del vendors["claude"]["witnessed"]["how"]
        with self.assertRaisesRegex(ValueError, "needs a \"how\""):
            packaging.agents_table(vendors)
        real = packaging.read
        text = json.dumps(vendors)
        err = io.StringIO()
        with mock.patch.object(packaging, "read", lambda path: text if path.endswith("vendors.json") else real(path)), \
                contextlib.redirect_stderr(err):
            self.assertEqual(packaging.main(["--check", "--base", "HEAD"]), 1)
        self.assertIn("needs a", err.getvalue())

    def test_the_readme_table_lists_every_tool_and_is_current(self):
        readme = read("docs/overview.md")
        table = readme.split(packaging.TABLE_BEGIN)[1].split(packaging.TABLE_END)[0]
        for name in ("Claude Code", "Cursor", "Codex", "Devin", "Factory Droid", "Kimi Code", "Goose", "Antigravity",
                     "Gemini CLI", "OpenCode", "GitHub Copilot"):
            self.assertRegex(table, rf"\| {name} \| ")
        self.assertEqual(table.count("not witnessed"), 10)
        self.assertEqual(packaging.expected()["docs/overview.md"], readme)

    def test_check_refuses_a_hand_edited_table_and_a_readme_without_the_markers(self):
        real = packaging.read
        edited = read("docs/overview.md").replace("| Cursor | not witnessed |", "| Cursor | PASS on 2026-12-09 |", 1)
        self.assertNotEqual(edited, read("docs/overview.md"))
        for text, error in ((edited, "out of date: docs/overview.md"), ("# Title\n", "needs the lines")):
            def fake(path, text=text):
                """Return the edited README for the README path and the real text for any other."""
                return text if os.path.basename(path) == "overview.md" else real(path)
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.object(packaging, "read", fake), contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                code = packaging.main(["--check", "--base", "HEAD"])
            self.assertEqual(code, 1)
            self.assertIn(error, out.getvalue() + err.getvalue())


class WitnessLine(Sandbox):
    """dry_run.py report ends with one line to paste into an issue."""

    def setUp(self):
        """Start a dry run in a fresh folder and play the agent's stages through: only then is there a witness."""
        self.begin()
        self.complete()

    def lines(self, *args):
        """Return the report's witness lines."""
        code, out, err = run_script("dry_run.py", "report", *args, env=self.person)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(out.splitlines()[-1].split(":")[0], "witness")
        return [line for line in out.splitlines() if line.startswith("witness:")]

    def test_the_line_names_tool_version_case_result_and_date(self):
        line, = self.lines("--tool-version", "2.1.336")
        self.assertRegex(line, r"^witness: tool=Claude Code; version=2\.1\.336; case=word-count; result=pass; "
                               r"date=\d{4}-\d{2}-\d{2}$")

    def test_another_tool_with_no_version_given_says_unmeasured_and_odd_characters_are_dropped(self):
        line, = self.lines("--tool", "Codex\nCLI;x=y")
        self.assertEqual(line.split("; ")[:2], ["witness: tool=CodexCLIxy", "version=unmeasured"])

    @unittest.skipIf(os.name == "nt", "the stand-in claude is a shell script")
    def test_the_version_of_claude_code_is_read_from_claude_version(self):
        with tempfile.TemporaryDirectory() as folder:
            shim = os.path.join(folder, "claude")
            with open(shim, "w", encoding="utf-8") as handle:
                handle.write("#!/bin/sh\necho '2.7.8 (Claude Code)'\n")
            os.chmod(shim, os.stat(shim).st_mode | stat.S_IXUSR)
            self.person["PATH"] = folder + os.pathsep + os.environ["PATH"]
            self.assertIn("version=2.7.8;", self.lines()[0])
            with open(shim, "w", encoding="utf-8") as handle:
                handle.write("#!/bin/sh\necho 'no version here'\n")
            self.assertIn("version=unmeasured;", self.lines()[0])


if __name__ == "__main__":
    unittest.main()
