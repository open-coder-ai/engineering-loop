"""Tests for loop_migrate.py: a layout-1 project folder moves into layout 2, and refuses whatever is ambiguous."""
import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
from unittest import mock

from helpers import SCRIPTS, SYMLINKS, RepoCase, run_script, write, allow_remote
from test_check_backlog import BACKLOG, PERSON, VALID, edit

sys.path.insert(0, SCRIPTS)
import check_backlog  # noqa: E402
import loop_features  # noqa: E402
import loop_migrate  # noqa: E402
import loop_paths  # noqa: E402
from helpers import person_only  # noqa: E402

NAME = "demo"
TWO = ("--name", "W001=project-skeleton", "--name", "W002=lock-key")
SHA = "a" * 40


class Migration(RepoCase):
    """A production repo, a specs repo with a bare remote, and the person's settings folder."""

    def setUp(self):
        """Create the specs repo with a remote and save the specs link for the production repo."""
        super().setUp()
        self.specs, _ = self.specs_repo()
        self.project = os.path.join(self.specs, NAME)
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.env = {"ENGINEERING_LOOP_HOME": home.name, "ENGINEERING_LOOP_SPECS": ""}
        remote = tempfile.TemporaryDirectory()
        self.addCleanup(remote.cleanup)
        self.remote = os.path.realpath(remote.name)
        self.git("init", "-q", "--bare", "-b", "main", repo=self.remote)
        allow_remote(self.remote, home.name)
        self.git("remote", "add", "origin", self.remote, repo=self.specs)
        self.git("push", "-q", "-u", "origin", "main", repo=self.specs)
        self.git("config", "user.name", "Test", repo=self.specs)
        self.git("config", "user.email", "test@example.com", repo=self.specs)
        self.assertEqual(run_script("loop_paths.py", "set", "--specs", self.specs, "--name", NAME, "--repo", self.repo,
                                    env=self.env)[0], 0)

    def migrate(self, *args, specs=None):
        """Run loop_migrate.main in this process; return (exit code, stdout, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, self.env), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = loop_migrate.main([*args, "--repo", self.repo, "--specs", specs or self.specs])
        return code, out.getvalue(), err.getvalue()

    def paths(self):
        """Return the resolved paths of the project."""
        with mock.patch.dict(os.environ, self.env):
            return loop_paths.locate(self.repo, self.specs)

    def records(self):
        """Return where the driver keeps its lock, record, stop file and sessions for this project."""
        with mock.patch.dict(os.environ, self.env):
            return loop_migrate.records_of(self.paths())

    def where(self, *parts):
        """Return a path under the project folder."""
        return os.path.join(self.project, *parts)

    def read(self, *parts):
        """Return a file's text under the project folder."""
        with open(self.where(*parts), encoding="utf-8") as handle:
            return handle.read()

    def save(self, message="layout 1"):
        """Commit everything in the specs repo and push it."""
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", message, repo=self.specs)
        self.git("push", "-q", repo=self.specs)

    def layout1(self, **changes):
        """Write and commit the valid layout-1 project folder; a changed file is replaced, None removes it."""
        named = {k.replace("__", "/").replace("_md", ".md").replace("_", "-"): v for k, v in changes.items()}
        for name, text in {**VALID, **named}.items():
            if text is not None:
                write(self.project, f"project/{name}", text)
        self.save()

    def spec_folder(self, name, item=None, approval=None):
        """Write a spec folder with a claim and a spec; an item makes it an item folder of the project."""
        write(self.project, f"{name}/spec.md", "# spec\n")
        write(self.project, f"{name}/claim", f"Reserved: production repo x, branch loop/{name}\nReservation: t\n")
        if item:
            write(self.project, f"{name}/item.json", json.dumps({"item": item, "base": "project/demo",
                                                                  "approval": approval}))

    def finished(self, states=("merged", "failed")):
        """Write and commit a finished project: approval, status, two item folders and the final record."""
        self.layout1()
        folder = os.path.join(self.project, "project")
        files, _ = check_backlog.tracked_files(folder)
        write(folder, "approval.json", json.dumps({"approved_by": "p", "approved_at": "t", "files": files}))
        with open(os.path.join(folder, "approval.json"), "rb") as handle:
            digest = hashlib.sha256(handle.read()).hexdigest()
        write(folder, "status.json", json.dumps({
            "project": NAME, "branch": "project/demo", "approval": digest, "session": None, "stopped": None,
            "items": {"W001": {"state": states[0], "spec": "001-skeleton", "commit": SHA},
                      "W002": {"state": states[1], "spec": "002-lock-a-key", "commit": None}}}))
        write(folder, "status.md", "# status\n")
        self.spec_folder("001-skeleton", "W001", digest)
        self.spec_folder("002-lock-a-key", "W002", digest)
        write(self.project, "project-verify.md", "# record\n")
        self.save("finished")
        return digest

    def refused(self, text, *args):
        """Run the migration with --apply; assert it is refused with the text, and that nothing changed."""
        head = self.git("rev-parse", "HEAD", repo=self.specs)
        before = self.tree()
        code, out, err = self.migrate("--apply", *args)
        self.assertEqual(code, 2, out + err)
        self.assertIn(text, err)
        self.assertEqual(self.git("rev-parse", "HEAD", repo=self.specs), head)
        self.assertEqual(self.tree(), before)

    def tree(self):
        """Return every file under the project folder with its text, for a before-and-after comparison."""
        found = {}
        for root, _, names in os.walk(self.project):
            for name in names:
                path = os.path.join(root, name)
                with open(path, "rb") as handle:
                    found[os.path.relpath(path, self.project)] = handle.read()
        return found

    def remote_files(self):
        """Return the files the bare remote holds on main."""
        return self.git("ls-tree", "-r", "--name-only", "main", repo=self.remote).splitlines()


class Unstarted(Migration):
    """A project with a backlog, approved or not, that never started."""

    def test_a_dry_run_names_the_items_not_chosen_and_changes_nothing(self):
        self.layout1()
        before = self.tree()
        code, out, err = self.migrate()
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("- W001 (Skeleton): not chosen: give it with --name W001=feature-name", out)
        self.assertIn("dry run: nothing changed", out)
        self.assertIn("git fetch was run on the specs repo", out)
        self.assertEqual(self.tree(), before)

    def test_apply_needs_every_name_chosen(self):
        self.layout1()
        self.refused("not chosen", "--name", "W001=project-skeleton")

    def test_apply_moves_project_into_its_split_and_writes_one_feature_per_item(self):
        self.layout1()
        code, out, err = self.migrate("--apply", *TWO)
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(self.read(".layout"), "specs-layout: 2\n")
        self.assertEqual(self.read("demo", "split.md"), "kind: project\n")
        self.assertFalse(os.path.exists(self.where("project")))
        self.assertFalse(os.path.exists(self.where("demo", "backlog.md")))
        first = self.read("demo", "project-skeleton", "feature.md")
        self.assertTrue(first.startswith("# Feature: project-skeleton\n<!-- migrated from W001: Skeleton -->\n"))
        self.assertIn("- Milestone: M1\n- After: none\n", first)
        self.assertIn("- Not doing: the key lock (lock-key).", first)
        self.assertIn("- After: project-skeleton\n", self.read("demo", "lock-key", "feature.md"))
        self.assertTrue(self.read("demo", "lock-key", "claim").startswith("Reserved: production repo"))
        self.assertIn("| lock-key |", self.read("demo", "rules.md"))
        self.assertIn("| lock-key |", self.read("demo", "human-checks.md"))
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=no", repo=self.specs), "")
        self.assertIn(f"{NAME}/demo/lock-key/feature.md", self.remote_files())
        self.assertIn(f"{NAME}/.layout", self.remote_files())

    def test_json_prints_the_plan_for_the_named_items_and_changes_nothing(self):
        self.layout1()
        before = self.tree()
        code, out, err = self.migrate("--json", *TWO)
        self.assertEqual((code, err), (0, ""), out)
        plan = json.loads(out)
        self.assertEqual((plan["split"], plan["kind"]), ("demo", "unstarted"))
        self.assertEqual([(row["id"], row["name"], row["problem"]) for row in plan["items"]],
                         [("W001", "project-skeleton", None), ("W002", "lock-key", None)])
        self.assertEqual(self.tree(), before)

    def test_the_migrated_split_passes_the_layout_2_check(self):
        self.layout1()
        self.assertEqual(self.migrate("--apply", *TWO)[0], 0)
        code, out, err = run_script("check_backlog.py", "check", self.where("demo"), env=PERSON)
        self.assertEqual(code, 0, out + err)

    @person_only
    def test_an_old_approval_is_not_carried_over_and_the_split_needs_approval_again(self):
        self.layout1()
        folder = os.path.join(self.project, "project")
        files, _ = check_backlog.tracked_files(folder)
        write(folder, "approval.json", json.dumps({"approved_by": "p", "approved_at": "t", "files": files}))
        self.save("approved")
        self.assertEqual(self.migrate("--apply", *TWO)[0], 0)
        code, out, err = run_script("check_backlog.py", "verify-approval", self.where("demo"), env=PERSON)
        self.assertNotEqual(code, 0, out + err)
        self.assertFalse(os.path.exists(self.where("demo", "project-skeleton", "approval.json")))
        self.assertEqual(self.migrate("--apply")[0], 0)
        code, out, err = run_script("check_backlog.py", "approve", self.where("demo"), "--features",
                                    "project-skeleton,lock-key", "--by", "p", env=PERSON)
        self.assertEqual(code, 0, out + err)

    def test_a_second_run_changes_nothing(self):
        self.layout1()
        self.assertEqual(self.migrate("--apply", *TWO)[0], 0)
        head, before = self.git("rev-parse", "HEAD", repo=self.specs), self.tree()
        code, out, err = self.migrate("--apply", *TWO)
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("nothing to do", out)
        self.assertEqual((self.git("rev-parse", "HEAD", repo=self.specs), self.tree()), (head, before))

    def test_the_entry_point_in_loop_features_runs_the_migration(self):
        self.layout1()
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, self.env), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = loop_features.main(["migrate", "--repo", self.repo, "--specs", self.specs])
        self.assertEqual((code, err.getvalue()), (0, ""), out.getvalue())
        self.assertIn("dry run", out.getvalue())

    def test_the_layout_2_commands_name_migrate_for_a_layout_1_folder(self):
        self.layout1()
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, self.env), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = loop_features.main(["list", "--repo", self.repo, "--specs", self.specs])
        self.assertEqual(code, 2)
        self.assertIn("loop_features.py migrate", err.getvalue())

    def test_one_commit_per_step_and_one_push(self):
        self.layout1()
        pushes = []
        real = loop_features.push
        with mock.patch.object(loop_features, "push", side_effect=lambda *a, **k: (pushes.append(1), real(*a, **k))):
            self.assertEqual(self.migrate("--apply", *TWO)[0], 0)
        self.assertEqual(len(pushes), 1)
        log = self.git("log", "--format=%s", "-3", repo=self.specs).splitlines()
        self.assertEqual(log[2], "layout 1")
        self.assertTrue(log[1].endswith("specs layout 2, move the project folder into its split"), log)
        self.assertEqual(log[0], "chore(loop): demo: specs layout 2")
        self.assertEqual(self.git("rev-parse", "HEAD", repo=self.remote), self.git("rev-parse", "HEAD", repo=self.specs))

    def test_a_failing_step_pushes_nothing_and_says_where_it_stopped(self):
        self.layout1()
        pushed = self.git("rev-parse", "main", repo=self.remote)
        with mock.patch.object(loop_migrate, "step_marker", side_effect=OSError("disk full")):
            with mock.patch.object(loop_migrate, "STEPS", loop_migrate.STEPS):
                code, out, err = self.migrate("--apply", *TWO)
        self.assertEqual(code, 2)
        self.assertIn("stopped at the step 'write the layout marker'", err)
        self.assertIn("nothing was pushed", err)
        self.assertEqual(self.git("rev-parse", "main", repo=self.remote), pushed)


class HalfMigrated(Migration):
    """A migration that stopped part-way is never mistaken for a finished or an untouched folder."""

    def stop_at(self, name):
        """Run the migration with the step failing; return the exit code."""
        with mock.patch.object(loop_migrate, name, side_effect=OSError("disk full")):
            return self.migrate("--apply", *TWO)[0]

    def reruns_refuse(self):
        """Assert a dry run and an apply both refuse the folder as half migrated, changing nothing."""
        head, before = self.git("rev-parse", "HEAD", repo=self.specs), self.tree()
        for args in ((), ("--apply",)):
            code, out, err = self.migrate(*args, *TWO)
            self.assertEqual(code, 2, out)
            self.assertIn("half migrated", err)
            self.assertIn("revert --no-edit", err)
            self.assertIn("log --oneline --grep 'specs layout 2'", err)
        self.assertEqual((self.git("rev-parse", "HEAD", repo=self.specs), self.tree()), (head, before))

    def test_a_failure_in_the_marker_step_is_refused_on_the_next_run(self):
        self.layout1()
        self.assertEqual(self.stop_at("step_marker"), 2)
        self.reruns_refuse()

    def test_a_failure_in_the_spec_folder_step_is_refused_on_the_next_run(self):
        self.finished()
        self.assertEqual(self.stop_at("step_specs"), 2)
        self.reruns_refuse()

    def test_the_commands_in_the_message_return_to_before_the_migration(self):
        self.layout1()
        before = self.tree()
        self.assertEqual(self.stop_at("step_marker"), 2)
        self.git("revert", "--no-edit", "HEAD", repo=self.specs)
        self.assertEqual(self.tree(), before)
        self.assertEqual(self.migrate("--apply", *TWO)[0], 0)


class Legacy(Migration):
    """A migrated finished project is a record: it is never approved or verified again."""

    def refused_by(self, *args):
        """Run check_backlog.py as a person and assert it refuses with the legacy reason."""
        code, out, err = run_script("check_backlog.py", *args, env=PERSON)
        self.assertEqual(code, 1, out + err)
        self.assertIn("legacy: yes", out)

    def test_approve_and_verify_approval_refuse_a_legacy_split_and_its_features(self):
        self.finished()
        self.assertEqual(self.migrate("--apply")[0], 0)
        split, feature = self.where("demo"), self.where("demo", "001-skeleton")
        self.refused_by("approve", split, "--by", "p")
        self.refused_by("approve", split, "--features", "001-skeleton", "--by", "p")
        self.refused_by("approve", feature, "--by", "p")
        self.refused_by("verify-approval", split)
        self.refused_by("verify-approval", feature)
        self.assertFalse(os.path.exists(os.path.join(feature, "approval.json")))

    @person_only
    def test_a_split_that_is_not_legacy_is_approved_as_before(self):
        self.layout1()
        self.assertEqual(self.migrate("--apply", *TWO)[0], 0)
        code, out, err = run_script("check_backlog.py", "approve", self.where("demo"), "--by", "p", env=PERSON)
        self.assertEqual(code, 0, out + err)


class Refusals(Migration):
    """Each ambiguity or run in progress is refused, and nothing changes."""

    def test_a_project_in_progress_is_refused(self):
        self.finished(states=("merged", "running"))
        self.refused("the project is in progress (not finished: W002)")

    def test_a_driver_lock_is_refused(self):
        self.layout1()
        lock = self.records()["lock"]
        write(os.path.dirname(lock), os.path.basename(lock), "{}")
        self.refused("a driver lock file exists", *TWO)

    def test_a_stop_file_is_refused(self):
        self.finished()
        stop = self.records()["stop"]
        write(os.path.dirname(stop), os.path.basename(stop), "stop")
        self.refused("a driver stop file exists")

    def test_a_live_session_folder_is_refused(self):
        self.finished()
        sessions = self.records()["sessions"]
        write(sessions, "one.json", "{}")
        self.refused("a session folder is in use")

    def test_a_session_or_claim_in_status_is_refused(self):
        self.finished()
        path = self.where("project", "status.json")
        status = json.loads(self.read("project", "status.json"))
        status["runs"] = {"W002": {"pid": 1}}
        write(self.project, "project/status.json", json.dumps(status))
        self.save("claim")
        self.refused("shows a session or a run claim")

    def test_a_record_of_a_project_that_never_finished_is_refused(self):
        self.layout1()
        record = self.records()["record"]
        write(os.path.dirname(record), os.path.basename(record), "{}")
        self.refused("a driver record exists", *TWO)

    def test_a_record_of_a_finished_project_stays_where_it_is(self):
        self.finished()
        record = self.records()["record"]
        write(os.path.dirname(record), os.path.basename(record), "{}")
        self.assertEqual(self.migrate("--apply")[0], 0)
        self.assertTrue(os.path.exists(record))

    def test_the_project_branch_checked_out_in_another_work_tree_is_refused(self):
        self.layout1()
        tree = tempfile.TemporaryDirectory()
        self.addCleanup(tree.cleanup)
        self.git("worktree", "add", "-q", "-b", "project/demo", os.path.join(tree.name, "w"))
        self.refused("project/demo is checked out in the work tree", *TWO)

    def test_the_production_clone_on_a_project_or_loop_branch_is_refused(self):
        self.spec_folder("001-first")
        self.save("single")
        self.git("checkout", "-q", "-b", "loop/001-first")
        self.refused("the production clone")
        self.git("checkout", "-q", "main")
        self.assertEqual(self.migrate("--apply")[0], 0)

    def test_a_finished_project_with_the_clone_left_on_its_branch_is_refused_until_it_is_moved_off(self):
        self.finished()
        self.git("checkout", "-q", "-b", "project/demo")
        self.refused("has project/demo checked out")
        self.git("checkout", "-q", "main")
        self.assertEqual(self.migrate("--apply")[0], 0)

    def test_uncommitted_work_in_the_folder_is_refused(self):
        self.layout1()
        write(self.project, "project/brief.md", VALID["brief.md"] + "more\n")
        self.refused("has changes git has not committed", *TWO)

    def test_a_specs_repo_behind_its_upstream_is_refused(self):
        self.layout1()
        clone = tempfile.TemporaryDirectory()
        self.addCleanup(clone.cleanup)
        self.git("clone", "-q", self.remote, clone.name, repo=self.specs)
        write(clone.name, "other.md", "x\n")
        self.git("add", "-A", repo=clone.name)
        self.git("commit", "-q", "-m", "other", repo=clone.name)
        self.git("push", "-q", repo=clone.name)
        self.refused("commit(s) behind its upstream", *TWO)

    def test_a_missing_project_branch_line_is_refused(self):
        self.layout1(preflight_md=edit(VALID["preflight.md"], "Project branch: project/demo", "Branch: none"))
        self.refused("has no 'Project branch: project/[name]' line", *TWO)

    def test_a_brief_and_a_preflight_that_name_different_branches_are_refused(self):
        self.layout1(brief_md=VALID["brief.md"].replace("project/demo", "project/other"))
        self.refused("name different project branches", *TWO)

    def test_a_branch_that_cannot_be_a_split_name_is_refused(self):
        self.layout1(preflight_md=VALID["preflight.md"].replace("project/demo", "project/checks"),
                     brief_md=VALID["brief.md"].replace("project/demo", "project/checks"))
        self.refused("cannot be a split name", *TWO)

    def test_a_folder_of_an_unknown_kind_is_refused(self):
        self.layout1()
        write(self.project, "notes/a.md", "x\n")
        self.save("notes")
        self.refused("is a folder this migration does not know", *TWO)

    @SYMLINKS
    def test_a_symbolic_link_is_refused(self):
        self.layout1()
        os.symlink("brief.md", self.where("project", "link.md"))
        self.save("link")
        self.refused("is a symbolic link", *TWO)

    def test_an_item_id_in_a_document_that_the_backlog_does_not_hold_is_refused(self):
        self.layout1(rules_md=VALID["rules.md"].replace("| W002 |", "| W009 |"))
        self.refused("names W009, which backlog.md does not hold", *TWO)

    def test_a_malformed_or_repeated_item_id_is_refused(self):
        self.layout1(backlog_md=edit(BACKLOG, "### W002:", "### W2:"))
        self.refused("'W2' is not an item id", *TWO)
        self.layout1(backlog_md=edit(BACKLOG, "### W002:", "### W001:"))
        self.refused("W001 is used more than once", *TWO)

    def test_a_missing_backlog_is_refused(self):
        self.layout1(backlog_md=None)
        self.refused("has no backlog.md", *TWO)

    def test_names_that_are_bad_repeated_reserved_or_the_splits_are_refused(self):
        self.layout1()
        self.refused("'Lock Key' is not a feature name", "--name", "W001=project-skeleton", "--name", "W002=Lock Key")
        self.refused("is also the name of W001", "--name", "W001=lock-key", "--name", "W002=lock-key")
        self.refused("checks is reserved", "--name", "W001=checks", "--name", "W002=lock-key")
        self.refused("is the name of the split", "--name", "W001=demo", "--name", "W002=lock-key")
        self.refused("no such item", "--name", "W009=lock-key", *TWO)
        self.refused("is not W001=feature-name", "--name", "W001", "--name", "W002=lock-key")

    def test_a_name_whose_branch_exists_on_origin_is_refused(self):
        self.layout1()
        origin = tempfile.TemporaryDirectory()
        self.addCleanup(origin.cleanup)
        self.git("init", "-q", "--bare", "-b", "main", repo=origin.name)
        allow_remote(origin.name, self.env["ENGINEERING_LOOP_HOME"])
        self.git("remote", "add", "origin", origin.name)
        self.git("push", "-q", "origin", "main:refs/heads/loop/lock-key")
        self.refused("loop/lock-key exists on origin", *TWO)

    def test_a_finished_project_without_its_record_is_refused(self):
        self.finished()
        os.remove(self.where("project-verify.md"))
        self.save("no record")
        self.refused("has no project-verify.md")

    def test_a_record_with_no_status_is_refused(self):
        self.layout1()
        write(self.project, "project-verify.md", "# record\n")
        self.save("record")
        self.refused("project-verify.md exists but the project has no status.json", *TWO)

    def test_an_unreadable_status_is_refused(self):
        self.layout1()
        write(self.project, "project/status.json", "{")
        self.save("status")
        self.refused("cannot read", *TWO)

    def test_an_item_folder_whose_approval_is_not_the_projects_is_refused(self):
        self.finished()
        write(self.project, "001-skeleton/item.json", json.dumps({"item": "W001", "base": "project/demo",
                                                                   "approval": "b" * 64}))
        self.save("approval")
        self.refused("carries an approval that is not the one in project/approval.json")

    def test_an_item_folder_with_another_base_is_refused(self):
        digest = self.finished()
        write(self.project, "001-skeleton/item.json", json.dumps({"item": "W001", "base": "project/other",
                                                                   "approval": digest}))
        self.save("base")
        self.refused("has the base project/other, not project/demo")

    def test_a_status_that_names_another_branch_is_refused(self):
        self.finished()
        status = json.loads(self.read("project", "status.json"))
        status["branch"] = "project/other"
        write(self.project, "project/status.json", json.dumps(status))
        self.save("branch")
        self.refused("says the branch is project/other")

    def test_a_status_without_items_is_refused(self):
        self.layout1()
        write(self.project, "project/status.json", json.dumps({"project": NAME}))
        self.save("status")
        self.refused("has no items", *TWO)

    def test_a_finished_project_without_its_backlog_is_refused(self):
        self.finished()
        self.git("rm", "-q", f"{NAME}/project/backlog.md", repo=self.specs)
        self.save("no backlog")
        self.refused("a finished project has no backlog.md")

    def test_two_spec_folders_with_one_number_are_refused(self):
        self.spec_folder("001-first")
        self.spec_folder("001-second")
        self.save("two")
        self.refused("share the number 001")

    def test_an_item_folder_status_does_not_know_is_refused(self):
        digest = self.finished()
        self.spec_folder("003-extra", "W002", digest)
        self.save("extra")
        self.refused("status.json does not say it ran there")

    def test_an_item_that_ran_in_a_folder_that_is_gone_is_refused(self):
        self.finished()
        self.git("rm", "-r", "-q", f"{NAME}/002-lock-a-key", repo=self.specs)
        self.save("gone")
        self.refused("there is no such spec folder with an item.json")

    def test_an_item_folder_of_a_project_that_never_ran_is_refused(self):
        self.layout1()
        self.spec_folder("001-skeleton", "W001", "a" * 64)
        self.save("item")
        self.refused("nothing says where it belongs", *TWO)

    def test_a_legacy_folder_name_that_cannot_be_a_feature_name_is_refused(self):
        self.layout1()
        self.spec_folder("001-" + "x" * 60)
        self.save("long")
        self.refused("cannot keep its name as a feature", *TWO)

    def test_a_folder_already_named_single_is_refused(self):
        self.spec_folder("001-first")
        write(self.project, "single/x.md", "x\n")
        self.save("single")
        self.refused("is a folder this migration does not know")

    def test_a_mixed_folder_is_refused(self):
        self.layout1()
        write(self.project, ".layout", "specs-layout: 2\n")
        self.save("mixed")
        self.refused("mixed folder", *TWO)

    def test_an_unknown_marker_is_refused(self):
        self.layout1()
        write(self.project, ".layout", "specs-layout: 3\n")
        self.save("marker")
        self.refused("this loop reads only", *TWO)


class Finished(Migration):
    """A project that ran to its end moves with its records; its folders become features by their old names."""

    def test_the_folder_moves_untouched_and_is_marked_legacy(self):
        digest = self.finished()
        status = self.read("project", "status.json")
        self.assertEqual(self.migrate("--apply")[0], 0)
        self.assertEqual(self.read("demo", "status.json"), status)
        self.assertEqual(self.read("demo", "status.md"), "# status\n")
        self.assertEqual(self.read("demo", "project-verify.md"), "# record\n")
        self.assertEqual(self.read("demo", "backlog.md"), BACKLOG)
        self.assertEqual(self.read("demo", "split.md"), "kind: project\nlegacy: yes\n")
        self.assertFalse(os.path.exists(self.where("project-verify.md")))
        self.assertTrue(digest)

    def test_item_folders_keep_their_names_and_get_a_feature_md_and_a_new_item_json(self):
        digest = self.finished()
        self.assertEqual(self.migrate("--apply")[0], 0)
        feature = self.read("demo", "001-skeleton", "feature.md")
        self.assertTrue(feature.startswith("# Feature: 001-skeleton\n<!-- migrated from W001: Skeleton -->\n"))
        self.assertIn("- Legacy: W001\n", feature)
        item = json.loads(self.read("demo", "002-lock-a-key", "item.json"))
        content = loop_paths.approved_content(self.where("demo", "approval.json"))
        self.assertEqual(item, {"feature": "002-lock-a-key", "base": "project/demo", "split_content": content,
                                "feature_content": "0" * 64})
        self.assertEqual(self.read("demo", "001-skeleton", "spec.md"), "# spec\n")
        self.assertTrue(self.read("demo", "001-skeleton", "claim").startswith("Reserved:"))
        self.assertNotEqual(digest, content)

    def test_the_features_are_found_by_the_layout_2_helpers_and_the_approval_is_not_valid(self):
        self.finished()
        self.assertEqual(self.migrate("--apply")[0], 0)
        paths = self.paths()
        self.assertEqual(sorted(name for name, _, _ in loop_paths.feature_dirs(paths)),
                         ["001-skeleton", "002-lock-a-key"])
        code, out, err = run_script("check_backlog.py", "verify-approval", self.where("demo"), env=PERSON)
        self.assertNotEqual(code, 0, out + err)

    def test_a_single_run_beside_a_finished_project_goes_to_the_single_split(self):
        self.finished()
        self.spec_folder("003-hotfix")
        self.save("single")
        self.assertEqual(self.migrate("--apply")[0], 0)
        self.assertEqual(self.read("single", "split.md"), "kind: single\n")
        self.assertTrue(os.path.isfile(self.where("single", "003-hotfix", "spec.md")))
        self.assertTrue(self.read("single", "003-hotfix", "feature.md").startswith("# Feature: 003-hotfix\n"))
        self.assertEqual(sorted(name for name, _, _ in loop_paths.feature_dirs(self.paths())),
                         ["001-skeleton", "002-lock-a-key", "003-hotfix"])

    def test_a_second_run_changes_nothing(self):
        self.finished()
        self.assertEqual(self.migrate("--apply")[0], 0)
        head = self.git("rev-parse", "HEAD", repo=self.specs)
        self.assertEqual(self.migrate("--apply")[0], 0)
        self.assertEqual(self.git("rev-parse", "HEAD", repo=self.specs), head)


class Singles(Migration):
    """A project folder with spec folders and no project/ holds single runs."""

    def test_every_spec_folder_becomes_a_feature_of_the_single_split(self):
        self.spec_folder("001-first")
        self.spec_folder("002-second")
        self.save("singles")
        code, out, err = self.migrate("--apply")
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(self.read(".layout"), "specs-layout: 2\n")
        self.assertEqual(loop_paths.split_kind(self.where("single")), "single")
        self.assertEqual(sorted(name for name, _, _ in loop_paths.feature_dirs(self.paths())),
                         ["001-first", "002-second"])
        self.assertTrue(os.path.isfile(self.where("single", "001-first", "claim")))
        self.assertFalse(os.path.exists(self.where("001-first")))
        self.assertIn(f"{NAME}/single/002-second/spec.md", self.remote_files())

    def test_a_folder_with_nothing_to_migrate_says_so(self):
        write(self.project, "engineering-loop.md", "x\n")
        self.save("settings")
        code, out, err = self.migrate("--apply")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("nothing to do", out)
        self.assertFalse(os.path.exists(self.where(".layout")))


if __name__ == "__main__":
    import unittest
    unittest.main()
