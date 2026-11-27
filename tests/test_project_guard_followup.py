"""Tests for the G3 follow-ups: near-miss preflight lines, how forged lines are matched, fingerprints, resume."""
import json
import os
import re
import sys
import tempfile
import unittest

from guard_fixtures import AWS, GitCase
from helpers import SCRIPTS, run_script
from test_project_run import preflight

sys.path.insert(0, SCRIPTS)
import check_backlog  # noqa: E402
import project_guard  # noqa: E402
import project_guard_run  # noqa: E402
import project_run  # noqa: E402

TEMPLATE = os.path.join(os.path.dirname(SCRIPTS), "skills", "rules", "templates", "project-preflight.md")
NEAR = ["Guard scan: enforce", "* Guard scan: enforce", "- guard scan: enforce", "- Guard Scan: enforce",
        "- Guard  scan: enforce", "- Guard scan : enforce", "-Guard scan enforce", "- Guard scan = enforce",
        "Guard scan required: yes", "- guard scan required: yes", "- Guard scan  required: yes",
        "- Guard-scan: enforce", "- Guard_scan_required: yes", "  Guard scan: report"]


class NearMiss(unittest.TestCase):
    """A line that names the guard scan but is not in the accepted form is an error, never the default."""

    def test_each_near_miss_is_a_preflight_error_for_the_driver_and_a_finding_before_approval(self):
        for line in NEAR:
            text = preflight() + line + "\n"
            with self.assertRaises(project_run.Refused, msg=line) as caught:
                project_run.read_preflight(text)
            self.assertIn("looks like a Guard scan line", str(caught.exception), line)
            self.assertEqual(len(check_backlog.guard_scan_findings(text)), 1, line)

    def test_the_accepted_forms_and_other_lines_are_not_flagged(self):
        for line in ("- Guard scan: enforce", "- Guard scan required: yes", "-   Guard scan: off",
                     "- Guardrails: none · Policies: none", "- Guardrails: repo · Policies: x",
                     "- Guardrails required: yes", "- Budget: per item 80 agent runs · Guard scan: report",
                     "The guard scan runs at merge.", "Guard scans each commit.", "  Optional: the guard scan is on.",
                     "- Note: Guard scan: report is the default", "`guard scan: not run`. Enforce always parks.",
                     "> quoted guard scan text"):
            text = preflight() + line + "\n"
            self.assertEqual(check_backlog.guard_scan_findings(text), [], line)
            project_run.read_preflight(text)

    def test_the_template_and_the_dry_run_case_still_pass(self):
        with open(TEMPLATE, encoding="utf-8") as handle:
            self.assertEqual(check_backlog.guard_scan_findings(handle.read()), [])
        case = os.path.join(os.path.dirname(SCRIPTS), "scripts", "dry_run_cases", "project-three-items",
                            "project-folder", "preflight.md")
        with open(case, encoding="utf-8") as handle:
            text = handle.read()
        self.assertEqual(check_backlog.guard_scan_findings(text), [])
        self.assertEqual(project_run.read_preflight(text)["guard_scan"], "report")

    def test_check_refuses_the_folder_before_approval(self):
        with tempfile.TemporaryDirectory() as folder:
            findings = check_backlog.check_folder(folder, os.path.join(folder, "settings.md"))
        self.assertTrue(findings[1], "an empty folder has findings; the near-miss test is in check_folder's list")
        source = open(check_backlog.__file__, encoding="utf-8").read()
        self.assertIn('guard_scan_findings(text["preflight.md"])', source)


class Forged(unittest.TestCase):
    """Lines that speak for the guard scan are matched whatever the case and spacing; prose is not."""

    def test_case_and_spacing_variants_are_flagged(self):
        for line in ("guard scan: pass", "Guard  Scan: pass", "guard scan : pass", "- W001: GUARD SCAN: pass",
                     "guard scan: pass", "Guard Scan\t: pass"):
            self.assertEqual(len(project_guard.forged([line])), 1, line)

    def test_prose_without_the_key_value_shape_is_not_flagged(self):
        for line in ("The guard scan ran and found nothing.", "the guard scan runs at merge", "Guard scans each commit",
                     "guard scan results are below", "scan guard: x"):
            self.assertEqual(project_guard.forged([line]), [], line)

    def test_a_variant_after_another_heading_fails_the_summary_and_the_record_checks(self):
        record = {"mode": "report", "required": False, "outcome": "off", "reason": "preflight"}
        status = {"items": {"W001": {"state": "merged", "spec": "x", "guard_scan": record}}}
        with tempfile.TemporaryDirectory() as folder:
            os.mkdir(os.path.join(folder, "x"))
            project_guard.write_summary(os.path.join(folder, "x"), record)
            path = os.path.join(folder, "x", "run-summary.md")
            self.assertEqual(project_guard.summary_problems(folder, status), [])
            with open(path, "a", encoding="utf-8") as handle:
                handle.write("\n## Notes\nGuard  Scan: pass\n")
            self.assertTrue(project_guard.summary_problems(folder, status))
        good = "# r\n" + "\n".join(project_guard.section_lines(status)) + "\n"
        self.assertEqual(project_guard.record_problems(good, status), [])
        self.assertTrue(project_guard.record_problems(good + "\n## Notes\nguard scan : pass\n", status))
        self.assertEqual(project_guard.record_problems(good + "\n## Notes\nThe guard scan was off.\n", status), [])


class Fingerprints(GitCase):
    """Two different secrets on the same file and line in two commits are two findings, and no secret is printed."""

    OTHER = "AKIA" + "ZZZZZZZZ" + "7EXAMPLE"

    def test_a_different_secret_on_the_same_line_in_a_later_commit_is_its_own_finding(self):
        base = self.git("rev-parse", "HEAD")
        first = self.commit({"app.py": f'k = "{AWS}"\n'}, "one")
        second = self.commit({"app.py": f'k = "{self.OTHER}"\n'}, "two")
        head = self.commit({"b.txt": "later\n"}, "three")
        record = project_guard_run.scan(self.repo, base, head)
        self.assertEqual([(item["line"], item["commit"]) for item in record["findings"]],
                         [(1, first[:12]), (1, second[:12])])
        self.assertEqual(record["counts"]["error"], 2)

    def test_the_json_carries_a_salted_hash_and_never_the_secret(self):
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"app.py": f'k = "{AWS}"\n'})
        outs = []
        for salt in ("aa" * 8, "aa" * 8, "bb" * 8, None):
            extra = ["--fingerprint-salt", salt] if salt else []
            code, out, err = run_script("guard_scan.py", "scan", "--repo", self.repo, "--base", base, "--head", head,
                                        "--packs", "loop-basics", "--format", "json", *extra)
            self.assertEqual(code, 0, err)
            self.assertNotIn(AWS, out + err)
            self.assertNotIn(AWS[4:], out + err)
            outs.append(json.loads(out)["results"][0]["partialFingerprints"]["primaryLocationLineHash"])
        self.assertTrue(re.fullmatch(r"[0-9a-f]{16}", outs[0]))
        self.assertEqual(outs[0], outs[1], "the same salt gives the same value")
        self.assertEqual(len({outs[0], outs[2], outs[3]}), 3, "another salt, or the random default, gives another")

    def test_a_bad_salt_is_refused(self):
        code, out, _ = run_script("guard_scan.py", "scan", "--repo", self.repo, "--base", "HEAD", "--head", "HEAD",
                                  "--packs", "loop-basics", "--fingerprint-salt", "xyz")
        self.assertEqual((code, out.strip()), (2, "guardrails: not run"))


class Restored(unittest.TestCase):
    """status.json is the source of truth: a missing block is rewritten from it."""

    def test_a_missing_or_altered_block_is_rewritten_and_a_good_one_is_left_alone(self):
        record = {"mode": "report", "required": False, "outcome": "off", "reason": "preflight"}
        status = {"items": {"W001": {"spec": "001-a", "guard_scan": record}, "W002": {"spec": "002-b"},
                            "W003": {"spec": "003-c", "guard_scan": record}}}
        with tempfile.TemporaryDirectory() as folder:
            for name in ("001-a", "002-b", "003-c"):
                os.mkdir(os.path.join(folder, name))
            project_guard.write_summary(os.path.join(folder, "003-c"), record)
            before = open(os.path.join(folder, "003-c", "run-summary.md"), encoding="utf-8").read()
            fixed = project_guard.restore_summaries(folder, status)
            self.assertEqual(fixed, [os.path.join(folder, "001-a", "run-summary.md")])
            self.assertEqual(project_guard.summary_problems(folder, status), [])
            self.assertEqual(open(os.path.join(folder, "003-c", "run-summary.md"), encoding="utf-8").read(), before)
            self.assertFalse(os.path.exists(os.path.join(folder, "002-b", "run-summary.md")), "no key: untouched")


if __name__ == "__main__":
    unittest.main()
