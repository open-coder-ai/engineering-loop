"""Tests for B1 (owner decision 2026-12-03): an item whose tests lock records only changes a reviewing agent approved,
each explained by its change chain, is delivered without a park, and each change is listed where the person who
merges reads (status.json, the finish output, project-verify.md); every other lock problem still parks. Run against
the real deliver(), gate and tests lock script."""
import json
import os
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, write
from test_project_deliver_locks import TEST, LockedItem

sys.path.insert(0, SCRIPTS)
import check_tests_locked  # noqa: E402
import project_run  # noqa: E402
import project_trust  # noqa: E402
import project_verify  # noqa: E402
import project_verify_packages  # noqa: E402

REASON = "the test asserted only the prefix; the plan asks for the full message"


class ReviewAtMerge(LockedItem):
    """deliver() with a change to the item's own locked test that a reviewing agent approved."""

    def held(self):
        """Return the hash the item's lock holds for the test now."""
        return check_tests_locked.locked_files(check_tests_locked.load_lock(self.spec))[TEST]

    def hand_lock(self, changes, held=None):
        """Write the item lock by hand: the test held at held (its current content), with these change entries."""
        with open(self.lock_path(), encoding="utf-8") as handle:
            data = json.load(handle)
        data["tasks"]["T01"]["files"][TEST] = held or check_tests_locked.digest(self.repo, TEST)
        data["changes"] = changes
        write(self.spec, "tests-lock.json", json.dumps(data, indent=2, sort_keys=True) + "\n")
        self.commit_specs()
        self.verify_again()

    def change(self, old, new, approver="reviewer-agent", reason=REASON):
        """Return one change entry as 'lock' writes it."""
        return {"task": "T01", "file": TEST, "from": old, "to": new, "reason": reason, "approved_by": approver}

    def test_an_agent_approved_change_from_the_first_hash_is_delivered_and_listed(self):
        self.session_ended()
        first = self.held()
        self.loosen()
        self.lock("T01", "--reason", REASON, "--approved-by", "reviewer-agent")
        self.verify_again()
        self.assertIsNone(self.deliver())
        self.assertEqual(self.project_head(), self.tip)
        listed = self.status["items"]["W001"]["test_changes"]
        self.assertEqual(listed, [{"file": TEST, "reason": REASON, "approved_by": "reviewer-agent", "from": first,
                                   "to": self.held()}])

    def test_a_changed_tool_config_is_delivered_and_listed_as_a_fact(self):
        self.session_ended()
        write(self.repo, ".flake8", "[flake8]\nmax-line-length = 400\n")
        self.commit(f"[{self.number}] T01: loosen the lint")
        self.verify_again()
        self.assertIsNone(self.deliver())
        self.assertEqual(self.project_head(), self.tip)
        self.assertEqual(self.status["items"]["W001"]["tool_configs"][0]["file"], ".flake8")

    def test_an_item_that_changes_no_tool_config_records_none(self):
        self.session_ended()
        self.verify_again()
        self.assertIsNone(self.deliver())
        self.assertNotIn("tool_configs", self.status["items"]["W001"])

    def test_an_added_package_is_delivered_and_listed_as_a_fact(self):
        self.session_ended()
        write(self.repo, "requirements.txt", "requests\n")
        self.commit(f"[{self.number}] T01: add a package")
        self.verify_again()
        self.assertIsNone(self.deliver())
        self.assertEqual(self.project_head(), self.tip)
        self.assertEqual(self.status["items"]["W001"]["packages"], [{"file": "requirements.txt", "what": "requests"}])

    def test_an_item_that_adds_no_package_records_none(self):
        self.session_ended()
        self.verify_again()
        self.assertIsNone(self.deliver())
        self.assertNotIn("packages", self.status["items"]["W001"])

    def test_a_failed_package_read_is_listed_as_not_read_and_delivery_completes(self):
        self.session_ended()
        self.verify_again()
        with mock.patch.object(project_verify_packages.check_dependencies, "check_manifests", side_effect=OSError("boom")):
            self.assertIsNone(self.deliver())
        self.assertEqual(self.status["items"]["W001"]["packages"], [{"file": "added packages", "what": "not read: boom"}])

    def test_a_system_exit_from_the_fact_call_is_a_not_read_row_and_delivery_completes(self):
        self.session_ended()
        self.verify_again()
        with mock.patch.object(project_verify_packages.check_sizing, "changed_files", side_effect=SystemExit(2)):
            self.assertIsNone(self.deliver())
        self.assertEqual(self.status["items"]["W001"]["packages"], [{"file": "added packages", "what": "not read: stopped (exit 2)"}])

    def test_a_manifest_the_fact_cannot_read_is_a_not_read_row(self):
        self.session_ended()
        write(self.repo, "requirements.txt", "requests\n")
        self.commit(f"[{self.number}] T01: add a package")
        self.verify_again()
        failed = ([], [("requirements.txt", "boom")], [], [])
        with mock.patch.object(project_verify_packages.check_dependencies, "check_manifests", return_value=failed):
            self.assertIsNone(self.deliver())
        self.assertEqual(self.status["items"]["W001"]["packages"],
                         [{"file": "added packages", "what": "not read: requirements.txt: boom"}])

    def test_a_manifest_type_that_is_not_read_gives_a_row(self):
        self.session_ended()
        write(self.repo, "Gemfile", "gem 'rails'\n")
        self.commit(f"[{self.number}] T01: add a gem")
        self.verify_again()
        self.assertIsNone(self.deliver())
        rows = self.status["items"]["W001"]["packages"]
        self.assertEqual([row["file"] for row in rows], ["added packages"])
        self.assertIn("Gemfile", rows[0]["what"])

    def test_an_invalid_utf8_requirements_file_gives_a_not_read_row(self):
        self.session_ended()
        with open(os.path.join(self.repo, "requirements.txt"), "wb") as handle:
            handle.write(b"requests\n\xff\xfe\n")
        self.commit(f"[{self.number}] T01: add a package")
        self.verify_again()
        self.assertIsNone(self.deliver())
        rows = self.status["items"]["W001"]["packages"]
        self.assertTrue(all(row["what"].startswith("not read: ") for row in rows) and rows, rows)

    def test_two_agent_approved_changes_in_a_chain_are_delivered_and_both_listed(self):
        self.session_ended()
        first = self.held()
        self.loosen()
        self.lock("T01", "--reason", "first fix", "--approved-by", "verifier-agent")
        write(self.repo, TEST, "assert True  # second\n")
        self.commit(f"[{self.number}] T01 tests: second")
        self.lock("T01", "--reason", "second fix", "--approved-by", "security-reviewer-agent")
        self.verify_again()
        self.assertIsNone(self.deliver())
        listed = self.status["items"]["W001"]["test_changes"]
        self.assertEqual([(one["from"] == first, one["approved_by"]) for one in listed],
                         [(True, "verifier-agent"), (False, "security-reviewer-agent")])
        self.assertEqual(listed[1]["to"], self.held())

    def test_a_change_with_no_driver_record_of_the_first_hash_parks(self):
        self.loosen()  # no session ended: the driver never recorded the test's first hash
        self.lock("T01", "--reason", REASON, "--approved-by", "reviewer-agent")
        self.verify_again()
        self.parked("records 1 change(s) to a locked test", "approved by reviewer-agent", "a person must look")
        self.assertNotIn("test_changes", self.status["items"]["W001"])

    def test_a_dropped_test_parks_whoever_approved_it(self):
        self.session_ended()
        first = self.held()
        drop = {"task": "T01", "file": TEST, "from": first, "dropped": True, "reason": "build output",
                "approved_by": "reviewer-agent"}
        with open(self.lock_path(), encoding="utf-8") as handle:
            data = json.load(handle)
        data["tasks"]["T01"]["files"].pop(TEST)
        data["changes"] = [drop]
        write(self.spec, "tests-lock.json", json.dumps(data, indent=2, sort_keys=True) + "\n")
        self.commit_specs()
        self.verify_again()
        self.parked("records 1 change(s) to a locked test", "no longer in the lock")

    def test_a_change_with_no_approver_or_a_code_writer_as_approver_parks(self):
        self.session_ended()
        first = self.held()
        self.loosen()
        self.hand_lock([self.change(first, check_tests_locked.digest(self.repo, TEST), "")])
        self.parked("records 1 change(s) to a locked test", "approved by nobody")
        first = {TEST: "a" * 64}
        lock = {"tasks": {"T01": {"files": {TEST: "b" * 64}}}, "changes": [self.change("a" * 64, "b" * 64, "")]}
        for approver in ("", "implementer-agent", "person:owner", "builder"):
            lock["changes"][0]["approved_by"] = approver
            self.assertIsNone(project_trust.reviewed_at_merge(first, lock), approver)
            self.assertIn("records 1 change(s)", project_trust.lock_park(first, lock, None, "d" * 64))
        lock["changes"][0]["approved_by"] = "reviewer-agent"
        self.assertIsNotNone(project_trust.reviewed_at_merge(first, lock))
        lock["changes"][0]["reason"] = "  "
        self.assertIsNone(project_trust.reviewed_at_merge(first, lock))

    def test_a_person_approved_change_beside_an_agent_approved_one_parks(self):
        self.session_ended()
        first = self.held()
        self.loosen()
        middle = check_tests_locked.digest(self.repo, TEST)
        write(self.repo, TEST, "assert True  # again\n")
        self.commit(f"[{self.number}] T01 tests: again")
        last = check_tests_locked.digest(self.repo, TEST)
        self.hand_lock([self.change(first, middle), self.change(middle, last, "person:owner")])
        self.parked("records 2 change(s) to a locked test", "approved by person:owner, reviewer-agent")

    def test_a_chain_that_does_not_start_at_the_driver_first_hash_parks_as_moved(self):
        self.session_ended()
        self.loosen()
        self.hand_lock([self.change("e" * 64, check_tests_locked.digest(self.repo, TEST))])
        self.parked("records 1 change(s)", "not the first one the driver recorded (tests/test_export.py)")

    def test_a_committed_first_content_the_chain_does_not_explain_parks_as_rewritten(self):
        first = {TEST: "a" * 64}
        lock = {"tasks": {"T01": {"files": {TEST: "b" * 64}}}, "changes": [self.change("a" * 64, "b" * 64)]}
        self.assertIsNone(project_trust.lock_park(first, lock, None, "d" * 64, rewritten={TEST: "a" * 64}))
        found = project_trust.lock_park(first, lock, None, "d" * 64, rewritten={TEST: "c" * 64})
        self.assertIn("records 1 change(s)", found)
        self.assertIn("not the file as the item first committed it (tests/test_export.py)", found)
        found = project_trust.lock_park(first, lock, None, "d" * 64, rewritten=[TEST])  # no hash: not explained
        self.assertIn("not the file as the item first committed it", found)

    def test_a_recorded_file_gone_from_the_lock_or_an_unlocked_test_still_parks(self):
        first = {TEST: "a" * 64, "tests/test_gone.py": "f" * 64}
        lock = {"tasks": {"T01": {"files": {TEST: "b" * 64}}}, "changes": [self.change("a" * 64, "b" * 64)]}
        self.assertIn("no longer in the lock (tests/test_gone.py)", project_trust.lock_park(first, lock, None, "d"))
        first.pop("tests/test_gone.py")
        self.assertIn("no tests lock holds (tests/test_new.py)",
                      project_trust.lock_park(first, lock, None, "d", unlocked=["tests/test_new.py"]))

    def test_a_committed_lock_that_does_not_parse_parks(self):
        self.session_ended()
        write(self.spec, "tests-lock.json", "{not json\n")
        self.commit_specs()
        self.verify_again()
        self.parked("its committed tests lock is not a lock 'lock' writes")


class Record(unittest.TestCase):
    """project-verify.md lists each agent-approved test change status.json records; the check holds it to them."""

    STATUS = {"items": {"W001": {"state": "merged", "test_changes": [
        {"file": TEST, "reason": "a | b <b>bold</b>", "approved_by": "reviewer-agent", "from": "a" * 64,
         "to": "b" * 64}]}, "W002": {"state": "merged"}}}

    def test_the_driver_section_is_written_and_passes_the_check(self):
        text = "\n".join(project_verify.test_change_lines(self.STATUS))
        self.assertIn(f"## {project_verify.TEST_CHANGES}", text)
        self.assertIn("a" * 64, text)
        self.assertEqual(project_verify.hidden_text.hiding(text), [])
        self.assertEqual(project_verify.test_change_problems(text, self.STATUS), [])

    def test_a_record_that_leaves_out_or_alters_a_change_is_refused(self):
        text = "\n".join(project_verify.test_change_lines(self.STATUS))
        for bad in ("", text.replace("b" * 64, "c" * 64), text + "\n| W009 | x | y | reviewer-agent | a | b |"):
            self.assertEqual(len(project_verify.test_change_problems(bad, self.STATUS)), 1, bad)

    def test_no_change_means_no_section_and_no_finding(self):
        status = {"items": {"W001": {"state": "merged"}}}
        self.assertEqual(project_verify.test_change_lines(status), [])
        self.assertEqual(project_verify.test_change_problems("# record\n", status), [])


class ToolConfigRecord(unittest.TestCase):
    """project-verify.md lists each tool config change status.json records; the check holds it to them."""

    STATUS = {"items": {"W001": {"state": "merged", "tool_configs": [{"file": ".flake8", "what": "a | <b>"}]},
                        "W002": {"state": "merged"}}}

    def test_the_driver_section_is_written_and_passes_the_check(self):
        text = "\n".join(project_verify.tool_config_lines(self.STATUS))
        self.assertIn(f"## {project_verify.TOOL_CONFIGS}", text)
        self.assertEqual(project_verify.hidden_text.hiding(text), [])
        self.assertEqual(project_verify.tool_config_problems(text, self.STATUS), [])

    def test_a_record_that_leaves_out_or_alters_a_row_is_refused(self):
        text = "\n".join(project_verify.tool_config_lines(self.STATUS))
        for bad in ("", text.replace(".flake8", ".other"), text + "\n| W009 | x | y |"):
            self.assertEqual(len(project_verify.tool_config_problems(bad, self.STATUS)), 1, bad)

    def test_no_change_means_no_section_and_no_finding(self):
        status = {"items": {"W001": {"state": "merged"}}}
        self.assertEqual(project_verify.tool_config_lines(status), [])
        self.assertEqual(project_verify.tool_config_problems("# record\n", status), [])


PYPROJECT = ('[project]\nname = "{name}"\n[tool.hatch.build.sources]\nsrc = "x"\n'
             '[tool.setuptools.dynamic]\ndependencies = {{file = ["{file}"]}}\n')


class UnreadParts(RepoCase):
    """A note row appears only for an unread part the item's range added or changed."""

    def second(self, name="a", file="r.txt", old=None):
        """Commit a base pyproject, then one that differs by name or file; return packages_added over the two."""
        write(self.repo, "pyproject.toml", old or PYPROJECT.format(name="a", file="r.txt"))
        before = self.commit("base")
        write(self.repo, "pyproject.toml", PYPROJECT.format(name=name, file=file))
        return project_verify.packages_added(self.repo, before, self.commit("change"))

    def test_a_rename_that_leaves_the_unread_sections_alone_gives_no_row(self):
        self.assertEqual(self.second(name="b"), [])

    def test_a_change_to_an_unread_section_gives_its_row(self):
        rows = self.second(file="other.txt")
        self.assertEqual(len(rows), 1, rows)
        self.assertIn("tool.setuptools.dynamic", rows[0]["what"])
        self.assertTrue(rows[0]["what"].startswith("not read: pyproject.toml: "))

    def test_a_new_manifest_of_an_unread_type_gives_its_row(self):
        write(self.repo, "Gemfile", "gem 'rails'\n")
        rows = project_verify.packages_added(self.repo, self.base, self.commit("gem"))
        self.assertIn("Gemfile", rows[0]["what"])

    def between(self, path, old, new):
        """Commit old then new at path; return packages_added over the two."""
        write(self.repo, path, old)
        self.git("add", "-A")
        before = self.commit("base") if self.git("status", "--porcelain") else self.git("rev-parse", "HEAD")
        write(self.repo, path, new)
        return project_verify.packages_added(self.repo, before, self.commit("change"))

    def test_the_reason_a_stop_printed_is_the_row(self):
        rows = project_verify.packages_added(self.repo, "deadbeef", "HEAD")
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["what"].startswith("not read: "), rows)
        self.assertNotIn("not read: 2", rows[0]["what"])

    def test_the_stop_reason_is_one_short_line(self):
        def printing(*_):
            print("first\nerror: the last line " + "x" * 300, file=sys.stderr)
            sys.exit(2)
        for effect, want in ((printing, "the last line "), (SystemExit(2), "stopped (exit 2)"),
                             (OSError("a\n  b\n" + "y" * 300), "a b yyy")):
            with mock.patch.object(project_verify_packages.check_sizing, "changed_files", side_effect=effect):
                what = project_verify.packages_added(self.repo, self.base, "HEAD")[0]["what"]
            self.assertTrue(what.startswith("not read: " + want), what)
            self.assertLessEqual(len(what), len("not read: ") + 200)
            self.assertNotIn("\n", what)

    def test_a_dotted_name_that_reaches_two_sections_is_listed(self):
        text = '[tool.a.b.dependencies]\nx = 1\n[tool."a.b".dependencies]\ny = NUM\n'
        rows = self.between("pyproject.toml", text.replace("NUM", "1"), text.replace("NUM", "2"))
        self.assertEqual(len(rows), 1, rows)

    def test_an_unread_section_the_walk_cannot_reach_is_listed(self):
        text = '[project]\nname = "{}"\n[[tool.foo]]\ndependencies = ["x"]\n'
        self.assertEqual(len(self.between("pyproject.toml", text.format("a"), text.format("b"))), 1)

    def test_an_unread_section_the_range_deleted_is_listed(self):
        rows = self.second(old=PYPROJECT.format(name="a", file="r.txt") + '[tool.hatch.metadata.dependencies]\nx = 1\n')
        self.assertEqual(len(rows), 1, rows)
        self.assertIn("tool.hatch.metadata.dependencies", rows[0]["what"])

    def test_a_pdm_dev_dependency_group_is_read_and_not_called_unread(self):
        rows = self.second(old=PYPROJECT.format(name="a", file="r.txt") + '[tool.pdm.dev-dependencies]\ntest = ["x"]\n')
        self.assertEqual(rows, [])

    def test_a_part_the_walk_cannot_compare_is_listed(self):
        with mock.patch.object(project_verify_packages, "walk", side_effect=ValueError("x")):
            rows = self.second(name="b")
        self.assertEqual(len(rows), 2, rows)

    def test_two_requirement_lines_that_differ_after_character_80_are_told_apart(self):
        url = "--index-url https://pypi.example.com/" + "a" * 60 + "/simple\n"
        rows = self.between("requirements.txt", url, url.replace("a/simple", "aa/simple"))
        self.assertEqual(len(rows), 1, rows)
        wheel = "https://example.com/" + "p" * 60 + "/foo-1.0-py3-none-any.whl\n"
        rows = self.between("requirements.txt", wheel, wheel.replace("foo-1.0", "foo-2.0"))
        self.assertEqual(len(rows), 1, rows)

    def test_a_lockfile_change_gives_no_row(self):
        self.assertEqual(self.between("package-lock.json", "{}\n", '{"a": 1}\n'), [])
        self.assertEqual(self.between("Cargo.lock", "a\n", "b\n"), [])
        self.assertEqual(self.between("go.sum", "a\n", "b\n"), [])

    def test_a_go_mod_edit_beside_an_unchanged_replace_gives_no_row_and_a_changed_replace_does(self):
        text = "module m\ngo 1.21\nrequire x v{}\nreplace x => ./{}\n"
        self.assertEqual(self.between("go.mod", text.format("1.0.0", "a"), text.format("1.1.0", "a")), [])
        rows = self.between("go.mod", text.format("1.1.0", "a"), text.format("1.1.0", "b"))
        self.assertEqual(len(rows), 1, rows)

    def test_a_real_rename_with_the_same_unread_parts_gives_no_row(self):
        write(self.repo, "reqs/a.txt", "-r base.txt\nrequests\n")
        write(self.repo, "Cargo.toml", '[package]\nname = "a"\n[patch.crates-io]\nfoo = { path = "x" }\n')
        before = self.commit("base")
        self.git("mv", "reqs/a.txt", "reqs/b.txt")
        os.makedirs(os.path.join(self.repo, "sub"))
        self.git("mv", "Cargo.toml", "sub/Cargo.toml")
        self.assertEqual(project_verify.packages_added(self.repo, before, self.commit("rename")), [])

    def test_a_row_for_a_manifest_that_was_read_does_not_say_not_read(self):
        rows = self.between("requirements.txt", "requests\n", "requests\nfoo @ git+https://h/foo#egg=foo\n")
        what = [row["what"] for row in rows if row["file"] == "added packages"]
        self.assertTrue(what and all(not value.startswith("not read:") for value in what), rows)
        self.assertTrue(any(value.startswith("source noted: ") for value in what), what)

    def test_a_cargo_rename_leaves_the_patch_section_unlisted_and_a_changed_one_listed(self):
        text = '[package]\nname = "{}"\n[patch.crates-io]\nfoo = {{ path = "{}" }}\n'
        self.assertEqual(self.between("Cargo.toml", text.format("a", "x"), text.format("b", "x")), [])
        rows = self.between("Cargo.toml", text.format("b", "x"), text.format("b", "y"))
        self.assertEqual(len(rows), 1, rows)

    def test_a_requirements_bump_beside_an_unchanged_index_url_is_unlisted_and_a_changed_url_is_listed(self):
        text = "requests=={}\n--index-url https://{}/simple\n"
        self.assertEqual(self.between("requirements.txt", text.format(1, "a"), text.format(2, "a")), [])
        rows = self.between("requirements.txt", text.format(2, "a"), text.format(2, "b"))
        self.assertEqual(len(rows), 2, rows)  # the line that went and the line that came


class PackageRecord(unittest.TestCase):
    """project-verify.md lists each added package status.json records; the check holds it to them."""

    STATUS = {"items": {"W001": {"state": "merged", "packages": [{"file": "package.json", "what": "left|pad"}]},
                        "W002": {"state": "merged"}}}

    def test_the_driver_section_is_written_and_passes_the_check(self):
        text = "\n".join(project_verify.package_lines(self.STATUS))
        self.assertIn(f"## {project_verify.PACKAGES}", text)
        self.assertEqual(project_verify.package_problems(text, self.STATUS), [])

    def test_a_record_that_leaves_out_or_alters_a_row_is_refused(self):
        text = "\n".join(project_verify.package_lines(self.STATUS))
        for bad in ("", text.replace("package.json", "other.json"), text + "\n| W009 | x | y |"):
            self.assertEqual(len(project_verify.package_problems(bad, self.STATUS)), 1, bad)

    def test_no_package_means_a_section_that_says_what_is_not_listed_and_no_finding(self):
        status = {"items": {"W001": {"state": "merged"}}}
        text = "\n".join(project_verify.package_lines(status))
        for words in ("version, hash or feature", "lockfile", "branch, tag or commit", "another path on the same host",
                      "only package.json's move into dependencies", "new registry or index", "more are not shown"):
            self.assertIn(words, text)
        self.assertEqual(project_verify.package_problems(text, status), [])
        self.assertEqual(project_verify.package_problems("# record\n", status), [])


if __name__ == "__main__":
    unittest.main()
