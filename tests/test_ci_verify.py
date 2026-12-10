"""Tests for verify_record.py ci: the judgement a CI job makes from a specs checkout and a production clone."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time

from helpers import RepoCase, SYMLINKS, bad_locks, run_script, seal, write
from test_verify_record import R1, R2, SPEC, TABLE

KEY = "github.com/acme/app"
LIMIT = 140
PREFIXES = {0: "engineering-loop: verified", 1: "engineering-loop: not verified:",
            2: "engineering-loop: could not judge:"}
LINE_STARTS = ("verified: ", "tests locked: ", "loop files: ", "secret files: ", "engineering-loop: ")
NOTE = "lock history: not available in this checkout"
SAME_NOTE = (
    "engineering-loop: note: default branch comparison: not compared (the checkout is the default branch; "
    "set SPECS_REF to compare a specs PR)")


def lock_json(files):
    """Return the text of a tests lock that holds the given {file: sha256}."""
    return json.dumps({"changes": [], "tasks": {"T01": {"files": files}}}, indent=2, sort_keys=True) + "\n"


class CiVerify(RepoCase):
    """verify_record.py ci with a production repo (self.repo) and a specs repo, each a real git repository."""

    def setUp(self):
        """Create both repos with a spec and a test file, but no lock and no verification record yet."""
        super().setUp()
        self.specs, self.project = self.specs_repo()
        self.name = f"{os.path.basename(self.project)}/001-export"
        self.spec = os.path.join(self.project, "001-export")
        write(self.project, ".production-key", KEY + "\n")
        write(self.spec, "spec.md", SPEC)
        write(self.repo, "tests/test_export.py", "assert export() == 1\n")
        self.commit("tests")
        self.save("spec")
        self.env = {"HOME": os.path.join(self.repo, "no-home"),
                    "ENGINEERING_LOOP_HOME": os.path.join(self.repo, "none")}

    def save(self, message):
        """Commit everything in the specs repo."""
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", message, repo=self.specs)

    def record(self, rows=(R1, R2)):
        """Write verify.md for the production repo's current commit and the spec folder as it is now."""
        code, out, err = run_script("verify_record.py", "stamp", self.spec, "--repo", self.repo)
        self.assertEqual(code, 0, err)
        write(self.spec, "verify.md", "# Verify 001: Export\n\n" + out.strip() + "\n" + TABLE + "\n".join(rows) + "\n")
        seal(self.spec)

    def lock(self, *files, task="T01"):
        """Lock test files of the production repo in the spec folder, with the real script."""
        code, out, err = run_script("check_tests_locked.py", "lock", self.spec, "--task", task, "--also", *files,
                                    "--repo", self.repo)
        self.assertEqual(code, 0, out + err)

    def finished(self, lock=True, rows=(R1, R2)):
        """Finish a run: lock the tests, record a verification for the current commit, commit it in the specs repo."""
        if lock:
            self.lock("tests/test_export.py")
        self.record(rows)
        self.save("verified")

    def ci(self, *extra, head=None, specs=None, folder=True):
        """Run ci, check what every outcome must hold, and return (exit code, stdout lines)."""
        head = head or self.git("rev-parse", "HEAD")
        args = ["--specs", specs or self.specs, "--production", self.repo, "--head", head]
        args += ["--spec-folder", self.name] if folder else []
        code, out, err = run_script("verify_record.py", "ci", *args, *extra, env=self.env)
        lines = out.splitlines()
        self.assertTrue(lines, err)
        last = lines[-1]
        self.assertLessEqual(len(last), LIMIT, last)
        self.assertTrue(last.startswith(PREFIXES[code]), (code, last))
        for path in (self.repo, self.specs, os.path.dirname(self.repo) + os.sep):
            self.assertNotIn(path, out)
        for line in lines:
            self.assertTrue(line.startswith(LINE_STARTS), line)
        self.assertEqual(out, "".join(f"{line}\n" for line in lines))
        self.assertFalse(re.search(r"[\x00-\x08\x0b-\x1f\x7f`]", out), out)
        return code, lines

    def refused(self, says, *extra, **options):
        """Assert ci refuses with exit 1 and a finding that says this."""
        code, lines = self.ci(*extra, **options)
        self.assertEqual(code, 1, lines)
        self.assertTrue(any(says in line for line in lines[:-1]), (says, lines))
        return lines

    def snapshot(self):
        """Return every file of both repos (git folders aside) with its bytes, and both repos' git status."""
        found = []
        for path in (self.repo, self.specs):
            found.append(self.git("status", "--porcelain", repo=path))
            for root, folders, files in os.walk(path):
                folders[:] = [name for name in folders if name != ".git"]
                for name in sorted(files):
                    with open(os.path.join(root, name), "rb") as handle:
                        found.append((os.path.relpath(os.path.join(root, name), path), handle.read()))
        return found

    def test_a_verified_run_passes_and_writes_nothing(self):
        self.finished()
        before = self.snapshot()
        self.assertEqual(self.ci(), (0, ["engineering-loop: verified"]))
        self.assertEqual(self.ci("--merge"), (0, [SAME_NOTE, "engineering-loop: verified (default branch comparison: "
                                                  "not compared)"]))
        self.assertEqual(self.snapshot(), before)

    def test_a_range_that_adds_a_secret_named_file_is_refused_and_a_public_key_passes(self):
        self.git("checkout", "-q", "-b", "loop/001-export")
        write(self.repo, "id_rsa.pub", "ssh-rsa AAAA\n")
        self.commit("public key")
        self.finished()
        self.assertEqual(self.ci()[0], 0)
        write(self.repo, ".env", "TOKEN=1\n")
        self.commit("env")
        self.finished()
        self.refused("secret files: .env")

    def test_a_run_without_a_tests_lock_passes_when_the_record_says_none(self):
        self.finished(lock=False)
        self.assertEqual(self.ci()[0], 0)

    def test_rule_1_a_missing_or_malformed_verify_md_is_refused(self):
        self.refused("has no verify.md")
        self.finished(rows=(R1,))
        self.refused("verified: verify.md: R2 has no row")
        self.record((R1, R2.replace("| pass |", "| PASSED |")))
        self.save("bad result")
        self.refused("must be exactly pass, fail or cannot tell")

    def test_rule_1_a_test_file_the_record_names_must_exist_at_the_head_commit_not_the_checkout(self):
        self.record((R1, R2.replace("tests/test_export.py, empty", "tests/later.py, empty")))
        self.save("names a later file")
        self.refused("names no file the production repo has at this commit")

    def test_rule_2_a_newer_commit_on_the_branch_means_not_verified(self):
        self.finished()
        write(self.repo, "src/export.py", "x = 1\n")
        newer = self.commit("a fix after verification")
        self.refused("but the branch is now at", head=newer)
        self.assertEqual(self.ci(head=self.base)[0], 1)

    def test_rule_2_the_head_need_not_be_checked_out(self):
        write(self.repo, "src/export.py", "x = 1\n")
        newer = self.commit("work")
        self.finished()
        self.git("checkout", "-q", "--detach", self.base)
        self.assertEqual(self.ci(head=newer)[0], 0)

    def test_rule_3_an_edited_spec_is_refused(self):
        self.finished()
        write(self.spec, "spec.md", SPEC.replace("returns a CSV", "returns a TSV"))
        self.save("spec edited")
        self.refused("spec.md has changed since it was verified")

    def test_rule_3_a_tests_lock_that_is_not_the_recorded_one_is_refused(self):
        self.finished(lock=False)
        write(self.spec, "tests-lock.json", lock_json({"tests/test_export.py": "0" * 64}))
        self.save("lock added")
        self.refused("tests-lock.json is not the one that was verified")

    def test_rule_3_a_recorded_lock_whose_file_is_gone_is_refused(self):
        self.finished()
        os.remove(os.path.join(self.spec, "tests-lock.json"))
        self.save("lock removed")
        self.refused("tests-lock.json is not the one that was verified")

    def test_rule_4_a_fail_row_is_refused_with_or_without_merge(self):
        self.finished(rows=(R1.replace("| pass | |", "| fail | returns JSON |"), R2))
        self.refused("R1 is 'fail'")
        self.refused("R1 is 'fail'", "--merge")

    def test_rule_4_cannot_tell_passes_without_merge_and_is_refused_with_it(self):
        self.finished(rows=(R1, R2.replace("| pass | |", "| cannot tell | prod only |")))
        self.assertEqual(self.ci()[0], 0)
        self.refused("R2 is 'cannot tell'", "--merge")

    def test_rule_5_a_locked_test_changed_in_a_later_commit_is_refused_though_the_record_is_re_stamped(self):
        self.finished()
        write(self.repo, "tests/test_export.py", "assert True\n")
        newer = self.commit("weaken the test")
        self.record()
        self.save("re-stamped for the new commit")
        self.refused("tests locked: tests/test_export.py differs from the tests lock", head=newer)

    def test_rule_6_a_lock_that_lost_an_entry_in_the_specs_history_is_refused(self):
        write(self.repo, "tests/test_other.py", "assert other() == 2\n")
        self.commit("more tests")
        self.lock("tests/test_export.py", task="T01")
        self.lock("tests/test_other.py", task="T02")
        self.record()
        self.save("two tasks locked")
        path = os.path.join(self.spec, "tests-lock.json")
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        del data["tasks"]["T02"]
        write(self.spec, "tests-lock.json", json.dumps(data, indent=2, sort_keys=True) + "\n")
        self.record()
        self.save("T02 dropped, record re-stamped")
        self.refused("tests locked: T02 no longer locks tests/test_other.py")

    def test_rule_6_without_history_it_says_so_and_does_not_fail(self):
        self.finished()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        clone = os.path.join(folder.name, "clone")
        self.git("clone", "-q", "--depth", "1", f"file://{self.specs}", clone, repo=self.specs)
        code, lines = self.ci(specs=clone)
        self.assertEqual(code, 0)
        self.assertEqual(lines[-1], f"engineering-loop: verified ({NOTE})")
        self.assertIn(f"engineering-loop: note: {NOTE}", lines)
        self.assertEqual(self.ci()[1], ["engineering-loop: verified"])

    def test_the_secret_check_in_a_shallow_production_clone_passes_or_could_not_judge_without_a_crash(self):
        self.git("checkout", "-q", "-b", "loop/001-export")
        self.finished()
        head = self.git("rev-parse", "HEAD")
        outcomes = {}
        for name in ("with the default branch", "without it"):
            folder = tempfile.TemporaryDirectory()
            self.addCleanup(folder.cleanup)
            clone = os.path.join(folder.name, "clone")
            if name == "without it":
                self.git("init", "-q", clone)
                self.git("fetch", "-q", "--depth", "1", f"file://{self.repo}", head, repo=clone)
                self.git("checkout", "-q", "--detach", "FETCH_HEAD", repo=clone)
            else:
                self.git("clone", "-q", "--depth", "1", f"file://{self.repo}", clone)
            code, out, err = run_script("verify_record.py", "ci", "--specs", self.specs, "--production", clone,
                                        "--head", head, "--spec-folder", self.name, env=self.env)
            self.assertNotIn("Traceback", err, name)
            outcomes[name] = (code, out.splitlines()[-1])
        self.assertEqual(outcomes["with the default branch"], (0, "engineering-loop: verified"))
        code, last = outcomes["without it"]
        self.assertEqual(code, 2)
        self.assertTrue(last.startswith("engineering-loop: could not judge: the secret-name check cannot run"), last)
        self.assertLessEqual(len(last), LIMIT)

    def test_rule_7_a_loop_file_in_the_production_tree_at_the_head_is_refused(self):
        write(self.repo, ".engineering-loop.md", "settings\n")
        write(self.repo, "specs/001-export/spec.md", "copy\n")
        self.commit("loop files")
        self.finished()
        lines = self.refused("loop files: ")
        self.assertTrue(any(".engineering-loop.md" in line and "specs/001-export/spec.md" in line for line in lines))

    def test_the_spec_folder_is_found_from_the_branch_and_the_production_key(self):
        self.finished()
        by_key = ("--branch", "loop/001-export", "--production-key", KEY)
        self.assertEqual(self.ci(*by_key, folder=False)[0], 0)
        self.assertEqual(self.ci("--branch", "loop/001-export", "--production-key", KEY.upper(), folder=False)[0], 0)

    def test_a_branch_and_key_that_find_nothing_or_two_projects_could_not_be_judged(self):
        self.finished()
        for extra in (("--branch", "loop/001-export", "--production-key", "github.com/acme/other"),
                      ("--branch", "loop/002-export", "--production-key", KEY),
                      ("--branch", "main", "--production-key", KEY),
                      ("--branch", "loop/001-export"),
                      ("--spec-folder", self.name, "--branch", "loop/001-export", "--production-key", KEY)):
            self.assertEqual(self.ci(*extra, folder=False)[0], 2, extra)
        write(self.specs, "second/.production-key", KEY + "\n")
        self.save("a second project claims the key")
        code, lines = self.ci("--branch", "loop/001-export", "--production-key", KEY, folder=False)
        self.assertEqual((code, lines), (2, [
            "engineering-loop: could not judge: 2 project folders hold the production key, not one"]))

    def test_a_spec_folder_that_is_missing_or_outside_the_checkout_could_not_be_judged(self):
        self.finished()
        for folder in ("nothing/001-export", "..", ".", "", os.path.dirname(self.specs), f"{self.name}/../.."):
            code, out, _ = run_script("verify_record.py", "ci", "--specs", self.specs, "--production", self.repo,
                                      "--head", self.git("rev-parse", "HEAD"), "--spec-folder", folder, env=self.env)
            self.assertEqual(code, 2, folder)
            self.assertTrue(out.splitlines()[-1].startswith(PREFIXES[2]))

    def test_an_unknown_or_malformed_head_could_not_be_judged(self):
        self.finished()
        for head in ("0" * 40, "abc1234", "HEAD", "main", "g" * 40):
            self.assertEqual(self.ci(head=head)[0], 2, head)

    def test_missing_checkouts_and_arguments_could_not_be_judged_with_a_summary_line(self):
        self.finished()
        head = self.git("rev-parse", "HEAD")
        missing = os.path.join(self.repo, "missing")
        for args in (("--specs", missing, "--production", self.repo), ("--specs", self.specs, "--production", missing)):
            code, out, _ = run_script("verify_record.py", "ci", *args, "--head", head, "--spec-folder", self.name,
                                      env=self.env)
            self.assertEqual(code, 2)
            self.assertEqual(out, "engineering-loop: could not judge: a checkout was not found\n")
        code, out, _ = run_script("verify_record.py", "ci", "--specs", self.specs, env=self.env)
        self.assertEqual((code, out), (2, "engineering-loop: could not judge: the arguments were not understood\n"))

    def test_a_malformed_tests_lock_could_not_be_judged(self):
        write(self.spec, "tests-lock.json", "not json\n")
        self.record()
        self.save("broken lock")
        code, lines = self.ci()
        self.assertEqual((code, lines), (2, [
            "engineering-loop: could not judge: tests-lock.json is not a valid tests lock"]))

    def test_a_long_finding_is_cut_so_the_summary_stays_within_the_limit(self):
        self.finished()
        self.record((R1, R2.replace("| pass |", "| " + "very long " * 40 + " |")))
        self.save("long cell")
        lines = self.refused("must be exactly pass, fail or cannot tell")
        self.assertLessEqual(len(lines[-1]), LIMIT)
        self.assertTrue(lines[-1].endswith("..."))

    def test_hostile_text_in_a_requirement_cell_does_not_reach_the_output_as_anything_but_one_plain_line(self):
        hostile = "pass\x1b[31m `rm -rf x` $(id)\x07\u202e::error::boom"
        self.finished(rows=(R1, R2.replace("| pass |", f"| {hostile} |")))
        lines = self.refused("must be exactly pass, fail or cannot tell")
        self.assertTrue(lines[-1].startswith(PREFIXES[1]))
        self.assertIn("$(id)", "\n".join(lines))

    def test_hostile_text_in_a_locked_file_name_does_not_break_the_last_line(self):
        digest = hashlib.sha256(b"assert export() == 1\n").hexdigest()
        name = "tests/`x`::error::boom::set-output name=a::b"
        write(self.spec, "tests-lock.json", lock_json({"tests/test_export.py": digest, name: "0" * 64}))
        self.record()
        self.save("hostile lock")
        lines = self.refused("tests locked: ")
        self.assertTrue(lines[-1].startswith(PREFIXES[1]))
        self.assertTrue(any("::error::boom" in line and line.startswith("tests locked: ") for line in lines))
        broken = f"{name[:8]}\n{name[8:]}"
        write(self.spec, "tests-lock.json", lock_json({"tests/test_export.py": digest, broken: "0" * 64}))
        self.record()
        self.save("hostile lock with a line break in a name")
        self.assertEqual(self.ci()[0], 2)

    def test_the_summary_prefix_and_length_hold_in_all_three_outcomes(self):
        self.finished()
        outcomes = {self.ci()[0], self.ci(head="0" * 40)[0]}
        write(self.spec, "spec.md", SPEC + "\n")
        self.save("spec edited")
        outcomes.add(self.ci()[0])
        self.assertEqual(outcomes, {0, 1, 2})

    @SYMLINKS
    def test_F5_a_symlink_among_the_files_read_or_an_oversize_one_could_not_be_judged_and_nothing_is_read(self):
        self.finished()
        for name in ("spec.md", "verify.md", "tests-lock.json"):
            path = os.path.join(self.spec, name)
            os.rename(path, path + ".saved")
            os.symlink("/dev/zero", path)
            code, lines = self.ci()
            self.assertEqual((code, lines), (2, [f"engineering-loop: could not judge: {name} is a symbolic link"]))
            os.remove(path)
            os.rename(path + ".saved", path)
        write(self.spec, "spec.md", "x" * (2 * 1024 * 1024 + 1))
        self.assertEqual(self.ci(), (2, ["engineering-loop: could not judge: spec.md is over 2 MB"]))
        write(self.spec, "spec.md", SPEC)
        os.remove(os.path.join(self.project, ".production-key"))
        os.symlink("/dev/zero", os.path.join(self.project, ".production-key"))
        code, lines = self.ci("--branch", "loop/001-export", "--production-key", KEY, folder=False)
        self.assertEqual((code, lines), (2, ["engineering-loop: could not judge: .production-key is a symbolic link"]))

    def test_F6_a_file_name_that_is_not_utf8_in_the_production_commit_is_still_judged(self):
        self.finished()
        blob = self.git("hash-object", "-w", "--stdin", input_text="x = 1\n")
        subprocess.run(["git", "-C", self.repo, "update-index", "--add", "-z", "--index-info"], check=True,
                       input=b"100644 " + blob.encode() + b"\tsrc\xff\xfe.py\0")
        self.git("commit", "-q", "-m", "a name that is not utf-8")
        self.record()
        self.save("verified again")
        code, lines = self.ci()
        self.assertEqual((code, lines[-1]), (0, "engineering-loop: verified"), lines)

    def test_a_record_of_18000_rows_is_refused_as_not_judgeable_in_seconds_not_minutes(self):
        spec = SPEC + "".join(f"| R{n} | When {n}, the system does {n} | unit |\n" for n in range(3, 18001))
        write(self.spec, "spec.md", spec)
        self.record()
        extra = [f"| R{n} | When {n}, the system does {n} | tests/test_export.py, n{n} | 1 passed | e | pass | |"
                 for n in range(3, 18001)]
        with open(os.path.join(self.spec, "verify.md"), "a", encoding="utf-8") as handle:
            handle.write("\n".join(extra) + "\n")
        self.assertGreater(os.path.getsize(os.path.join(self.spec, "verify.md")), 1_000_000)
        self.save("a huge record")
        started = time.monotonic()
        code, lines = self.ci()
        self.assertLess(time.monotonic() - started, 20)
        self.assertEqual((code, lines), (2, ["engineering-loop: could not judge: more than 500 requirement rows"]))

    def test_a_locked_test_changed_in_the_lock_history_is_all_pass_failure_but_verified_may_stand(self):
        self.lock("tests/test_export.py")
        self.save("lock")
        write(self.repo, "tests/test_export.py", "assert True\n")
        newer = self.commit("weaken the test")
        path = os.path.join(self.spec, "tests-lock.json")
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        first = data["tasks"]["T01"]["files"]["tests/test_export.py"]
        data["tasks"]["T01"]["files"]["tests/test_export.py"] = hashlib.sha256(b"assert True\n").hexdigest()
        data["changes"].append({"task": "T01", "file": "tests/test_export.py", "reason": "r", "approved_by": "person:alice",
                                "from": first, "to": data["tasks"]["T01"]["files"]["tests/test_export.py"]})
        write(self.spec, "tests-lock.json", json.dumps(data, indent=2, sort_keys=True) + "\n")
        self.record()
        self.save("edited lock with a hand-written change")
        self.assertEqual(self.ci(head=newer), (0, ["engineering-loop: verified (locked test changed, see record)"]))
        lines = self.refused("a locked test changed after it was locked; a person must look", "--merge", head=newer)
        self.assertEqual(len(lines), 3)  # the finding, the default-branch note and the summary

    def test_a_lock_whose_first_change_starts_from_a_hash_never_held_is_refused_everywhere(self):
        self.lock("tests/test_export.py")
        self.save("lock")
        path = os.path.join(self.spec, "tests-lock.json")
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        now = hashlib.sha256(b"assert True\n").hexdigest()
        data["tasks"]["T01"]["files"]["tests/test_export.py"] = now
        data["changes"].append({"task": "T01", "file": "tests/test_export.py", "reason": "r", "approved_by": "person:alice",
                                "from": "0" * 64, "to": now})
        write(self.spec, "tests-lock.json", json.dumps(data, indent=2, sort_keys=True) + "\n")
        self.record()
        self.save("a change from a hash the file never had")
        for extra in ((), ("--merge",)):
            self.refused("starts from a hash the lock never held first", *extra)

    def test_a_current_lock_outside_the_strict_schema_is_could_not_judge_never_success(self):
        self.finished()
        sha = hashlib.sha256(b"assert export() == 1\n").hexdigest()
        for name in ("tasks as pairs", "files as pairs", "duplicate file", "number hash", "path parent",
                     "unknown top-level key", "path backslash"):
            write(self.spec, "tests-lock.json", bad_locks("tests/test_export.py", sha)[name])
            self.record()
            self.save(name)
            for extra in ((), ("--merge",)):
                self.assertEqual(self.ci(*extra), (2, ["engineering-loop: could not judge: tests-lock.json is not a valid tests lock"]),
                                 name)

    def test_a_historical_lock_outside_the_schema_is_all_pass_failure_and_noted_on_verified(self):
        sha = hashlib.sha256(b"assert export() == 1\n").hexdigest()
        write(self.spec, "tests-lock.json", bad_locks("tests/test_export.py", sha)["tasks as pairs"])
        self.save("lock as pairs")
        write(self.repo, "tests/test_export.py", "assert True\n")
        newer = self.commit("weaken the test")
        weak = hashlib.sha256(b"assert True\n").hexdigest()
        write(self.spec, "tests-lock.json", lock_json({"tests/test_export.py": weak}))
        self.record()
        self.save("the lock again, in the right form, with the weakened test")
        note = "this spec's lock history holds a version that cannot be read"
        self.assertEqual(self.ci(head=newer), (0, [f"engineering-loop: verified ({note})"]))
        self.refused(note, "--merge", head=newer)

    def topic(self):
        """Leave the default branch (main) as it is and continue on a topic branch in the specs repo."""
        self.git("checkout", "-q", "-b", "topic", repo=self.specs)

    def test_s_b13_a_changed_lock_under_merge_is_refused_naming_the_file_and_not_without_merge(self):
        write(self.repo, "tests/test_other.py", "assert other() == 2\n")
        self.commit("more tests")
        self.finished()
        self.topic()
        self.lock("tests/test_other.py", task="T02")
        self.record()
        self.save("a second task locked")
        lines = self.refused("tests locked: tests-lock.json content differs from the specs default branch (main)",
                             "--merge")
        self.assertTrue(any("verified: verify.md stamp line differs" in line for line in lines), lines)
        self.assertEqual(self.ci()[0], 0)

    def test_s_b13_identical_content_under_merge_exits_zero(self):
        self.finished()
        self.topic()
        self.assertEqual(self.ci("--merge"), (0, [SAME_NOTE, "engineering-loop: verified (default branch comparison: "
                                                  "not compared)"]))
        self.save_topic_commit()
        self.assertEqual(self.ci("--merge"), (0, ["engineering-loop: verified"]))

    def save_topic_commit(self):
        """Make topic differ from main in an unrelated file, so the checkout is not the default branch."""
        write(self.specs, "NOTES.md", "topic\n")
        self.save("unrelated change")

    def test_s_b13_a_spec_the_default_branch_lacks_is_not_compared_and_not_refused(self):
        self.finished()
        self.topic()
        shutil.copytree(self.spec, os.path.join(self.project, "002-new"))
        self.save("a new spec")
        self.name = f"{os.path.basename(self.project)}/002-new"
        code, lines = self.ci("--merge")
        self.assertEqual(code, 0, lines)
        self.assertIn("engineering-loop: note: default branch comparison: not compared (002-new has no entry on the "
                      "default branch)", lines)

    def test_s_b13_a_moved_spec_with_a_changed_lock_is_not_refused_but_the_note_names_the_move(self):
        write(self.repo, "tests/test_other.py", "assert other() == 2\n")
        self.commit("more tests")
        self.finished()
        self.topic()
        self.git("mv", self.spec, os.path.join(self.project, "002-moved"), repo=self.specs)
        self.spec = os.path.join(self.project, "002-moved")
        self.name = f"{os.path.basename(self.project)}/002-moved"
        self.lock("tests/test_other.py", task="T02")
        self.record()
        self.save("moved and relocked")
        code, lines = self.ci("--merge")
        self.assertEqual(code, 0, lines)
        self.assertIn("engineering-loop: note: default branch comparison: not compared (002-moved has no entry on the "
                      "default branch, and 001-export exist there but not here; a move cannot be told from a new "
                      "spec)", lines)

    def test_s_b13_a_file_the_default_branch_lacks_is_named_not_skipped_silently(self):
        self.finished(lock=False)
        self.topic()
        self.save_topic_commit()
        self.git("rm", "-q", os.path.join(self.spec, "verify.md"), repo=self.specs)
        self.git("commit", "-q", "-m", "default branch without a record", repo=self.specs)
        self.git("checkout", "-q", "main", repo=self.specs)
        self.git("reset", "-q", "--hard", "topic", repo=self.specs)
        self.git("checkout", "-q", "topic", repo=self.specs)
        self.record()
        self.save("record on topic")
        code, lines = self.ci("--merge")
        self.assertEqual(code, 0, lines)
        self.assertIn("engineering-loop: note: default branch comparison: verify.md not compared (the default branch "
                      "has no verify.md for this spec)", lines)

    def test_s_b13_a_shallow_checkout_without_the_default_branch_says_unmeasured(self):
        self.finished()
        self.topic()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        clone = os.path.join(folder.name, "clone")
        self.git("clone", "-q", "--depth", "1", "--branch", "topic", f"file://{self.specs}", clone, repo=self.specs)
        code, lines = self.ci("--merge", specs=clone)
        self.assertEqual(code, 0, lines)
        self.assertTrue(any("default branch comparison: unmeasured (shallow checkout" in line for line in lines), lines)
        self.assertFalse(any("not compared" in line for line in lines), lines)

    @SYMLINKS
    def test_a_locked_test_replaced_by_a_symlink_with_the_same_text_is_a_failure_at_the_commit(self):
        self.finished()
        os.remove(os.path.join(self.repo, "tests/test_export.py"))
        os.symlink("assert export() == 1\n", os.path.join(self.repo, "tests/test_export.py"))
        newer = self.commit("symlink")
        self.record()
        self.save("verified again")
        self.refused("tests/test_export.py is no longer a regular file at commit", head=newer)


if __name__ == "__main__":
    import unittest

    unittest.main()
