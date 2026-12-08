"""Tests for verify_statement.py: verify.md written as an unsigned in-toto Statement that decides nothing."""
import contextlib
import hashlib
import io
import json
import os
import re
import sys
import tempfile

from helpers import SCRIPTS, SYMLINKS, RepoCase, run_script, write

sys.path.insert(0, SCRIPTS)
import verify_record  # noqa: E402
import verify_statement  # noqa: E402

TARGET = "verify.statement.json"
TYPE_URI = re.compile(r"[a-z][a-z0-9+.-]*://[a-z0-9.-]+(?::[0-9]+)?(?:/\S*)?")
LOWER_HEX = re.compile(r"[0-9a-f]+")
PREDICATE_KEYS = {"unsigned", "notice", "record", "stamp", "recordCheck", "counts", "requirements", "producer"}
TABLE = ("\n## Every requirement\n"
         "| ID | Wording (from the spec) | Tests that prove it (file, name) | Ran and passed | Code (file, lines) "
         "| Result | Reason |\n| --- | --- | --- | --- | --- | --- | --- |\n")
RESULTS = {"pass": ("1 passed", ""), "fail": ("0 passed, 1 failed", "the export drops the header"),
           "cannot tell": ("not run", "needs a browser")}


def spec_text(count):
    """Return a spec with requirements R1..R<count>."""
    rows = "".join(f"| R{n} | When the user asks for report {n}, the system returns it | unit |\n"
                   for n in range(1, count + 1))
    return "# Spec: Export\n\n## Requirements\n| ID | Requirement | How it is tested |\n| --- | --- | --- |\n" + rows


def record_text(header, results):
    """Return a verify.md with the header line and one row per result, R1 first."""
    rows = []
    for n, result in enumerate(results, 1):
        ran, reason = RESULTS.get(result, ("1 passed", ""))
        rows.append(f"| R{n} | report {n} | tests/test_export.py, report {n} | {ran} | export.py | {result} "
                    f"| {reason} |")
    return "# Verify: Export\n\n" + header + "\n" + TABLE + "\n".join(rows) + "\n"


def problems_with(document):
    """Return what is wrong with a parsed Statement by in-toto Statement v1 and this predicate; nothing when valid."""
    found = []
    if not isinstance(document, dict):
        return ["not an object"]
    if document.get("_type") != "https://in-toto.io/Statement/v1":
        found.append("_type")
    subject = document.get("subject")
    if not isinstance(subject, list) or not subject:
        found.append("subject is not a non-empty list")
    for entry in subject if isinstance(subject, list) else []:
        digest = entry.get("digest") if isinstance(entry, dict) else None
        if not isinstance(digest, dict) or not digest:
            found.append("a subject has no digest object")
            continue
        for value in digest.values():
            if not isinstance(value, str) or not LOWER_HEX.fullmatch(value):
                found.append(f"digest value {value!r} is not lowercase hex")
    if not isinstance(document.get("predicateType"), str) or not TYPE_URI.fullmatch(document["predicateType"]):
        found.append("predicateType is not a TypeURI with a lowercase scheme and host")
    predicate = document.get("predicate")
    if not isinstance(predicate, dict):
        return found + ["predicate is not an object"]
    if set(predicate) != PREDICATE_KEYS:
        found.append(f"predicate keys {sorted(predicate)}")
    if predicate.get("unsigned") is not True:
        found.append("unsigned is not True")
    if predicate.get("notice") != verify_statement.NOTICE:
        found.append("notice differs from the constant")
    if predicate.get("recordCheck") != "ok":
        found.append("recordCheck")
    return found


def digests(value):
    """Yield every digest object anywhere in a parsed document."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "digest":
                yield item
            yield from digests(item)
    elif isinstance(value, list):
        for item in value:
            yield from digests(item)


class VerifyStatement(RepoCase):
    """verify_statement.py against a spec folder in a specs repo and a production repo."""

    def setUp(self):
        """Put a spec in a specs repo and a test file in the production repo."""
        super().setUp()
        _, self.project = self.specs_repo()
        self.spec = os.path.join(self.project, "001-export")
        write(self.spec, "spec.md", spec_text(2))
        write(self.repo, "tests/test_export.py", "assert export() == 1\n")
        self.commit("tests")

    def stamp(self, spec=None):
        """Return the header line for the current candidate."""
        return verify_record.stamp_line(spec or self.spec, self.repo)

    def record(self, results=("pass", "pass"), header=None, spec=None):
        """Write verify.md with the given header (default: a fresh stamp) and one row per result."""
        spec = spec or self.spec
        write(spec, "verify.md", record_text(header or self.stamp(spec), results))

    def run_it(self, command="write", spec=None, cwd=None, env=None):
        """Run the script and return (exit code, stdout, stderr)."""
        return run_script("verify_statement.py", command, spec or self.spec, "--repo", self.repo, cwd=cwd, env=env)

    def written(self, spec=None):
        """Return the Statement file's bytes, or None when there is none."""
        path = os.path.join(spec or self.spec, TARGET)
        if not os.path.lexists(path):
            return None
        with open(path, "rb") as handle:
            return handle.read()

    def crlf(self, name, spec=None):
        """Rewrite a spec folder file with CRLF line endings, as a checkout with core.autocrlf writes it."""
        path = os.path.join(spec or self.spec, name)
        with open(path, "rb") as handle:
            raw = handle.read()
        with open(path, "wb") as handle:
            handle.write(raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))

    def test_a_record_that_stands_is_written_as_a_valid_unsigned_statement(self):
        self.record()
        code, out, err = self.run_it()
        self.assertEqual(code, 0, out + err)
        self.assertIn("unsigned", out)
        document = json.loads(self.written())
        self.assertEqual(problems_with(document), [])
        self.assertEqual(document["predicateType"], verify_statement.PREDICATE_TYPE)
        self.assertEqual(document["predicate"]["counts"], {"requirements": 2, "pass": 2, "fail": 0, "cannotTell": 0})
        self.assertEqual(document["predicate"]["requirements"][0],
                         {"id": "R1", "result": "pass", "tests": "tests/test_export.py, report 1"})
        self.assertEqual(document["predicate"]["stamp"]["testsLockText"], "none")
        self.assertEqual(document["predicate"]["stamp"]["hashed"], "text, LF line endings")
        self.assertEqual(document["predicate"]["producer"]["script"], "verify_statement.py")
        with open(verify_statement.PLUGIN_JSON, encoding="utf-8") as handle:
            self.assertEqual(document["predicate"]["producer"]["pluginVersion"], json.load(handle)["version"])

    def test_the_subject_is_the_commit_and_no_digest_claims_a_sha256(self):
        self.record()
        self.assertEqual(self.run_it()[0], 0)
        document = json.loads(self.written())
        self.assertEqual(document["subject"], [{"name": "_", "digest": {"gitCommit": self.git("rev-parse", "HEAD")}}])
        found = list(digests(document))
        self.assertEqual(len(found), 1)
        self.assertTrue(all("sha256" not in digest for digest in found))

    def test_on_crlf_files_the_stamp_keeps_its_text_hash_and_the_record_hash_names_the_bytes(self):
        self.crlf("spec.md")
        self.record()
        self.crlf("verify.md")
        self.assertEqual(self.run_it()[0], 0)
        predicate = json.loads(self.written())["predicate"]
        stamped = re.search(r"Spec: sha256 ([0-9a-f]{64})", self.stamp()).group(1)
        with open(os.path.join(self.spec, "spec.md"), "rb") as handle:
            spec_bytes = hashlib.sha256(handle.read()).hexdigest()
        with open(os.path.join(self.spec, "verify.md"), "rb") as handle:
            raw = handle.read()
        self.assertIn(b"\r\n", raw)
        self.assertEqual(predicate["stamp"]["specText"], stamped)
        self.assertNotEqual(predicate["stamp"]["specText"], spec_bytes)
        self.assertEqual(predicate["record"]["sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(predicate["counts"]["requirements"], 2)

    def test_the_same_inputs_give_the_same_bytes_from_any_folder_and_time_zone(self):
        write(self.spec, "tests-lock.json", "{}\n")
        self.record()
        self.assertEqual(self.run_it()[0], 0)
        first = self.written()
        self.assertEqual(self.run_it()[0], 0)
        self.assertEqual(self.written(), first)
        with tempfile.TemporaryDirectory() as elsewhere:
            code, _, err = self.run_it(cwd=elsewhere, env={"TZ": "Pacific/Kiritimati"})
        self.assertEqual(code, 0, err)
        self.assertEqual(self.written(), first)
        code, out, _ = self.run_it("show")
        self.assertEqual((code, out.encode("utf-8")), (0, first))
        self.assertTrue(first.endswith(b"}\n") and b"\r" not in first)
        self.assertEqual(json.loads(first)["predicate"]["stamp"]["testsLockText"], verify_record.lock_hash(self.spec))

    def test_show_prints_the_statement_and_writes_nothing(self):
        self.record()
        code, out, err = self.run_it("show")
        self.assertEqual(code, 0, err)
        self.assertEqual(problems_with(json.loads(out)), [])
        self.assertIsNone(self.written())

    def assert_refused(self, code_wanted, says, command="write"):
        """Assert the run exits with the code, names the problem and leaves no Statement."""
        code, out, err = self.run_it(command)
        self.assertEqual(code, code_wanted, out + err)
        self.assertIn(says, out + err)
        self.assertIsNone(self.written())

    def test_a_stale_commit_a_changed_spec_or_lock_or_a_malformed_record_exits_1_and_writes_nothing(self):
        self.record()
        write(self.repo, "later.txt", "later\n")
        self.commit("later")
        self.assert_refused(1, "Verify again with a fresh verifier agent")
        self.record()
        write(self.spec, "spec.md", spec_text(2).replace("report 2", "report two"))
        self.assert_refused(1, "spec.md has changed since it was verified")
        self.record()
        write(self.spec, "tests-lock.json", "{}\n")
        self.assert_refused(1, "tests-lock.json is not the one that was verified")
        self.record()
        write(self.spec, "verify.md", record_text(self.stamp(), ("pass",)))
        self.assert_refused(1, "verify.md: R2 has no row.")
        self.assert_refused(1, "verify.md: R2 has no row.", "show")
        write(self.spec, "verify.md", record_text("- Commit verified: abc", ("pass", "pass")))
        self.assert_refused(1, "full 40-character commit hash")

    def test_an_unreadable_repo_exits_2_and_writes_nothing(self):
        self.record()
        with tempfile.TemporaryDirectory() as empty:
            code, out, err = run_script("verify_statement.py", "write", self.spec, "--repo", empty)
        self.assertEqual(code, 2, out + err)
        self.assertIn("error:", err)
        self.assertIsNone(self.written())

    @SYMLINKS
    def test_a_symbolic_link_at_the_target_or_an_input_is_refused(self):
        self.record()
        outside = os.path.join(self.repo, "outside.json")
        write(self.repo, "outside.json", "kept\n")
        os.symlink(outside, os.path.join(self.spec, TARGET))
        code, out, err = self.run_it()
        self.assertEqual(code, 2, out + err)
        self.assertIn("symbolic link", err)
        with open(outside, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "kept\n")
        self.assertTrue(os.path.islink(os.path.join(self.spec, TARGET)))
        os.remove(os.path.join(self.spec, TARGET))
        os.rename(os.path.join(self.spec, "verify.md"), os.path.join(self.repo, "verify.md"))
        os.symlink(os.path.join(self.repo, "verify.md"), os.path.join(self.spec, "verify.md"))
        self.assert_refused(2, "symbolic link")

    def test_a_directory_at_the_target_is_refused(self):
        self.record()
        os.makedirs(os.path.join(self.spec, TARGET))
        code, out, err = self.run_it()
        self.assertEqual(code, 2, out + err)
        self.assertIn("not a regular file", err)

    def test_a_fail_and_a_cannot_tell_are_written_as_they_stand(self):
        write(self.spec, "spec.md", spec_text(3))
        self.record(("pass", "fail", "cannot tell"))
        code, out, err = self.run_it()
        self.assertEqual(code, 0, out + err)
        predicate = json.loads(self.written())["predicate"]
        self.assertEqual(predicate["counts"], {"requirements": 3, "pass": 1, "fail": 1, "cannotTell": 1})
        self.assertEqual([row["result"] for row in predicate["requirements"]], ["pass", "fail", "cannot tell"])
        self.assertEqual(predicate["recordCheck"], "ok")

    def test_removing_or_editing_the_statement_changes_no_verdict(self):
        write(self.spec, "spec.md", spec_text(3))
        self.record(("pass", "pass", "cannot tell"))

        def verdicts():
            return [run_script("verify_record.py", "check", self.spec, "--repo", self.repo, *extra)
                    for extra in ((), ("--merge",), ("--pr",))]

        before = verdicts()
        self.assertEqual([found[0] for found in before], [0, 1, 0])
        self.assertEqual(self.run_it()[0], 0)
        self.assertEqual(verdicts(), before)
        document = json.loads(self.written())
        document["predicate"]["requirements"][2]["result"] = "pass"
        document["predicate"]["counts"] = {"requirements": 3, "pass": 3, "fail": 0, "cannotTell": 0}
        write(self.spec, TARGET, json.dumps(document))
        self.assertEqual(verdicts(), before)
        write(self.spec, TARGET, "not json")
        self.assertEqual(verdicts(), before)
        os.remove(os.path.join(self.spec, TARGET))
        self.assertEqual(verdicts(), before)

    def test_two_hundred_ordinary_records_are_all_written_and_every_stale_or_malformed_one_is_refused(self):
        def run(spec):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = verify_statement.main(["write", spec, "--repo", self.repo])
            return code, out.getvalue() + err.getvalue()

        written, refused, ordinary = 0, [], 200
        for n in range(ordinary):
            spec = os.path.join(self.project, f"{n:03d}-item")
            count = 1 + n % 13
            write(spec, "spec.md", spec_text(count))
            if n % 3 == 0:
                write(spec, "tests-lock.json", "{}\n")
            results = [("pass", "fail", "cannot tell")[(n + k) % 3] if n % 4 == 0 else "pass" for k in range(count)]
            self.record(results, spec=spec)
            if n % 2:
                for name in ("spec.md", "verify.md") + (("tests-lock.json",) if n % 3 == 0 else ()):
                    self.crlf(name, spec)
            code, out = run(spec)
            if code == 0 and problems_with(json.loads(self.written(spec))) == []:
                written += 1
            else:
                refused.append((spec, code, out))
        bad = []
        for n in range(40):
            spec = os.path.join(self.project, f"bad-{n:03d}")
            write(spec, "spec.md", spec_text(2))
            self.record(spec=spec)
            if n % 4 == 0:
                write(spec, "spec.md", spec_text(3))
            elif n % 4 == 1:
                write(spec, "tests-lock.json", "{}\n")
            elif n % 4 == 2:
                write(spec, "verify.md", record_text(self.stamp(spec), ("pass", "maybe")))
            else:
                header = self.stamp(spec).replace("Spec: sha256 ", "Spec: ")
                write(spec, "verify.md", record_text(header, ("pass",) * 2))
            bad.append((run(spec)[0], self.written(spec)))
        print(f"\nverify_statement: ordinary records written {written} of {ordinary}, refused {len(refused)}; "
              f"stale or malformed refused {sum(code == 1 and data is None for code, data in bad)} of {len(bad)}",
              file=sys.stderr)
        self.assertEqual((written, refused), (ordinary, []))
        self.assertEqual(bad, [(1, None)] * len(bad))
