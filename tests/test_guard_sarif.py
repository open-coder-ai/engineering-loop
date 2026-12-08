"""Tests that guard_scan.py scan --format sarif prints a log its own strict check accepts, refuses what it should, and
leaves the other formats alone; the official schema is not vendored, so nothing here validates against it."""
import base64
import contextlib
import copy
import gzip
import io
import json
import os
import subprocess
import unittest
import unittest.mock

from guard_fixtures import AWS, BIDI, INDEX, GitCase, guard_scan

from guard_checks import sarif  # noqa: E402

PACK = next(iter(INDEX))  # the shipped pack; no test names a pack id
BIG_TEXT = b"x" * 5_000_001
ODD_NAMES = ["src/app (1).py", "docs/a#b.md", "what?.txt", "100%.txt", "ünï.txt", "dir with space/x.js", "a'b.txt",
             "plain.py", "deep/er/path/file.md", "UPPER.TXT", "a;b.txt", "tilde~.txt", "[brackets].txt", "x=y.txt", "back\\slash.env"]


def run_main(*argv):
    """Run guard_scan.main in this process and return (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    code = 0
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            guard_scan.main(list(argv))
        except SystemExit as stopped:
            code = stopped.code or 0
    return code, out.getvalue(), err.getvalue()


def good_log():
    """Return a small valid log with one CWE rule and two results."""
    pack = {"id": "p", "mode": "enforce"}
    row = {"pack": "p", "ruleId": "secrets/credential-pattern", "level": "error", "message": {"text": "m"},
           "locations": [{"physicalLocation": {"artifactLocation": {"uri": "a.py"}, "region": {"startLine": 3}}}],
           "partialFingerprints": {"primaryLocationLineHash": "0123456789abcdef"}, "cwe": "CWE-798"}
    other = {**row, "ruleId": "text/invisible-character", "level": "warning"}
    del other["cwe"]
    return sarif.wrap([(pack, row), (pack, other)], "0.1.0")


class Sarif(GitCase):
    """The command over real commits."""

    def sarif(self, base, head, *extra):
        """Run scan --format sarif in this process; return (exit code, stdout, stderr)."""
        return run_main("scan", "--repo", self.repo, "--base", base, "--head", head, "--packs", PACK,
                        "--format", "sarif", *extra)

    def fixture_commits(self):
        """Return (base, head) pairs: a violation of each check, a clean change, a rename, odd names, a big file."""
        first = self.git("rev-parse", "HEAD")
        files = {"a.py": f'aws = "{AWS}"\n', ".env": "A=1\n", ".github/workflows/ci.yml": "steps:\n  - uses: x/y@v4\n",
                 "package.json": '{"scripts": {"postinstall": "node x.js"}}\n', "web/package-lock.json": "{}\n",
                 "b.py": f"x = '{BIDI}'\n", "tests/test_a.py": "@unittest.skip('x')\ndef test_a(): pass\n"}
        second = self.commit(files)
        third = self.commit({"README.txt": "hello again\n"})
        fourth = self.commit({}, rename=[("a.py", "moved a.py")])
        fifth = self.commit({"big.txt": BIG_TEXT, "ok.txt": "fine\n"})
        return [(first, second), (second, third), (third, fourth), (fourth, fifth)]

    def test_every_fixture_commit_prints_a_log_that_passes_validate_and_limits(self):
        for base, head in self.fixture_commits():
            code, out, err = self.sarif(base, head)
            self.assertEqual(code, 0, err)
            log = json.loads(out)
            sarif.validate(log)
            sarif.limits(log)
            self.assertEqual(log["version"], "2.1.0")
            self.assertEqual(log["runs"][0]["tool"]["driver"], {
                **log["runs"][0]["tool"]["driver"], "name": "engineering-loop guard_scan", "version": "0.1.0"})
            self.assertEqual(len(log["runs"]), 1)
            ids = {rule["id"] for rule in log["runs"][0]["tool"]["driver"]["rules"]}
            self.assertEqual({r["ruleId"] for r in log["runs"][0]["results"]}, ids)
            self.assertTrue(log["runs"][0]["invocations"][0]["executionSuccessful"])

    def test_the_results_are_the_json_results_moved_into_properties_with_no_fingerprint(self):
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"a b.py": f'aws = "{AWS}"\n'})
        as_json = json.loads(self.scan(base, head, "--format", "json")[1])["results"]
        log = json.loads(self.sarif(base, head)[1])
        results = log["runs"][0]["results"]
        self.assertEqual(len(results), len(as_json))
        for new, old in zip(results, as_json):
            self.assertEqual((new["ruleId"], new["level"], new["message"]), (old["ruleId"], old["level"], old["message"]))
            self.assertEqual(new["properties"], {"pack": PACK, "mode": "report", **({"cwe": old["cwe"]} if "cwe" in old else {})})
            self.assertNotIn("partialFingerprints", new)
            self.assertNotIn("pack", new)
        self.assertEqual(results[0]["locations"][0]["physicalLocation"]["artifactLocation"]["uri"], "a%20b.py")

    def test_a_whole_file_finding_has_start_line_1_and_a_cwe_check_carries_its_tag(self):
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"big.txt": BIG_TEXT, "a.py": f'aws = "{AWS}"\n'})
        run = json.loads(self.sarif(base, head)[1])["runs"][0]
        whole = [r for r in run["results"] if r["ruleId"] == "scan/file-not-scanned"]
        self.assertEqual(len(whole), 1)
        self.assertEqual(whole[0]["locations"][0]["physicalLocation"]["region"], {"startLine": 1})
        rules = {rule["id"]: rule for rule in run["tool"]["driver"]["rules"]}
        self.assertEqual(rules["secrets/credential-pattern"]["properties"]["tags"], ["security", "external/cwe/cwe-798"])
        self.assertNotIn("properties", rules["scan/file-not-scanned"])

    def test_a_scan_that_did_not_run_prints_a_valid_log_with_no_results_and_exits_2(self):
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"a.py": "x = 1\n"})
        with unittest.mock.patch.object(guard_scan, "run_pack", return_value=([], "error", "RuntimeError: boom")):
            code, out, err = self.sarif(base, head)
        self.assertEqual(code, 2)
        log = json.loads(out)
        sarif.validate(log)
        run = log["runs"][0]
        self.assertEqual(run["results"], [])
        self.assertFalse(run["invocations"][0]["executionSuccessful"])
        self.assertIn("boom", run["invocations"][0]["toolExecutionNotifications"][0]["message"]["text"])
        self.assertIn("could not run", err)

    def test_a_stopped_scan_prints_a_valid_not_run_log(self):
        code, out, _ = run_main("scan", "--repo", self.repo, "--packs", "no-such-pack", "--format", "sarif",
                                "--commit", self.git("rev-parse", "HEAD"))
        self.assertEqual(code, 2)
        log = json.loads(out)
        sarif.validate(log)
        self.assertFalse(log["runs"][0]["invocations"][0]["executionSuccessful"])

    def test_the_exit_code_is_the_json_exit_code_in_enforce_mode(self):
        import tempfile
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"a.py": f'aws = "{AWS}"\n'})
        with tempfile.TemporaryDirectory() as folder:
            index = os.path.join(folder, "packs.json")
            with open(guard_scan.INDEX, encoding="utf-8") as handle:
                packs = json.load(handle)
            packs["packs"][0]["mode"] = "enforce"
            with open(index, "w", encoding="utf-8") as handle:
                json.dump(packs, handle)
            codes = [run_main("scan", "--repo", self.repo, "--base", base, "--head", head, "--packs", PACK,
                              "--format", kind, "--index", index)[0] for kind in ("json", "sarif")]
        self.assertEqual(codes, [1, 1])

    def test_25001_results_exit_2_cannot_export_and_print_nothing_on_stdout(self):
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"a.py": "x = 1\n"})
        item = guard_scan.Finding("secrets/secret-file-name", "a.py", 1, "m", "warning")
        for count, expect in ((25000, 0), (25001, 2)):
            with unittest.mock.patch.object(guard_scan, "run_pack", return_value=([item] * count, "pass", None)):
                code, out, err = self.sarif(base, head)
            self.assertEqual(code, expect, err)
            if expect:
                self.assertEqual(out, "")
                self.assertIn("cannot export: 25001 results is over the limit of 25000", err)

    def test_a_log_over_10_mb_gzip_exits_2_cannot_export_and_prints_nothing_on_stdout(self):
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"a.py": "x = 1\n"})
        noise = [guard_scan.Finding("secrets/secret-file-name", "a.py", 1,
                                    base64.b64encode(os.urandom(150_000)).decode(), "warning") for _ in range(100)]
        with unittest.mock.patch.object(guard_scan, "run_pack", return_value=(noise, "pass", None)):
            code, out, err = self.sarif(base, head)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("cannot export: ", err)
        self.assertIn("gzip-compressed is over the limit of 10000000 bytes", err)

    def test_the_other_formats_still_print_what_they_printed(self):
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"a.py": f'aws = "{AWS}"\n'})
        self.assertEqual(json.loads(self.scan(base, head, "--format", "json")[1])["results"][0]["partialFingerprints"]
                         ["primaryLocationLineHash"].__len__(), 16)
        self.assertTrue(self.scan(base, head, "--no-header")[1].startswith("non-blocking: [secrets/credential-pattern]"))
        self.assertEqual(guard_scan.build_parser().parse_args(["packs"]).format, "text")

    def ordinary_commits(self, count):
        """Make count ordinary commits with git fast-import (odd file names included) and return (parent, commit) pairs."""
        branch = self.git("rev-parse", "--abbrev-ref", "HEAD")
        stream = bytearray()
        parent = self.git("rev-parse", "HEAD").encode()
        for number in range(count):
            name = ODD_NAMES[number % len(ODD_NAMES)] if number % 2 else f"src/m{number % 17}.py"
            body = f"# note {number}\nvalue = {number}\nprint('ordinary line {number}')\n".encode()
            message = f"ordinary {number}".encode()
            stream += b"commit refs/heads/" + branch.encode() + b"\ncommitter t <t@example.com> %d +0000\n" % (
                1700000000 + number) + b"data %d\n" % len(message) + message + (b"\nfrom " + parent if number == 0 else b"") + b"\nM 100644 inline " + name.encode()
            stream += b"\ndata %d\n" % len(body) + body + b"\n"
        subprocess.run(["git", "-C", self.repo, "fast-import", "--quiet"], input=bytes(stream), check=True)
        shas = self.git("rev-list", "--reverse", "HEAD").split()
        return list(zip(shas, shas[1:]))

    def test_200_ordinary_commits_print_valid_logs_with_no_refusal_by_validate_or_limits(self):
        pairs = self.ordinary_commits(200)
        self.assertEqual(len(pairs), 200)
        refused = 0
        for base, head in pairs:
            code, out, err = self.sarif(base, head)
            if code != 0 or "cannot export" in err:
                refused += 1
                continue
            sarif.validate(json.loads(out))
        self.assertEqual(refused, 0)


class Check(unittest.TestCase):
    """validate refuses each wrong shape, one test each; limits refuses what GitHub would."""

    def refuses(self, edit, text=""):
        """Apply edit to a copy of a valid log and assert validate refuses it, the message containing text."""
        log = copy.deepcopy(good_log())
        edit(log)
        with self.assertRaises(sarif.CannotExport) as caught:
            sarif.validate(log)
        self.assertIn(text, str(caught.exception))

    def test_the_good_log_passes(self):
        sarif.validate(good_log())
        sarif.limits(good_log())
        self.assertEqual(json.loads(sarif.render(good_log()))["version"], "2.1.0")

    def test_an_extra_result_key_is_refused(self):
        self.refuses(lambda log: log["runs"][0]["results"][0].update(pack="p"), "unknown key pack")
        self.refuses(lambda log: log["runs"][0]["results"][0].update(partialFingerprints={}), "partialFingerprints")

    def test_level_blocking_is_refused(self):
        self.refuses(lambda log: log["runs"][0]["results"][0].update(level="blocking"), "'blocking'")

    def test_start_line_0_is_refused(self):
        def edit(log):
            log["runs"][0]["results"][0]["locations"][0]["physicalLocation"]["region"]["startLine"] = 0
        self.refuses(edit, "startLine 0")

    def test_a_missing_version_is_refused(self):
        self.refuses(lambda log: log.pop("version"), "lacks version")

    def test_version_2_0_0_is_refused(self):
        self.refuses(lambda log: log.update(version="2.0.0"), "'2.0.0'")

    def test_a_missing_driver_name_is_refused(self):
        self.refuses(lambda log: log["runs"][0]["tool"]["driver"].pop("name"), "lacks name")

    def test_an_unknown_key_anywhere_is_refused(self):
        self.refuses(lambda log: log.update(extra=1), "unknown key extra")
        self.refuses(lambda log: log["runs"][0]["tool"]["driver"].update(informationUri="x"), "informationUri")
        self.refuses(lambda log: log["runs"][0]["tool"]["driver"]["rules"][0].update(name="n"), "name")

    def test_other_wrong_shapes_are_refused(self):
        def line(log, value):
            log["runs"][0]["results"][0]["locations"][0]["physicalLocation"]["region"]["startLine"] = value

        def uri(log, value):
            log["runs"][0]["results"][0]["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] = value
        self.refuses(lambda log: line(log, True), "startLine")
        self.refuses(lambda log: line(log, "3"), "startLine")
        self.refuses(lambda log: uri(log, "a b.py"), "relative URI")
        self.refuses(lambda log: uri(log, "file:///a.py"), "relative URI")
        self.refuses(lambda log: uri(log, "a#1"), "relative URI")
        self.refuses(lambda log: log["runs"][0]["results"][0].update(ruleId="nope"), "ruleId")
        self.refuses(lambda log: log["runs"][0]["results"][0]["properties"].update(mode="x"), "mode")
        self.refuses(lambda log: log["runs"][0]["results"][0]["properties"].update(cwe="798"), "cwe")
        self.refuses(lambda log: log["runs"][0]["tool"]["driver"]["rules"].append({"id": "secrets/credential-pattern"}), "repeats")
        self.refuses(lambda log: log["runs"][0]["invocations"][0].update(executionSuccessful="yes"), "boolean")
        self.refuses(lambda log: log.update(runs={}), "not an array")
        self.refuses(lambda log: log.update({"$schema": "https://example.com/x"}), "schema")

    def test_a_backslash_in_a_file_name_is_encoded_not_turned_into_a_slash(self):
        self.assertEqual(sarif.uri_of("back\\slash.env"), "back%5Cslash.env")
        self.assertEqual(sarif.uri_of("dir/a b#c?d%e.txt"), "dir/a%20b%23c%3Fd%25e.txt")

    def test_21_runs_are_refused_by_limits_and_20_are_not(self):
        log = good_log()
        twenty = {**log, "runs": log["runs"] * 20}
        sarif.limits(twenty)
        with self.assertRaises(sarif.CannotExport) as caught:
            sarif.limits({**log, "runs": log["runs"] * 21})
        self.assertIn("21 runs is over the limit of 20", str(caught.exception))

    def test_a_gzip_size_just_over_the_limit_is_refused(self):
        log = good_log()
        log["runs"][0]["results"][0]["message"]["text"] = base64.b64encode(os.urandom(11_000_000)).decode()
        self.assertGreater(len(gzip.compress(sarif.dump(log).encode())), sarif.MAX_GZIP)
        with self.assertRaises(sarif.CannotExport):
            sarif.limits(log)


if __name__ == "__main__":
    unittest.main()
