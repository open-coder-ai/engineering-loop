"""Tests that the secret check finds ASCII patterns in any UTF text wherever they sit, and that its prefilter drops nothing."""
import json
import re
import unittest

from guard_fixtures import AWS, GitCase, guard_scan

KEY = f"K={AWS[:-1]}Q\n"
ENCODINGS = ("utf-8", "utf-8-sig", "utf-16", "utf-16-le", "utf-16-be", "utf-32", "utf-32-le", "utf-32-be")
OFFSETS = (0, 7_999, 8_001, 100_000)


def sample_lines():
    """Return one made-up line per alternative of the secret pattern, assembled at run time."""
    h32, a = "0123456789abcdef" * 2, "AbCdEfGhIjKlMnOpQrSt"
    d = a.replace("E", "3").replace("I", "1").replace("O", "0")  # with digits: a letters-only value reads as a name
    return [AWS, "gh" + "p_" + a * 2 + "AbCdEfGhIjKlMnOp", "github" + "_pat_" + a + "AbCd", "xo" + "xb-1234567890-" + a,
            "sk" + "_live_" + a, "sk" + "-proj-" + a, "sk" + "-ant-" + a, "sk" + "-" + a, "AI" + "za" + a + a[:15],
            "np" + "m_" + a * 2 + "AbCdEfGhIjKlMnOp", "SG" + "." + a + "." + a, "ey" + "J" + a + "." + a + "." + a,
            'api_key = "' + a + '"', 'password = "' + a + '"', "-----BEGIN RSA PRIVATE " + "KEY-----",
            "password: " + a, "DB_SECRET = '" + d + "'", "https://user:" + a + "@db.internal.test/x",
            "Authorization: Bearer " + d, "curl -u user:" + a + " http://h", "docker login -p " + a, "mysql -p" + a,
            "sshpass -p " + a, "glp" + "at-" + a, "hf" + "_" + a + a[:14], "ya" + "29." + a, "SK" + h32,
            "hvs" + "." + a + "AbCd", "dapi" + h32, "pplx" + "-" + a * 2 + "AbCdEfGh", "HRKU" + "-" + a * 2,
            "pypi" + "-" + a * 5, "ENV_TOKEN=" + d]


class Encodings(GitCase):
    """One table: every encoding, every offset, a BOM in front of UTF-8: the key is reported once per file."""

    def test_the_key_is_reported_exactly_once_per_file_in_every_encoding_and_at_every_offset(self):
        base = self.git("rev-parse", "HEAD")
        files = {}
        for name in ENCODINGS:
            for offset in OFFSETS:
                files[f"{name}_{offset}.txt"] = (("a" * offset + "\n" + KEY) if offset else KEY).encode(name)
        files["ff_fe_prefix.txt"] = b"\xff\xfe" + KEY.encode()
        files["fe_ff_prefix.txt"] = b"\xfe\xff" + ("a" * 9000 + "\n" + KEY).encode()
        files["nul_after_8000.txt"] = b"a" * 9000 + b"\nK=A\0K\0I\0A\0IOSFODNN7EXAMPLQ\n"
        files["utf16_after_9000_ascii.txt"] = b"a" * 9000 + b"\n" + KEY.encode("utf-16-le")
        report = json.loads(self.scan(base, self.commit(files), "--format", "json")[1])
        seen = [item["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] for item in report["results"]]
        self.assertEqual(sorted(seen), sorted(files))
        lines = {item["locations"][0]["physicalLocation"]["artifactLocation"]["uri"]:
                 item["locations"][0]["physicalLocation"]["region"]["startLine"] for item in report["results"]}
        for name in ENCODINGS:
            for offset in OFFSETS:
                self.assertEqual(lines[f"{name}_{offset}.txt"], 2 if offset else 1, (name, offset))
        self.assertEqual(lines["nul_after_8000.txt"], 2)
        self.assertEqual(lines["utf16_after_9000_ascii.txt"], 2)


class Prefilter(unittest.TestCase):
    """The prefilter is only a speed-up: whatever the pattern matches, it lets through."""

    def test_every_alternative_of_the_pattern_matches_its_sample_and_the_prefilter_lets_it_through(self):
        pattern, quick = guard_scan.compiled("secret_patterns.json"), re.compile(
            guard_scan.data("secret_patterns.json")["prefilter"])
        samples = sample_lines()
        self.assertGreater(len(samples), 30)
        matched = [line for line in samples if pattern.search(line)]
        self.assertEqual(matched, samples, [line[:12] for line in samples if line not in matched])
        self.assertEqual([line for line in matched if not quick.search(line)], [])

    def test_the_prefilter_drops_a_line_of_interleaved_nuls_and_one_of_blanks(self):
        quick = re.compile(guard_scan.data("secret_patterns.json")["prefilter"])
        self.assertIsNone(quick.search("a\0b\0c\0d\0e\0"))
        self.assertIsNone(quick.search("ab  cd  \t ef"))
        self.assertIsNotNone(quick.search("x password=1"))


if __name__ == "__main__":
    unittest.main()
