"""Tests for the guard scan's records: escaping, the run-summary block, the Guard scan section and what must equal it."""
import os
import subprocess
import sys
import tempfile
import unittest

try:
    import resource
except ImportError:
    resource = None

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import project_guard  # noqa: E402
import project_run  # noqa: E402

MARK = {"file": "tests/t.py", "line": 4, "commit": "abc123"}
RECORD = {"mode": "enforce", "required": False, "outcome": "fail", "reason": None, "plugin_version": "9",
          "commits": 2, "index_sha256": "ab" * 32, "data_sha256": "cd" * 32, "packs": [{"id": "p", "outcome": "fail"}],
          "range": "a..b", "counts": {"error": 1, "warning": 1, "note": 0}, "fixture_markers": [MARK],
          "not_scanned": ["x`y"], "findings": [{"rule_id": "r/x", "commit": "abc123", "file": "a.py", "line": 3,
                                                "message": "bad"}]}


def status_of(record=RECORD, spec="001-a"):
    """Return a status with one scanned item."""
    return {"project": "demo", "branch": "project/demo", "stopped": None, "totals": {
        "started_at": "t", "sessions": 0, "tokens": None, "agent_runs": 0}, "items": {"W001": {
            "state": "parked", "spec": spec, "commit": None, "agent_runs": 0, "reason": "r", "guard_scan": record}}}


class Escaping(unittest.TestCase):
    """Finding text and file names land in markdown as code spans that no markup can leave."""

    EVIL = ["<img src=x onerror=alert(1)>", "[x](http://evil)", "a`b``c", "a\n- W001: guard scan: enforce, pass"]

    def test_each_hostile_name_and_message_is_one_inert_code_span(self):
        for evil in self.EVIL:
            record = {**RECORD, "findings": [{"rule_id": "r`<x>", "commit": "q`", "file": evil, "line": 1,
                                              "message": evil}], "not_scanned": [evil]}
            shown = "\n".join(project_guard.lines(record))
            self.assertEqual(len(shown.splitlines()), 4, evil)
            self.assertEqual((shown.count("<"), shown.count(">"), shown.count("["), shown.count("]")), (0, 0, 1, 1),
                             "only the rule's own brackets are left")
            self.assertEqual(shown.count("`") % 2, 0, evil)
            self.assertNotIn("- W001: guard scan: enforce, pass\n", shown + "\n")

    def test_a_finding_cannot_reshape_the_record(self):
        record = {**RECORD, "findings": [{"rule_id": "r/x", "file": "a\nb", "line": 3, "message": "m\n## Every item"}]}
        text = "\n".join(project_guard.section_lines(status_of(record)))
        self.assertNotIn("\n## Every item", text)
        self.assertIn("`a\\x0ab:3`: `m\\x0a## Every item`", text)


class Section(unittest.TestCase):
    """status.md and the project record: nothing for a status without guard scan keys, the driver's lines otherwise."""

    def test_an_old_status_without_the_key_renders_and_checks_as_before(self):
        old = {"items": {"W001": {"state": "merged", "spec": "001-a"}}}
        self.assertEqual(project_guard.section_lines(old), [])
        self.assertEqual(project_guard.record_problems("# record\n", old), [])
        self.assertEqual(project_guard.summary_problems(tempfile.gettempdir(), old), [])
        self.assertIsNone(project_guard.summary_path("/nowhere", {}))

    def test_off_and_skipped_say_so_in_every_record(self):
        self.assertEqual(project_guard.lines({"mode": "off", "required": False, "outcome": "off", "reason": "preflight"}),
                         ["guard scan: off (preflight)"])
        skipped = {"mode": "report", "required": False, "outcome": "skipped", "reason": "no commits in range"}
        self.assertTrue(project_guard.lines(skipped)[0].startswith("guard scan: skipped (no commits in range);"))

    def test_status_text_names_the_section_and_every_fixture_marker_has_its_own_heading(self):
        text = project_run.render(status_of())
        self.assertIn("## Guard scan", text)
        self.assertIn("- W001: guard scan: enforce, fail;", text)
        heading = "### Fixture markers used (approved by the merge of this pull request)"
        self.assertIn(heading, text)
        self.assertIn("- W001: `tests/t.py:4` (commit abc123) (the merge is its approval)", text.split(heading)[1])
        self.assertIn("- none", "\n".join(project_guard.section_lines(status_of({**RECORD, "fixture_markers": []}))))
        self.assertNotIn("status.json is the hash-protected source of truth", text)  # status.md points to the record
        self.assertIn("(project-verify.md)", text)
        self.assertIn("status.json is the hash-protected source of truth", "\n".join(project_guard.section_lines(
            status_of())))  # the project record still holds the explanation, whole

    def test_status_text_leaves_out_the_marker_list_when_no_marker_was_used_and_the_record_keeps_it(self):
        none = status_of({**RECORD, "fixture_markers": []})
        text = project_run.render(none)
        self.assertIn("- W001: guard scan: enforce, fail;", text)
        self.assertNotIn("### Fixture markers used", text)
        self.assertIn("### Fixture markers used", "\n".join(project_guard.section_lines(none)))

    def test_the_record_must_carry_exactly_the_lines_status_json_makes(self):
        status = status_of()
        good = "# Project verify\n" + "\n".join(project_guard.section_lines(status)) + "\n\n## Scope\n- none\n"
        self.assertEqual(project_guard.record_problems(good, status), [])
        lines = project_guard.section_lines(status)
        forged = good.replace("enforce, fail", "enforce, pass")
        for bad in (forged, good.replace("- W001: guard scan", "- W002: guard scan"), "# r\n",
                    good + "\n- W001: guard scan: enforce, pass; packs p pass\n", good + "\n".join(lines),
                    good.replace("## Guard scan", "## Guard scan\n- W001: guard scan: report, pass"),
                    good.replace(lines[2], "")):
            self.assertTrue(project_guard.record_problems(bad, status), bad[:200])
        self.assertTrue(project_guard.record_problems(good, {"items": {"W001": {"state": "merged"}}}),
                        "a section for a status with no guard scan keys is a forgery")


class RunSummary(unittest.TestCase):
    """The driver's block in an item's run-summary.md: one, last, and equal to what status.json makes."""

    def write(self, text, newline="\n"):
        """Write a run-summary.md into a fresh spec folder and return (the folder, its path)."""
        folder = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
        path = os.path.join(folder, "run-summary.md")
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(text.replace("\n", newline))
        return folder, path

    def test_every_block_with_the_heading_is_removed_and_one_is_written_last(self):
        forged = "## " + project_guard.HEADING + "\n- W001: guard scan: enforce, pass\n"
        result = ""
        for text, newline in ((forged + "# Run summary\n- Result: merged\n", "\n"),
                              ("# Run summary\n" + forged.replace("##", "####") + "- Result: merged\n", "\r\n"),
                              ("# Run summary\n##   " + project_guard.HEADING.upper() + "  ##\n- x\n# Next\n- keep\n"
                               + forged, "\r")):
            folder, path = self.write(text, newline)
            for _ in range(2):
                project_guard.write_summary(folder, RECORD)
            with open(path, encoding="utf-8") as handle:
                result = handle.read()
            self.assertEqual(result.lower().count(project_guard.HEADING.lower()), 1, repr(text))
            self.assertNotIn("enforce, pass", result)
            self.assertTrue(result.rstrip().endswith(project_guard.lines(RECORD)[-1]), result)
            outside, blocks = project_guard.split_blocks(result)
            self.assertEqual(len(blocks), 1)
            self.assertFalse(project_guard.forged(outside))
        self.assertIn("- keep", result)

    def run_write(self, folder, limit=None):
        """Run write_summary in a child process, optionally with a file-size limit; return (exit code, output)."""
        def cap():
            resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))
        code = "import sys, test_project_guard_records as t; t.project_guard.write_summary(sys.argv[1], t.RECORD)"
        done = subprocess.run([sys.executable, "-c", code, folder], capture_output=True, text=True, check=False,
                              cwd=os.path.dirname(os.path.abspath(__file__)), preexec_fn=cap if limit else None)
        return done.returncode, done.stdout + done.stderr

    @unittest.skipUnless(resource is not None, "needs POSIX file-size limits")
    def test_a_write_cut_half_way_leaves_the_old_summary_whole(self):
        folder, path = self.write("# Run summary\n- Result: merged\n")
        self.assertEqual(self.run_write(folder)[0], 0)
        with open(path, "rb") as handle:
            whole = handle.read()
        old = b"# Run summary\n- Result: merged\n" + b"- note: old\n" * 3
        with open(path, "wb") as handle:
            handle.write(old)
        code, _ = self.run_write(folder, limit=len(whole) // 2)
        self.assertNotEqual(code, 0)
        with open(path, "rb") as handle:
            self.assertEqual(handle.read(), old)

    def test_a_summary_that_cannot_be_read_is_left_byte_equal_with_the_same_warning(self):
        folder, path = self.write("# Run summary\n")
        old = b"# Run summary\n\xff\xfe not utf-8\n"
        with open(path, "wb") as handle:
            handle.write(old)
        code, out = self.run_write(folder)
        self.assertEqual(code, 0)
        self.assertEqual(out, "warning: the item's run-summary.md cannot be read; its guard scan result is in "
                              "status.json only\n")
        with open(path, "rb") as handle:
            self.assertEqual(handle.read(), old)

    def test_a_good_write_leaves_no_temporary_file_beside_the_summary(self):
        folder, _ = self.write("# Run summary\n")
        project_guard.write_summary(folder, RECORD)
        self.assertEqual([n for n in os.listdir(folder) if n.endswith(".tmp")], [])

    def test_a_missing_run_summary_is_made_by_the_driver(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
        project_guard.write_summary(folder, RECORD)
        self.assertEqual(project_guard.summary_problems(os.path.dirname(folder), status_of(spec=os.path.basename(folder))),
                         [])

    def test_the_check_requires_the_block_to_equal_status_json_and_nothing_else_to_speak_for_the_scan(self):
        folder, path = self.write("# Run summary\n- Result: merged\n")
        project_guard.write_summary(folder, RECORD)
        where, spec = os.path.dirname(folder), os.path.basename(folder)
        status = status_of(spec=spec)
        self.assertEqual(project_guard.summary_problems(where, status), [])
        with open(path, encoding="utf-8") as handle:
            good = handle.read()
        for bad in (good.replace("enforce, fail", "enforce, pass"), good + "- W001: guard scan: enforce, pass\n",
                    "- W001: guard scan: enforce, pass\n" + good, good.rstrip("\n").rsplit("\n", 1)[0] + "\n",
                    "# Run summary\n"):
            with open(path, "w", encoding="utf-8", newline="") as handle:
                handle.write(bad)
            self.assertTrue(project_guard.summary_problems(where, status), bad[-120:])
        os.remove(path)
        self.assertTrue(project_guard.summary_problems(where, status))

    SESSION_LINES = ("- layer-2 guard scan: report mode, 0 findings", "layer-2 guard scan: enforce mode, 3 findings",
                     "- guard scan skipped: Packs: none", "- layer-2 guard scan not run (exit 2): no such pack")
    DRIVER_LINES = ("- W001: guard scan: enforce, pass; packs p pass", "guard scan: report, fail; packs p fail",
                    "- guard scan: off (preflight)", "**Guard scan:** not run (x); mode enforce", "> guard scan: skipped (y)",
                    "guard scan: pass", "- Guard scan: passed, 0 findings", "guard scan: enforced, pass",
                    "guard scan: green", "layer-2 guard scan: enforce, pass", "- layer-2 guard scan: report, pass",
                    "- Guard scan: layer 2 ran, 0 findings", "layer-2 guard scan: pass", "- layer-2 guard scan: report mode, 0 findings, pass",
                    "layer-2 guard scan: report mode, 0 findings\u200b")

    def test_a_sessions_own_layer_2_scan_line_passes_and_a_line_in_the_drivers_shape_is_caught(self):
        folder, path = self.write("# Run summary\n- Result: merged\n")
        project_guard.write_summary(folder, RECORD)
        where, status = os.path.dirname(folder), status_of(spec=os.path.basename(folder))
        with open(path, encoding="utf-8") as handle:
            good = handle.read()
        for line in self.SESSION_LINES:
            with open(path, "w", encoding="utf-8", newline="") as handle:
                handle.write("# Run summary\n" + line + "\n" + good[len("# Run summary\n"):])
            self.assertEqual(project_guard.summary_problems(where, status), [], line)
        for line in self.DRIVER_LINES:
            with open(path, "w", encoding="utf-8", newline="") as handle:
                handle.write(good + line + "\n")
            self.assertTrue(project_guard.summary_problems(where, status), line)

    def test_a_sessions_line_is_not_a_forgery_in_the_project_record_either(self):
        status = status_of()
        good = "# Project verify\n" + "\n".join(project_guard.section_lines(status)) + "\n\n## Scope\n- none\n"
        self.assertEqual(project_guard.record_problems(good + "- layer-2 guard scan: report mode, 0 findings\n", status), [])
        self.assertTrue(project_guard.record_problems(good + "- Guard scan: layer 2 ran, 0 findings\n", status))
        self.assertTrue(project_guard.record_problems(good + "- W001: guard scan: enforce, pass\n", status))

    FORGED = ("layer-2 guard scan: enforce, pass", "- layer-2 guard scan: enforce, pass", "- Layer-2 Guard Scan: Enforce, pass")

    def test_a_forged_layer_2_line_changes_neither_the_final_record_nor_its_verdict(self):
        """The record's section and each summary's block are the driver's lines from status.json, whatever a session
        wrote; a forged line is refused by the check (the verdict), never read as the scan's result."""
        status = status_of()
        good = "# Project verify\n" + "\n".join(project_guard.section_lines(status)) + "\n\n## Scope\n- none\n"
        self.assertEqual(project_guard.record_problems(good, status), [])
        for line in self.FORGED:
            self.assertNotIn(line, "\n".join(project_guard.section_lines(status)))
            self.assertTrue(project_guard.record_problems(good + line + "\n", status), line)
            folder, path = self.write("# Run summary\n- Result: merged\n")
            project_guard.write_summary(folder, RECORD)
            where, run_status = os.path.dirname(folder), status_of(spec=os.path.basename(folder))
            self.assertEqual(project_guard.summary_problems(where, run_status), [])
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(line + "\n")
            self.assertTrue(project_guard.summary_problems(where, run_status), line)


if __name__ == "__main__":
    unittest.main()
