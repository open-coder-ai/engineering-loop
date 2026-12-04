"""Tests for project_run.py on a layout-2 specs folder: one split's driver state, features for items, the checks."""
import argparse
import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, write
from test_check_backlog import PREFLIGHT

sys.path.insert(0, SCRIPTS)
import check_backlog  # noqa: E402
import loop_paths  # noqa: E402
import project_run  # noqa: E402
import project_sync  # noqa: E402
import project_trust  # noqa: E402
import project_verify  # noqa: E402

NAME = "demo"
PERSON = {"CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""}
ALLOWED = "- Agent tool: claude · Commands allowed without a prompt: `git status`, `python -m unittest`\n"
FEATURE = "# Feature: {name}\n- After: {after}\n- Kind: feature\n- Goal: {name} works.\n"


def sha(text):
    """Return the sha256 of a text as approve records a file."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class Layout2Case(RepoCase):
    """A production repo and a specs repo laid out in splits, with one driver home per test."""

    def setUp(self):
        """Create the specs repo, a settings home, and the saved link from the production repo to the specs repo."""
        super().setUp()
        self.specs, _ = self.specs_repo()
        self.project = os.path.join(self.specs, NAME)
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        patch = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": home.name, "ENGINEERING_LOOP_SPECS": "",
                                             "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.com",
                                             "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.com",
                                             **PERSON})
        patch.start()
        self.addCleanup(patch.stop)
        write(self.project, ".layout", "specs-layout: 2\n")
        self.assertEqual(loop_paths.main(["set", "--specs", self.specs, "--name", NAME, "--repo", self.repo]), 0)

    def split(self, name, kind="project", features=(), approved=(), dropped=(), after=None):
        """Write a split with its documents and approval, and features; approve those named in `approved`."""
        folder = os.path.join(self.project, name)
        write(folder, "split.md", f"kind: {kind}\n")
        if kind == "single":
            return folder
        write(folder, "brief.md", "A brief.\n")
        write(folder, "preflight.md", PREFLIGHT.replace("project/demo", f"project/{name}") + ALLOWED)
        files = {key: check_backlog.sha256(os.path.join(folder, key)) for key in ("brief.md", "preflight.md")}
        write(folder, "approval.json", json.dumps({"approved_by": "person:alice", "approved_at": "then",
                                                   "files": files}))
        content = loop_paths.approved_content(os.path.join(folder, "approval.json"))
        for feature in features:
            text = FEATURE.format(name=feature, after=(after or {}).get(feature, "none"))
            text += "dropped: yes\n" if feature in dropped else ""
            path = write(folder, f"{feature}/feature.md", text)
            if feature in approved:
                self.approve(folder, feature, content, {"feature.md": check_backlog.sha256(path)})
        return folder

    def approve(self, folder, feature, content, files):
        """Write a feature's approval.json as check_backlog.py approve records it."""
        write(folder, f"{feature}/approval.json", json.dumps({"feature": feature, "files": files,
                                                              "split_content": content, "by": "person:alice",
                                                              "at": "then"}))

    def driver_status(self, ctx, **more):
        """Return a status as the driver of a split saves it, with one merged feature, alpha."""
        return {
            "project": NAME, "branch": f"project/{ctx['split']}", "approval": project_run.approved_of(
                ctx, os.path.join(ctx["project_dir"], "approval.json")), "stopped": None, "streak": 0, "ended": [],
            "repair": None, "session": None, "incomplete": False, "final_pr": None,
            "plugin_sha256": project_trust.plugin_digest(), "delivered_tip": "a" * 40,
            "totals": {"agent_runs": 0, "tokens": None, "cache_read_tokens": 0, "sessions": 0, "sessions_measured": 0,
                       "sessions_costed": 0, "usd": 0.0, "started_at": project_run.now()},
            "items": {"alpha": {**project_run.new_item(), "state": "merged", "commit": "a" * 40}}, **more}

    def args(self, split=None, **more):
        """Return the command-line namespace project_run.context reads."""
        return argparse.Namespace(repo=self.repo, specs=self.specs, agent="claude", agent_command=None, gh="gh",
                                  backlog_check=None, preflight=None, gate_check=None, split=split, **more)

    def ctx(self, split, **more):
        """Return the driver context of a split."""
        return project_run.context(self.args(split, **more))


class Context(Layout2Case):
    """A layout-2 command works on one named split, and two splits never share driver state."""

    def test_no_split_refuses_and_names_the_project_splits(self):
        self.split("release-1")
        self.split("single", kind="single")
        with self.assertRaises(project_run.Refused) as caught:
            self.ctx(None)
        self.assertIn("--split", str(caught.exception))
        self.assertIn("release-1", str(caught.exception))
        self.assertNotIn("single)", str(caught.exception))

    def test_the_context_of_a_split_files_everything_under_that_split(self):
        folder = self.split("release-1")
        ctx = self.ctx("release-1")
        key = loop_paths.run_key(loop_paths.resolve(self.repo, self.specs), "release-1")
        self.assertEqual(ctx["project_dir"], folder)
        self.assertEqual((ctx["layout"], ctx["split"], ctx["key"]), (2, "release-1", key))
        self.assertEqual(ctx["status"], os.path.join(folder, "status.json"))
        self.assertEqual(ctx["status_md"], os.path.join(folder, "status.md"))
        for name in ("lock", "state", "sessions_dir", "stop_file"):
            self.assertIn(key, os.path.basename(ctx[name]))

    def test_two_splits_share_no_driver_state(self):
        self.split("release-1")
        self.split("bugs-2027-01")
        first, second = self.ctx("release-1"), self.ctx("bugs-2027-01")
        for name in ("lock", "state", "sessions_dir", "stop_file", "status", "status_md", "project_dir"):
            self.assertNotEqual(first[name], second[name], name)

    def test_the_locks_of_two_splits_are_held_at_once_and_one_split_has_one_driver(self):
        self.split("release-1")
        self.split("bugs-2027-01")
        first, second, again = self.ctx("release-1"), self.ctx("bugs-2027-01"), self.ctx("release-1")
        self.addCleanup(project_run.drop_lock, first)
        self.addCleanup(project_run.drop_lock, second)
        project_run.take_lock(first)
        project_run.take_lock(second)
        with self.assertRaises(project_run.Refused):
            project_run.take_lock(again)

    def test_a_single_split_and_an_unknown_split_are_refused(self):
        self.split("release-1")
        self.split("single", kind="single")
        with self.assertRaises(project_run.Refused) as caught:
            self.ctx("single")
        self.assertIn("single split", str(caught.exception))
        with self.assertRaises(project_run.Refused) as caught:
            self.ctx("release-9")
        self.assertIn("no split", str(caught.exception))

    def test_a_split_whose_split_md_is_unreadable_stops_only_its_own_commands(self):
        folder = self.split("release-1")
        write(self.project, "release-2/split.md", "no kind here\n")
        self.assertEqual(self.ctx("release-1")["project_dir"], folder)
        with self.assertRaises(project_run.Refused) as caught:
            self.ctx("release-2")
        self.assertIn("kind: project", str(caught.exception))
        with self.assertRaises(project_run.Refused) as caught:
            self.ctx(None)
        self.assertIn("release-1", str(caught.exception))
        self.assertNotIn("release-2", str(caught.exception))

    def test_a_layout_1_project_refuses_a_split(self):
        os.remove(os.path.join(self.project, ".layout"))
        write(self.project, "project/brief.md", "A brief.\n")
        with self.assertRaises(project_run.Refused) as caught:
            self.ctx("release-1")
        self.assertIn("not laid out in splits", str(caught.exception))

    def test_a_layout_1_project_keeps_its_names_and_folders(self):
        os.remove(os.path.join(self.project, ".layout"))
        write(self.project, "project/brief.md", "A brief.\n")
        ctx = self.ctx(None)
        tag = hashlib.sha256(self.project.encode("utf-8")).hexdigest()[:10]
        self.assertEqual((ctx["layout"], ctx["split"]), (1, None))
        self.assertEqual(ctx["project_dir"], os.path.join(self.project, "project"))
        self.assertTrue(ctx["lock"].endswith(f"{NAME}-{tag}.lock"))
        self.assertTrue(ctx["state"].endswith(f"{NAME}-{tag}.state.json"))


class Backlog(Layout2Case):
    """The features a split runs are the approved ones that are not dropped, named, never numbered."""

    def test_the_backlog_is_the_approved_features_that_are_not_dropped(self):
        folder = self.split("release-1", features=("alpha", "beta", "gamma", "delta"),
                            approved=("alpha", "beta", "delta"), dropped=("delta",), after={"beta": "alpha"})
        found = project_run.parse_features(folder)
        self.assertEqual([item["id"] for item in found], ["alpha", "beta"])
        self.assertEqual([item["after"] for item in found], [[], ["alpha"]])
        self.assertEqual(found[0]["title"], "")

    def test_prepare_reads_the_split_and_settle_orders_its_features(self):
        self.split("release-1", features=("alpha", "beta"), approved=("alpha", "beta"), after={"beta": "alpha"})
        ctx, backlog = project_run.prepare(self.args("release-1"))
        status = {"items": {item["id"]: project_run.new_item() for item in backlog}}
        project_run.settle(status, backlog)
        self.assertEqual({name: entry["state"] for name, entry in status["items"].items()},
                         {"alpha": "ready", "beta": "waiting"})
        self.assertEqual(ctx["backlog"], backlog)

    def test_a_legacy_split_is_never_started_or_run(self):
        folder = self.split("release-1", features=("alpha",), approved=("alpha",))
        write(folder, "split.md", "kind: project\nlegacy: yes\n")
        with self.assertRaises(project_run.Refused) as caught:
            project_run.prepare(self.args("release-1"))
        self.assertIn("legacy", str(caught.exception))

    def test_a_legacy_split_refuses_every_command_that_reads_its_state(self):
        folder = self.split("release-1", features=("alpha",), approved=("alpha",))
        write(folder, "split.md", "kind: project\nlegacy: yes\n")
        for words in (("reopen",), ("ship",), ("unpark", "--feature", "alpha"), ("accept",), ("status",),
                      ("clear-session", "--feature", "alpha")):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = project_run.main([*words, "--repo", self.repo, "--specs", self.specs, "--split", "release-1"])
            self.assertEqual(code, 2, words)
            self.assertIn("legacy: yes", err.getvalue(), words)

    def test_a_split_with_no_approved_feature_refuses(self):
        self.split("release-1", features=("alpha",))
        with self.assertRaises(project_run.Refused) as caught:
            project_run.prepare(self.args("release-1"))
        self.assertIn("no approved feature", str(caught.exception))

    def test_a_name_in_two_splits_refuses_the_run_and_picks_neither(self):
        self.split("release-1", features=("alpha",), approved=("alpha",))
        self.split("release-2", features=("alpha",), approved=("alpha",))
        with self.assertRaises(project_run.Refused) as caught:
            project_run.prepare(self.args("release-1"))
        self.assertIn("duplicate feature name alpha", str(caught.exception))
        self.assertIn("release-2", str(caught.exception))


class Approval(Layout2Case):
    """A split's approval is its approved content; a feature's own approval is judged beside it."""

    def setUp(self):
        """One split with an approved feature, a context, and the approved content as a run would record it."""
        super().setUp()
        self.folder = self.split("release-1", features=("alpha",), approved=("alpha",))
        self.ctx1 = self.ctx("release-1")
        self.approval = os.path.join(self.folder, "approval.json")
        self.content = project_run.approved_of(self.ctx1, self.approval)
        self.status = {"approval": self.content}

    def approval_record(self):
        """Return the split's approval.json as a dict."""
        with open(self.approval, encoding="utf-8") as handle:
            return json.load(handle)

    def test_approving_again_with_nothing_changed_stops_no_run(self):
        record = self.approval_record()
        write(self.folder, "approval.json", json.dumps({**record, "approved_by": "person:bob", "approved_at": "later"}))
        self.assertEqual(project_run.approved_of(self.ctx1, self.approval), self.content)
        self.ctx1["backlog_check"] = [sys.executable, "-c", "pass"]
        self.assertEqual(project_run.check_project(self.ctx1, self.content), self.content)

    def test_a_changed_approved_document_stops_the_run(self):
        record = self.approval_record()
        record["files"]["brief.md"] = "0" * 64
        write(self.folder, "approval.json", json.dumps(record))
        self.ctx1["backlog_check"] = [sys.executable, "-c", "pass"]
        with self.assertRaises(project_run.Stopped) as caught:
            project_run.check_project(self.ctx1, self.content)
        self.assertIn("approved documents changed", caught.exception.reason)

    def test_a_missing_approval_refuses(self):
        os.remove(self.approval)
        with self.assertRaises(project_run.Refused):
            project_run.check_project(self.ctx1, self.content)

    def test_an_approved_feature_stands(self):
        project_run.check_feature(self.ctx1, self.status, "alpha")

    def test_a_feature_with_no_approval_stops(self):
        os.remove(os.path.join(self.folder, "alpha", "approval.json"))
        with self.assertRaises(project_run.Stopped) as caught:
            project_run.check_feature(self.ctx1, self.status, "alpha")
        self.assertIn("not approved", caught.exception.reason)

    def test_an_edited_feature_stops(self):
        write(self.folder, "alpha/feature.md", FEATURE.format(name="alpha", after="none") + "- Must: more\n")
        with self.assertRaises(project_run.Stopped) as caught:
            project_run.check_feature(self.ctx1, self.status, "alpha")
        self.assertIn("feature.md was changed after approval", caught.exception.reason)

    def test_a_feature_approved_with_other_split_documents_stops(self):
        status = {"approval": "f" * 64}  # the split the run began with is not the one the feature was approved with
        with self.assertRaises(project_run.Stopped) as caught:
            project_run.check_feature(self.ctx1, status, "alpha")
        self.assertIn("split documents other than", caught.exception.reason)

    def test_a_result_that_predates_the_drivers_first_session_never_counts(self):
        spec = os.path.join(self.folder, "alpha")
        write(spec, "result.json", json.dumps({"feature": "alpha", "state": "merged", "commit": "a" * 40}))
        with self.assertRaises(project_run.Stopped) as caught:
            project_run.mark_feature(self.ctx1, self.status, "alpha", project_run.new_item())
        self.assertIn("before the driver's first session", caught.exception.reason)
        fresh = project_run.new_item()
        self.assertIsNone(project_run.own_result(self.ctx1, fresh, spec, "alpha"))  # no session has run
        self.assertIsNotNone(project_run.own_result(self.ctx1, {**fresh, "attempts": 1}, spec, "alpha"))

    def test_a_person_made_repair_name_is_refused_and_is_never_the_registered_repair(self):
        self.split("release-1", features=("alpha", "repair-7"), approved=("alpha", "repair-7"))
        with self.assertRaises(project_run.Refused) as caught:
            project_run.parse_features(self.folder)
        self.assertIn("repair-7", str(caught.exception))
        write(self.folder, "repair-7/spec.md", "edited after approval\n")
        self.ctx1["backlog_check"] = [sys.executable, "-c", "pass"]
        with self.assertRaises(project_run.Stopped):
            project_run.check_item(self.ctx1, self.status, "repair-7", {"own_spec": False})
        self.status["repair"] = {"item": "repair-1", "prompt": "p"}
        project_run.check_item(self.ctx1, self.status, "repair-1", {})  # the driver's own repair has no approval

    def test_the_runs_own_spec_is_tolerated_only_when_the_feature_was_approved_without_one(self):
        write(self.folder, "alpha/spec.md", "The run's own spec.\n")
        with self.assertRaises(project_run.Stopped):
            project_run.check_feature(self.ctx1, self.status, "alpha", {"own_spec": False})
        with self.assertRaises(project_run.Stopped):
            project_run.check_feature(self.ctx1, self.status, "alpha")
        project_run.check_feature(self.ctx1, self.status, "alpha", {"own_spec": True})

    def test_the_tolerance_covers_nothing_else(self):
        write(self.folder, "alpha/spec.md", "The run's own spec.\n")
        write(self.folder, "alpha/feature.md", FEATURE.format(name="alpha", after="none") + "- Must: more\n")
        with self.assertRaises(project_run.Stopped) as caught:
            project_run.check_feature(self.ctx1, self.status, "alpha", {"own_spec": True})
        self.assertIn("feature.md was changed after approval", caught.exception.reason)

    def test_an_approved_spec_changed_by_the_run_stops(self):
        path = write(self.folder, "alpha/spec.md", "Approved spec.\n")
        content = loop_paths.approved_content(self.approval)
        self.approve(self.folder, "alpha", content, {"feature.md": check_backlog.sha256(
            os.path.join(self.folder, "alpha", "feature.md")), "spec.md": check_backlog.sha256(path)})
        project_run.check_feature(self.ctx1, self.status, "alpha", {"own_spec": False})
        write(self.folder, "alpha/spec.md", "Rewritten by the run.\n")
        with self.assertRaises(project_run.Stopped):
            project_run.check_feature(self.ctx1, self.status, "alpha", {"own_spec": True})

    def test_the_first_run_notes_whether_the_run_writes_the_spec(self):
        entry = project_run.new_item()
        project_run.mark_feature(self.ctx1, self.status, "alpha", entry)
        self.assertEqual((entry["spec"], entry["own_spec"]), ("alpha", True))
        path = write(self.folder, "beta/spec.md", "Approved spec.\n")
        write(self.folder, "beta/feature.md", FEATURE.format(name="beta", after="none"))
        self.approve(self.folder, "beta", self.content, {
            "feature.md": check_backlog.sha256(os.path.join(self.folder, "beta", "feature.md")),
            "spec.md": check_backlog.sha256(path)})
        other = project_run.new_item()
        project_run.mark_feature(self.ctx1, self.status, "beta", other)
        self.assertEqual((other["spec"], other["own_spec"]), ("beta", False))

    def test_the_spec_folder_of_a_feature_is_its_own_folder(self):
        self.assertEqual(project_run.spec_for(self.ctx1, "alpha", 0), os.path.join(self.folder, "alpha"))
        self.assertIsNone(project_run.spec_for(self.ctx1, "beta", 0))
        self.assertEqual(project_run.highest_spec(self.ctx1), 0)

    def test_a_dead_attempt_never_drops_the_approved_folder(self):
        entry = {**project_run.new_item(), "attempts": 1, "floor": 0, "own_spec": True}
        spec = os.path.join(self.folder, "alpha")
        self.ctx1["cfg"] = {"hours": 2}
        why, kept = project_run.attempt_check(self.ctx1, entry, spec)
        self.assertEqual((why, kept), (None, spec))

    def test_the_approved_spec_is_not_work_done(self):
        spec = os.path.join(self.folder, "alpha")
        write(spec, "spec.md", "Approved spec.\n")
        def no_branch(repo, *args):
            """Succeed at the fetch, find no item branch."""
            return (0, "") if args[0] == "fetch" else (1, "")

        with mock.patch.object(project_run, "run_git", side_effect=no_branch):
            self.assertTrue(project_run.progressed({"layout": 1, "production": self.repo}, spec))  # layout 1: work
            self.assertFalse(project_run.progressed(self.ctx1, spec))
            write(spec, "plan.md", "A plan the run wrote.\n")
            self.assertTrue(project_run.progressed(self.ctx1, spec))

    def test_a_result_may_name_the_feature_and_only_that_feature(self):
        spec = os.path.join(self.folder, "alpha")
        write(spec, "result.json", json.dumps({"feature": "alpha", "state": "failed", "reason": "x"}))
        self.assertIsNotNone(project_run.result_of(spec, "alpha", True))
        self.assertIsNone(project_run.result_of(spec, "alpha"))
        self.assertIsNone(project_run.result_of(spec, "beta", True))
        write(spec, "result.json", json.dumps({"feature": "alpha", "item": "beta", "state": "failed"}))
        self.assertIsNone(project_run.result_of(spec, "alpha", True))

    def test_the_project_branch_is_the_splits_own(self):
        self.ctx1["backlog_check"] = [sys.executable, "-c", "pass"]
        project_run.load_preflight(self.ctx1)
        self.assertEqual(self.ctx1["cfg"]["branch"], "project/release-1")
        write(self.folder, "preflight.md", PREFLIGHT + ALLOWED)  # names project/demo, not this split's branch
        files = self.approval_record()["files"]
        files["preflight.md"] = check_backlog.sha256(os.path.join(self.folder, "preflight.md"))
        write(self.folder, "approval.json", json.dumps({"files": files}))
        with self.assertRaises(project_run.Refused) as caught:
            project_run.load_preflight(self.ctx1)
        self.assertIn("project/release-1", str(caught.exception))


class Endings(Layout2Case):
    """An ending is an entry of the ended list; the Stop after streak is derived from the list."""

    def setUp(self):
        """A split context and a status that has begun."""
        super().setUp()
        self.split("release-1", features=("alpha",), approved=("alpha",))
        self.ctx1 = self.ctx("release-1")
        self.ctx1["backlog"] = [{"id": "alpha", "after": []}, {"id": "beta", "after": []}]
        self.status = {"items": {"alpha": project_run.new_item(), "beta": project_run.new_item()}, "streak": 0,
                       "ended": []}

    def test_each_ending_is_listed_and_the_streak_counts_the_failed_and_parked_at_the_end(self):
        clock = iter(f"2026-12-04T10:00:0{second}.000000+00:00" for second in range(1, 5))
        with mock.patch.object(project_run, "ended_now", side_effect=lambda: next(clock)):
            for name, state in (("alpha", "failed"), ("beta", "parked")):
                project_run.record_end(self.ctx1, self.status, name, state)
            self.assertEqual([(one["feature"], one["state"]) for one in self.status["ended"]],
                             [("alpha", "failed"), ("beta", "parked")])
            self.assertEqual(self.status["streak"], 2)
            project_run.record_end(self.ctx1, self.status, "alpha", "merged")
            self.assertEqual(self.status["streak"], 0)
            project_run.record_end(self.ctx1, self.status, "beta", "failed")
            self.assertEqual(self.status["streak"], 1)

    def test_end_item_records_the_ending(self):
        entry = self.status["items"]["alpha"]
        entry["state"] = "failed"
        with mock.patch.object(project_run, "save"), mock.patch.object(project_run, "publish"):
            project_run.end_item(self.ctx1, self.status, "alpha", entry, os.path.join(self.project, "release-1",
                                                                                     "alpha"))
        self.assertEqual(self.status["streak"], 1)
        self.assertEqual(self.status["ended"][0]["feature"], "alpha")
        self.assertEqual(entry["spec"], "alpha")

    def test_layout_1_keeps_its_counter(self):
        status = {"items": {}, "streak": 1}
        project_run.record_end({"layout": 1}, status, "W001", "failed")
        self.assertEqual((status["streak"], "ended" in status), (2, False))
        project_run.record_end({"layout": 1}, status, "W002", "merged")
        self.assertEqual(status["streak"], 0)

    def test_repair_items_are_named_repair_n_in_layout_2_and_R_in_layout_1(self):
        self.status["items"]["repair-1"] = project_run.new_item()
        self.assertEqual(project_run.next_repair(self.status), "repair-2")
        self.assertEqual(project_run.next_repair({"items": {"R001": {}}}), "R002")

    def test_a_session_prompt_names_the_feature(self):
        self.assertEqual(project_run.item_prompt({**self.status, "branch": "project/release-1"}, "alpha"),
                         "/engineering-loop:run --feature alpha --base project/release-1 --no-questions")
        self.assertEqual(project_run.item_prompt({"branch": "project/demo"}, "W001"),
                         "/engineering-loop:run --item W001 --base project/demo --no-questions")

    def test_the_commands_a_person_runs_name_the_split_and_the_feature(self):
        self.assertIn("--split release-1", project_run.accept_command(self.ctx1))
        self.assertIn("clear-session --feature alpha", project_run.clear_command(self.ctx1, "alpha"))
        self.assertIn("--split release-1", project_run.lift_command(self.ctx1))
        self.assertNotIn("--split", project_run.accept_command({"production": self.repo}))
        self.assertIn("clear-session --item W001", project_run.clear_command({"production": self.repo}, "W001"))


class SplitState(Layout2Case):
    """finish closes the split, reopen reverses it, ship ends it; nothing starts on a closed or shipped split."""

    def setUp(self):
        """A split context."""
        super().setUp()
        self.folder = self.split("release-1", features=("alpha",), approved=("alpha",))
        self.ctx1 = self.ctx("release-1")

    def finish(self, status, tip="a" * 40):
        """Run finish against stand-ins for git, the suite and the record builder; return (exit code, record path)."""
        record = os.path.join(self.folder, project_verify.RECORD)
        with mock.patch.multiple(project_run, check_plugin=mock.DEFAULT, note_tip=mock.DEFAULT, save=mock.DEFAULT,
                                 publish=mock.DEFAULT, say_next=mock.DEFAULT, record_stands=mock.DEFAULT,
                                 leave_on_project_branch=mock.DEFAULT, project_tip=mock.DEFAULT,
                                 suite_of=mock.DEFAULT) as stand, \
                mock.patch.object(project_run.verify_sweep, "run", return_value=[]), \
                mock.patch.object(project_run, "is_ancestor", return_value=True), \
                mock.patch.object(project_verify, "build", return_value="record\n") as built:
            stand["project_tip"].return_value = tip
            stand["suite_of"].return_value = ["python -m unittest"]
            stand["record_stands"].return_value = False
            self.built = built
            return project_run.finish(self.ctx1, status, checked=True), record

    def status(self, **more):
        """Return a status of one merged feature."""
        return {"items": {"alpha": {**project_run.new_item(), "state": "merged", "commit": "a" * 40}},
                "branch": "project/release-1", "streak": 0, "ended": [], "stopped": None, **more}

    def test_finish_writes_the_record_in_the_split_and_closes_the_split_at_the_head(self):
        status = self.status()
        code, record = self.finish(status)
        self.assertEqual(code, 0)
        with open(record, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "record\n")
        self.assertEqual(self.built.call_args.args[0], self.folder)
        self.assertEqual(status["closed"]["head"], "a" * 40)
        self.assertEqual(project_run.split_state(status), "closed")

    def test_finish_run_again_keeps_the_first_close_of_a_head_and_a_new_head_replaces_it(self):
        status = self.status(closed={"head": "a" * 40, "at": "first"})
        self.finish(status)
        self.assertEqual(status["closed"], {"head": "a" * 40, "at": "first"})
        self.finish(status, tip="b" * 40)
        self.assertEqual(status["closed"]["head"], "b" * 40)
        self.assertNotEqual(status["closed"]["at"], "first")

    def test_a_red_branch_closes_nothing_and_a_green_one_does(self):
        status = self.status()
        record = os.path.join(self.folder, project_verify.RECORD)
        with mock.patch.multiple(project_run, check_plugin=mock.DEFAULT, note_tip=mock.DEFAULT, save=mock.DEFAULT,
                                 publish=mock.DEFAULT, leave_on_project_branch=mock.DEFAULT,
                                 project_tip=mock.DEFAULT, suite_of=mock.DEFAULT, is_ancestor=mock.DEFAULT,
                                 suite_state=mock.DEFAULT) as stand, \
                mock.patch.object(project_run.verify_sweep, "run", return_value=[]):
            stand["is_ancestor"].return_value = True
            stand["project_tip"].return_value = "a" * 40
            stand["suite_of"].return_value = ["python -m unittest"]
            stand["suite_state"].return_value = "python -m unittest"
            self.assertEqual(project_run.finish(self.ctx1, status), 1)
        self.assertNotIn("closed", status)
        self.assertFalse(os.path.exists(record))
        status["stopped"] = None  # the loop clears the stop before it finishes again
        self.assertEqual(self.finish(status)[0], 0)
        self.assertEqual(status["closed"]["head"], "a" * 40)

    def test_a_closed_split_refuses_an_item_a_run_and_a_new_feature(self):
        status = self.status(runs={})
        project_sync.claim(status, "alpha")  # an open split takes a run
        self.assertEqual(list(status["runs"]), ["alpha"])
        status = self.status(closed={"head": "a" * 40, "at": "now"}, runs={})
        with self.assertRaises(project_run.Refused) as caught:
            project_run.next_item(self.ctx1, status, [{"id": "alpha", "after": []}])
        self.assertIn("closed at aaaaaaaaaaaa", str(caught.exception))
        with self.assertRaises(project_run.Refused):
            project_sync.claim(status, "alpha")
        self.assertEqual(status["runs"], {})

    def test_status_md_says_when_the_split_is_closed_or_shipped(self):
        status = self.driver_status(self.ctx1)
        self.assertNotIn("Closed", project_run.render(status))
        status["closed"] = {"head": "a" * 40, "at": "then"}
        self.assertIn("Closed at aaaaaaaaaaaa", project_run.render(status))
        status["shipped"] = {"head": "a" * 40, "at": "later"}
        text = project_run.render(status)
        self.assertIn("Shipped at aaaaaaaaaaaa", text)
        self.assertNotIn("Closed at", text)

    def test_reopen_clears_the_close_and_keeps_its_history(self):
        status = self.status(closed={"head": "a" * 40, "at": "then"})
        project_run.reopen_split(self.ctx1, status)
        self.assertEqual(project_run.split_state(status), "open")
        self.assertEqual(status["reopened"][0]["head"], "a" * 40)
        with self.assertRaises(project_run.Refused):
            project_run.reopen_split(self.ctx1, status)  # nothing to reverse

    def test_ship_needs_a_close_and_ends_the_split_for_good(self):
        status = self.status()
        with self.assertRaises(project_run.Refused):
            project_run.ship_split(status)
        status["closed"] = {"head": "a" * 40, "at": "then"}
        project_run.ship_split(status)
        self.assertEqual((project_run.split_state(status), status["shipped"]["head"]), ("shipped", "a" * 40))
        with self.assertRaises(project_run.Refused):
            project_run.ship_split(status)
        with self.assertRaises(project_run.Refused) as caught:
            project_run.reopen_split(self.ctx1, status)
        self.assertIn("never reopened", str(caught.exception))
        with self.assertRaises(project_run.Refused):
            project_sync.claim(status, "alpha")

    def test_a_feature_approved_after_the_split_began_gets_its_own_entry_unless_the_split_is_closed(self):
        write(self.folder, "beta/feature.md", FEATURE.format(name="beta", after="none"))
        self.approve(self.folder, "beta", project_run.approved_of(self.ctx1, os.path.join(self.folder,
                                                                                         "approval.json")),
                     {"feature.md": check_backlog.sha256(os.path.join(self.folder, "beta", "feature.md"))})
        backlog = project_run.parse_features(self.folder)
        self.assertEqual([item["id"] for item in backlog], ["alpha", "beta"])
        status = {**self.status(), "session": None, "approval": "x", "plugin_sha256": "p", "totals": {}}
        with mock.patch.multiple(project_run, load_status=mock.DEFAULT, check_plugin=mock.DEFAULT,
                                 record_lock=mock.DEFAULT, person_stop=mock.DEFAULT, refuse_live=mock.DEFAULT,
                                 publish_branch=mock.DEFAULT, save=mock.DEFAULT) as stand, \
                mock.patch.object(project_run.project_guard, "restore_summaries", return_value=([], [])):
            stand["load_status"].return_value = status
            project_run.reopen_project(self.ctx1, backlog)
            self.assertEqual(status["items"]["beta"]["state"], "waiting")
            status["items"].pop("beta")
            status["closed"] = {"head": "a" * 40, "at": "then"}
            with self.assertRaises(project_run.Refused):
                project_run.reopen_project(self.ctx1, backlog)
        self.assertNotIn("beta", status["items"])


class Steps(Layout2Case):
    """A person's steps on a split: reopen and ship go through the driver's lock, save and record."""

    def setUp(self):
        """A split whose driver has saved a closed status, and the person's shell."""
        super().setUp()
        self.folder = self.split("release-1", features=("alpha",), approved=("alpha",))
        self.ctx1 = self.ctx("release-1")
        self.status = self.driver_status(self.ctx1, closed={"head": "a" * 40, "at": "then"})
        project_run.save(self.ctx1, self.status)

    def main(self, *words):
        """Run project_run.main with a command for the split; return (exit code, stdout, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(project_run.project_trust, "adopt_orphans", return_value=False):
            code = project_run.main([*words, "--repo", self.repo, "--specs", self.specs, "--split", "release-1"])
        return code, out.getvalue(), err.getvalue()

    def saved(self):
        """Return the status.json on disk."""
        with open(os.path.join(self.folder, "status.json"), encoding="utf-8") as handle:
            return json.load(handle)

    def test_reopen_opens_the_split_and_the_next_save_agrees_with_the_record(self):
        code, out, err = self.main("reopen")
        self.assertEqual(code, 0, err)
        self.assertIn("is now open", out)
        saved = self.saved()
        self.assertNotIn("closed", saved)
        self.assertEqual(saved["reopened"][0]["head"], "a" * 40)
        project_run.load_status(self.ctx("release-1"))  # the driver's hash record and anchor hold what was saved

    def test_ship_after_a_close_ships_and_a_second_ship_refuses(self):
        code, out, err = self.main("ship")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.saved()["shipped"]["head"], "a" * 40)
        code, _, err = self.main("ship")
        self.assertEqual(code, 2)
        self.assertIn("shipped already", err)

    def test_reopen_of_an_open_split_refuses(self):
        self.assertEqual(self.main("reopen")[0], 0)
        code, _, err = self.main("reopen")
        self.assertEqual(code, 2)
        self.assertIn("no finish to reverse", err)

    def test_an_agents_shell_cannot_reopen_without_the_persons_allow(self):
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1"}):
            code, _, err = self.main("reopen")
        self.assertEqual(code, 2)
        self.assertIn("is for a person's own terminal", err)
        self.assertIn("closed", self.saved())

    def test_a_hand_edit_that_clears_the_close_stops_the_next_load(self):
        saved = self.saved()
        saved.pop("closed")
        write(self.folder, "status.json", json.dumps(saved, indent=2) + "\n")
        with self.assertRaises(project_run.StateChanged):
            project_run.load_status(self.ctx("release-1"))

    def test_unpark_and_clear_session_name_a_feature_in_layout_2_and_an_item_in_layout_1(self):
        for word in ("unpark", "clear-session"):
            code, _, err = self.main(word, "--item", "W001")
            self.assertEqual(code, 2, word)
            self.assertIn("--feature", err)

    def test_clear_session_of_a_feature_with_no_launch_has_nothing_to_clear(self):
        code, out, err = self.main("clear-session", "--feature", "alpha")
        self.assertEqual(code, 0, err)
        self.assertIn("no session launch of alpha", out)


if __name__ == "__main__":
    unittest.main()
