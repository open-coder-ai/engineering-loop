"""Tests for the driver's own work on a layout-2 feature run: item.json, the work checkout, the session's names."""
import contextlib
import io
import json
import os
import subprocess
import sys
import time
import unittest
from unittest import mock

from helpers import SCRIPTS, write
from step_layout2 import StepLayout2

sys.path.insert(0, SCRIPTS)
import gate_layout2  # noqa: E402
import loop_paths  # noqa: E402
import suite_clone  # noqa: E402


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
        self.assertEqual(self.status()["items"]["alpha"]["state"], "ready")  # review L-d: nothing ran, nothing is running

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


class LeftWork(StepLayout2):
    """Review H2: work in a parked checkout that origin cannot reproduce is kept or stops the run, never deleted."""

    def work(self, name):
        """Return a feature's checkout folder."""
        return os.path.join(self.home, "work", "demo", name)

    def survives(self, mutate, holds):
        """Park alpha (moved), let mutate(folder) add work to its checkout, run it again; return whether some folder of
        the feature (the checkout or one moved aside) still satisfies holds(folder)."""
        self.started()
        self.plan(alpha="moved")
        self.ok("run", "--feature", "alpha", split=False, code=1)
        folder = self.work("alpha")
        made = mutate(folder)
        self.plan()
        self.ok("resume")
        self.ok("tip")
        self.step("run", "--feature", "alpha", split=False)
        parent = os.path.dirname(folder)
        found = [os.path.join(parent, name) for name in sorted(os.listdir(parent)) if name.startswith("alpha")]
        return any(holds(one, made) for one in found), found

    def sh(self, folder, *args):
        """Run git in a checkout and return its output."""
        return self.git(*args, repo=folder)

    def check(self, mutate, holds):
        """Assert the work survived somewhere."""
        kept, found = self.survives(mutate, holds)
        self.assertTrue(kept, f"the work is in none of {found}")

    def test_an_ignored_file_survives(self):
        def mutate(folder):
            os.makedirs(os.path.join(folder, ".git", "info"), exist_ok=True)
            with open(os.path.join(folder, ".git", "info", "exclude"), "a", encoding="utf-8") as handle:
                handle.write("secrets.env\n")
            write(folder, "secrets.env", "token\n")
        self.check(mutate, lambda one, made: os.path.isfile(os.path.join(one, "secrets.env")))

    def test_a_stash_survives(self):
        def mutate(folder):
            with open(os.path.join(folder, "check.py"), "a", encoding="utf-8") as handle:
                handle.write("# stashed\n")
            self.sh(folder, "stash", "push", "-q")
        self.check(mutate, lambda one, made: bool(self.sh(one, "stash", "list")))

    def test_a_commit_only_a_detached_head_holds_survives(self):
        def mutate(folder):
            self.sh(folder, "checkout", "-q", "--detach")
            write(folder, "detached.txt", "d\n")
            self.sh(folder, "add", "detached.txt")
            self.sh(folder, "commit", "-q", "-m", "detached")
            return self.sh(folder, "rev-parse", "HEAD")
        self.check(mutate, lambda one, made: subprocess.run(["git", "-C", one, "cat-file", "-e", made],
                                                            capture_output=True).returncode == 0)

    def test_an_unpushed_tag_on_a_commit_no_branch_holds_survives(self):
        def mutate(folder):
            self.sh(folder, "checkout", "-q", "--detach")
            write(folder, "tagged.txt", "t\n")
            self.sh(folder, "add", "tagged.txt")
            self.sh(folder, "commit", "-q", "-m", "tagged")
            self.sh(folder, "tag", "keep-me")
            made = self.sh(folder, "rev-parse", "HEAD")
            self.sh(folder, "checkout", "-q", "loop/alpha")
            return made
        self.check(mutate, lambda one, made: subprocess.run(["git", "-C", one, "cat-file", "-e", made],
                                                            capture_output=True).returncode == 0)

    def test_an_edit_hidden_by_assume_unchanged_or_skip_worktree_survives(self):
        for flag in ("--assume-unchanged", "--skip-worktree"):
            with self.subTest(flag=flag):
                self.tearDown_extra = None
                self.setUp()
                def mutate(folder):
                    self.sh(folder, "update-index", flag, "check.py")
                    with open(os.path.join(folder, "check.py"), "a", encoding="utf-8") as handle:
                        handle.write("# hidden edit\n")
                def holds(one, made):
                    with open(os.path.join(one, "check.py"), encoding="utf-8") as handle:
                        return "# hidden edit" in handle.read()
                self.check(mutate, holds)

    def test_git_notes_survive(self):
        def mutate(folder):
            self.sh(folder, "notes", "add", "-m", "a note", "HEAD")
        self.check(mutate, lambda one, made: bool(self.sh(one, "notes", "list")))

    def test_a_commit_the_origin_ref_was_moved_to_by_hand_survives(self):
        def mutate(folder):
            write(folder, "hand.txt", "h\n")
            self.sh(folder, "add", "hand.txt")
            self.sh(folder, "commit", "-q", "-m", "hand")
            made = self.sh(folder, "rev-parse", "HEAD")
            self.sh(folder, "update-ref", "refs/remotes/origin/loop/alpha", made)
            return made
        self.check(mutate, lambda one, made: subprocess.run(["git", "-C", one, "cat-file", "-e", made],
                                                            capture_output=True).returncode == 0)

    def reachable(self, one, made):
        """Say whether a commit exists in a folder's repository."""
        return subprocess.run(["git", "-C", one, "cat-file", "-e", made], capture_output=True).returncode == 0

    def test_a_commit_only_the_reflog_holds_survives(self):
        def mutate(folder):
            write(folder, "gone.txt", "g\n")
            self.sh(folder, "add", "gone.txt")
            self.sh(folder, "commit", "-q", "-m", "reset away")
            made = self.sh(folder, "rev-parse", "HEAD")
            self.sh(folder, "reset", "-q", "--hard", "HEAD~1")
            return made
        self.check(mutate, self.reachable)

    def test_a_commit_of_a_deleted_branch_survives(self):
        def mutate(folder):
            self.sh(folder, "checkout", "-q", "-b", "side")
            write(folder, "side.txt", "s\n")
            self.sh(folder, "add", "side.txt")
            self.sh(folder, "commit", "-q", "-m", "side")
            made = self.sh(folder, "rev-parse", "HEAD")
            self.sh(folder, "checkout", "-q", "loop/alpha")
            self.sh(folder, "branch", "-D", "side")
            return made
        self.check(mutate, self.reachable)

    def test_a_commit_in_a_worktree_outside_the_folder_survives(self):
        def mutate(folder):
            tree = folder + "-wt"
            self.sh(folder, "worktree", "add", "-q", "-b", "wt", tree)
            write(tree, "wt.txt", "w\n")
            self.sh(tree, "add", "wt.txt")
            self.sh(tree, "commit", "-q", "-m", "in the worktree")
            return self.sh(tree, "rev-parse", "HEAD")
        self.check(mutate, self.reachable)

    def test_a_file_inside_dot_git_and_the_lfs_cache_survive(self):
        def mutate(folder):
            write(os.path.join(folder, ".git"), "my-notes.txt", "kept\n")
            write(os.path.join(folder, ".git", "lfs", "objects", "aa"), "obj", "lfs\n")
        self.check(mutate, lambda one, made: os.path.isfile(os.path.join(one, ".git", "my-notes.txt"))
                   and os.path.isfile(os.path.join(one, ".git", "lfs", "objects", "aa", "obj")))

    def test_a_note_in_dot_git_info_survives(self):
        """Review round 5: only the top of .git was listed, so a file below an allowed folder was lost."""
        def mutate(folder):
            write(os.path.join(folder, ".git", "info"), "mynotes.txt", "kept\n")
        self.check(mutate, lambda one, made: os.path.isfile(os.path.join(one, ".git", "info", "mynotes.txt")))

    def test_a_user_hook_and_a_modified_sample_survive(self):
        for name in ("pre-commit", "pre-push.sample"):
            with self.subTest(name=name):
                self.setUp()

                def mutate(folder):
                    write(os.path.join(folder, ".git", "hooks"), name, "#!/bin/sh\necho mine\n")
                self.check(mutate, lambda one, made: os.path.isfile(os.path.join(one, ".git", "hooks", name)))

    def test_a_note_in_a_cache_folder_survives_and_real_cache_files_do_not(self):
        """Review round 5, LOW: __pycache__/notes.txt and .mypy_cache/mydata are not cache files."""
        write(self.repo, ".gitignore", "__pycache__/\n.mypy_cache/\n")
        self.commit("ignore caches")
        self.git("push", "-q", "origin", "main")

        def mutate(folder):
            write(folder, "__pycache__/notes.txt", "mine\n")
            write(folder, ".mypy_cache/mydata", "mine\n")
            write(folder, "__pycache__/mod.cpython-313.pyc", "bytes")
        self.check(mutate, lambda one, made: os.path.isfile(os.path.join(one, "__pycache__", "notes.txt"))
                   and os.path.isfile(os.path.join(one, ".mypy_cache", "mydata")))

    def test_the_cache_file_shapes(self):
        import project_step
        for path in ("__pycache__/m.cpython-313.pyc", "a/__pycache__/m.opt-2.pyc", "m.pyc", ".pytest_cache/v/cache/nodeids",
                     ".mypy_cache/3.13/x.meta.json", ".ruff_cache/0.5.0/0123456789abcdef"):
            self.assertTrue(project_step.cache_file(path), path)
        for path in ("__pycache__/notes.txt", ".mypy_cache/mydata", ".pytest_cache/v/cache/mine.txt",
                     ".ruff_cache/0.5.0/notes", "secrets.env", "build/out.bin"):
            self.assertFalse(project_step.cache_file(path), path)

    def test_a_tag_on_a_pushed_commit_is_kept(self):
        """A tag is a name only this checkout has: it is not provably nothing."""
        def mutate(folder):
            self.sh(folder, "tag", "mine")
        self.check(mutate, lambda one, made: bool(self.sh(one, "tag", "--list", "mine")))

    def test_a_reflog_entry_whose_commit_an_origin_branch_holds_is_not_work(self):
        """The control for the reflog: a reset to the same commit and a branch switch leave only held commits."""
        self.started()
        self.plan(alpha="moved")
        self.ok("run", "--feature", "alpha", split=False, code=1)
        folder = self.work("alpha")
        self.sh(folder, "reset", "-q", "--hard", "HEAD")
        self.sh(folder, "checkout", "-q", "-b", "tmp")
        self.sh(folder, "checkout", "-q", "loop/alpha")
        self.sh(folder, "branch", "-D", "tmp")
        self.plan()
        self.ok("resume")
        self.ok("tip")
        self.ok("run", "--feature", "alpha", split=False)
        self.assertEqual([name for name in os.listdir(os.path.dirname(folder)) if name.startswith("alpha")], [])

    def test_twelve_reruns_over_a_checkout_with_only_a_bytecode_cache_make_no_folder_and_no_refusal(self):
        """Review round 4, 1a and 1b: __pycache__ is no work, and a branch the origin moved past is not either."""
        write(self.repo, ".gitignore", "__pycache__/\n")
        self.commit("ignore caches")
        self.git("push", "-q", "origin", "main")
        self.started()
        self.plan(alpha="moved_always")
        for _ in range(12):
            self.ok("run", "--feature", "alpha", split=False, code=1)
            write(self.work("alpha"), "__pycache__/mod.cpython-313.pyc", "bytes")
            self.ok("resume")
            self.ok("tip")
        self.assertEqual([name for name in os.listdir(os.path.dirname(self.work("alpha")))
                          if name.startswith("alpha.left")], [])

    def removed(self, mutate):
        """Park alpha, let mutate(folder) make what git itself writes, run again: no folder of alpha may be kept."""
        kept, found = self.survives(mutate, lambda one, made: True)
        self.assertEqual(found, [], "git's own files made a clone count as work")

    def test_a_clone_git_gc_and_update_server_info_wrote_to_is_removed(self):
        """Review round 6: info/refs and gc.log are git's, not notes."""
        def mutate(folder):
            self.sh(folder, "gc", "-q")
            self.sh(folder, "update-server-info")
            write(os.path.join(folder, ".git"), "gc.log", "warning\n")
            write(os.path.join(folder, ".git"), "gc.log.lock", "1\n")
            self.assertTrue(os.path.isfile(os.path.join(folder, ".git", "info", "refs")))
        self.removed(mutate)

    def test_a_clone_with_a_commit_graph_chain_and_a_multi_pack_index_is_removed(self):
        def mutate(folder):
            self.sh(folder, "repack", "-q", "-a", "-d")
            self.sh(folder, "commit-graph", "write", "--reachable", "--split")
            self.sh(folder, "multi-pack-index", "write")
            graphs = os.path.join(folder, ".git", "objects", "info", "commit-graphs")
            self.assertTrue(os.listdir(graphs))
            self.assertTrue(os.path.isfile(os.path.join(folder, ".git", "objects", "pack", "multi-pack-index")))
        self.removed(mutate)

    def test_a_clone_with_rerere_and_a_worktree_config_is_removed(self):
        def mutate(folder):
            write(os.path.join(folder, ".git"), "MERGE_RR", "")
            write(os.path.join(folder, ".git"), "config.worktree", "[user]\n\tname = someone\n")
        self.removed(mutate)

    def test_a_name_with_a_trailing_newline_is_not_a_git_file(self):
        """Review round 7, 1: $ matched before a final newline, so these counted as git's own."""
        import project_step
        sha = "a" * 40
        for rel in (f"objects/info/commit-graphs/graph-{sha}.graph\n", f"sharedindex.{sha}\n"):
            with self.subTest(rel=rel):
                git_dir = os.path.join(self.tmp, "gd-" + str(abs(hash(rel))))
                write(git_dir, rel, "mine\n")
                self.assertEqual(project_step.git_dir_unexpected(git_dir), rel)

    def test_a_sharedindex_name_with_a_newline_holding_work_is_kept(self):
        def mutate(folder):
            write(os.path.join(folder, ".git"), "sharedindex." + "b" * 40 + "\n", "work\n")
        self.check(mutate, lambda one, made: os.path.isfile(
            os.path.join(one, ".git", "sharedindex." + "b" * 40 + "\n")))

    def test_a_linked_objects_info_is_not_followed_and_nothing_in_its_target_is_deleted(self):
        """Review round 7, 2: the graph files in the link's target were deleted before the link was refused."""
        target = os.path.join(self.tmp, "elsewhere")
        graph = os.path.join(target, "commit-graphs", "graph-" + "c" * 40 + ".graph")
        write(target, os.path.join("commit-graphs", "graph-" + "c" * 40 + ".graph"), "theirs\n")

        def mutate(folder):
            info = os.path.join(folder, ".git", "objects", "info")
            for name in os.listdir(info):
                os.remove(os.path.join(info, name))
            os.rmdir(info)
            os.symlink(target, info)
        self.check(mutate, lambda one, made: os.path.islink(os.path.join(one, ".git", "objects", "info")))
        self.assertTrue(os.path.isfile(graph))

    def test_a_kept_checkout_keeps_its_commit_graph_files(self):
        """Review round 7, 3: files were deleted from a checkout that was then kept, not removed."""
        def mutate(folder):
            self.sh(folder, "commit-graph", "write", "--reachable", "--split")
            write(folder, "mine.txt", "work\n")
            return len(os.listdir(os.path.join(folder, ".git", "objects", "info", "commit-graphs")))
        self.check(mutate, lambda one, made: made and os.path.isfile(os.path.join(one, "mine.txt")) and len(
            os.listdir(os.path.join(one, ".git", "objects", "info", "commit-graphs"))) == made)

    def test_a_note_next_to_git_files_still_survives(self):
        def mutate(folder):
            self.sh(folder, "gc", "-q")
            self.sh(folder, "commit-graph", "write", "--reachable", "--split")
            write(os.path.join(folder, ".git", "objects", "info"), "mynotes.txt", "kept\n")
        self.check(mutate, lambda one, made: os.path.isfile(os.path.join(one, ".git", "objects", "info", "mynotes.txt")))

    def test_a_clean_fully_pushed_checkout_is_removed_not_piled_up(self):
        """The control: nothing to lose, nothing kept."""
        self.started()
        self.plan(alpha="moved")
        self.ok("run", "--feature", "alpha", split=False, code=1)
        self.plan()
        self.ok("resume")
        self.ok("tip")
        self.ok("run", "--feature", "alpha", split=False)
        self.assertEqual([name for name in os.listdir(os.path.dirname(self.work("alpha")))
                          if name.startswith("alpha")], [])

    def test_the_folders_kept_aside_are_capped_and_listed(self):
        """Review H2: 50 leaves made 50 folders. At the cap the run is refused and names them."""
        import project_step
        self.started()
        folder = self.work("alpha")
        os.makedirs(folder)
        write(folder, "mine.txt", "x")
        for number in range(1, project_step.KEPT + 1):
            os.makedirs(f"{folder}.left-{number}")
        with self.assertRaises(project_step.run.Refused) as caught:
            project_step.settle_left(folder, self.repo)
        self.assertIn("alpha.left-1", str(caught.exception))
        self.assertTrue(os.path.isfile(os.path.join(folder, "mine.txt")))
        os.rmdir(f"{folder}.left-{project_step.KEPT}")
        project_step.settle_left(folder, self.repo)
        self.assertTrue(os.path.isfile(os.path.join(f"{folder}.left-{project_step.KEPT}", "mine.txt")))


class CloneEnvironment(StepLayout2):
    """The first clone of a work checkout runs with the account's plain environment; every later git is hardened."""

    def ctx_of(self):
        """Return the driver context of the split, as the steps make it."""
        import project_run
        return project_run.context(self.args(self.SPLIT))

    def recorder(self, calls):
        """Set self.recording to a patch of run_in that notes each call's word, environment and whether its folder was
        a driver checkout when it was made."""
        real = loop_paths.run_in

        def record(repo, args, **options):
            """Note what each git call is given, then make it."""
            target = args[-1] if args[:1] == ["clone"] else repo
            calls.append({"word": next(word for word in args if not word.startswith("-")),
                          "env": options.get("env"), "guarded": loop_paths.driver_checkout(target) is not None})
            return real(repo, args, **options)
        self.recording = mock.patch.object(loop_paths, "run_in", side_effect=record)

    def recorded_make_work(self, account=None):
        """Start the split and run make_work in this process (with the account's environment given) with run_in
        recorded; return (the calls, the folder)."""
        import project_step
        self.started()
        ctx = self.ctx_of()
        calls = []
        self.recorder(calls)
        with mock.patch.dict(os.environ, account or {}), self.recording:
            folder = project_step.make_work(ctx, {"branch": f"project/{self.SPLIT}"}, "alpha")
        return calls, folder

    def test_only_the_first_clone_gets_the_plain_environment_and_every_later_git_is_hardened(self):
        """The clone: the account's environment (no location names), its folder not yet a driver checkout. Every other
        call: an environment with no GIT_* name, in a folder that is a driver checkout."""
        calls, folder = self.recorded_make_work({"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.compression",
                                                 "GIT_CONFIG_VALUE_0": "1"})
        clone = [call for call in calls if call["word"] == "clone"]
        self.assertEqual(len(clone), 1, calls)
        self.assertFalse(clone[0]["guarded"])
        self.assertEqual(clone[0]["env"]["GIT_CONFIG_COUNT"], "1")  # the account's, which a hardened clone drops
        later = calls[calls.index(clone[0]) + 1:]
        self.assertTrue(later)
        for call in later:
            self.assertTrue(call["guarded"], call)
            self.assertIsNotNone(call["env"], call)
            # W2-44b: every git gets no lazy fetch and no transport but for a verb that reaches a remote on purpose;
            # no other GIT_* name (the account's, a caller's) is passed on
            self.assertEqual(sorted(name for name in call["env"] if name.upper().startswith("GIT_")
                                    and name != "GIT_ALLOW_PROTOCOL"), ["GIT_NO_LAZY_FETCH"], call)
            self.assertEqual(call["env"]["GIT_NO_LAZY_FETCH"], "1", call)
            if call["word"] in loop_paths.CONTACTS:
                self.assertNotIn("GIT_ALLOW_PROTOCOL", call["env"], call)  # harden gives it https and ssh
            else:
                self.assertEqual(call["env"]["GIT_ALLOW_PROTOCOL"], "", call)
        self.assertIsNotNone(loop_paths.driver_checkout(folder))

    def test_the_clones_environment_keeps_the_accounts_settings_and_drops_the_names_that_place_a_repository(self):
        """GIT_DIR and GIT_WORK_TREE in the caller's environment would put the clone's git folder in the wrong place."""
        import project_step
        with mock.patch.dict(os.environ, {"GIT_DIR": "/x", "GIT_WORK_TREE": "/y", "GIT_INDEX_FILE": "/z",
                                          "GIT_CONFIG_COUNT": "1", "GIT_SSH_COMMAND": "ssh -i k"}):
            env = project_step.clone_environment()
        self.assertEqual([name for name in env if name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")], [])
        self.assertEqual((env["GIT_CONFIG_COUNT"], env["GIT_SSH_COMMAND"]), ("1", "ssh -i k"))

    def test_a_rerun_over_a_left_checkout_clones_with_the_accounts_environment_too(self):
        """Review H3: looking at a left folder must not register its path, or the next clone is hardened."""
        import project_step
        calls, folder = self.recorded_make_work()
        for kind in ("clean", "dirty"):
            if kind == "dirty":
                write(folder, "notes.txt", "a person's")
            with mock.patch.dict(os.environ, {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.compression",
                                              "GIT_CONFIG_VALUE_0": "1"}):
                calls = []
                self.recorder(calls)
                with self.recording:
                    project_step.make_work(self.ctx_of(), {"branch": f"project/{self.SPLIT}"}, "alpha")
            clone = [call for call in calls if call["word"] == "clone"]
            self.assertEqual(len(clone), 1, (kind, calls))
            self.assertFalse(clone[0]["guarded"], kind)
            self.assertEqual(clone[0]["env"].get("GIT_CONFIG_COUNT"), "1", kind)
        self.assertTrue(os.path.isdir(folder + ".left-1"))

    def test_the_one_clone_receives_the_accounts_git_settings(self):
        """An account setting given by the environment (here core.logAllRefUpdates=false, which makes git leave
        logallrefupdates out of the new config) reaches the clone; a hardened clone does not see it."""
        import project_step
        folder = os.path.join(self.home, "work", "demo", "alpha")
        loop_paths.trust_local(self.origin)
        account = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.logAllRefUpdates", "GIT_CONFIG_VALUE_0": "false"}
        with mock.patch.dict(os.environ, account):
            project_step.plain_clone(self.origin, folder)
        made = subprocess.run(["git", "config", "--file", os.path.join(folder, ".git", "config"), "--list"],
                              capture_output=True, text=True, check=True).stdout
        self.assertEqual(made.count("logallrefupdates"), 0)
        self.assertIsNotNone(loop_paths.driver_checkout(folder))
        other = os.path.join(self.home, "work", "demo", "beta")
        with mock.patch.dict(os.environ, account):
            loop_paths.trust_checkout(other)  # registered first, as before this change: the setting is dropped
            os.makedirs(other)
            code, _ = suite_clone.git(os.path.dirname(other), "clone", "--quiet", "--no-checkout", "--", self.origin,
                                      other)
        self.assertEqual(code, 0)
        listed = subprocess.run(["git", "config", "--file", os.path.join(other, ".git", "config"), "--list"],
                                capture_output=True, text=True, check=True).stdout
        self.assertEqual(listed.count("logallrefupdates"), 1)

    def test_account_settings_that_write_into_the_new_clone_do_not_make_the_run_refuse(self):
        """core.sharedRepository and clone.defaultRemoteName from the account's config (review M-b) are accepted."""
        import project_step
        self.started()
        for key, value in (("core.sharedRepository", "group"), ("clone.defaultRemoteName", "upstream")):
            with mock.patch.dict(os.environ, {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": key,
                                              "GIT_CONFIG_VALUE_0": value}):
                folder = project_step.make_work(self.ctx_of(), {"branch": f"project/{self.SPLIT}"}, "alpha")
            self.assertEqual(self.git("rev-parse", "--abbrev-ref", "HEAD", repo=folder), "loop/alpha", key)
            self.assertEqual(self.git("remote", repo=folder), "origin", key)
            project_step.remove_work(folder)

    def test_a_folder_swapped_for_a_link_while_the_clone_runs_is_refused_and_registered_nowhere(self):
        """Review M-c: the clone goes into a private folder whose identity is checked after it; a swap is refused."""
        import project_step
        self.started()
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(outside)
        real = loop_paths.run_in

        def swap(repo, args, **options):
            """Replace the folder git is about to clone into by a link to an outside folder."""
            if args[:1] == ["clone"]:
                target = args[-1]
                os.rmdir(target)
                os.symlink(outside, target)
            return real(repo, args, **options)
        folder = os.path.join(self.home, "work", "demo", "alpha")
        with mock.patch.object(loop_paths, "run_in", side_effect=swap):
            with self.assertRaises(project_step.run.Refused):
                project_step.plain_clone(self.origin, folder)
        self.assertFalse(os.path.lexists(folder))
        self.assertIsNone(loop_paths.driver_checkout(folder))

    def test_a_folder_that_is_there_or_a_link_is_refused_for_the_clone(self):
        """The clone goes only to a path with nothing at it, never through a link."""
        import project_step
        folder = os.path.join(self.home, "work", "demo", "alpha")
        os.makedirs(folder)
        with self.assertRaises(project_step.run.Refused):
            project_step.plain_clone(self.origin, folder)
        os.rmdir(folder)
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(outside)
        os.symlink(outside, folder)
        with self.assertRaises(project_step.run.Refused):
            project_step.plain_clone(self.origin, folder)
        self.assertEqual(os.listdir(outside), [])

    def test_a_folder_swapped_for_a_link_after_the_identity_check_is_refused_at_its_final_path(self):
        """Review round 4, M-c: the check after the move, not before it; the link is removed, its target untouched."""
        import project_step
        self.started()
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(outside)
        real = os.rename

        def swap(source, target):
            """Put a link where the cloned folder was, just before it is moved into place."""
            if os.path.basename(source).startswith(".clone-"):
                real(source, source + ".real")
                os.symlink(outside, source)
            return real(source, target)
        folder = os.path.join(self.home, "work", "demo", "alpha")
        with mock.patch.object(project_step.os, "rename", side_effect=swap):
            with self.assertRaises(project_step.run.Refused):
                project_step.plain_clone(self.origin, folder)
        self.assertFalse(os.path.lexists(folder))
        self.assertEqual(os.listdir(outside), [])
        self.assertIsNone(loop_paths.driver_checkout(folder))

    def test_a_config_planted_after_the_clone_runs_nothing_in_the_hardened_steps(self):
        """The cloned checkout is guarded from its first git on: a program-running key refuses every later command."""
        calls, folder = self.recorded_make_work()
        marker = os.path.join(self.tmp, "marker")
        hook = write(self.tmp, "hook.py", f"open({marker!r}, 'w').close()\n")
        with open(os.path.join(folder, ".git", "config"), "a", encoding="utf-8") as handle:
            handle.write(f"[core]\n\tfsmonitor = {sys.executable} {hook}\n")
        code, output = suite_clone.git(folder, "status")
        self.assertNotEqual(code, 0, output)
        self.assertFalse(os.path.exists(marker))

    def test_a_checkout_that_holds_lfs_pointer_files_says_so_once(self):
        """The hardened checkout runs no filter; the driver prints one line naming `git lfs pull`."""
        import project_step
        calls, folder = self.recorded_make_work()
        write(folder, "sub/.gitattributes", "*.bin filter=lfs diff=lfs merge=lfs -text\n")
        self.git("add", "sub/.gitattributes", repo=folder)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            project_step.note_lfs(folder, "alpha")
        self.assertEqual(out.getvalue().count("git lfs pull"), 1)


if __name__ == "__main__":
    unittest.main()
