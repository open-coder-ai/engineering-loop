"""Tests for the G3 follow-ups: near-miss preflight lines, how forged lines are matched, fingerprints, resume."""
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
from unittest import mock
import unittest

from guard_fixtures import ALL, AWS, GitCase
from helpers import SCRIPTS, run_script
from test_project_run import preflight

sys.path.insert(0, SCRIPTS)
import check_backlog  # noqa: E402
import project_guard  # noqa: E402
import project_guard_run  # noqa: E402
import project_run  # noqa: E402

SALT_ENV = project_guard_run.SALT_ENV
TEMPLATE = os.path.join(os.path.dirname(SCRIPTS), "skills", "rules", "templates", "project-preflight.md")
NEAR = ["Guard scan: enforce", "* Guard scan: enforce", "- guard scan: enforce", "- Guard Scan: enforce",
        "- Guard  scan: enforce", "- Guard scan : enforce", "-Guard scan enforce", "- Guard scan = enforce",
        "Guard scan required: yes", "- guard scan required: yes", "- Guard scan  required: yes",
        "- Guard-scan: enforce", "- Guard_scan_required: yes", "  Guard scan: report", "> Guard scan: enforce",
        "Guard scan required yes", "Guard scan off", "Guard scan: [report | enforce | off]",
        "Guard scan required: [yes | no]", "# Guard scan: enforce"]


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
                     "> quoted guard scan text", "Guard scan off the record is fine.", "Guard scan yes or no? Ask.",
                     "Guard scan: enforce the rule", "Guard scan required before the merge.",
                     "Guard scan report is what runs at merge", "Guard scanner: no"):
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
        source = pathlib.Path(check_backlog.__file__).read_text(encoding="utf-8")
        self.assertIn('guard_scan_findings(text["preflight.md"])', source)


class Forged(unittest.TestCase):
    """Lines that speak for the guard scan are matched whatever the case and spacing; prose is not."""

    def test_case_and_spacing_variants_are_flagged(self):
        for line in ("guard scan: report, pass", "Guard  Scan: report, pass", "guard scan : report, pass", "- W001: GUARD SCAN: report, pass",
                     "guard scan: report, pass", "Guard Scan\t: report, pass"):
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
                handle.write("\n## Notes\nGuard  Scan: report, pass\n")
            self.assertTrue(project_guard.summary_problems(folder, status))
        good = "# r\n" + "\n".join(project_guard.section_lines(status)) + "\n"
        self.assertEqual(project_guard.record_problems(good, status), [])
        self.assertTrue(project_guard.record_problems(good + "\n## Notes\nguard scan : report, pass\n", status))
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
            env = {SALT_ENV: salt} if salt else {}
            code, out, err = run_script("guard_scan.py", "scan", "--repo", self.repo, "--base", base, "--head", head,
                                        "--packs", ALL, "--format", "json", env=env)
            self.assertEqual(code, 0, err)
            self.assertNotIn(AWS, out + err)
            self.assertNotIn(AWS[4:], out + err)
            outs.append(json.loads(out)["results"][0]["partialFingerprints"]["primaryLocationLineHash"])
        self.assertTrue(re.fullmatch(r"[0-9a-f]{16}", outs[0]))
        self.assertEqual(outs[0], outs[1], "the same salt gives the same value")
        self.assertEqual(len({outs[0], outs[2], outs[3]}), 3, "another salt, or the random default, gives another")

    def test_a_bad_salt_is_refused_and_the_option_is_gone(self):
        code, out, _ = run_script("guard_scan.py", "scan", "--repo", self.repo, "--base", "HEAD", "--head", "HEAD",
                                  "--packs", ALL, env={SALT_ENV: "xyz"})
        self.assertEqual((code, out.strip()), (2, "guardrails: not run"))
        code, out, _ = run_script("guard_scan.py", "scan", "--repo", self.repo, "--base", "HEAD", "--head", "HEAD",
                                  "--packs", ALL, "--fingerprint-salt", "aa" * 8)
        self.assertEqual(code, 2)

    def test_the_driver_keeps_the_salt_off_the_command_line_and_in_the_scan_environment_only(self):
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"a.py": "x = 1\n"})
        real, seen = project_guard_run.subprocess.run, []

        def spy(argv, **kwargs):
            """Record each call's command line and environment, then run it."""
            seen.append((argv, kwargs.get("env") or {}))
            return real(argv, **kwargs)

        with mock.patch.object(project_guard_run.subprocess, "run", spy):
            project_guard_run.scan(self.repo, base, head)
        calls = [(argv, env) for argv, env in seen if "guard_scan.py" in " ".join(argv)]
        self.assertTrue(calls)
        for argv, env in calls:
            salt = env[SALT_ENV]
            self.assertRegex(salt, r"^[0-9a-f]{32}$")
            self.assertFalse([word for word in argv if salt in word or "salt" in word], argv)
        self.assertEqual(len({env[SALT_ENV] for _, env in calls}), 1, "one salt for the whole pass")
        self.assertTrue(all(SALT_ENV not in env for argv, env in seen if "rev-list" in argv))


class Restored(unittest.TestCase):
    """status.json is the source of truth: a missing block is rewritten from it, truthfully."""

    RECORD = {"mode": "report", "required": False, "outcome": "off", "reason": "preflight"}

    def setUp(self):
        """Make a specs repo with three item folders: 001-a without a summary, 002-b with a forged line, 003-c good."""
        self.specs = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(self.specs, ignore_errors=True))
        self.status = {"items": {"W001": {"spec": "001-a", "guard_scan": self.RECORD},
                                 "W002": {"spec": "002-b", "guard_scan": self.RECORD},
                                 "W003": {"spec": "003-c", "guard_scan": self.RECORD},
                                 "W004": {"spec": "004-d"}}}
        for name in ("001-a", "002-b", "003-c", "004-d"):
            os.mkdir(os.path.join(self.specs, name))
        project_guard.write_summary(os.path.join(self.specs, "003-c"), self.RECORD)
        self.write("002-b", "# Run summary\n- Result: merged\n")
        self.git("init", "-q")
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@e.c", "commit", "-q", "-m", "x")

    def git(self, *args):
        """Run git in the specs repo and return its output."""
        return subprocess.run(["git", "-C", self.specs, *args], capture_output=True, text=True, check=True).stdout

    def write(self, name, text, binary=None):
        """Write a spec folder's run-summary.md."""
        with open(os.path.join(self.specs, name, "run-summary.md"), "wb") as handle:
            handle.write(binary if binary is not None else text.encode("utf-8"))

    def test_a_missing_block_is_rewritten_a_good_one_and_an_unkeyed_item_are_left_alone(self):
        before = pathlib.Path(os.path.join(self.specs, "003-c", "run-summary.md")).read_text(encoding="utf-8")
        commit, notes = project_guard.restore_summaries(self.specs, self.specs, self.status)
        self.assertEqual(sorted(os.path.basename(os.path.dirname(path)) for path in commit), ["001-a", "002-b"])
        self.assertEqual(notes, [])
        self.assertEqual(project_guard.summary_problems(self.specs, self.status), [])
        self.assertEqual(pathlib.Path(os.path.join(self.specs, "003-c", "run-summary.md")).read_text(encoding="utf-8"), before)
        self.assertFalse(os.path.exists(os.path.join(self.specs, "004-d", "run-summary.md")), "no key: untouched")

    def test_an_unreadable_file_is_not_rewritten_not_reported_fixed_and_not_committed(self):
        self.write("002-b", "", binary=b"\xff\xfe\x00 not utf-8 \x80")
        commit, notes = project_guard.restore_summaries(self.specs, self.specs, self.status)
        self.assertEqual([os.path.basename(os.path.dirname(path)) for path in commit], ["001-a"])
        self.assertEqual(len(notes), 1)
        self.assertIn("002-b", notes[0])
        self.assertIn("cannot be read as UTF-8, so nothing was rewritten; a person must fix it", notes[0])
        with open(os.path.join(self.specs, "002-b", "run-summary.md"), "rb") as handle:
            self.assertEqual(handle.read(), b"\xff\xfe\x00 not utf-8 \x80")

    def test_a_forged_line_outside_the_block_is_named_by_file_and_line_and_nothing_is_committed(self):
        self.write("002-b", "# Run summary\n- Result: merged\n\n## Notes\nguard scan: report, pass\n")
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@e.c", "commit", "-q", "-m", "forged")
        commit, notes = project_guard.restore_summaries(self.specs, self.specs, self.status)
        self.assertNotIn("002-b", " ".join(commit))
        self.assertEqual(len(notes), 1)
        self.assertRegex(notes[0], r"002-b[/\\]run-summary\.md:5: a line speaks for the guard scan outside")
        self.assertTrue(project_guard.summary_problems(self.specs, {"items": {"W002": self.status["items"]["W002"]}}))
        text = pathlib.Path(os.path.join(self.specs, "002-b", "run-summary.md")).read_text(encoding="utf-8")
        self.assertEqual(project_guard.split_blocks(text)[1].__len__(), 1, "the driver's block is there")

    def test_an_agent_edit_that_is_not_committed_is_not_committed_by_the_restore(self):
        self.write("002-b", "# Run summary\n- Result: merged\n- agent wrote this later\n")
        commit, notes = project_guard.restore_summaries(self.specs, self.specs, self.status)
        self.assertNotIn("002-b", " ".join(commit))
        self.assertIn("differs from the committed file outside the driver's block", " ".join(notes))
        with open(os.path.join(self.specs, "002-b", "run-summary.md"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("agent wrote this later", text)
        self.assertEqual(project_guard.summary_problems(self.specs, {"items": {"W002": self.status["items"]["W002"]}}),
                         [])

    def test_a_summary_the_agent_made_and_never_committed_is_left_uncommitted(self):
        self.write("001-a", "# Run summary\n- an agent's file\n")
        commit, notes = project_guard.restore_summaries(self.specs, self.specs, self.status)
        self.assertNotIn("001-a", " ".join(commit))
        self.assertIn("not in the specs repo and not the driver's", " ".join(notes))


if __name__ == "__main__":
    unittest.main()
