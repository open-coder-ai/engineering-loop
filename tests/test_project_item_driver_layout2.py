"""Tests for the driver's own work on a layout-2 feature run: item.json, the work checkout, the session's names."""
import json
import os
import subprocess
import sys
import time
import unittest

from helpers import SCRIPTS
from step_layout2 import StepLayout2

sys.path.insert(0, SCRIPTS)
import gate_layout2  # noqa: E402
import loop_paths  # noqa: E402


class ItemFile(StepLayout2):
    """The driver writes and commits item.json before the feature's first session."""

    def test_item_json_is_written_committed_and_is_what_the_gate_reads(self):
        """feature, base, and both approved contents; committed in the specs repo before the session ran."""
        self.started()
        self.plan(alpha="hang")
        process = self.start_process("run", "--feature", "alpha", split=False)
        try:
            for _ in range(100):
                if os.path.exists(os.path.join(self.tmp, "started-alpha")):
                    break
                time.sleep(0.1)
            folder = os.path.join(self.project, self.SPLIT, "alpha")
            with open(os.path.join(folder, "item.json"), encoding="utf-8") as handle:
                text = handle.read()
            item = gate_layout2.parse_item(text, "item.json", folder)  # the gate's own reader accepts it
            split = os.path.join(self.project, self.SPLIT)
            self.assertEqual(item, {"feature": "alpha", "base": "project/release-1",
                                    "split_content": loop_paths.approved_content(os.path.join(split, "approval.json")),
                                    "feature_content": loop_paths.approved_content(
                                        os.path.join(folder, "approval.json"))})
            committed = self.git("show", f"HEAD:demo/{self.SPLIT}/alpha/item.json", repo=self.specs)
            self.assertEqual(json.loads(committed), item)
            self.assertEqual(self.git("status", "--porcelain", "--", f"demo/{self.SPLIT}/alpha/item.json",
                                      repo=self.specs), "")
        finally:
            process.kill()
            process.communicate()


class WorkCheckout(StepLayout2):
    """Each feature's session runs in a clone of the origin of its own, outside both repos."""

    def work(self, name):
        """Return a feature's checkout folder."""
        return os.path.join(self.home, "work", "demo", name)

    def test_the_checkout_is_a_clone_on_the_feature_branch_cut_from_the_project_branch(self):
        """loop/<feature> at origin/project/<split>, a clone with its own object store, origin the real one."""
        self.started()
        self.plan(alpha="hang")
        process = self.start_process("run", "--feature", "alpha", split=False)
        try:
            for _ in range(100):
                if os.path.exists(os.path.join(self.tmp, "started-alpha")):
                    break
                time.sleep(0.1)
            folder = self.work("alpha")
            self.assertEqual(self.git("rev-parse", "--abbrev-ref", "HEAD", repo=folder), "loop/alpha")
            self.assertEqual(self.git("rev-parse", "HEAD", repo=folder),
                             self.git("rev-parse", "origin/project/release-1", repo=self.repo))
            self.assertEqual(self.git("remote", "get-url", "origin", repo=folder), self.origin)
            self.assertFalse(os.path.exists(os.path.join(folder, ".git", "objects", "info", "alternates")))
            self.assertEqual(self.git("rev-parse", "--abbrev-ref", "HEAD", repo=self.repo), "main")
        finally:
            process.kill()
            process.communicate()

    def test_a_failed_feature_keeps_its_checkout_for_a_person_to_read(self):
        """The checkout of a feature that did not merge stays; only a delivered one is removed."""
        self.started()
        self.plan(alpha="crash")
        self.ok("run", "--feature", "alpha", split=False, code=1)
        self.assertEqual(self.status()["items"]["alpha"]["state"], "failed")
        self.assertTrue(os.path.isdir(self.work("alpha")))

    def test_a_folder_that_holds_something_is_moved_aside_never_deleted(self):
        """A left folder with untracked files (or no checkout at all) is kept as <feature>.left-<n> and said."""
        self.started()
        os.makedirs(self.work("alpha"))
        stale = os.path.join(self.work("alpha"), "stale.txt")
        with open(stale, "w", encoding="utf-8") as handle:
            handle.write("a person's note")
        self.plan(alpha="hang")
        process = self.start_process("run", "--feature", "alpha", split=False)
        try:
            for _ in range(100):
                if os.path.exists(os.path.join(self.tmp, "started-alpha")):
                    break
                time.sleep(0.1)
            self.assertFalse(os.path.exists(stale))
            aside = self.work("alpha") + ".left-1"
            with open(os.path.join(aside, "stale.txt"), encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "a person's note")
            self.assertEqual(self.git("rev-parse", "--abbrev-ref", "HEAD", repo=self.work("alpha")), "loop/alpha")
        finally:
            process.kill()
            process.communicate()

    def test_a_parked_checkout_with_untracked_files_and_unpushed_commits_survives_the_next_run(self):
        """Design 4.5 / review H2: the work of a feature that parked is a person's until they have read it."""
        self.started()
        self.plan(alpha="moved")
        self.ok("run", "--feature", "alpha", split=False, code=1)
        self.assertEqual(self.status()["items"]["alpha"]["state"], "parked")
        folder = self.work("alpha")
        with open(os.path.join(folder, "notes.txt"), "w", encoding="utf-8") as handle:
            handle.write("untracked")
        with open(os.path.join(folder, "local.txt"), "w", encoding="utf-8") as handle:
            handle.write("committed, never pushed")
        self.git("add", "local.txt", repo=folder)
        self.git("commit", "-q", "-m", "local only", repo=folder)
        local = self.git("rev-parse", "HEAD", repo=folder)
        self.plan()
        self.ok("resume")
        self.ok("tip")
        out = self.ok("run", "--feature", "alpha", split=False)
        self.assertIn("moved aside", out)
        aside = folder + ".left-1"
        self.assertTrue(os.path.exists(os.path.join(aside, "notes.txt")))
        self.assertEqual(self.git("rev-parse", "HEAD", repo=aside), local)

    def test_a_link_at_the_checkout_path_or_above_it_is_refused_and_nothing_runs_through_it(self):
        """A symbolic link at <home>/work/<project>/<feature> or at <home>/work/<project> is never followed."""
        self.started()
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(outside)
        os.makedirs(os.path.dirname(self.work("alpha")))
        os.symlink(outside, self.work("alpha"))
        got, out, err = self.step("run", "--feature", "alpha", split=False)
        self.assertEqual(got, 2, out + err)
        self.assertIn("link", err)
        self.assertEqual(os.listdir(outside), [])
        os.remove(self.work("alpha"))
        os.rmdir(os.path.dirname(self.work("alpha")))
        os.symlink(outside, os.path.dirname(self.work("alpha")))
        got, out, err = self.step("run", "--feature", "alpha", split=False)
        self.assertEqual(got, 2, out + err)
        self.assertEqual(os.listdir(outside), [])
        self.assertEqual(self.events_text(), "")

    def test_a_relative_origin_is_read_from_the_production_repo(self):
        """start accepted it, so run must: the clone resolves it from the production repo's folder."""
        self.git("remote", "set-url", "origin", os.path.relpath(self.origin, self.repo))
        self.started()
        self.ok("run", "--feature", "alpha", split=False)
        self.assertEqual(self.status()["items"]["alpha"]["state"], "merged")

    def test_the_feature_branch_tracks_nothing(self):
        """A bare pull or push in the checkout must never aim at the project branch."""
        self.started()
        self.plan(alpha="hang")
        process = self.start_process("run", "--feature", "alpha", split=False)
        try:
            for _ in range(100):
                if os.path.exists(os.path.join(self.tmp, "started-alpha")):
                    break
                time.sleep(0.1)
            done = subprocess.run(["git", "-C", self.work("alpha"), "config", "--get", "branch.loop/alpha.merge"],
                                  capture_output=True, text=True, check=False)
            self.assertEqual((done.returncode, done.stdout), (1, ""))
        finally:
            process.kill()
            process.communicate()

    def test_a_planted_config_in_a_left_checkout_never_runs_a_program(self):
        """A checkout a session left with a program-running config (fsmonitor, a filter) is removed, never run in."""
        self.started()
        old = self.work("alpha")
        os.makedirs(os.path.dirname(old), exist_ok=True)
        subprocess.run(["git", "init", "-q", old], check=True)
        marker = os.path.join(self.tmp, "marker")
        hook = os.path.join(self.tmp, "hook.py")
        with open(hook, "w", encoding="utf-8") as handle:
            handle.write(f"open({marker!r}, 'w').close()\n")
        with open(os.path.join(old, ".git", "config"), "a", encoding="utf-8") as handle:
            handle.write(f"[core]\n\tfsmonitor = {sys.executable} {hook}\n")
            handle.write(f"[filter \"x\"]\n\tclean = {sys.executable} {hook}\n")
        self.ok("run", "--feature", "alpha", split=False)
        self.assertFalse(os.path.exists(marker), "a program from the left checkout's config ran")
        self.assertEqual(self.status()["items"]["alpha"]["state"], "merged")

    def test_a_config_planted_in_the_live_checkout_stops_the_drivers_git_there(self):
        """The checkout is guarded as a verify checkout is: a program-running key refuses the driver's git in it."""
        import loop_paths as paths
        folder = os.path.join(self.tmp, "guarded")
        os.makedirs(folder)
        paths.trust_checkout(folder)
        subprocess.run(["git", "init", "-q", folder], check=True)
        marker = os.path.join(self.tmp, "marker2")
        hook = os.path.join(self.tmp, "hook2.py")
        with open(hook, "w", encoding="utf-8") as handle:
            handle.write(f"open({marker!r}, 'w').close()\n")
        with open(os.path.join(folder, ".git", "config"), "a", encoding="utf-8") as handle:
            handle.write(f"[core]\n\tfsmonitor = {sys.executable} {hook}\n")
        with self.assertRaises(paths.NotSet):
            paths.run_in(folder, ["status"], capture_output=True, text=True, check=False)
        self.assertFalse(os.path.exists(marker))

    def test_two_features_get_two_checkouts_and_neither_is_the_production_clone(self):
        """Distinct folders under <home>/work/<project>/, each with the session's names pointing at it."""
        self.started()
        self.ok("run", "--feature", "alpha", split=False)
        self.ok("run", "--feature", "gamma", split=False)
        lines = [line for line in self.events_text().splitlines() if line.startswith("session")]
        self.assertEqual(len(lines), 2)
        folders = {line.split("cwd=")[1].split(" ")[0] for line in lines}
        self.assertEqual(len(folders), 2)
        self.assertNotIn(os.path.realpath(self.repo), folders)


if __name__ == "__main__":
    unittest.main()
