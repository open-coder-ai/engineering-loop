"""Tests for `project_run.py resume --approval HASH`: the person's re-pin of an amended approval (design G-2).

The sandbox is the layout-2 step harness with the real `check_backlog.py verify-approval`: the amendment is prepared by
hand (G-3's `amend` does not exist yet): the documents are edited and approved again, the unstarted features are approved
against them, amendments.md holds the block and status.json holds `amending`.
"""
import json
import os
import re
import subprocess
import sys
import unittest

from helpers import SCRIPTS, write
from step_layout2 import StepLayout2
from test_project_run_layout2 import FEATURE

sys.path.insert(0, SCRIPTS)
import approval_chain  # noqa: E402
import check_backlog  # noqa: E402
import loop_paths  # noqa: E402
import project_run  # noqa: E402
import project_trust  # noqa: E402
import person_step  # noqa: E402
from helpers import person_only  # noqa: E402

RUN_WRAPPER = """import json, sys
sys.path.insert(0, {scripts!r})
import project_run
over = json.load(open({overrides!r}))
real = project_run.context
def context(args):
    for key, value in over.items():
        setattr(args, key, value)
    return real(args)
project_run.context = context
sys.exit(project_run.main())
"""
BLOCK = "## A1: a second goal\n- Date: 2026-12-10\n- Previous approval: {previous}\n- What: the brief gains a goal\n" \
        "- Why: it was missed\n- Features changed: {changed}\n- Merged work: none\n"


class Repin(StepLayout2):
    """Alpha merged under approval 1; the split's documents are then edited and approved again, beta, gamma likewise."""

    def setUp(self):
        """Use the real approval check; approve the split and its features by what `approve` hashes."""
        super().setUp()
        overrides = os.path.join(self.tmp, "overrides.json")
        with open(overrides, encoding="utf-8") as handle:
            kept = {key: value for key, value in json.load(handle).items() if key != "backlog_check"}
        write(self.tmp, "overrides.json", json.dumps(kept))
        self.run_wrapper = write(self.tmp, "run.py", RUN_WRAPPER.format(scripts=SCRIPTS, overrides=overrides))
        self.folder = os.path.join(self.project, self.SPLIT)
        self.approve_split("person:alice", "then")
        self.commit_specs("approved")

    def commit_specs(self, message):
        """Commit every change in the specs repo."""
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", message, repo=self.specs)

    def approve_split(self, by, at, features=None):
        """Write the split's approval.json as `approve` does (every tracked file) and approve each unstarted feature."""
        files, _ = check_backlog.tracked_files(self.folder)
        write(self.folder, "approval.json", json.dumps({"approved_by": by, "approved_at": at, "files": files}))
        for name in features if features is not None else self.FEATURES:
            self.approve_feature(name)

    def approve_feature(self, name):
        """Write a feature's approval.json against the split's approved content now."""
        folder = os.path.join(self.folder, name)
        files, _ = check_backlog.feature_files(folder)
        write(folder, "approval.json", json.dumps({
            "feature": name, "files": files, "by": "person:alice", "at": "then",
            "split_content": loop_paths.approved_content(os.path.join(self.folder, "approval.json"))}))

    def content(self):
        """Return the split's approved content on disk now."""
        return loop_paths.approved_content(os.path.join(self.folder, "approval.json"))

    def person_run(self, *words, env=None):
        """Run a project_run.py command in a person's terminal; return (exit code, output, error text)."""
        done = subprocess.run([sys.executable, self.run_wrapper, *words, "--repo", self.repo, "--specs", self.specs,
                               "--split", self.SPLIT], capture_output=True, text=True, check=False,
                              env=env or self.env, timeout=300)
        return done.returncode, done.stdout, done.stderr

    def edit_status(self, **changes):
        """Edit status.json by hand and accept it, as a person does after a hand edit."""
        path = os.path.join(self.folder, "status.json")
        with open(path, encoding="utf-8") as handle:
            status = json.load(handle)
        for key, value in changes.items():
            if value is None:
                status.pop(key, None)
            else:
                status[key] = value
        write(self.folder, "status.json", json.dumps(status, indent=2) + "\n")
        self.assertEqual(self.person_run("accept")[0], 0)

    def amend(self, changed="beta", edit=True, record=None):
        """Alpha runs and merges; the brief gains a goal and is approved again with beta and gamma; the amendment opens.

        The record is a file of the split, so it is written before the approval: `record(pin)` gives its text, None the
        usual block, "" no file.
        """
        self.started()
        self.ok("run", "--feature", "alpha", split=False)
        self.pin = self.status()["approval"]
        text = BLOCK.format(previous=self.pin, changed=changed) if record is None else record(self.pin)
        if text:
            write(self.folder, "amendments.md", text)  # approved with the rest
        if edit:
            write(self.folder, "brief.md", "A brief.\nA second goal.\n")
            self.approve_split("person:bob", "later", features=("beta", "gamma"))
        self.edit_status(amending={"n": 1, "previous": self.pin})
        return self.content()

    def refused(self, number, *words, text=""):
        """Run the re-pin; require exit 2 naming the condition and its words, and the status as it was."""
        before = self.status()
        code, out, err = self.person_run("resume", "--approval", *words)
        self.assertEqual(code, 2, out + err)
        self.assertIn(f"condition {number}", err)
        self.assertIn(text, err)
        self.assertEqual(self.status(), before)
        return err


class TheSandboxSequence(Repin):
    """Design 3.2 with a prepared amendment: the re-pin, plain resume, then beta and gamma under the new pin."""

    def test_start_writes_the_first_entry_of_the_chain(self):
        self.started()
        status = self.status()
        self.assertEqual(status["approvals"], [{"n": 1, "hash": status["approval"], "by": "person:alice",
                                                "at": "then", "amendment": None}])

    @person_only
    def test_the_chain_is_anchored_a_hand_edit_of_it_is_refused_until_accept(self):
        self.started()
        self.edit_status(approvals=[{"n": 1, "hash": "0" * 64, "by": None, "at": None, "amendment": None}])
        pinned = self.status()
        pinned["approvals"] = [{**pinned["approvals"][0], "by": "someone else"}]
        write(self.folder, "status.json", json.dumps(pinned, indent=2) + "\n")
        got, out, err = self.step("resume")
        self.assertNotEqual(got, 0, out + err)
        self.assertIn("status.json", out + err)

    @person_only
    def test_the_repin_runs_no_item_and_the_run_goes_on_under_the_new_pin(self):
        new = self.amend()
        sessions = self.events_text().count("session ")
        out = self.person_run("resume", "--approval", new[:12])
        self.assertEqual(out[0], 0, out)
        self.assertIn("approval 2", out[1])
        self.assertIn("the brief gains a goal", out[1])
        self.assertEqual(self.events_text().count("session "), sessions)  # no item ran
        status = self.status()
        self.assertEqual((status["approval"], status["items"]["beta"]["state"]), (new, "ready"))
        self.assertNotIn("amending", status)
        self.assertEqual([one["n"] for one in status["approvals"]], [1, 2])
        self.assertEqual(status["approvals"][1], {"n": 2, "hash": new, "by": "person:bob", "at": "later",
                                                  "amendment": "A1: the brief gains a goal"})
        self.assertEqual(status["approvals"][0]["hash"], self.pin)
        self.ok("resume")  # plain resume carries on under the new pin
        for name in ("beta", "gamma"):
            self.ok("run", "--feature", name, split=False)
        status = self.status()
        self.assertEqual([status["items"][name]["state"] for name in self.FEATURES], ["merged"] * 3)
        for name, want in (("alpha", self.pin), ("beta", new), ("gamma", new)):
            with open(os.path.join(self.folder, name, "item.json"), encoding="utf-8") as handle:
                self.assertEqual(json.load(handle)["split_content"], want, name)
        self.assertEqual(approval_chain.contents(status), {self.pin, new})

    @person_only
    def test_the_full_hash_names_it_too(self):
        new = self.amend()
        self.assertEqual(self.person_run("resume", "--approval", new)[0], 0)

    @person_only
    def test_a_plain_resume_after_a_reapproval_still_stops_with_todays_message(self):
        self.amend()
        self.edit_status(amending=None)
        got, out, err = self.step("resume")
        self.assertEqual(got, 1, out + err)
        self.assertIn("the approved documents changed after the run began", out)
        self.assertEqual(self.person_run("resume")[0], 1)

    @person_only
    def test_the_two_person_flags_are_not_run_together(self):
        new = self.amend()
        code, out, err = self.person_run("resume", "--lift-stop", "--approval", new[:12])
        self.assertEqual(code, 2, out + err)
        self.assertEqual(self.status()["approval"], self.pin)


class EachCondition(Repin):
    """Conditions 1-6 of the re-pin, each refused with its own number and cause, and nothing changed."""

    @person_only
    def test_1_no_amendment_is_open(self):
        new = self.amend()
        self.edit_status(amending=None)
        self.refused(1, new[:12], text="no amendment is open")

    @person_only
    def test_1_a_run_that_is_alive_refuses(self):
        new = self.amend()
        me = {"pid": os.getpid(), "start": project_trust.start_time(os.getpid())}
        self.edit_status(runs={"beta": {**me, "session": None}})
        self.refused(1, new[:12], text="items are still running (beta)")

    @person_only
    def test_1_a_session_that_is_alive_refuses(self):
        new = self.amend()
        self.edit_status(session={"pid": os.getpid(), "start": project_trust.start_time(os.getpid())})
        self.refused(1, new[:12], text="is still running")

    @person_only
    def test_2_a_hash_that_is_not_the_approved_content_refuses(self):
        new = self.amend()
        self.refused(2, ("0" if new[0] != "0" else "1") + new[1:12], text="is not the start of the approved content")

    @person_only
    def test_2_a_hash_under_twelve_digits_refuses(self):
        new = self.amend()
        self.refused(2, new[:11], text="is not the start of the approved content")

    @person_only
    def test_2_the_pin_itself_refuses(self):
        self.amend(edit=False)
        self.refused(2, self.pin[:12], text="the pin already")

    @person_only
    def test_3_a_document_edited_after_the_person_approved_refuses(self):
        new = self.amend()
        write(self.folder, "brief.md", "A brief.\nA second goal.\nAnd a sly one.\n")
        self.refused(3, new[:12], text="verify-approval no longer passes")

    @person_only
    def test_4_no_amendment_record_refuses(self):
        new = self.amend(record=lambda pin: "")
        self.refused(4, new[:12], text="amendments.md must be A1")

    @person_only
    def test_4_a_previous_approval_that_is_not_the_pin_refuses(self):
        new = self.amend(record=lambda pin: BLOCK.format(previous="a" * 64, changed="beta"))
        self.refused(4, new[:12], text="as its Previous approval")

    @person_only
    def test_4_a_number_that_is_not_the_chains_length_refuses(self):
        new = self.amend(record=lambda pin: BLOCK.format(previous=pin, changed="beta").replace("A1", "A2"))
        self.refused(4, new[:12], text="must be A1")

    @person_only
    def test_5_a_merged_features_file_edited_after_it_merged_refuses(self):
        new = self.amend()
        with open(os.path.join(self.folder, "alpha", "feature.md"), "a", encoding="utf-8") as handle:
            handle.write("- A change after it merged.\n")
        self.refused(5, new[:12], text="merged feature alpha is not intact: feature.md was changed after approval")

    @person_only
    def test_5_a_merged_features_spec_the_run_wrote_passes_when_the_status_says_own_spec(self):
        new = self.amend()
        write(self.folder, "alpha/spec.md", "the run's own spec\n")
        items = self.status()["items"]
        self.assertTrue(items["alpha"]["own_spec"])
        self.edit_status(items={**items, "alpha": {**items["alpha"], "own_spec": False}})
        self.refused(5, new[:12], text="spec.md was added after approval")
        self.edit_status(items=items)
        self.assertEqual(self.person_run("resume", "--approval", new[:12])[0], 0)

    @person_only
    def test_5_a_merged_feature_named_under_features_changed_refuses(self):
        new = self.amend(changed="alpha, beta")
        self.refused(5, new[:12], text="lists it under Features changed")

    def named_as(self, changed):
        """Open the amendment with this `Features changed` field and require condition 5 to refuse."""
        new = self.amend(changed=changed)
        self.refused(5, new[:12], text="lists it under Features changed")

    @person_only
    def test_5_a_merged_feature_named_with_a_comma_and_no_space_refuses(self):
        self.named_as("alpha,beta")

    @person_only
    def test_5_a_merged_feature_named_in_backticks_refuses(self):
        self.named_as("`alpha`, beta")

    @person_only
    def test_5_a_merged_feature_named_after_a_semicolon_refuses(self):
        self.named_as("alpha; beta")

    @person_only
    def test_5_a_merged_feature_named_on_a_continuation_line_refuses(self):
        self.named_as("beta,\n  alpha")

    @person_only
    def test_2_a_missing_approval_json_refuses_with_no_traceback(self):
        new = self.amend()
        os.remove(os.path.join(self.folder, "approval.json"))
        err = self.refused(2, new[:12], text="no approved content on disk")
        self.assertNotIn("Traceback", err)

    @person_only
    def test_5_a_merged_features_item_json_under_a_hash_outside_the_chain_refuses(self):
        new = self.amend()
        path = os.path.join(self.folder, "alpha", "item.json")
        with open(path, encoding="utf-8") as handle:
            item = json.load(handle)
        write(self.folder, "alpha/item.json", json.dumps({**item, "split_content": "b" * 64}))
        self.refused(5, new[:12], text="outside the chain")

    @person_only
    def test_5_a_merged_features_approval_that_is_not_the_one_it_ran_under_refuses(self):
        new = self.amend()
        path = os.path.join(self.folder, "alpha", "item.json")
        with open(path, encoding="utf-8") as handle:
            item = json.load(handle)
        write(self.folder, "alpha/item.json", json.dumps({**item, "feature_content": "c" * 64}))
        self.refused(5, new[:12], text="not the one its item.json recorded")

    @person_only
    def test_6_an_unstarted_feature_not_approved_again_is_named_with_the_words_to_fix_it(self):
        new = self.amend()
        write(self.folder, "gamma/feature.md", FEATURE.format(name="gamma", after="none") + "- A late edit.\n")
        err = self.refused(6, new[:12], text="feature gamma needs approval again")
        self.assertIn(f"check_backlog.py approve {self.folder} --features gamma", err)

    @person_only
    def test_6_an_unstarted_feature_approved_under_the_old_split_is_named(self):
        new = self.amend()
        write(self.folder, "gamma/approval.json", json.dumps({
            "feature": "gamma", "files": {}, "by": "x", "at": "y", "split_content": self.pin}))
        self.refused(6, new[:12], text="feature gamma needs approval again")


class Surfaces(Repin):
    """What may and may not carry the flag: project_step.py, the headless rules, the person-step list."""

    @person_only
    def test_project_step_has_no_approval_flag(self):
        new = self.amend()
        got, out, err = self.step("resume", "--approval", new[:12])
        self.assertEqual(got, 2, out + err)
        self.assertIn("unrecognized arguments", err)
        self.assertEqual(self.status()["approval"], self.pin)

    def test_no_generated_headless_rule_carries_the_flag(self):
        for lead in (False, True):
            rules = project_run.driver_rules("claude", lead=lead)
            self.assertFalse([rule for rule in rules if "--approval" in rule], rules)
        with open(os.path.join(SCRIPTS, "headless.json"), encoding="utf-8") as handle:
            self.assertNotIn("--approval", json.dumps(json.load(handle)["claude"]))  # gemini's own --approval-mode

    @person_only
    def test_an_agents_shell_without_the_persons_allow_cannot_repin(self):
        new = self.amend()
        agent = {**self.env, "CLAUDECODE": "1"}
        agent.pop("CHOCK_AGENT_COMMIT", None)
        code, out, err = self.person_run("resume", "--approval", new[:12], env=agent)
        self.assertEqual(code, 2, out + err)
        self.assertIn("no grant", err)
        self.assertEqual(self.status()["approval"], self.pin)


class PersonStepList(unittest.TestCase):
    """The gate's command judge asks person_step.step_of: the flag makes resume a person's step, plain resume is not."""

    def called(self, line):
        return person_step.step_of(line.split())

    def test_resume_with_the_approval_flag_is_a_step(self):
        for line in ("python3 project_run.py resume --approval abcdef123456 --repo R",
                     "python3 project_run.py resume --repo R --approval=abcdef123456",
                     "python3 project_run.py resume --repo R --approval abcdef123456 --split S"):
            self.assertEqual(self.called(line)[1][0], "resume", line)

    def test_plain_resume_and_project_steps_resume_are_not(self):
        for line in ("python3 project_run.py resume --repo R", "python3 project_run.py resume",
                     "python3 project_step.py resume --repo R", "python3 project_step.py resume --approval abcdef123456",
                     "python3 project_run.py resume --approvals abcdef123456"):
            self.assertIsNone(self.called(line), line)

    def test_the_lift_stop_form_still_is_one(self):
        self.assertIsNotNone(self.called("python3 project_run.py resume --lift-stop --repo R"))

    def test_the_prompt_says_what_a_repin_does(self):
        words = "resume --approval abcdef123456 --repo prod".split()
        said = person_step.ask_reason("project_run.py", words)
        self.assertIn("re-pin the run of repo prod", said)
        self.assertNotIn("lift the stop", said)


if __name__ == "__main__":
    unittest.main()
