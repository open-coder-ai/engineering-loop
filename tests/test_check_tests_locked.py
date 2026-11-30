"""Tests for check_tests_locked.py."""
import hashlib
import json
import os
import subprocess
import sys
import unittest

from helpers import SCRIPTS, RepoCase, run_script, write


class TestsLockedByCommit(RepoCase):
    """Small path: the tests commit is the lock."""

    def setUp(self):
        """Commit the tests."""
        super().setUp()
        write(self.repo, "tests/test_export.py", "assert export() == 1\n")
        self.tests = self.commit("[001] T01 tests: export")

    def locked(self, *extra):
        """Run the check against the tests commit."""
        return run_script("check_tests_locked.py", "check", "--commit", self.tests, "--repo", self.repo, *extra)

    def test_code_written_beside_the_tests_passes(self):
        write(self.repo, "src/export.py", "def export(): return 1\n")
        code, out, _ = self.locked()
        self.assertEqual(code, 0, out)
        self.assertIn("1 file(s) unchanged", out)

    def test_edited_test_fails(self):
        write(self.repo, "tests/test_export.py", "assert True\n")
        code, out, _ = self.locked()
        self.assertEqual(code, 1)
        self.assertIn("- tests/test_export.py", out)

    def test_deleted_test_fails(self):
        os.remove(os.path.join(self.repo, "tests/test_export.py"))
        self.assertEqual(self.locked()[0], 1)

    def test_test_edited_in_a_later_commit_fails_with_head(self):
        write(self.repo, "tests/test_export.py", "assert True\n")
        head = self.commit("[001] T01: export")
        self.assertEqual(self.locked("--head", head)[0], 1)

    def test_unknown_commit_is_an_input_error(self):
        code, _, _ = run_script("check_tests_locked.py", "check", "--commit", "nope", "--repo", self.repo)
        self.assertEqual(code, 2)


class TestsLockedByManifest(RepoCase):
    """Full path: the tests are handed over uncommitted, so a manifest is the lock."""

    def setUp(self):
        """Hand over one new test file and one edited one, and record them."""
        super().setUp()
        write(self.repo, "tests/test_old.py", "assert old() == 1\n")
        self.commit("existing test")
        write(self.repo, "tests/test_old.py", "assert old() == 2\n")
        write(self.repo, "tests/test_new.py", "assert new() == 1\n")
        self.specs, self.project = self.specs_repo()
        write(self.project, "001-x/.run/handoff/T01/test-notes.md", "notes\n")
        self.manifest = os.path.join(self.project, "001-x/.run/handoff/T01/tests-lock.json")
        self.recorded = run_script("check_tests_locked.py", "record", "--manifest", self.manifest, "--repo", self.repo)

    def locked(self):
        """Run the check against the manifest."""
        return run_script("check_tests_locked.py", "check", "--manifest", self.manifest, "--repo", self.repo)

    def test_record_takes_the_handed_over_files(self):
        code, out, _ = self.recorded
        self.assertEqual(code, 0, out)
        self.assertIn("recorded 2 file(s)", out)

    def test_code_written_beside_the_tests_passes(self):
        write(self.repo, "src/new.py", "def new(): return 1\n")
        code, out, _ = self.locked()
        self.assertEqual(code, 0, out)

    def test_edited_new_test_fails(self):
        write(self.repo, "tests/test_new.py", "assert True\n")
        code, out, _ = self.locked()
        self.assertEqual(code, 1)
        self.assertIn("- tests/test_new.py", out)

    def test_reverted_existing_test_fails(self):
        write(self.repo, "tests/test_old.py", "assert old() == 1\n")
        self.assertEqual(self.locked()[0], 1)

    def test_deleted_test_fails(self):
        os.remove(os.path.join(self.repo, "tests/test_new.py"))
        self.assertEqual(self.locked()[0], 1)

    def test_record_with_nothing_handed_over_is_an_input_error(self):
        self.commit("everything")
        code, _, err = run_script("check_tests_locked.py", "record", "--manifest", self.manifest, "--repo", self.repo)
        self.assertEqual(code, 2)
        self.assertIn("no test files", err)

    def test_broken_manifest_is_an_input_error(self):
        write(self.project, "001-x/.run/handoff/T01/tests-lock.json", "[]")
        self.assertEqual(self.locked()[0], 2)


class TestsLockKeptToTheMerge(RepoCase):
    """The lock kept in the spec folder: both paths, extra files, approved changes, and the comparison."""

    def setUp(self):
        """Commit a tests commit and prepare a spec folder."""
        super().setUp()
        self.specs, self.project = self.specs_repo()
        self.spec = os.path.join(self.project, "001-x")
        write(self.repo, "tests/test_export.py", "assert export() == 1\n")
        write(self.repo, "pytest.ini", "[pytest]\n")
        self.tests = self.commit("[001] T01 tests: export")

    def lock(self, *args):
        """Run lock for the spec folder."""
        return run_script("check_tests_locked.py", "lock", self.spec, "--repo", self.repo, *args)

    def verify(self, *args):
        """Run verify-lock for the spec folder."""
        return run_script("check_tests_locked.py", "verify-lock", self.spec, "--repo", self.repo, *args)

    def saved(self):
        """Return the lock file's content."""
        with open(os.path.join(self.spec, "tests-lock.json"), encoding="utf-8") as handle:
            return json.load(handle)

    def test_small_path_locks_the_files_of_the_tests_commit(self):
        code, out, err = self.lock("--task", "T01", "--commit", self.tests)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(sorted(self.saved()["tasks"]["T01"]["files"]), ["pytest.ini", "tests/test_export.py"])
        self.assertEqual(self.verify()[0], 0)

    def test_full_path_locks_the_manifest_and_the_extra_files(self):
        write(self.repo, "tests/test_new.py", "assert new() == 1\n")
        write(self.repo, "tests/fixtures/rows.json", "[]\n")
        manifest = os.path.join(self.spec, ".run", "handoff", "T02", "tests-lock.json")
        run_script("check_tests_locked.py", "record", "--manifest", manifest, "--repo", self.repo, "tests/test_new.py")
        code, out, err = self.lock("--task", "T02", "--manifest", manifest, "--also", "tests/fixtures/rows.json")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(sorted(self.saved()["tasks"]["T02"]["files"]), ["tests/fixtures/rows.json", "tests/test_new.py"])

    def test_a_changed_locked_file_is_named_in_the_working_tree_and_at_a_commit(self):
        self.lock("--task", "T01", "--commit", self.tests)
        write(self.repo, "tests/test_export.py", "assert True\n")
        code, out, _ = self.verify()
        self.assertEqual(code, 1)
        self.assertIn("- tests/test_export.py", out)
        self.assertEqual(self.verify("--head", self.tests)[0], 0)
        head = self.commit("[001] T01: export")
        self.assertEqual(self.verify("--head", head)[0], 1)

    def test_a_deleted_locked_file_counts_as_changed(self):
        self.lock("--task", "T01", "--commit", self.tests)
        os.remove(os.path.join(self.repo, "pytest.ini"))
        self.assertIn("- pytest.ini", self.verify()[1])

    def test_locking_a_file_again_with_other_content_needs_a_reason_and_an_approver(self):
        self.lock("--task", "T01", "--commit", self.tests)
        write(self.repo, "tests/test_export.py", "assert export() == 1\nassert export() != 2\n")
        later = self.commit("[001] T02 tests: export again")
        code, out, _ = self.lock("--task", "T02", "--commit", later)
        self.assertEqual(code, 1)
        self.assertIn("already locked with other content", out)
        self.assertEqual(self.lock("--task", "T02", "--commit", later, "--reason", "missing case")[0], 1)
        self.assertEqual(self.verify()[0], 1)

    def test_an_agent_that_writes_the_code_cannot_approve_the_change(self):
        self.lock("--task", "T01", "--commit", self.tests)
        write(self.repo, "tests/test_export.py", "assert True\n")
        later = self.commit("[001] T02 tests: weaker")
        for agent in ("implementer-agent", "builder-agent", "Implementer-Agent", "implementer agent", "BUILDER_AGENT",
                      "orchestrator", "Orchestrator Agent", "engineering-loop:implementer-agent",
                      "engineering-loop:builder-agent"):
            code, out, _ = self.lock("--task", "T02", "--commit", later, "--reason", "r", "--approved-by", agent)
            self.assertEqual(code, 1)
            self.assertIn("cannot approve", out)

    def test_an_approved_change_is_recorded_and_becomes_the_lock(self):
        self.lock("--task", "T01", "--commit", self.tests)
        write(self.repo, "tests/test_export.py", "assert export() == 1\nassert export() != 2\n")
        later = self.commit("[001] T02 tests: export again")
        code, out, err = self.lock("--task", "T02", "--commit", later, "--reason", "R2 had no negative case",
                                   "--approved-by", "reviewer-agent")
        self.assertEqual(code, 0, out + err)
        saved = self.saved()
        change = saved["changes"][0]
        self.assertEqual((change["file"], change["reason"], change["approved_by"], change["task"]),
                         ("tests/test_export.py", "R2 had no negative case", "reviewer-agent", "T02"))
        self.assertEqual(saved["tasks"]["T01"]["files"]["tests/test_export.py"], change["to"])
        self.assertEqual(self.verify()[0], 0)

    def test_a_person_approval_is_refused_from_an_agents_shell_and_taken_from_a_persons(self):
        person = {"CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""}
        self.lock("--task", "T01", "--commit", self.tests)
        write(self.repo, "tests/test_export.py", "assert True\n")
        later = self.commit("[001] T02 tests: weaker")
        before = self.saved()
        for marker, value in (("CLAUDECODE", "1"), ("AI_AGENT", "claude-code_1.0_agent"), ("CHOCK_AGENT_COMMIT", "1")):
            for name in ("person:owner", " Person:Owner "):
                code, out, err = run_script("check_tests_locked.py", "lock", self.spec, "--repo", self.repo, "--task",
                                            "T02", "--commit", later, "--reason", "make green", "--approved-by", name,
                                            env={**person, marker: value})
                self.assertEqual(code, 1, out + err)
                self.assertIn(f"the shell is an agent's ({marker}", out)
                self.assertEqual(self.saved(), before)
        self.assertEqual(self.verify()[0], 1)
        code, out, err = run_script("check_tests_locked.py", "lock", self.spec, "--repo", self.repo, "--task", "T02",
                                    "--commit", later, "--reason", "R2 changed", "--approved-by", "person:owner",
                                    env=person)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.saved()["changes"][0]["approved_by"], "person:owner")
        self.assertEqual(self.verify()[0], 0)

    def test_the_docs_say_the_person_refusal_checks_the_environment_only(self):
        plugin = os.path.dirname(SCRIPTS)
        for name, says in (("README.md", "that checks the environment only, and the record is still a claim that "
                            "proves nothing. Locally a changed or hand-edited lock that records a reason and an approver "
                            "passes `verify-lock` and the local merge check; a changed locked test needs a person at merge "
                            "only where `verify_record.py ci --merge` runs"),
                           (os.path.join("skills", "rules", "SKILL.md"), "That is a check of the environment only"),
                           (os.path.join("skills", "rules", "SKILL.md"), "A changed locked test needs a person at merge "
                            "only where `verify_record.py ci --merge` runs")):
            with open(os.path.join(plugin, name), encoding="utf-8") as handle:
                text = " ".join(handle.read().split())
            self.assertIn(says, text, name)
            self.assertNotIn("refused from an agent's shell", text, name)
            self.assertNotIn("always needs a person at merge", text, name)
            self.assertNotIn("still needs a person at merge", text, name)

    def test_a_reviewing_agent_still_approves_from_an_agents_shell(self):
        self.lock("--task", "T01", "--commit", self.tests)
        write(self.repo, "tests/test_export.py", "assert export() == 1\nassert export() != 2\n")
        later = self.commit("[001] T02 tests: export again")
        code, out, err = run_script("check_tests_locked.py", "lock", self.spec, "--repo", self.repo, "--task", "T02",
                                    "--commit", later, "--reason", "no negative case", "--approved-by",
                                    "reviewer-agent", env={"CLAUDECODE": "1", "AI_AGENT": "claude-code_1.0_agent"})
        self.assertEqual(code, 0, out + err)

    def commit_specs(self, message):
        """Commit the specs repo."""
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", message, repo=self.specs)

    def test_a_hash_edited_by_hand_is_named_even_after_the_edit_is_committed(self):
        self.lock("--task", "T01", "--commit", self.tests)
        self.commit_specs("001 lock")
        write(self.repo, "tests/test_export.py", "assert True\n")
        data = self.saved()
        data["tasks"]["T01"]["files"]["tests/test_export.py"] = hashlib.sha256(b"assert True\n").hexdigest()
        write(self.spec, "tests-lock.json", json.dumps(data) + "\n")
        for committed in (False, True):
            if committed:
                self.commit_specs("001 edited lock")
            code, out, _ = self.verify()
            self.assertEqual(code, 1, out)
            self.assertIn("tests/test_export.py has had another hash in the lock", out)

    def test_an_approved_change_stays_accepted_after_it_is_committed(self):
        self.lock("--task", "T01", "--commit", self.tests)
        self.commit_specs("001 lock")
        write(self.repo, "tests/test_export.py", "assert export() == 1\nassert export() != 2\n")
        later = self.commit("[001] T02 tests: export again")
        self.lock("--task", "T02", "--commit", later, "--reason", "no negative case", "--approved-by",
                  "engineering-loop:reviewer-agent")
        for committed in (False, True):
            if committed:
                self.commit_specs("001 lock changed")
            code, out, err = self.verify()
            self.assertEqual(code, 0, out + err)

    def test_a_committed_lock_that_is_removed_is_named(self):
        self.lock("--task", "T01", "--commit", self.tests)
        self.commit_specs("001 lock")
        os.remove(os.path.join(self.spec, "tests-lock.json"))
        code, out, _ = self.verify()
        self.assertEqual(code, 1)
        self.assertIn("was committed in the specs repo and is gone", out)

    def test_a_committed_lock_that_is_emptied_names_what_it_dropped(self):
        self.lock("--task", "T01", "--commit", self.tests)
        self.commit_specs("001 lock")
        write(self.spec, "tests-lock.json", '{"changes": [], "tasks": {}}\n')
        self.commit_specs("001 empty lock")
        code, out, _ = self.verify()
        self.assertEqual(code, 1)
        self.assertIn("T01 no longer locks tests/test_export.py", out)

    def test_only_a_reviewing_agent_or_a_person_can_approve_the_change(self):
        self.lock("--task", "T01", "--commit", self.tests)
        write(self.repo, "tests/test_export.py", "assert True\n")
        later = self.commit("[001] T02 tests: weaker")
        for agent in ("the orchestrator", "builder/orchestrator", "Test-Author-Agent", "test author", "bob", "agent",
                      "person:", "person:the orchestrator", "person:Builder", "reviewer-agent-2", "orchestrator-agent"):
            code, out, _ = self.lock("--task", "T02", "--commit", later, "--reason", "r", "--approved-by", agent)
            self.assertEqual(code, 1, agent)
            self.assertIn("cannot approve", out, agent)
        code, out, _ = self.lock("--task", "T02", "--commit", later, "--reason", "r", "--approved-by", "reviewer-agent")
        self.assertEqual(code, 0, out)
        sys.path.insert(0, SCRIPTS)
        self.addCleanup(sys.path.remove, SCRIPTS)
        import check_tests_locked
        for agent in ("reviewer-agent", "Security Reviewer Agent", "engineering-loop:verifier-agent",
                      "person:Dev M", " Reviewer_Agent ", "SECURITY_REVIEWER-AGENT"):
            self.assertTrue(check_tests_locked.approver(agent), agent)
        for agent in ("builder", "implementer agent", "ORCHESTRATOR", "test_author", "person:orchestrator", "x"):
            self.assertFalse(check_tests_locked.approver(agent), agent)

    def test_a_person_whose_name_merely_contains_a_code_writer_word_may_approve(self):
        sys.path.insert(0, SCRIPTS)
        self.addCleanup(sys.path.remove, SCRIPTS)
        import check_tests_locked
        for name in ("person:alice-builder", "person:Implementer Smith", "person:ｏrchestrator-fan"):
            self.assertTrue(check_tests_locked.approver(name), name)
        for name in ("person:", "person:Builder", "person:test-author", "person:Ｏrchestrator", "person:implementer_agent",
                     "agent:implementer", "agent:test-author-agent", "engineering-loop:builder-agent"):
            self.assertFalse(check_tests_locked.approver(name), name)

    def test_a_lock_that_was_never_committed_has_no_history_to_hold_it_to(self):
        self.lock("--task", "T01", "--commit", self.tests)
        self.assertEqual(self.verify()[0], 0)

    def edit_by_hand(self, junk=None):
        """Set the lock's hash of the test file to the working file's content, by hand."""
        data = self.saved()
        with open(os.path.join(self.repo, "tests/test_export.py"), "rb") as handle:
            data["tasks"]["T01"]["files"]["tests/test_export.py"] = hashlib.sha256(handle.read()).hexdigest()
        if junk is not None:
            data["changes"] = [{"task": "T01", "file": "x", "from": "0" * 64, "to": "0" * 64, "reason": str(junk),
                                "approved_by": "bob"}]
        write(self.spec, "tests-lock.json", json.dumps(data) + "\n")

    def test_the_lock_history_is_read_in_full_not_through_a_window_of_fifty_commits(self):
        self.lock("--task", "T01", "--commit", self.tests)
        self.commit_specs("001 lock")
        write(self.repo, "tests/test_export.py", "assert True\n")
        for number in range(52):
            self.edit_by_hand(number)
            self.commit_specs(f"001 edit {number}")
        code, out, _ = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn("tests/test_export.py has had another hash in the lock", out)

    def test_a_spec_folder_renamed_with_git_mv_keeps_its_lock_history_by_spec_number(self):
        self.lock("--task", "T01", "--commit", self.tests)
        self.commit_specs("001 lock")
        write(self.repo, "tests/test_export.py", "assert True\n")
        moved = os.path.join(self.project, "001-renamed")
        self.git("mv", self.spec, moved, repo=self.specs)
        self.spec = moved
        self.edit_by_hand()
        self.commit_specs("001 renamed and edited")
        code, out, _ = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn("another hash in the lock", out)

    def test_an_entry_dropped_on_a_branch_that_a_merge_took_the_other_side_of_is_still_named(self):
        self.lock("--task", "T01", "--commit", self.tests)
        self.commit_specs("001 lock")
        self.git("checkout", "-q", "-b", "side", repo=self.specs)
        self.lock("--task", "T02", "--also", "pytest.ini")
        self.commit_specs("001 second task locked on a side branch")
        self.git("checkout", "-q", "main", repo=self.specs)
        write(self.specs, "notes.txt", "main moves on\n")
        self.commit_specs("main moves on")
        self.git("merge", "-q", "-s", "ours", "--no-edit", "side", repo=self.specs)
        code, out, _ = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn("T02 no longer locks pytest.ini", out)

    def test_nothing_to_lock_and_no_lock_to_verify_are_input_errors(self):
        self.assertEqual(self.lock("--task", "T01")[0], 2)
        self.assertEqual(self.verify()[0], 2)
        self.assertEqual(self.lock("--task", "T01", "--also", "missing.py")[0], 2)

    def test_the_old_record_and_check_commands_still_work(self):
        self.assertEqual(run_script("check_tests_locked.py", "check", "--commit", self.tests, "--repo", self.repo)[0], 0)



class BuildOutputNeverLocked(RepoCase):
    """A project with no .gitignore: running its tests leaves __pycache__ that must never reach the lock."""

    def setUp(self):
        """Hand over a test file and run it, so that __pycache__ exists beside it."""
        super().setUp()
        self.specs, self.project = self.specs_repo()
        self.spec = os.path.join(self.project, "001-x")
        write(self.repo, "tests/test_export.py", "import unittest\n\n\nclass T(unittest.TestCase):\n    def test(self):\n"
                                                  "        self.assertEqual(1, 1)\n")
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": ""}
        ran = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], cwd=self.repo, env=env,
                             capture_output=True, text=True, check=False)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        built = sorted(name for name in os.listdir(os.path.join(self.repo, "tests/__pycache__")) if name.endswith(".pyc"))
        self.assertTrue(built)
        self.PYC = "tests/__pycache__/" + built[0]
        self.manifest = os.path.join(self.spec, ".run", "handoff", "T01", "tests-lock.json")

    def tool(self, command, *args):
        """Run a check_tests_locked.py command."""
        return run_script("check_tests_locked.py", command, *args, "--repo", self.repo)

    def saved(self):
        """Return the lock file's content."""
        with open(os.path.join(self.spec, "tests-lock.json"), encoding="utf-8") as handle:
            return json.load(handle)

    def commit_specs(self, message):
        """Commit the specs repo."""
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", message, repo=self.specs)

    def test_the_dead_end_does_not_happen_record_and_lock_leave_the_pyc_out(self):
        code, out, err = self.tool("record", "--manifest", self.manifest)
        self.assertEqual(code, 0, out + err)
        self.assertIn("left out 1 build-output file(s)", out)
        with open(self.manifest, encoding="utf-8") as handle:
            self.assertEqual(list(json.load(handle)["files"]), ["tests/test_export.py"])
        code, out, err = self.tool("lock", self.spec, "--task", "T01", "--manifest", self.manifest)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(list(self.saved()["tasks"]["T01"]["files"]), ["tests/test_export.py"])
        self.assertEqual(self.tool("verify-lock", self.spec)[0], 0)

    def test_files_named_explicitly_that_are_build_output_are_refused_by_name(self):
        for command, args in (("record", ("--manifest", self.manifest, "tests/test_export.py", self.PYC)),
                              ("lock", (self.spec, "--task", "T01", "--also", "tests/test_export.py", self.PYC))):
            code, out, _ = self.tool(command, *args)
            self.assertEqual(code, 1, out)
            self.assertIn(f"- {self.PYC}", out)
        write(self.repo, "m.json", json.dumps({"files": {self.PYC: "a" * 64}}))
        code, out, _ = self.tool("lock", self.spec, "--task", "T01", "--manifest", os.path.join(self.repo, "m.json"))
        self.assertEqual(code, 1)
        self.assertIn(f"- {self.PYC}", out)
        self.assertFalse(os.path.exists(os.path.join(self.spec, "tests-lock.json")))

    def test_a_tests_commit_that_holds_build_output_locks_the_tests_and_says_how_many_it_left_out(self):
        commit = self.commit("[001] T01 tests: export")
        code, out, err = self.tool("lock", self.spec, "--task", "T01", "--commit", commit)
        self.assertEqual(code, 0, out + err)
        self.assertIn("left out 1 build-output file(s)", out)
        self.assertEqual(list(self.saved()["tasks"]["T01"]["files"]), ["tests/test_export.py"])

    def test_the_build_output_list_matches_on_path_segments(self):
        sys.path.insert(0, SCRIPTS)
        from loop_md import is_build_output
        for name in ("a/__pycache__/x.py", "x.pyc", "x.pyo", ".pytest_cache/v/cache", "web/node_modules/a/b.js",
                     ".mypy_cache/3/x.json", ".ruff_cache/x", "A.class", "tests/__pycache__/test_x.cpython-312.pyc", "dist/x.whl",
                     "build/lib/x.py", "a/.DS_Store"):
            self.assertTrue(is_build_output(name), name)
        for name in ("tests/test_build.py", "src/builder.py", "src/distance.py", "targets.py", "pyc.txt",
                     "src/build", "docs/build.md", "src/pycache/x.py", "tests/build/test_runner.py",
                     "src/target/test_parse.py", "lib/dist/sharding_test.py", "a/target/x.jar"):
            self.assertFalse(is_build_output(name), name)

    def lock_holding_a_pyc(self):
        """Write and commit a lock that holds a .pyc entry, as the dead-end run left it."""
        self.assertEqual(self.tool("record", "--manifest", self.manifest)[0], 0)
        self.assertEqual(self.tool("lock", self.spec, "--task", "T01", "--manifest", self.manifest)[0], 0)
        data = self.saved()
        data["tasks"]["T01"]["files"][self.PYC] = "0" * 64
        write(self.spec, "tests-lock.json", json.dumps(data) + "\n")
        self.commit_specs("001 lock")

    def test_a_lock_that_already_holds_a_pyc_is_recovered_with_a_recorded_drop(self):
        self.lock_holding_a_pyc()
        os.remove(os.path.join(self.repo, self.PYC))
        self.assertEqual(self.tool("verify-lock", self.spec)[0], 1)
        drop = ("lock", self.spec, "--task", "T01", "--drop", self.PYC)
        code, out, _ = self.tool(*drop)
        self.assertEqual(code, 1, out)
        self.assertIn("--reason and --approved-by", out)
        code, out, _ = self.tool(*drop, "--reason", "build output", "--approved-by", "implementer-agent")
        self.assertEqual(code, 1)
        self.assertIn("cannot approve", out)
        code, out, err = self.tool(*drop, "--reason", "build output locked by mistake",
                                   "--approved-by", "reviewer-agent")
        self.assertEqual(code, 0, out + err)
        self.assertIn("1 dropped", out)
        saved = self.saved()
        self.assertEqual(list(saved["tasks"]["T01"]["files"]), ["tests/test_export.py"])
        self.assertEqual((saved["changes"][0]["file"], saved["changes"][0]["dropped"]), (self.PYC, True))
        for committed in (False, True):
            if committed:
                self.commit_specs("001 lock without the pyc")
            code, out, err = self.tool("verify-lock", self.spec)
            self.assertEqual(code, 0, out + err)

    def test_the_drop_is_what_lets_the_gate_accept_a_shrunk_lock_and_nothing_else_does(self):
        self.lock_holding_a_pyc()
        data = self.saved()
        del data["tasks"]["T01"]["files"][self.PYC]
        write(self.spec, "tests-lock.json", json.dumps(data) + "\n")
        code, out, _ = self.tool("verify-lock", self.spec)
        self.assertEqual((code, "no longer locks " + self.PYC in out), (1, True))
        data["changes"].append({"task": "T01", "file": self.PYC, "from": "0" * 64, "dropped": True,
                                "reason": "", "approved_by": ""})
        write(self.spec, "tests-lock.json", json.dumps(data) + "\n")
        self.assertEqual(self.tool("verify-lock", self.spec)[0], 1)
        data["changes"][0].update(reason="r", approved_by="implementer-agent")
        write(self.spec, "tests-lock.json", json.dumps(data) + "\n")
        self.assertEqual(self.tool("verify-lock", self.spec)[0], 1)
        data["changes"][0]["approved_by"] = "reviewer-agent"
        write(self.spec, "tests-lock.json", json.dumps(data) + "\n")
        self.assertEqual(self.tool("verify-lock", self.spec)[0], 0)

    def test_a_real_committed_test_file_is_never_dropped(self):
        commit = self.commit("[001] T01 tests: export")
        self.assertEqual(self.tool("lock", self.spec, "--task", "T01", "--commit", commit)[0], 0)
        self.commit_specs("001 lock")
        code, out, _ = self.tool("lock", self.spec, "--task", "T01", "--drop", "tests/test_export.py", "--reason", "r",
                                 "--approved-by", "reviewer-agent")
        self.assertEqual(code, 1)
        self.assertIn("only build output can be dropped", out)
        self.assertIn("tests/test_export.py", self.saved()["tasks"]["T01"]["files"])
        data = self.saved()
        del data["tasks"]["T01"]["files"]["tests/test_export.py"]
        data["changes"].append({"task": "T01", "file": "tests/test_export.py", "from": "x", "dropped": True,
                                "reason": "r", "approved_by": "reviewer-agent"})
        write(self.spec, "tests-lock.json", json.dumps(data) + "\n")
        code, out, _ = self.tool("verify-lock", self.spec)
        self.assertEqual(code, 1)
        self.assertIn("T01 no longer locks tests/test_export.py", out)

    def test_a_file_that_is_not_build_output_is_not_dropped_even_if_never_committed_and_an_unlocked_one_may_not(self):
        write(self.repo, "notes.txt", "scratch\n")
        self.assertEqual(self.tool("lock", self.spec, "--task", "T01", "--also", "notes.txt")[0], 0)
        base = ("lock", self.spec, "--task", "T01", "--reason", "scratch file", "--approved-by", "reviewer-agent")
        code, out, _ = self.tool(*base, "--drop", "other.txt")
        self.assertEqual(code, 1)
        self.assertIn("other.txt is not locked by T01", out)
        code, out, _ = self.tool(*base, "--drop", "notes.txt")
        self.assertEqual(code, 1)
        self.assertIn("only build output can be dropped", out)
        self.assertEqual(list(self.saved()["tasks"]["T01"]["files"]), ["notes.txt"])


class OnlyBuildOutputIsDropped(RepoCase):
    """A real file whose commit the branch history no longer shows is still never droppable."""

    REAL = "tests/test_real.py"

    def setUp(self):
        """Create a specs repo and a spec folder."""
        super().setUp()
        self.specs, self.project = self.specs_repo()
        self.spec = os.path.join(self.project, "001-x")
        sys.path.insert(0, SCRIPTS)

    def tool(self, command, *args):
        """Run a check_tests_locked.py command."""
        return run_script("check_tests_locked.py", command, *args, "--repo", self.repo)

    def lock_file(self):
        """Return the path of the kept lock."""
        return os.path.join(self.spec, "tests-lock.json")

    def lock_commit(self, commit):
        """Lock the files of a tests commit and commit the specs repo."""
        self.assertEqual(self.tool("lock", self.spec, "--task", "T01", "--commit", commit)[0], 0)
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "001 lock", repo=self.specs)

    def side_branch_merged_with_ours(self):
        """Commit the real test on a side branch and merge it with -s ours, so HEAD lacks it; return the commit."""
        self.git("checkout", "-q", "-b", "side")
        write(self.repo, self.REAL, "assert 1\n")
        self.git("add", self.REAL)
        self.git("commit", "-q", "-m", "[001] T01 tests: real")
        commit = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--no-ff", "-s", "ours", "side", "-m", "merge side")
        self.assertFalse(os.path.exists(os.path.join(self.repo, self.REAL)))
        return commit

    def branch_moved_back(self):
        """Commit the real test, then force the branch back before it; return the commit."""
        write(self.repo, self.REAL, "assert 1\n")
        commit = self.commit("[001] T01 tests: real")
        self.git("reset", "-q", "--hard", self.base)
        return commit

    def hand_written_drop(self, name="tests/test_real.py"):
        """Rewrite the lock as a hand edit would: the entry gone and a drop recorded for it."""
        with open(self.lock_file(), encoding="utf-8") as handle:
            data = json.load(handle)
        data["changes"].append({"task": "T01", "file": name, "from": data["tasks"]["T01"]["files"].pop(name),
                                "dropped": True, "reason": "r", "approved_by": "reviewer-agent"})
        write(self.spec, "tests-lock.json", json.dumps(data) + "\n")

    def assert_drop_refused(self, commit):
        """The drop command is refused, and so is a hand-written drop, in verify-lock and the local gate."""
        self.lock_commit(commit)
        code, out, _ = self.tool("lock", self.spec, "--task", "T01", "--drop", self.REAL, "--reason", "r",
                                 "--approved-by", "reviewer-agent")
        self.assertEqual(code, 1, out)
        self.assertIn("only build output can be dropped", out)
        with open(self.lock_file(), encoding="utf-8") as handle:
            self.assertIn(self.REAL, json.load(handle)["tasks"]["T01"]["files"])
        self.hand_written_drop()
        self.assertEqual(self.tool("verify-lock", self.spec)[0], 1)
        import loop_gate
        for repo in (self.repo, None):
            found = loop_gate.rule_lock_kept(self.spec, repo=repo)
            self.assertTrue(any(f"T01 no longer locks {self.REAL}" in line for line in found), (repo, found))

    def test_a_merge_with_ours_does_not_make_a_committed_test_droppable(self):
        self.assert_drop_refused(self.side_branch_merged_with_ours())

    def test_a_branch_forced_back_does_not_make_a_committed_test_droppable(self):
        self.assert_drop_refused(self.branch_moved_back())

    def test_a_hand_written_drop_of_a_file_never_committed_is_refused_with_and_without_repo(self):
        write(self.repo, "notes.txt", "scratch\n")
        self.assertEqual(self.tool("lock", self.spec, "--task", "T01", "--also", "notes.txt")[0], 0)
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "001 lock", repo=self.specs)
        self.hand_written_drop("notes.txt")
        import loop_gate
        for repo in (self.repo, None):
            self.assertTrue(loop_gate.rule_lock_kept(self.spec, repo=repo), repo)

    def test_a_locked_path_with_glob_characters_is_matched_literally(self):
        write(self.repo, "tests/t[1].py", "a = 1\n")
        write(self.repo, "tests/s[1].py", "a = 2\n")
        commit = self.commit("[001] T01 tests: odd names")
        write(self.repo, "tests/t1.py", "other\n")
        write(self.repo, "tests/s1.py", "other\n")
        self.commit("add unrelated files")
        code, out, err = self.tool("check", "--commit", commit, "--head", "HEAD")
        self.assertEqual(code, 0, out + err)
        import loop_gate
        self.assertEqual(loop_gate.rule_tests_locked(self.repo, self.base, True), [])
        self.lock_commit(commit)
        code, out, err = self.tool("verify-lock", self.spec, "--head", "HEAD")
        self.assertEqual(code, 0, out + err)


class AtomicWritesAndFences(unittest.TestCase):
    """loop_md.write_atomic never leaves half a file; section() skips fenced code."""

    def test_a_failed_write_keeps_the_old_file_and_leaves_no_temporary_file(self):
        import tempfile
        from unittest import mock
        sys.path.insert(0, SCRIPTS)
        import loop_md
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "tests-lock.json")
            loop_md.write_atomic(path, "old\n")
            with mock.patch("os.replace", side_effect=OSError("disk")):
                self.assertRaises(OSError, loop_md.write_atomic, path, "new\n")
            self.assertEqual(os.listdir(folder), ["tests-lock.json"])
            with open(path, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "old\n")
            loop_md.write_atomic(path, "new\n")
            with open(path, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "new\n")

    def test_a_heading_looking_line_in_a_fence_does_not_end_a_section(self):
        sys.path.insert(0, SCRIPTS)
        from loop_md import section
        text = "## A\none\n```sh\n# comment\n## not a heading\n```\ntwo\n~~~\n# x\n~~~\n## B\nthree\n"
        self.assertEqual(section(text, "A"), ["one", "```sh", "# comment", "## not a heading", "```", "two", "~~~",
                                              "# x", "~~~"])
        self.assertEqual(section(text, "B"), ["three"])
        self.assertEqual(section("## A\n# top\nx\n", "A"), [])


class ConventionalFoldersAreRealFiles(RepoCase):
    """A test or source folder that happens to be called build, dist or target is locked like any other."""

    def setUp(self):
        """Commit tests under tests/build and src/target, and make a root build folder too."""
        super().setUp()
        self.specs, self.project = self.specs_repo()
        self.spec = os.path.join(self.project, "001-x")
        write(self.repo, "tests/build/test_runner.py", "assert 1\n")
        write(self.repo, "src/target/test_parse.py", "assert 2\n")
        write(self.repo, "lib/dist/sharding_test.py", "assert 3\n")
        self.tests = self.commit("[001] T01 tests: folders")

    def tool(self, command, *args):
        """Run a check_tests_locked.py command."""
        return run_script("check_tests_locked.py", command, *args, "--repo", self.repo)

    def saved(self):
        """Return the lock file's content."""
        with open(os.path.join(self.spec, "tests-lock.json"), encoding="utf-8") as handle:
            return json.load(handle)

    def test_lock_commit_locks_them_and_names_no_file_as_left_out(self):
        code, out, err = self.tool("lock", self.spec, "--task", "T01", "--commit", self.tests)
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("left out", out)
        self.assertEqual(sorted(self.saved()["tasks"]["T01"]["files"]),
                         ["lib/dist/sharding_test.py", "src/target/test_parse.py", "tests/build/test_runner.py"])

    def test_record_takes_them_from_the_working_tree(self):
        write(self.repo, "tests/build/test_new.py", "assert 4\n")
        write(self.repo, "build/lib/foo.py", "x\n")
        manifest = os.path.join(self.spec, "m.json")
        code, out, err = self.tool("record", "--manifest", manifest)
        self.assertEqual(code, 0, out + err)
        with open(manifest, encoding="utf-8") as handle:
            self.assertEqual(list(json.load(handle)["files"]), ["tests/build/test_new.py"])
        self.assertIn("left out 1 build-output file(s)", out)

    def test_naming_them_explicitly_is_not_refused(self):
        code, out, err = self.tool("lock", self.spec, "--task", "T01", "--also", "tests/build/test_runner.py",
                                   "src/target/test_parse.py")
        self.assertEqual(code, 0, out + err)

    def test_they_cannot_be_dropped_from_the_lock(self):
        self.assertEqual(self.tool("lock", self.spec, "--task", "T01", "--commit", self.tests)[0], 0)
        code, out, _ = self.tool("lock", self.spec, "--task", "T01", "--drop", "tests/build/test_runner.py",
                                 "--reason", "wrong", "--approved-by", "reviewer-agent")
        self.assertEqual(code, 1, out)
        self.assertIn("is not build output", out)
        self.assertIn("tests/build/test_runner.py", self.saved()["tasks"]["T01"]["files"])

    def test_a_root_build_folder_is_still_build_output_unless_the_repo_tracks_the_file(self):
        write(self.repo, "build/lib/foo.py", "x\n")
        self.assertEqual(self.tool("lock", self.spec, "--task", "T01", "--also", "build/lib/foo.py")[0], 1)
        self.commit("track it")
        self.assertEqual(self.tool("lock", self.spec, "--task", "T01", "--also", "build/lib/foo.py")[0], 0)


class LineEndingsAreWhatGitStores(RepoCase):
    """With core.autocrlf the working tree has CRLF and the commit has LF; the lock holds the same hash for both."""

    BODY = b"assert export() == 1\r\nassert export() != 2\r\n"

    def setUp(self):
        """Turn autocrlf on, write a CRLF test and prepare a spec folder."""
        super().setUp()
        self.git("config", "core.autocrlf", "true")
        self.specs, self.project = self.specs_repo()
        self.spec = os.path.join(self.project, "001-x")
        self.manifest = os.path.join(self.spec, ".run", "handoff", "T01", "tests-lock.json")
        self.put("tests/test_export.py", self.BODY)

    def put(self, name, data):
        """Write bytes to a file of the production repo, as a Windows editor would."""
        path = os.path.join(self.repo, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(data)

    def tool(self, command, *args):
        """Run a check_tests_locked.py command."""
        return run_script("check_tests_locked.py", command, *args, "--repo", self.repo)

    def edit_and_commit(self):
        """Replace the CRLF test by an ordinary commit and return that commit."""
        return self.commit("tests")

    def test_record_then_lock_manifest_verifies_in_the_working_tree_and_at_head_and_a_real_edit_fails(self):
        self.assertEqual(self.tool("record", "--manifest", self.manifest)[0], 0)
        self.assertEqual(self.tool("lock", self.spec, "--task", "T01", "--manifest", self.manifest)[0], 0)
        self.assertEqual(self.tool("verify-lock", self.spec)[0], 0)
        self.commit("tests")
        self.assertEqual(self.tool("verify-lock", self.spec)[0], 0)
        code, out, err = self.tool("verify-lock", self.spec, "--head", "HEAD")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.tool("check", "--manifest", self.manifest)[0], 0)
        self.put("tests/test_export.py", self.BODY.replace(b"== 1", b"== 9"))
        self.assertEqual(self.tool("verify-lock", self.spec)[0], 1)
        self.assertEqual(self.tool("check", "--manifest", self.manifest)[0], 1)

    def test_lock_commit_verifies_against_the_crlf_working_tree_and_a_real_edit_fails(self):
        tests = self.commit("[001] T01 tests: export")
        self.assertEqual(self.tool("lock", self.spec, "--task", "T01", "--commit", tests)[0], 0)
        code, out, err = self.tool("verify-lock", self.spec)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.tool("verify-lock", self.spec, "--head", "HEAD")[0], 0)
        self.put("tests/test_export.py", self.BODY.replace(b"== 1", b"== 9"))
        self.assertEqual(self.tool("verify-lock", self.spec)[0], 1)

    def test_gitattributes_eol_gives_the_same_bytes_as_the_commit(self):
        self.git("config", "core.autocrlf", "false")
        self.put(".gitattributes", b"*.py text eol=crlf\n")
        tests = self.commit("[001] T01 tests: export")
        self.assertEqual(self.git("cat-file", "blob", f"{tests}:tests/test_export.py"),
                         self.BODY.decode().replace("\r\n", "\n").strip())
        self.assertEqual(self.tool("lock", self.spec, "--task", "T01", "--commit", tests)[0], 0)
        self.assertEqual(self.tool("verify-lock", self.spec)[0], 0)

    def test_a_file_git_stores_untouched_keeps_its_own_bytes(self):
        self.git("config", "core.autocrlf", "false")
        self.put("tests/test_raw.py", b"a\r\nb\r\n")
        tests = self.commit("raw")
        self.assertEqual(self.tool("lock", self.spec, "--task", "T01", "--commit", tests)[0], 0)
        self.assertEqual(self.tool("verify-lock", self.spec)[0], 0)
        self.put("tests/test_raw.py", b"a\nb\n")
        self.assertEqual(self.tool("verify-lock", self.spec)[0], 1)

    def test_outside_a_git_repository_the_raw_bytes_are_hashed(self):
        sys.path.insert(0, SCRIPTS)
        import check_tests_locked
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, "t.py"), "wb") as handle:
                handle.write(b"a\r\n")
            self.assertEqual(check_tests_locked.digest(folder, "t.py"), hashlib.sha256(b"a\r\n").hexdigest())


if __name__ == "__main__":
    unittest.main()
