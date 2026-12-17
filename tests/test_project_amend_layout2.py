"""Tests for `project_run.py amend --split S` and the record `amendments.md` (design G-3).

The sandbox is G-2's: the layout-2 step harness with the real `check_backlog.py verify-approval`. The end-to-end test
also uses the real `check_backlog.py check` and `approve`, on a split that holds every document a split needs.
"""
import argparse
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS, run_script, write
from test_project_repin_layout2 import RUN_WRAPPER, Repin
from test_project_run_layout2 import FEATURE

sys.path.insert(0, SCRIPTS)
import approval_chain  # noqa: E402
import check_backlog  # noqa: E402
import person_step  # noqa: E402
import project_verify  # noqa: E402
import project_run  # noqa: E402
import project_trust  # noqa: E402
from helpers import person_only  # noqa: E402

RULE = ("amendments.md holds one block per re-pin: A1 opens approval 2, A2 opens approval 3 and so on; "
        "a feature-only change is not recorded here")
OPEN = "an amendment is open: finish it, approve, then `project_run.py resume --approval <hash>`"
ALL_DOCUMENTS = {"rules.md": "The rules.\n", "decisions.md": "The decisions.\n", "human-checks.md": "The checks.\n"}
BRIEF = "# Brief\n\n## Goals\n| ID | Goal | Milestone |\n| --- | --- | --- |\n| G1 | It exports | M1 |\n"
FILLED = ("## A1: a second goal\n- Date: 2026-12-10\n- Previous approval: {previous}\n"
          "- What: the brief gains a goal\n- Why: it was missed\n- Features changed: {changed}\n"
          "- Merged work: none\n")


def fields(text, number=None):
    """Return {label: value} of the `- Label: value` lines of the last (or the numbered) block of amendments.md."""
    blocks = re.findall(r"^## A(\d+):[^\n]*\n(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
    body = next(one[1] for one in blocks if number in (None, int(one[0]))) if number else blocks[-1][1]
    return dict(re.findall(r"^- ([^:\n]+):[ \t]*(.*)$", body, re.MULTILINE))


class Amending(Repin):
    """A started split with alpha merged, and the commands a person runs."""

    def begin(self):
        """Start, run alpha to merged; return the pin."""
        self.started()
        self.ok("run", "--feature", "alpha", split=False)
        return self.status()["approval"]

    def amend_it(self, env=None):
        """Run `amend` in a person's terminal (or the given shell); return (exit code, output, error text)."""
        return self.person_run("amend", env=env)

    def record(self):
        """Return the text of amendments.md, None when there is none."""
        try:
            with open(os.path.join(self.folder, "amendments.md"), encoding="utf-8") as handle:
                return handle.read()
        except FileNotFoundError:
            return None

    def agent_env(self):
        """Return an agent's shell: a marker set, no grant."""
        env = {**self.env, "CLAUDECODE": "1"}
        env.pop("CHOCK_AGENT_COMMIT", None)
        return env

    def refused_amend(self, text, **changes):
        """Run amend after the status changes; require exit 2 with the words, and nothing changed."""
        if changes:
            self.edit_status(**changes)
        before, record = self.status(), self.record()
        code, out, err = self.amend_it()
        self.assertEqual(code, 2, out + err)
        self.assertIn(text, err)
        self.assertEqual((self.status(), self.record()), (before, record))
        return err


class TheSkeleton(Amending):
    """What amend writes: the facts a model must not type, equal to status.json, and a state the re-pin expects."""

    @person_only
    def test_the_skeleton_facts_equal_status_json(self):
        pin = self.begin()
        status = self.status()
        status["items"]["gamma"]["state"] = "parked"
        self.edit_status(items=status["items"])
        code, out, err = self.amend_it()
        self.assertEqual(code, 0, out + err)
        text = self.record()
        status = self.status()
        got = fields(text)
        self.assertTrue(text.startswith("## A1: <title>\n"))
        self.assertEqual(got["Previous approval"], pin)
        self.assertEqual(got["Previous approval"], status["approval"])
        self.assertEqual(got["Date"], project_run.now()[:10])
        self.assertEqual(got["Merged features (they change only by a new feature)"], "alpha")
        self.assertEqual(got["Amendable features (not merged)"], f"beta ({status['items']['beta']['state']}), "
                                                               "gamma (parked)")
        self.assertEqual(status["items"]["beta"]["state"], "ready")
        self.assertEqual(status["amending"]["n"], 1)
        self.assertEqual(status["amending"]["previous"], pin)
        self.assertEqual(status["amending"]["n"], len(status["approvals"]))
        self.assertIn("A1 is open", out)

    @person_only
    def test_a_failed_feature_is_amendable_too(self):
        self.begin()
        items = self.status()["items"]
        items["beta"]["state"] = "failed"
        self.edit_status(items=items)
        self.assertEqual(self.amend_it()[0], 0)
        self.assertIn("beta (failed)", fields(self.record())["Amendable features (not merged)"])

    @person_only
    def test_amend_edits_no_document_and_starts_no_session(self):
        self.begin()
        sessions, before = self.events_text().count("session "), check_backlog.tracked_files(self.folder)[0]
        features = {name: check_backlog.feature_files(os.path.join(self.folder, name))[0] for name in self.FEATURES}
        self.assertEqual(self.amend_it()[0], 0)
        after = check_backlog.tracked_files(self.folder)[0]
        self.assertEqual({name: value for name, value in after.items() if name != "amendments.md"}, before)
        self.assertEqual(set(after) - set(before), {"amendments.md"})
        self.assertEqual(features, {name: check_backlog.feature_files(os.path.join(self.folder, name))[0]
                                    for name in self.FEATURES})
        self.assertEqual(self.events_text().count("session "), sessions)

    @person_only
    def test_the_state_it_leaves_is_what_the_repin_reads(self):
        pin = self.begin()
        self.amend_it()
        files = check_backlog.tracked_files(self.folder)[0]
        with open(os.path.join(self.folder, "approval.json"), encoding="utf-8") as handle:
            approved = json.load(handle)["files"]
        self.assertEqual(self.status()["amending"], {"n": 1, "previous": pin, "previous_files": approved})
        self.assertNotEqual(files, self.status()["amending"]["previous_files"])  # amendments.md is new since the pin

    @person_only
    def test_a_second_amendment_numbers_itself_from_the_chain_and_names_the_new_pin(self):
        self.begin()
        self.amend_it()
        record = FILLED.format(previous=self.pin_of(1), changed="beta")
        write(self.folder, "amendments.md", record)
        write(self.folder, "brief.md", "A brief.\nA second goal.\n")
        self.approve_split("person:bob", "later", features=("beta", "gamma"))
        new = self.content()
        self.assertEqual(self.person_run("resume", "--approval", new[:12])[0], 0)
        self.assertEqual(self.amend_it()[0], 0)
        text = self.record()
        self.assertTrue(text.startswith(record + "\n## A2: <title>\n"), text)
        self.assertEqual(fields(text)["Previous approval"], new)
        self.assertEqual(self.status()["amending"]["n"], 2)

    def pin_of(self, number):
        """Return the hash of a chain entry."""
        return approval_chain.chain(self.status())[number - 1]["hash"]


class Refusals(Amending):
    """Each refusal of amend, with its message, and nothing changed."""

    def test_an_agents_shell_with_no_grant_cannot_amend(self):
        self.begin()
        before = self.status()
        code, out, err = self.amend_it(env=self.agent_env())
        self.assertEqual(code, 2, out + err)
        self.assertIn("no grant", err)
        self.assertIn("amend is for a person's own terminal", err)
        self.assertEqual((self.status(), self.record()), (before, None))

    @person_only
    def test_a_live_driver_refuses(self):
        self.begin()
        context = project_run.context(argparse.Namespace(
            repo=self.repo, specs=self.specs, split=self.SPLIT, agent="claude", agent_command=None, gh="gh",
            backlog_check=None, preflight=None, gate_check=None))
        write(os.path.dirname(context["lock"]), os.path.basename(context["lock"]), json.dumps(
            {"pid": os.getpid(), "start": project_trust.start_time(os.getpid()), "at": "now"}))
        self.addCleanup(lambda: os.path.exists(context["lock"]) and os.remove(context["lock"]))
        self.refused_amend("holds the lock for this project")

    @person_only
    def test_a_live_run_refuses(self):
        self.begin()
        me = {"pid": os.getpid(), "start": project_trust.start_time(os.getpid())}
        self.refused_amend("items are still running (beta)", runs={"beta": {**me, "session": None}})

    @person_only
    def test_a_live_session_refuses(self):
        self.begin()
        self.refused_amend("is still running: amend once it has ended",
                           session={"pid": os.getpid(), "start": project_trust.start_time(os.getpid())})

    @person_only
    def test_a_closed_split_refuses(self):
        self.begin()
        self.refused_amend("the split is closed at abc", closed={"head": "abcdef0123456789", "at": "then"})

    @person_only
    def test_a_shipped_split_refuses(self):
        self.begin()
        self.refused_amend("the split is shipped", shipped={"head": "abcdef0123456789", "at": "then"})

    @person_only
    def test_an_open_amendment_refuses_a_second(self):
        self.begin()
        self.assertEqual(self.amend_it()[0], 0)
        self.refused_amend("amendment A1 is already open: finish it, approve, then `project_run.py resume --approval")

    @person_only
    def test_a_record_that_does_not_end_at_the_last_amendment_refuses(self):
        self.begin()
        write(self.folder, "amendments.md", FILLED.format(previous="a" * 64, changed="beta"))
        err = self.refused_amend("amendments.md ends at A1 and the run holds 1 approval(s), so the next block is A1")
        self.assertIn(RULE, err)

    @person_only
    def test_a_layout_1_project_refuses_and_says_migrate_first(self):
        self.begin()
        with mock.patch.dict(os.environ, {"ENGINEERING_LOOP_SPECS": ""}):
            layout1 = os.path.join(self.tmp, "layout1")
            os.makedirs(os.path.join(layout1, "project"))
            specs = write(layout1, "project/backlog.md", "### W001: x\n")
            self.assertTrue(specs)
            done = subprocess.run([sys.executable, self.run_wrapper, "amend", "--repo", self.repo, "--specs", layout1,
                                   "--split", self.SPLIT], capture_output=True, text=True, check=False,
                                  env=self.env, timeout=300)
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("layout 1", done.stderr)
        self.assertIn("migrate it to splits first", done.stderr)

    @person_only
    def test_no_status_refuses(self):
        code, out, err = self.amend_it()
        self.assertEqual(code, 2, out + err)
        self.assertIn("use start", err)
        self.assertIsNone(self.record())


class RollbackAndFinish(Amending):
    """A save that fails leaves no trace of the block, and finish refuses while an amendment is open."""

    def amend_with_failing_save(self):
        """Run amend in this process, in a person's shell, with save raising; return what it raised."""
        argv = ["amend", "--repo", self.repo, "--specs", self.specs, "--split", self.SPLIT]
        with mock.patch.dict(os.environ, {"CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""}), \
                mock.patch.object(project_run, "save", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                project_run.main(argv)

    def status_text(self):
        """Return status.json's bytes."""
        with open(os.path.join(self.folder, "status.json"), "rb") as handle:
            return handle.read()

    @person_only
    def test_a_failed_save_removes_the_file_amend_made(self):
        self.begin()
        before = self.status_text()
        self.amend_with_failing_save()
        self.assertIsNone(self.record())
        self.assertEqual(self.status_text(), before)
        self.assertNotIn("amending", self.status())

    @person_only
    def test_a_failed_save_restores_an_existing_file_to_its_bytes(self):
        self.begin()
        for notes in (b"earlier notes\n", b"no final newline", b""):
            with open(os.path.join(self.folder, "amendments.md"), "wb") as handle:
                handle.write(notes)
            before = self.status_text()
            self.amend_with_failing_save()
            with open(os.path.join(self.folder, "amendments.md"), "rb") as handle:
                self.assertEqual(handle.read(), notes)
            self.assertEqual(self.status_text(), before)
            self.assertNotIn("amending", self.status())

    @person_only
    def test_finish_refuses_with_the_one_line_while_an_amendment_is_open(self):
        self.begin()
        self.amend_it()
        os.remove(os.path.join(self.folder, "amendments.md"))  # the record is gone; the open amendment is not
        for run in (lambda: self.person_run("finish"), lambda: self.step("finish")):
            code, out, err = run()
            self.assertEqual(code, 2, out + err)
            self.assertIn(OPEN, err)
        self.assertFalse(os.path.exists(os.path.join(self.folder, "project-verify.md")))
        self.assertNotIn("closed", self.status())


class ChangedFileNames(unittest.TestCase):
    """The changed-files line is read by a person before they allow the re-pin: no name may act on the terminal."""

    def line(self, name):
        """Return the changed-files line for one added file of this name."""
        old = {"a.md": "1" * 64}
        status = {"approval": approval_chain.content_of(json.dumps({"files": old})),
                  "amending": {"previous_files": old}}
        return project_run.files_changed(status, {"a.md": "1" * 64, name: "2" * 64})

    def test_a_newline_in_a_name_cannot_start_a_line(self):
        shown = self.line("x\nnext: project_run.py resume --approval abc")
        self.assertNotIn("\n", shown)
        self.assertIn("x\\x0anext:", shown)

    def test_an_escape_and_other_controls_are_shown_not_sent(self):
        shown = self.line("x\x1b[2Jy\ttab\u202e")
        self.assertNotIn("\x1b", shown)
        self.assertNotIn("\t", shown)
        self.assertIn("x\\x1b[2Jy\\x09tab\\u202e (added)", shown)

    def test_an_ordinary_name_is_as_it_was(self):
        self.assertEqual(self.line("docs/rules.md"), "docs/rules.md (added)")


class WhileItIsOpen(Amending):
    """resume and next_item refuse with the one line, and the other person's steps still run."""

    @person_only
    def test_resume_and_the_steps_refuse_with_the_one_line(self):
        self.begin()
        self.assertEqual(self.amend_it()[0], 0)
        for run in (lambda: self.person_run("resume"), lambda: self.step("resume"), lambda: self.step("tip"),
                    lambda: self.step("run", "--feature", "beta", split=False)):
            code, out, err = run()
            self.assertEqual(code, 2, out + err)
            self.assertIn(OPEN, err)
        self.assertEqual(self.status()["items"]["beta"]["state"], "ready")

    @person_only
    def test_the_same_sequence_as_g2s_plain_resume_test_with_the_amendment_open_gives_the_one_line(self):
        self.amend_prepared = self.amend()  # re-approved, amending open, as G-2's test prepares it
        for run in (lambda: self.step("resume"), lambda: self.person_run("resume")):
            code, out, err = run()
            self.assertEqual(code, 2, out + err)
            self.assertIn(OPEN, err)
            self.assertNotIn("the approved documents changed", out + err)

    @person_only
    def test_next_item_refuses(self):
        self.begin()
        self.amend_it()
        context = project_run.context(argparse.Namespace(
            repo=self.repo, specs=self.specs, split=self.SPLIT, agent="claude", agent_command=None, gh="gh",
            backlog_check=None, preflight=None, gate_check=None))
        with self.assertRaises(project_run.Refused) as caught:
            project_run.next_item(context, self.status(), project_run.parse_features(self.folder))
        self.assertEqual(str(caught.exception), OPEN)

    def test_without_an_amendment_next_item_and_resume_do_not_refuse_for_one(self):
        self.begin()
        self.assertEqual(self.step("resume")[0], 0)
        code, out, err = self.person_run("resume")
        self.assertNotIn(OPEN, out + err)

    @person_only
    def test_a_person_can_still_lift_their_stop_and_stop(self):
        self.begin()
        self.amend_it()
        self.assertEqual(self.person_run("stop")[0], 0)
        self.assertEqual(self.person_run("resume", "--lift-stop")[0], 0)


class TheRecordCheck(Repin):
    """`check_backlog.py check` on amendments.md: byte-identical without it, each malformed case refused."""

    def setUp(self):
        """Give the split every document it needs, so only the record decides."""
        super().setUp()
        for name, text in ALL_DOCUMENTS.items():
            write(self.folder, name, text)

    def check(self, record=None):
        """Run the real check on the split with the record (None: no file); return (exit code, output)."""
        path = os.path.join(self.folder, "amendments.md")
        if record is None:
            if os.path.exists(path):
                os.remove(path)
        else:
            write(self.folder, "amendments.md", record)
        code, out, err = run_script("check_backlog.py", "check", self.folder)
        return code, out + err

    def refused(self, record, *words):
        """Require a refusal that holds every word."""
        code, out = self.check(record)
        self.assertEqual(code, 1, out)
        for word in words:
            self.assertIn(word, out)

    def good(self, previous="a" * 64, changed="beta"):
        """Return a filled-in block."""
        return FILLED.format(previous=previous, changed=changed)

    def test_with_no_file_the_output_is_what_it_was(self):
        """The output with no amendments.md is what the code printed before amendment_findings existed."""
        code, out = self.check(None)
        self.assertEqual(code, 0, out)
        self.assertEqual(check_backlog.amendment_findings(self.folder, {"beta": 1}), [])
        with mock.patch.object(check_backlog, "amendment_findings", return_value=[]):
            self.assertEqual(checked_in_process(self.folder), out)
        self.assertEqual(checked_in_process(self.folder), out)

    def test_a_filled_record_passes(self):
        code, out = self.check(self.good())
        self.assertEqual(code, 0, out)
        self.assertEqual(self.check(self.good() + "\n" + self.good().replace("A1", "A2"))[0], 0)
        self.assertEqual(self.check(self.good(changed="beta,\n  gamma"))[0], 0)
        self.assertEqual(self.check(self.good(changed="none"))[0], 0)
        self.assertEqual(self.check(self.good(changed="`beta`; gamma"))[0], 0)

    def test_the_skeleton_as_amend_writes_it_is_refused_for_each_placeholder(self):
        skeleton = project_run.amend_skeleton(1, "a" * 64, {"alpha": "merged", "beta": "ready"})
        code, out = self.check(skeleton)
        self.assertEqual(code, 1, out)
        for placeholder in check_backlog.AMEND_PLACEHOLDERS:
            self.assertIn(f"still holds the skeleton's `{placeholder}`", out)
        self.assertNotIn("names", out)  # the placeholder is the finding, not each word of it

    def test_one_placeholder_left_is_refused(self):
        titles, what, why, changed, covers = check_backlog.AMEND_PLACEHOLDERS
        for old, new, placeholder in (("a second goal", titles, titles), ("the brief gains a goal", what, what),
                                      ("it was missed", why, why), ("Features changed: beta", f"Features changed: {changed}",
                                                                    changed),
                                      ("Merged work: none", f"Merged work: {covers}", covers)):
            self.refused(self.good().replace(old, new), f"still holds the skeleton's `{placeholder}`")

    def test_numbers_that_are_not_one_to_n_in_order_are_refused(self):
        second = self.good().replace("A1", "A2")
        self.refused(second, "numbered A2, not A1 to A1 in order", RULE)
        self.refused(self.good() + "\n" + self.good(), "numbered A1, A1, not A1 to A2 in order")
        self.refused(second + "\n" + self.good(), "numbered A2, A1, not A1 to A2 in order")
        self.refused(self.good() + "\n" + second.replace("A2", "A3"), "numbered A1, A3, not A1 to A2 in order")

    def test_a_features_changed_name_that_is_no_feature_is_refused(self):
        self.refused(self.good(changed="beta, zeta"), "Features changed names zeta, not a feature of the split")
        self.refused(self.good(changed="beta (the new rule)"), "names (the, new, rule)")
        self.refused(self.good(changed="beta\n  - omega"), "names omega")

    def test_a_previous_approval_that_is_not_64_hex_is_refused(self):
        for bad in ("", "abc", "g" * 64, "A" * 64, "a" * 63, "a" * 65, "<hash>"):
            self.refused(self.good(previous=bad), "A1:")
        self.refused(self.good(previous="abc"), "Previous approval is not a 64-digit sha256")

    def test_a_missing_or_empty_field_is_refused(self):
        for label in ("Date", "Previous approval", "What", "Why", "Features changed", "Merged work"):
            kept = [line for line in self.good().splitlines() if not line.startswith(f"- {label}:")]
            self.refused("\n".join(kept) + "\n", f"has no `- {label}:` line")
            blank = re.sub(rf"^- {label}:.*$", f"- {label}:", self.good(), flags=re.MULTILINE)
            self.refused(blank, f"`- {label}:` is empty")

    def test_a_date_that_is_no_day_is_refused(self):
        self.refused(self.good().replace("2026-12-10", "10 December"), "is not a day written YYYY-MM-DD")

    def test_a_heading_that_is_no_block_and_a_file_with_no_block_are_refused(self):
        self.refused(self.good() + "\n## Notes\nsome\n", "'## Notes' is no amendment heading")
        self.refused(self.good().replace("## A1: ", "## A1 "), "is no amendment heading")
        self.refused("some notes\n", "holds no `## A<n>: <title>` block")
        self.refused("", "holds no `## A<n>: <title>` block")

    def test_every_finding_of_a_malformed_block_is_listed_once_per_block(self):
        code, out = self.check(self.good(previous="zz", changed="zeta") + "\n" + self.good().replace("A1", "A2").replace(
            "a second goal", "<title>"))
        self.assertEqual(code, 1, out)
        self.assertEqual(out.count("A1:"), 2, out)
        self.assertEqual(out.count("A2:"), 1, out)

    def test_a_feature_checked_alone_does_not_read_the_record(self):
        write(self.folder, "amendments.md", "garbage\n")
        code, out, err = run_script("check_backlog.py", "check", os.path.join(self.folder, "beta"))
        self.assertEqual(code, 0, out + err)


def checked_in_process(folder):
    """Return what `check_backlog.py check` prints for a folder, run through its main in this process."""
    found = io.StringIO()
    with contextlib.redirect_stdout(found), contextlib.redirect_stderr(found):
        check_backlog.main(["check", folder])
    return found.getvalue()


class EndToEnd(Repin):
    """Amend, edit rules.md, fill the record, approve for real, re-pin, carry on, finish and verify."""

    def setUp(self):
        """A split with every document, approved by the real `approve` with its three features."""
        super().setUp()
        for name, text in ALL_DOCUMENTS.items():
            write(self.folder, name, text)
        write(self.folder, "brief.md", BRIEF)
        for name in self.FEATURES:
            write(self.folder, f"{name}/feature.md", FEATURE.format(name=name, after="none") + "- Goals: G1\n")
        code, out = self.real_approve("person:alice", "alpha,beta,gamma")
        self.assertEqual(code, 0, out)
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "really approved", repo=self.specs)

    def real_approve(self, who, features):
        """Run the real `check_backlog.py approve` in a person's terminal."""
        done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "check_backlog.py"), "approve", self.folder,
                               "--by", who, "--features", features], capture_output=True, text=True, check=False,
                              env=self.env, timeout=300)
        return done.returncode, done.stdout + done.stderr

    @person_only
    def test_the_whole_route(self):
        self.started()
        self.ok("run", "--feature", "alpha", split=False)
        pin = self.status()["approval"]
        code, out, err = self.person_run("amend")
        self.assertEqual(code, 0, out + err)
        write(self.folder, "rules.md", "The rules.\nA new rule.\n")
        with open(os.path.join(self.folder, "amendments.md"), encoding="utf-8") as handle:
            text = handle.read()
        code, out = self.real_approve("person:bob", "beta,gamma")  # the skeleton is not yet filled in
        self.assertEqual(code, 1, out)
        self.assertIn("still holds the skeleton's", out)
        self.assertEqual(self.content(), pin)  # nothing was approved: the refused approve wrote nothing
        filled = (text.replace("<title>", "a new rule").replace("<what changes>", "rules.md gains a rule")
                  .replace("<why>", "the work needs it").replace(
                      "<the amendable features this touches, or none>", "beta").replace(
                      "<the new features that cover it, or none>", "none"))
        write(self.folder, "amendments.md", filled)
        code, out = self.real_approve("person:bob", "beta,gamma")
        self.assertEqual(code, 0, out)
        new = self.content()
        self.assertNotEqual(new, pin)
        code, out, err = self.person_run("resume", "--approval", new[:12])
        self.assertEqual(code, 0, out + err)
        self.assertIn("approval 2", out)
        self.assertIn("rules.md (changed)", out)
        self.assertIn("amendments.md (added)", out)
        status = self.status()
        self.assertNotIn("amending", status)
        self.assertEqual([one["hash"] for one in status["approvals"]], [pin, new])
        self.assertEqual(self.step("resume")[0], 0)  # plain resume
        for name in ("beta", "gamma"):
            self.ok("run", "--feature", name, split=False)
        self.ok("finish", split=True)
        record = os.path.join(self.folder, project_verify.RECORD)
        with open(record, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("Approvals in order: 1 ", text)
        self.assertIn("merged under approval 1", text)
        self.assertIn("merged under approval 2", text)
        write(self.folder, project_verify.RECORD, text.replace(  # the verifier agent's and the person's lines
            f"| cannot tell | {project_verify.NOT_YET} |", "| pass | checked |").replace("not yet checked", "none"))
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "the verifier's judgement", repo=self.specs)
        code, out, err = run_script("project_verify.py", "check", self.folder, "--repo", self.repo)
        self.assertEqual((code, out.strip()), (0, "project verify: pass"), out + err)


SWAPPED = RUN_WRAPPER.replace("sys.exit(project_run.main())", """real_read = project_run.read_json
def read_json(path):
    found = real_read(path)
    if path.endswith("approval.json") and isinstance(found, dict) and "files" in found:
        return {{**found, "approved_by": "second-read", "approved_at": "later-read"}}  # a second read's view
    return found
project_run.read_json = read_json
sys.exit(project_run.main())""")


class CarriedOverFromG2(Repin):
    """The re-pin's record is parsed from the text its hash came from, and it prints the files the amendment changed."""

    def files_at_approval(self):
        """Return the files map of the split's approval.json now."""
        with open(os.path.join(self.folder, "approval.json"), encoding="utf-8") as handle:
            return json.load(handle)["files"]

    def repin(self, previous_files="absent", wrapper=None):
        """Prepare an amendment as G-2's tests do, add the earlier files map as amend records it, and re-pin."""
        old = self.files_at_approval()
        new = self.amend()
        if previous_files != "absent":
            self.edit_status(amending={"n": 1, "previous": self.pin, "previous_files": previous_files or old})
        words = ("resume", "--approval", new[:12])
        if wrapper:
            done = subprocess.run([sys.executable, wrapper, *words, "--repo", self.repo, "--specs", self.specs,
                                   "--split", self.SPLIT], capture_output=True, text=True, check=False, env=self.env,
                                  timeout=300)
            return done.returncode, done.stdout, done.stderr
        return self.person_run(*words)

    @person_only
    def test_the_records_by_and_at_come_from_the_text_the_hash_came_from(self):
        wrapper = write(self.tmp, "swapped.py", SWAPPED.format(
            scripts=SCRIPTS, overrides=os.path.join(self.tmp, "overrides.json")))
        code, out, err = self.repin(wrapper=wrapper)
        self.assertEqual(code, 0, out + err)
        entry = self.status()["approvals"][1]
        self.assertEqual((entry["by"], entry["at"]), ("person:bob", "later"))

    @person_only
    def test_the_repin_prints_the_files_the_amendment_changed(self):
        code, out, err = self.repin(previous_files=None)
        self.assertEqual(code, 0, out + err)
        self.assertIn("changed files: amendments.md (added), brief.md (changed)", out)

    def test_a_file_removed_and_one_unchanged_are_told_apart(self):
        old = {"a.md": "1" * 64, "b.md": "2" * 64, "c.md": "3" * 64}
        status = {"approval": approval_chain.content_of(json.dumps({"files": old})), "amending": {
            "n": 1, "previous": "x", "previous_files": old}}
        new = {"a.md": "1" * 64, "b.md": "4" * 64, "d.md": "5" * 64}
        self.assertEqual(project_run.files_changed(status, new), "b.md (changed), c.md (removed), d.md (added)")
        self.assertEqual(project_run.files_changed(status, old), "none")

    @person_only
    def test_with_no_earlier_files_recorded_it_says_so_and_still_re_pins(self):
        code, out, err = self.repin()
        self.assertEqual(code, 0, out + err)
        self.assertIn("changed files: not recorded for this amendment", out)

    @person_only
    def test_earlier_files_that_are_not_the_pins_are_not_believed(self):
        code, out, err = self.repin(previous_files={"brief.md": "6" * 64})
        self.assertEqual(code, 0, out + err)
        self.assertIn("changed files: not recorded for this amendment", out)
        self.assertNotIn("brief.md (", out)


class GateRecognition(unittest.TestCase):
    """The gate's command judge reads person_step.step_of: amend is a step, resume without a flag still is not."""

    def called(self, line):
        """Return what the gate's judge reads from a command line."""
        return person_step.step_of(line.split())

    def test_amend_is_a_person_step(self):
        for line in ("python3 project_run.py amend --split S --repo R", "python3 project_run.py amend --repo R --split S",
                     "python3 ../scripts/project_run.py amend --split S", "python3 -B project_run.py amend --split=S"):
            self.assertEqual(self.called(line)[0], "project_run.py", line)
            self.assertEqual(self.called(line)[1][0], "amend", line)

    def test_what_is_not_amend_is_not_a_step(self):
        for line in ("python3 project_step.py amend --split S", "python3 project_run.py amended --split S",
                     "python3 project_run.py status --split S", "python3 project_run.py --split S amend",
                     "python3 check_backlog.py amend S"):
            self.assertIsNone(self.called(line), line)

    def test_the_plain_resume_cases_of_g2_still_hold_with_amend_in_steps(self):
        self.assertIn("amend", person_step.STEPS["project_run.py"])
        for line in ("python3 project_run.py resume --repo R", "python3 project_run.py resume",
                     "python3 project_step.py resume --repo R", "python3 project_step.py resume --approval abcdef123456"):
            self.assertIsNone(self.called(line), line)
        for line in ("python3 project_run.py resume --approval abcdef123456 --repo R",
                     "python3 project_run.py resume --lift-stop --repo R"):
            self.assertEqual(self.called(line)[1][0], "resume", line)

    def test_the_prompt_says_what_amend_does_for_the_split(self):
        said = person_step.ask_reason("project_run.py", "amend --split release-1 --repo prod".split())
        self.assertIn("open an amendment of the approved split release-1 in repo prod", said)
        self.assertNotIn("lift the stop", said)


if __name__ == "__main__":
    unittest.main()
