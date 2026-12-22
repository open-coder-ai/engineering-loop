"""A *.pem file of public blocks is no secret; every other secret-like name stays refused, saying the way out."""
import base64
import os
import sys
import unittest

from helpers import SCRIPTS, SYMLINKS, RepoCase, write

sys.path.insert(0, SCRIPTS)
import gate_base  # noqa: E402
import gate_gitrepo_paths  # noqa: E402
import gate_rules_refs  # noqa: E402
import loop_gate  # noqa: E402
from guard_checks import secret_content  # noqa: E402
from guard_checks.base import ChangedFile  # noqa: E402
from guard_checks.secrets import secret_file_name, secret_pattern  # noqa: E402


def block(kind, der):
    """Return a PEM block of a kind around made-up bytes, built at run time so no key is written in this file."""
    return f"-----BEGIN {kind}-----\n{base64.b64encode(bytes(der)).decode()}\n-----END {kind}-----\n"


CERT_DER = [0x30, 0x08, 0x30, 0x06, 1, 2, 3, 4, 5, 6]  # a sequence opening with a sequence
KEY_DER = [0x30, 0x2E, 0x02, 0x01, 0x00, *range(43)]  # a sequence opening with a version: a private key
CERT = block("CERTIFICATE", CERT_DER)
PUBLIC = CERT + block("PUBLIC KEY", CERT_DER)
PRIVATE = block("PRIVATE " + "KEY", KEY_DER)
ALLOWED = (("certs/public.pem", PUBLIC), ("certs/CA.PEM", CERT + "\n" + CERT), ("a.pem", CERT.replace("\n", "\r\n")))
REFUSED = (
    ("certs/public.pem", PRIVATE), ("certs/public.pem", PUBLIC + PRIVATE), ("certs/key.pem", "not a certificate\n"),
    ("certs/public.pem", "subject=CN=example\n" + CERT), ("certs/public.pem", CERT + "trailing text\n"),
    ("certs/public.pem", block("CERTIFICATE", KEY_DER)), ("certs/public.pem", block("PUBLIC KEY", KEY_DER)),
    ("certs/public.pem", block("CERTIFICATE", PRIVATE.encode())), ("certs/a.pem", ""), ("certs/a.pem", "\0\1\2"),
    ("certs/a.pem", "-----BEGIN CERTIFICATE-----\nabc\n-----END CERTIFICATE-----\n"),
    ("src/i18n/en.key", "hello=Hello\n"), (".env.test", "APP_ENV=test\n"), (".env", CERT),
    (".env.production", "APP_ENV=test\n"), ("config/master.key", CERT),
)


class ByContent(RepoCase):
    """The content rule, and each place that refuses a secret-like name."""

    def change(self, path, text, old=None):
        """Return the guard's secret-file findings for one added (or, with old, modified) file."""
        return secret_file_name([ChangedFile(path, old, text, "added" if old is None else "modified")])

    def test_a_pem_of_public_blocks_is_not_a_secret_file(self):
        for path, text in ALLOWED:
            with self.subTest(path=path, text=text):
                self.assertEqual(secret_content.refused([path], lambda name, text=text: [text.encode()]), [])
                self.assertEqual(self.change(path, text), [])

    def test_everything_else_stays_refused(self):
        for path, text in REFUSED:
            with self.subTest(path=path, text=text):
                self.assertEqual(secret_content.refused([path], lambda name, text=text: [text.encode()]), [path])
                self.assertEqual(len(self.change(path, text)), 1)

    def test_a_file_that_cannot_be_read_is_refused(self):
        self.assertEqual(secret_content.refused(["a.pem"], lambda name: [None]), ["a.pem"])
        self.assertEqual(secret_content.refused(["a.pem"], lambda name: []), ["a.pem"])

    def test_a_refusal_by_name_says_the_way_out(self):
        for said in (gate_base.secret_refusal([".env.test"], "would be added")[0],
                     self.change(".env.test", "A=1\n")[0].message):
            self.assertRegex(said, "a person may commit (such a file|it) themselves, or it gets a name not on the list")

    def test_a_public_pem_that_stops_being_public_is_reported_and_an_old_secret_edit_is_not(self):
        self.assertEqual(len(self.change("certs/public.pem", PRIVATE, old=PUBLIC)), 1)
        self.assertEqual(self.change("certs/public.pem", PRIVATE + "\n", old=PRIVATE), [])
        self.assertEqual(self.change("certs/public.pem", PUBLIC + CERT, old=PUBLIC), [])

    def test_the_gate_lets_a_public_pem_be_committed_and_refuses_the_rest(self):
        write(self.repo, "certs/public.pem", PUBLIC)
        loop_gate.git(self.repo, "add", "-A", "-f")
        self.assertEqual(gate_rules_refs.rule_no_secret_files(self.repo), [])
        write(self.repo, ".env", "APP_ENV=test\n")
        write(self.repo, "certs/public.pem", PRIVATE)
        loop_gate.git(self.repo, "add", "-A", "-f")
        found = gate_rules_refs.rule_no_secret_files(self.repo)
        self.assertEqual(len(found), 1)
        self.assertIn(".env, certs/public.pem would be added", found[0])

    def test_the_staged_content_is_judged_as_well_as_the_work_tree(self):
        write(self.repo, "certs/public.pem", PRIVATE)
        loop_gate.git(self.repo, "add", "-A")
        write(self.repo, "certs/public.pem", PUBLIC)
        self.assertEqual(len(gate_rules_refs.rule_no_secret_files(self.repo)), 1)

    def test_a_committed_public_pem_may_not_turn_into_a_private_key(self):
        write(self.repo, "certs/public.pem", PUBLIC)
        base = self.commit("a public certificate")
        write(self.repo, "certs/public.pem", PRIVATE)
        self.assertEqual(len(gate_rules_refs.rule_no_secret_files(self.repo)), 1)
        head = self.commit("now a key")
        self.assertEqual(len(gate_rules_refs.rule_no_secret_files(self.repo, base, head)), 1)

    def test_a_secret_in_an_earlier_commit_of_the_range_is_still_refused(self):
        write(self.repo, "a.txt", "a\n")
        base = self.commit("start")
        write(self.repo, "certs/public.pem", PRIVATE)
        self.commit("a key")
        write(self.repo, "certs/public.pem", PUBLIC)
        head = self.commit("replaced")
        self.assertEqual(len(gate_rules_refs.rule_no_secret_files(self.repo, base, head)), 1)

    def test_a_public_pem_passes_the_range_check(self):
        write(self.repo, "a.txt", "a\n")
        base = self.commit("start")
        write(self.repo, "certs/public.pem", PUBLIC)
        head = self.commit("a certificate")
        self.assertEqual(gate_rules_refs.rule_no_secret_files(self.repo, base, head), [])

    def test_git_add_of_an_untracked_pem_is_judged_by_its_content(self):
        write(self.repo, "certs/public.pem", PUBLIC)
        write(self.repo, "certs/other.pem", PRIVATE)
        self.assertEqual(gate_gitrepo_paths.sweep(["certs/public.pem"], self.repo), [])
        self.assertEqual(gate_gitrepo_paths.sweep(["certs/other.pem"], self.repo), ["certs/other.pem"])
        self.assertEqual(gate_gitrepo_paths.sweep(["-A"], self.repo), ["certs/other.pem"])

    @unittest.skipUnless(SYMLINKS, "symbolic links are not available")
    def test_a_link_named_pem_is_refused(self):
        write(self.repo, "certs/real.txt", PUBLIC)
        os.symlink("real.txt", os.path.join(self.repo, "certs", "public.pem"))
        loop_gate.git(self.repo, "add", "-A")
        self.assertEqual(len(gate_rules_refs.rule_no_secret_files(self.repo)), 1)


class MarkerNamed(unittest.TestCase):
    """A refused value in a test file says how a made-up one is cleared; elsewhere it does not."""

    def message(self, path):
        """Return the finding's message for a secret-shaped value added to path."""
        value = "AK" + "IA" + "Q" * 16
        found = secret_pattern([ChangedFile(path, None, f'key = "{value}"\n', "added")])
        self.assertEqual(len(found), 1)
        return found[0].message

    def test_in_a_test_file_the_message_names_the_fixture_marker(self):
        self.assertIn("`guard-scan: fixture`", self.message("tests/test_login.py"))
        self.assertIn("`guard-scan: fixture-file`", self.message("tests/test_login.py"))

    def test_outside_a_test_file_it_does_not(self):
        self.assertNotIn("fixture", self.message("src/login.py"))


if __name__ == "__main__":
    unittest.main()
