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
FIELDS = ("id", "run", "led_by", "date", "tool", "tool_version", "platform", "model", "case", "permission_mode",
          "items_merged", "items_total", "report", "checks_passed", "checks_total", "tokens", "cost_usd", "wall_clock",
          "calls_denied", "run_by", "source")
FIGURES = ("tokens", "cost_usd", "wall_clock")
MEASURED = re.compile(r"<!-- measured-runs:begin -->(.*?)<!-- measured-runs:end -->", re.S)


def read(*path):
    """Return a repo file's text."""
    with open(os.path.join(ROOT, *path), encoding="utf-8") as handle:
        return handle.read()


def load_runs():
    """Return docs/runs.json's list of runs."""
    return json.loads(read("docs", "runs.json"))["runs"]


def measured_text(path):
    """Return the text between a file's measured-runs markers; fail when it has none."""
    found = MEASURED.search(read(*path.split("/")))
    if not found:
        raise AssertionError(f"{path} has no measured-runs:begin and measured-runs:end lines")
    return found.group(1)


def known_figures(runs):
    """Return (numbers, dates, versions) that runs.json holds, plus the counts of runs a text may name."""
    numbers = {float(len(runs))}
    for key in ("led_by", "report"):
        for value in {run[key] for run in runs}:
            numbers.add(float(sum(run[key] == value for run in runs)))
    for run in runs:
        for key in ("run", "items_merged", "items_total", "checks_passed", "checks_total", "tokens", "cost_usd"):
            if run[key] != UNMEASURED:
                numbers.add(float(run[key]))
        numbers.update(float(digits) for digits in re.findall(r"\d+", run["wall_clock"]))
    return numbers, {run["date"] for run in runs}, {run["tool_version"] for run in runs}


def refused_figures(text, runs):
    """Return what in a measured-run text has no entry in runs: its numbers, dates and versions."""
    numbers, dates, versions = known_figures(runs)
    text = re.sub(r"<!--.*?-->|`[^`]*`", "", text, flags=re.S)
    text = re.sub(r"\]\([^)]*\)", "]", text)
    found = [day for day in re.findall(r"\d{4}-\d{2}-\d{2}", text) if day not in dates]
    text = re.sub(r"\d{4}-\d{2}-\d{2}", "", text)
    found += [one for one in re.findall(r"\d+\.\d+\.\d+", text) if one not in versions]
    text = re.sub(r"\d+\.\d+\.\d+", "", text)
    return found + [one for one in re.findall(r"\d[\d,]*(?:\.\d+)?", text) if float(one.replace(",", "")) not in numbers]


def refused_averages(text, runs):
    """Return each average, mean or median in a text that names fewer runs than it claims, or none."""
    measured = min(sum(run[key] != UNMEASURED for run in runs) for key in FIGURES)
    refused = []
    for found in re.finditer(r"\b(average|mean|median)\b([^.]*)", text):
        named = re.search(r"of (\d+) runs", found.group(2))
        if not named or int(named.group(1)) > measured:
            refused.append(found.group(0))
    return refused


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
    """A number in the measured-run text needs an entry in runs.json."""

    def test_the_readme_and_the_dry_run_table_hold_only_numbers_that_runs_json_has(self):
        for path in ("README.md", "docs/dry-runs.md"):
            self.assertEqual(refused_figures(measured_text(path), load_runs()), [], path)

    def test_a_number_a_date_or_a_version_with_no_entry_is_refused(self):
        runs = load_runs()
        for text, refused in (("It took 99 min 5 s.", ["99"]), ("A cost of 5.5355 USD.", ["5.5355"]),
                              ("On 2026-01-01.", ["2026-01-01"]), ("Claude Code 9.9.9.", ["9.9.9"]),
                              ("5,025,882 tokens in 12 runs", []), ("5,025,883 tokens", ["5,025,883"])):
            self.assertEqual(refused_figures(text, runs), refused, text)

    def test_a_figure_in_code_or_a_link_target_is_not_read_as_a_claim(self):
        self.assertEqual(refused_figures("Item `W001` in [runs](docs/runs-42.json).", load_runs()), [])

    def test_an_average_must_name_the_runs_it_comes_from_and_not_more_than_have_the_figure(self):
        runs = load_runs()
        measured = min(sum(run[key] != UNMEASURED for run in runs) for key in FIGURES)
        self.assertGreater(measured, 1)
        self.assertEqual(refused_averages(f"The average of {measured} runs was 3 min.", runs), [])
        self.assertEqual(len(refused_averages(f"The average of {measured + 1} runs was 3 min.", runs)), 1)
        self.assertEqual(len(refused_averages("The average cost was 3 USD.", runs)), 1)
        self.assertEqual(refused_averages("It is one run, not a typical figure.", runs), [])
        for path in ("README.md", "docs/dry-runs.md"):
            self.assertEqual(refused_averages(measured_text(path), runs), [], path)


class SupportedAgents(unittest.TestCase):
    """vendors.json holds the last witnessed dry run or "not witnessed", and the README table is generated from it."""

    def test_a_witness_matches_the_run_it_names_and_every_other_tool_is_not_witnessed(self):
        runs = {run["id"]: run for run in load_runs()}
        vendors = json.loads(read("tools", "vendors.json"))
        for name in ("claude", "cursor", "copilot", "codex", "devin", "droid", "kimi", "openhands", "grok", "goose",
                     "antigravity"):
            self.assertIn(name, vendors)
        witnessed = []
        for name, vendor in vendors.items():
            seen = vendor["witnessed"]
            if seen == "not witnessed":
                continue
            witnessed.append(name)
            run = runs[seen["run"]]
            self.assertEqual((seen["date"], seen["version"], seen["result"]),
                             (run["date"], f"{run['tool']} {run['tool_version']}", run["report"]), name)
            self.assertEqual(set(seen), {"date", "version", "result", "by", "run"})
            self.assertEqual(vendor["display"], run["tool"], name)
        self.assertEqual(witnessed, ["claude"])

    def test_the_table_says_not_witnessed_for_a_tool_nobody_ran(self):
        table = packaging.agents_table({"a": {"display": "Alpha", "witnessed": "not witnessed"},
                                        "b": {"display": "Beta", "witnessed": {
                                            "date": "2026-01-02", "version": "Beta 1.0.0", "result": "PASS",
                                            "by": "someone", "run": "r1"}},
                                        "c": {"manifest": "x.json"}})
        self.assertIn("| Alpha | not witnessed | none |", table)
        self.assertIn("| Beta | PASS on 2026-01-02, Beta 1.0.0, by someone |", table)
        self.assertNotIn("manifest", table)

    def test_the_readme_table_lists_every_tool_and_is_current(self):
        readme = read("README.md")
        table = readme.split(packaging.TABLE_BEGIN)[1].split(packaging.TABLE_END)[0]
        for name in ("Claude Code", "Cursor", "Copilot", "Codex", "Devin", "Factory Droid", "Kimi Code", "OpenHands",
                     "Grok", "Goose", "Antigravity"):
            self.assertRegex(table, rf"\| {name} \| ")
        self.assertEqual(table.count("not witnessed"), 10)
        self.assertEqual(packaging.expected()["README.md"], readme)

    def test_check_refuses_a_hand_edited_table_and_a_readme_without_the_markers(self):
        real = packaging.read
        edited = read("README.md").replace("| Cursor | not witnessed |", "| Cursor | PASS on 2026-12-09 |", 1)
        self.assertNotEqual(edited, read("README.md"))
        for text, error in ((edited, "out of date: README.md"), ("# Title\n", "needs the lines")):
            def fake(path, text=text):
                """Return the edited README for the README path and the real text for any other."""
                return text if os.path.basename(path) == "README.md" else real(path)
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.object(packaging, "read", fake), contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                code = packaging.main(["--check", "--base", "HEAD"])
            self.assertEqual(code, 1)
            self.assertIn(error, out.getvalue() + err.getvalue())


class WitnessLine(Sandbox):
    """dry_run.py report ends with one line to paste into an issue."""

    def setUp(self):
        """Start a dry run in a fresh folder."""
        self.begin()

    def lines(self, *args):
        """Return the report's witness lines."""
        code, out, err = run_script("dry_run.py", "report", *args, env=self.env)
        self.assertEqual(code, 1, out + err)
        self.assertEqual(out.splitlines()[-1].split(":")[0], "witness")
        return [line for line in out.splitlines() if line.startswith("witness:")]

    def test_the_line_names_tool_version_case_result_and_date(self):
        line, = self.lines("--tool-version", "2.1.336")
        self.assertRegex(line, r"^witness: tool=Claude Code; version=2\.1\.336; case=word-count; result=FAIL; "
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
            self.env["PATH"] = folder + os.pathsep + os.environ["PATH"]
            self.assertIn("version=2.7.8;", self.lines()[0])
            with open(shim, "w", encoding="utf-8") as handle:
                handle.write("#!/bin/sh\necho 'no version here'\n")
            self.assertIn("version=unmeasured;", self.lines()[0])


if __name__ == "__main__":
    unittest.main()
