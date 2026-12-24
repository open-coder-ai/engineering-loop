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
from helpers import person_only  # noqa: E402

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


class Refusals(unittest.TestCase):
    """A choice the reader cannot honour, or would silently ignore, is refused where the preflight is read."""

    def test_a_required_scan_with_no_packs_is_refused_in_every_mode_but_not_when_required_is_left_out(self):
        for mode in ("report", "enforce", "off"):
            with self.assertRaises(ValueError, msg=mode) as caught:
                project_guard.read_settings(preflight(Guardrails="agent · Packs: none", **{
                    "Guard scan": mode, "Guard scan required": "yes"}))
            self.assertIn("required", str(caught.exception))
            if mode != "off":
                self.assertIn("Packs: none", str(caught.exception))
        with self.assertRaises(project_run.Refused):
            project_run.read_preflight(preflight(Guardrails="agent · Packs: none", **{"Guard scan required": "yes"}))
        for needed in ("no", None):
            self.assertEqual(project_guard.read_settings(preflight(Guardrails="agent · Packs: none", **{
                "Guard scan": "enforce", "Guard scan required": needed})), ("enforce", False))
        self.assertEqual(project_guard.read_settings(preflight(Guardrails=f"agent · Packs: {PACKS[0]}", **{
            "Guard scan": "enforce", "Guard scan required": "yes"})), ("enforce", True))

    def test_an_unknown_pack_fails_the_preflight_probe_check_and_names_it(self):
        where = tempfile.gettempdir()
        ctx = {"pre": preflight(Guardrails="agent · Packs: no-such-pack"), "folder": where, "agent": "claude",
               "agent_command": None}
        word, why = checks.probe_agent(ctx, os.path.join(where, "settings.json"))
        self.assertEqual(word, "fail")
        self.assertIn("no-such-pack", why)

    def test_none_with_ids_is_said_to_be_a_bad_mix_not_an_unknown_pack(self):
        for value in (f"none, {PACKS[0]}", f"{PACKS[0]}, none"):
            with self.assertRaises(ValueError, msg=value) as caught:
                project_guard.read_packs(preflight(Guardrails=f"agent · Packs: {value}"))
            self.assertIn("cannot be combined", str(caught.exception))
            self.assertNotIn("not in the pack index", str(caught.exception))

    def test_a_near_miss_spelling_is_refused_naming_it_and_the_exact_forms_are_not(self):
        for line in ("agent · packs: none", "agent · Packs : none", "agent · PACKS: none", "agent · packs:none"):
            with self.assertRaises(ValueError, msg=line) as caught:
                project_guard.read_packs(preflight(Guardrails=line))
            self.assertIn(line.split("·")[1].strip()[:6], str(caught.exception))
        for extra in ("  Packs: none\n", "packs: none\n", "- packs : none\n"):
            with self.assertRaises(ValueError, msg=extra):
                project_guard.read_packs(preflight() + extra)
        for fine in ("agent · Packs: none", f"none · Policies: none · Packs: {PACKS[0]} · Dependency allowlist: x"):
            project_guard.read_packs(preflight(Guardrails=fine))
        project_guard.read_packs(preflight() + "A line that says, in prose, packs: are described elsewhere.\n")

    def test_no_shipped_template_or_fixture_preflight_is_refused_for_its_packs_spelling(self):
        roots = [os.path.join(PLUGIN, "skills", "rules", "templates"), os.path.join(PLUGIN, "scripts"),
                 os.path.dirname(os.path.abspath(__file__))]
        seen = 0
        for root in roots:
            for folder, _, names in os.walk(root):
                for name in names:
                    if name.endswith(".md") and ("preflight" in name or "preflight" in folder):
                        with open(os.path.join(folder, name), encoding="utf-8") as handle:
                            text = handle.read()
                        seen += 1
                        self.assertEqual(project_guard.near_misses(text), [], os.path.join(folder, name))
        self.assertGreater(seen, 5)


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

    def test_a_row_the_gate_refuses_only_in_some_places_says_where(self):
        listing = load(PREVENT)
        ids = {row["id"] for row in listing["refuses"]}
        self.assertEqual(set(listing["scope"]), {"secret-file", "verify-no-proof"})
        self.assertLessEqual(set(listing["scope"]), ids)
        for words in ("on a commit in an item session (any repo, any branch)", "loop branch of a known project",
                      "a commit, a push, check pr and check merge", "feature-x", "own terminal"):
            self.assertIn(words, listing["scope"]["secret-file"])
        self.assertIn("check pr", listing["scope"]["verify-no-proof"])
        self.assertIn("check merge", listing["scope"]["verify-no-proof"])
        self.assertIn("not refused when the pass row is written", listing["scope"]["verify-no-proof"])

    def test_every_data_file_is_in_the_sources_table_or_its_written_for_the_loop_list(self):
        data = os.path.join(PLUGIN, "guardrails", "data")
        with open(os.path.join(data, "SOURCES.md"), encoding="utf-8") as handle:
            text = handle.read()
        copied = set(re.findall(r"^\| `([\w.]+\.json)` \|", text, re.M))
        written = set(re.findall(r"`([\w.]+\.json)`", text[text.index("Not copied, written for the loop"):].split("\n\n")[0]))
        own = set(re.findall(r"^`([\w.]+\.json)` is the loop's own", text, re.M))
        have = {name for name in os.listdir(data) if name.endswith(".json")}
        self.assertEqual(copied, {"secret_patterns.json", "invisible_chars.json"})
        self.assertEqual(have, copied | written | own)
        self.assertLessEqual({"limits.json", "checks.json"}, written)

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
        text = " ".join(self.read("skills", "idea-to-pr", "references", "preflight.md").split())
        for word in ("guardrails/packs.json", "propose_when", "guardrails/prevent.json", "`· Packs:` segment",
                     "`Guardrails:` line", "confirms"):
            self.assertIn(word, text)
        self.assertRegex(text, r"Never put a pack in `Policies:`")
        for pack in PACKS + [load(PREVENT)["id"]]:
            self.assertIsNone(re.search(rf"(?<![\w-]){re.escape(pack)}(?![\w-])", text.replace("prevent.json", "")),
                              pack)

    def test_project_lead_points_at_the_choice(self):
        self.assertIn("`Packs:` segment", " ".join(self.read("skills", "project-lead", "references", "start.md").split()))


class Approved(Folder):
    """preflight.md is in the approval hash, so a session cannot drop the segment after approval."""

    def run_check(self, *args):
        """Run check_backlog.py with the person's environment; return (exit code, output)."""
        code, out, err = run_script("check_backlog.py", *args, env=PERSON)
        return code, out + err

    @person_only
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
