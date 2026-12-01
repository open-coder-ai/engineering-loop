"""Tests that a file the scan cannot read as UTF-8 is still scanned, and one it cannot scan at all is never a pass."""
import json
import os
import subprocess
import tempfile
import unittest
import unittest.mock

from guard_fixtures import AWS, GitCase, guard_scan

SECRET = f'k = "{AWS}"\n'
BIG = b"x" * 5_000_001


class Unscanned(GitCase):
    """Odd encodings are scanned leniently; a file over the byte cap becomes a finding of its own."""

    def found(self, base, head, *extra):
        """Return the parsed JSON of a scan."""
        return json.loads(self.scan(base, head, "--format", "json", *extra)[1])

    def rule_ids(self, report):
        """Return the sorted ruleIds of a JSON report."""
        return sorted({item["ruleId"] for item in report["results"]})

    def test_a_bad_byte_a_nul_and_utf_16_with_or_without_a_bom_are_scanned_and_counted(self):
        base = self.git("rev-parse", "HEAD")
        # not nul.py: NUL is a device name on Windows, where no file can have it as its name
        files = {"bad_byte.py": b"\xff\n" + SECRET.encode(), "nul_bytes.py": b"\0" * 10 + SECRET.encode() + b"\0",
                 "bom16.py": b"\xff\xfe" + SECRET.encode("utf-16-le"), "plain16.py": SECRET.encode("utf-16-le")}
        head = self.commit(files)
        report = self.found(base, head)
        self.assertEqual(sorted(item["locations"][0]["physicalLocation"]["artifactLocation"]["uri"]
                                for item in report["results"]), sorted(files))
        self.assertEqual(report["skipped"], {"decoded-leniently": 4})
        self.assertEqual(report["not_scanned"], 0)
        self.assertEqual(report["unscanned"], [])

    def test_a_file_over_the_cap_is_a_finding_by_name_a_warning_in_report_mode_and_blocks_in_enforce(self):
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"big.txt": BIG, "ok.txt": "fine\n"})
        code, out, _ = self.scan(base, head, "--no-header")
        self.assertEqual(code, 0)
        self.assertIn("non-blocking: [scan/file-not-scanned] big.txt: the file was not scanned (too-large)", out)
        report = self.found(base, head)
        self.assertEqual((report["unscanned"], report["skipped"], report["blockers"]), (["big.txt"], {"too-large": 1}, 0))
        self.assertEqual(report["not_scanned"], 1)
        self.assertIn("not scanned: 1\n", self.scan(base, head)[1])
        self.assertEqual(report["results"][0]["level"], "warning")
        with tempfile.TemporaryDirectory() as folder:
            def index(unscanned):
                """Return an index copy in enforce mode with the pack's unscanned flag set."""
                with open(guard_scan.INDEX, encoding="utf-8") as handle:
                    data = json.load(handle)
                for pack in data["packs"]:
                    pack.update(mode="enforce", unscanned=unscanned)
                path = os.path.join(folder, unscanned + ".json")
                with open(path, "w", encoding="utf-8") as handle:
                    json.dump(data, handle)
                return path

            code, out, _ = self.scan(base, head, "--index", index("fail"))
            self.assertEqual(code, 1)
            self.assertIn("blocking: [scan/file-not-scanned] big.txt", out)
            self.assertEqual(self.scan(base, head, "--index", index("warn"))[0], 0)

    def test_the_size_is_read_before_the_blob_and_a_file_over_the_cap_is_never_read(self):
        from guard_checks import gitchange
        made = []
        real = gitchange.Blobs

        def spy(*args):
            """Keep each reader so the objects it was asked to read can be looked at."""
            made.append(real(*args))
            return made[-1]

        base = self.git("rev-parse", "HEAD")
        head = self.commit({"big.txt": BIG, "small.txt": "x = 1\n"})
        with unittest.mock.patch.object(gitchange, "Blobs", spy):
            change, counts = gitchange.changed_files(self.repo, base, head)
        self.assertEqual(counts["too-large"], 1)
        big, small = (self.git("rev-parse", f"{head}:{name}") for name in ("big.txt", "small.txt"))
        self.assertEqual(made[0].read, [small], "the over-cap blob was asked about (its size) and never read")
        self.assertNotIn(big, made[0].read)

    def test_a_huge_old_text_does_not_drop_the_new_text(self):
        self.commit({"app.py": BIG})
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"app.py": SECRET})
        report = self.found(base, head)
        self.assertEqual((self.rule_ids(report), report["unscanned"]), (["secrets/credential-pattern"], []))
        self.assertEqual(report["skipped"], {"old-too-large": 1})

    @unittest.skipIf(os.name == "nt", "a non-UTF-8 file name needs a POSIX file system")
    def test_a_file_name_that_is_not_utf_8_is_scanned_by_name_and_printed_escaped(self):
        base = self.git("rev-parse", "HEAD")
        head = self.blob_commit({b"caf\xe9.pem": b"key\n", b"caf\xe9.py": SECRET.encode()})
        report = self.found(base, head)
        self.assertEqual(self.rule_ids(report), ["secrets/credential-pattern", "secrets/secret-file-name"])
        out = self.scan(base, head, "--no-header")[1]
        self.assertIn("caf\\udce9.pem", out)

    def test_an_image_holding_a_secret_is_reported_but_its_hidden_looking_bytes_are_not(self):
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"logo.PNG": b"\x89PNG\0\xe2\x81\xa0" * 50 + SECRET.encode(), "pic.png": b"\x89PNG\0\xe2\x81\xa0" * 50})
        report = self.found(base, head)
        self.assertEqual([(item["ruleId"], item["locations"][0]["physicalLocation"]["artifactLocation"]["uri"])
                          for item in report["results"]], [("secrets/credential-pattern", "logo.PNG")])
        self.assertEqual(report["skipped"]["binary-asset"], 2)
        self.assertEqual(self.found(head, self.commit({"keys/server.p12": b"\0\1"}))["results"][0]["ruleId"],
                         "secrets/secret-file-name")

    def test_a_bom_cannot_switch_off_the_utf_8_reading_and_utf_32_is_read(self):
        base = self.git("rev-parse", "HEAD")
        key = f"K={AWS[:-1]}Q\n"
        files = {"ff_fe.txt": b"\xff\xfe" + key.encode(), "fe_ff.txt": b"\xfe\xff" + key.encode(),
                 "utf32le.txt": b"\xff\xfe\x00\x00" + key.encode("utf-32-le"),
                 "utf32be.txt": b"\x00\x00\xfe\xff" + key.encode("utf-32-be"), "utf32_nobom.txt": key.encode("utf-32-le"),
                 "utf16be.txt": b"\xfe\xff" + key.encode("utf-16-be"), "utf8_bom.txt": b"\xef\xbb\xbf" + key.encode()}
        report = self.found(base, self.commit(files))
        self.assertEqual(sorted(item["locations"][0]["physicalLocation"]["artifactLocation"]["uri"]
                                for item in report["results"]), sorted(files))
        self.assertEqual({item["ruleId"] for item in report["results"]}, {"secrets/credential-pattern"})

    def test_a_submodule_bump_is_counted_and_is_not_a_finding(self):
        base = self.git("rev-parse", "HEAD")
        subprocess.run(["git", "-C", self.repo, "update-index", "--add", "--cacheinfo", f"160000,{base},sub"],
                       capture_output=True, check=True)
        head = self.commit({})
        report = self.found(base, head)
        self.assertEqual([(item["ruleId"], item["level"], item["locations"][0]["physicalLocation"]["artifactLocation"]["uri"])
                          for item in report["results"]], [("scan/submodule-not-scanned", "note", "sub")])
        self.assertEqual((report["skipped"], report["unscanned"], report["not_scanned"]), ({"submodule": 1}, [], 1))


if __name__ == "__main__":
    unittest.main()
