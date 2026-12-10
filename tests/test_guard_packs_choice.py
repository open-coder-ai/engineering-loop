"""Tests for G5: the `Packs:` segment of the `Guardrails:` line, the prevent list, and the approval that covers them."""
import json
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

from guard_fixtures import GitCase
from helpers import SCRIPTS, run_script
from test_check_backlog import PERSON, PREFLIGHT, Folder, edit
from test_project_run import preflight

sys.path.insert(0, SCRIPTS)
import preflight as checks  # noqa: E402
import project_guard  # noqa: E402
import project_guard_run  # noqa: E402
import project_run  # noqa: E402

PLUGIN = os.path.dirname(SCRIPTS)
TEMPLATE = os.path.join(PLUGIN, "skills", "rules", "templates", "project-preflight.md")
PREVENT = os.path.join(PLUGIN, "guardrails", "prevent.json")
NEVER = os.path.join(SCRIPTS, "never_rules.json")


def load(path):
    """Return a JSON file's content."""
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


PACKS = [pack["id"] for pack in load(project_guard_run.INDEX)["packs"]]


class Segment(unittest.TestCase):
    """A `Guardrails:` line written per the template is read by the existing readers unchanged."""

    def test_the_template_line_names_the_segment_and_the_existing_readers_still_read_the_line(self):
        with open(TEMPLATE, encoding="utf-8") as handle:
            text = handle.read()
        self.assertEqual(text.count("· Packs: [ids | none]"), 1)
        self.assertEqual(project_run.field(text, "Guardrails"), "[repo | agent | none]")
        self.assertEqual(project_run.field(text, "Policies"), "[ids]")
        self.assertEqual(project_run.field(text, "Dependency allowlist"), "[in place | not used]")
        self.assertEqual(project_guard.read_settings(text), ("report", False))

    def test_a_line_with_the_segment_gives_the_same_readings_as_one_without(self):
        where = tempfile.gettempdir()
        for level, policies in (("none", "none"), ("agent", "none"), ("repo", "scan-secrets")):
            old = f"{level} · Policies: {policies}"
            new = f"{level} · Policies: {policies} · Packs: {PACKS[0]}"
            for field in ("Guardrails", "Policies"):
                self.assertEqual(project_run.field(preflight(Guardrails=old), field),
                                 project_run.field(preflight(Guardrails=new), field), (level, field))
            outcome = [checks.check_guardrails({"pre": preflight(Guardrails=line), "root": where, "folder": where})
                       for line in (old, new)]
            self.assertEqual(outcome[0], outcome[1], level)
            self.assertEqual(project_guard.read_settings(preflight(Guardrails=old)),
                             project_guard.read_settings(preflight(Guardrails=new)))

    def test_the_segment_reads_as_absent_none_or_a_list(self):
        self.assertIsNone(project_guard.read_packs(preflight(Guardrails="agent · Policies: none")))
        for value in ("none", "[none]", "None"):
            self.assertEqual(project_guard.read_packs(preflight(Guardrails=f"agent · Packs: {value}")), [], value)
        self.assertEqual(project_guard.read_packs(preflight(Guardrails=f"agent · Packs: [{PACKS[0]}] · Dependency: x")),
                         [PACKS[0]])
        self.assertEqual(project_guard.read_packs(preflight(Guardrails=f"agent · Packs: {PACKS[0]}, {PACKS[0]}")),
                         [PACKS[0]], "a repeated id counts once")

    def test_an_unknown_id_an_empty_value_and_a_second_segment_are_refused_naming_the_problem(self):
        with self.assertRaises(ValueError) as caught:
            project_guard.read_packs(preflight(Guardrails=f"agent · Packs: {PACKS[0]}, no-such-pack"))
        self.assertIn("no-such-pack", str(caught.exception))
        for bad in ("", "[ids | none]", "prevent"):
            with self.assertRaises(ValueError, msg=bad):
                project_guard.read_packs(preflight(Guardrails=f"agent · Packs: {bad}"))
        with self.assertRaises(ValueError):
            project_guard.read_packs(preflight(Guardrails=f"agent · Packs: {PACKS[0]}") + f"- Packs: {PACKS[0]}\n")


class ReadByTheDriver(unittest.TestCase):
    """project_run.read_preflight carries the choice to the merge step, and refuses a bad one."""

    def test_the_config_holds_none_for_no_segment_a_list_or_an_empty_list(self):
        self.assertIsNone(project_run.read_preflight(preflight())["guard_packs"])
        for value, want in ((PACKS[0], [PACKS[0]]), ("none", [])):
            line = f"agent · Policies: none · Packs: {value}"
            self.assertEqual(project_run.read_preflight(preflight(Guardrails=line))["guard_packs"], want, value)

    def test_an_unknown_pack_is_a_preflight_refusal_naming_it(self):
        with self.assertRaises(project_run.Refused) as caught:
            project_run.read_preflight(preflight(Guardrails="agent · Packs: no-such-pack"))
        self.assertIn("no-such-pack", str(caught.exception))


class Scanned(GitCase):
    """The driver scans every pack with no segment, only the chosen ones with one, and none with `none`."""

    def fake(self):
        """Patch the scan call to record its command and return a clean result for the packs it was asked for."""
        asked = []

        def call(prefix, tree, span, deadline, salt):
            asked.append(prefix[prefix.index("--packs") + 1])
            return {"packs": [{"id": name, "outcome": "pass"} for name in asked[-1].split(",")], "results": [],
                    "unscanned": []}, None
        return asked, mock.patch.object(project_guard_run, "call", call)

    def test_no_segment_scans_every_pack_exactly_as_before(self):
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"a.txt": "x\n"})
        asked, patch = self.fake()
        with patch:
            absent = project_guard_run.scan(self.repo, base, head, "report")
            explicit = project_guard_run.scan(self.repo, base, head, "report", PACKS)
        self.assertEqual(set(asked), {",".join(PACKS)})
        self.assertEqual(absent, explicit)
        real = project_guard_run.scan(self.repo, base, head, "report")
        self.assertEqual((real["outcome"], [pack["id"] for pack in real["packs"]]), ("pass", PACKS))

    def test_a_chosen_list_is_what_the_scan_is_asked_for_and_an_unknown_id_is_not_run_naming_it(self):
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"a.txt": "x\n"})
        asked, patch = self.fake()
        with patch:
            project_guard_run.scan(self.repo, base, head, "report", [PACKS[0]])
            lost = project_guard_run.scan(self.repo, base, head, "report", ["no-such-pack"])
        self.assertEqual(set(asked), {PACKS[0]})
        self.assertEqual(lost["outcome"], "not_run")
        self.assertIn("no-such-pack", lost["reason"])

    def test_packs_none_runs_no_scan_and_the_record_says_no_packs_chosen_not_clean(self):
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"a.txt": "x\n"})
        for mode in ("report", "enforce"):
            entry = {}
            with mock.patch.object(project_guard, "scan", side_effect=AssertionError("must not scan")):
                refused = project_guard.at_merge({"guard_scan": mode, "guard_scan_required": False, "guard_packs": []},
                                                 "W1", entry, self.repo, base, head, None)
            record = entry["guard_scan"]
            self.assertIsNone(refused, mode)
            self.assertEqual(record["outcome"], "off")
            text = " ".join(project_guard.lines(record))
            self.assertIn("guardrails: no packs chosen", text)
            self.assertNotIn("pass", text)
            self.assertNotIn("clean", text)

    def test_a_chosen_list_in_the_config_reaches_the_scan(self):
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"a.txt": "x\n"})
        with mock.patch.object(project_guard, "scan", return_value={"outcome": "skipped", "reason": "r",
                                                                   "commits": 2}) as scan:
            project_guard.at_merge({"guard_scan": "report", "guard_packs": [PACKS[0]]}, "W1", {}, self.repo, base,
                                   head, None)
            project_guard.at_merge({"guard_scan": "report"}, "W1", {}, self.repo, base, head, None)
        self.assertEqual([call.args[3:] for call in scan.call_args_list], [("report", [PACKS[0]]), ("report",)])


class Prevent(unittest.TestCase):
    """The prevent pack is data, kept equal to the gate's own rule source."""

    def test_the_listing_is_the_gate_tier_rows_of_never_rules(self):
        want = [{"id": rule["id"], "action": rule["action"], "why": rule["why"]}
                for rule in load(NEVER)["rules"] if rule["tier"] == "gate"]
        listing = load(PREVENT)
        self.assertTrue(want)
        self.assertEqual(listing["refuses"], want)
        self.assertEqual(listing["source"], "scripts/never_rules.json")

    def test_the_prevent_pack_is_not_a_scan_pack_and_a_preflight_cannot_choose_it(self):
        self.assertNotIn(load(PREVENT)["id"], PACKS)
        self.assertTrue(load(PREVENT)["propose_when"])

    def test_every_gate_row_has_a_test_that_runs_the_gate_on_its_example(self):
        for rule in load(NEVER)["rules"]:
            if rule["tier"] == "gate":
                self.assertTrue(rule["test"], rule["id"])


class Intake(unittest.TestCase):
    """The intake text reads the data and names no pack."""

    def read(self, *parts):
        """Return a plugin file's text."""
        with open(os.path.join(PLUGIN, *parts), encoding="utf-8") as handle:
            return handle.read()

    def test_step_8_of_idea_to_pr_reads_both_files_and_writes_the_segment_on_the_guardrails_line(self):
        text = " ".join(self.read("skills", "idea-to-pr", "SKILL.md").split())
        for word in ("guardrails/packs.json", "propose_when", "guardrails/prevent.json", "`· Packs:` segment",
                     "`Guardrails:` line", "confirms"):
            self.assertIn(word, text)
        self.assertRegex(text, r"Never put a pack in `Policies:`")
        for pack in PACKS + [load(PREVENT)["id"]]:
            self.assertIsNone(re.search(rf"(?<![\w-]){re.escape(pack)}(?![\w-])", text.replace("prevent.json", "")),
                              pack)

    def test_project_lead_points_at_the_choice(self):
        self.assertIn("`Packs:` segment", " ".join(self.read("skills", "project-lead", "SKILL.md").split()))


class Approved(Folder):
    """preflight.md is in the approval hash, so a session cannot drop the segment after approval."""

    def run_check(self, *args):
        """Run check_backlog.py with the person's environment; return (exit code, output)."""
        code, out, err = run_script("check_backlog.py", *args, env=PERSON)
        return code, out + err

    def test_dropping_or_changing_the_segment_after_approval_fails_verify_approval(self):
        line = "- Guardrails: none · Policies: none · Dependency allowlist: not used\n"
        folder = self.build(preflight_md=edit(PREFLIGHT, "- Install:", line.replace(
            "none · Policies", f"agent · Packs: {PACKS[0]} · Policies") + "- Install:"))
        self.assertEqual(self.run_check("approve", folder, "--by", "Dev")[0], 0)
        path = os.path.join(folder, "preflight.md")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("preflight.md", load(os.path.join(folder, "approval.json"))["files"])
        self.assertEqual(self.run_check("verify-approval", folder)[0], 0)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text.replace(f" · Packs: {PACKS[0]}", ""))
        code, out = self.run_check("verify-approval", folder)
        self.assertEqual(code, 1)
        self.assertIn("preflight.md was changed after approval", out)


if __name__ == "__main__":
    unittest.main()
