"""A secret-like name that is ambiguous (*.pem, a locale's *.key, .env.test) is judged by what the file holds."""
import os
import sys
import unittest

from helpers import SCRIPTS, SYMLINKS, RepoCase, write

sys.path.insert(0, SCRIPTS)
import gate_gitrepo_paths  # noqa: E402
import gate_rules_refs  # noqa: E402
import loop_gate  # noqa: E402
from guard_checks import secret_content  # noqa: E402
from guard_checks.base import ChangedFile  # noqa: E402
from guard_checks.secrets import secret_file_name, secret_pattern  # noqa: E402


def block(kind, body="TWFkZSB1cCBib2R5IG9mIGEgdGVzdCBibG9jaw=="):
    """Return a made-up PEM block of a kind, built at run time so no key header is written in this file."""
    return f"-----BEGIN {kind}-----\n{body}\n-----END {kind}-----\n"


RAW = "9f8e7d6c5b4a" * 3 + "\n"  # a bare hex blob, built at run time
PUBLIC = block("CERTIFICATE") + block("PUBLIC KEY")
PRIVATE = block("PRIVATE " + "KEY")
STRINGS = "# greetings\nhello=Hello\npassword.label=Password\nwelcome: Welcome back, {name}!\n"
TEST_ENV = ("# values the tests read\nAPP_ENV=test\nDEBUG=true\nPORT=8000\nAPI_KEY=test-key\nSECRET_TOKEN=\n"
            "DATABASE_URL=postgres://postgres:postgres@localhost:5432/app_test\n")
ALLOWED = (("src/i18n/en.key", STRINGS), ("locales/pt-BR.key", "hello=Ola\n"), ("certs/public.pem", PUBLIC),
           ("certs/chain.pem", "subject=CN=example\nissuer=CN=example\n" + block("CERTIFICATE")),
           (".env.test", TEST_ENV), ("app/.env.test", "export LOG_LEVEL=debug\nAPI_URL=https://api.example.com/v1\n"))
REFUSED = (
    ("certs/public.pem", PRIVATE), ("certs/public.pem", PUBLIC + PRIVATE), ("certs/key.pem", "not a certificate\n"),
    ("certs/public.pem", block("CERTIFICATE") + "c2VjcmV0\n"), ("certs/public.pem", "\0\1\2"), ("certs/a.pem", ""),
    ("src/i18n/en.key", PRIVATE), ("src/i18n/en.key", RAW),
    ("src/i18n/en.key", "hello=Hello\ndb.password=hunter2\n"), ("src/i18n/en.key", "value=" + "a1B2" * 12 + "\n"),
    ("src/i18n/en.key", "store=postgres://app:pa55word@db.internal/app\n"),
    ("config/master.key", RAW), ("certs/server.key", "hello=Hello\n"),
    (".env", "APP_ENV=test\n"), (".env.production", "APP_ENV=test\n"), (".env.test.local", "APP_ENV=test\n"),
    (".env.test", "API_KEY=" + "9f8e7d6c5b4a" * 2 + "\n"), (".env.test", "DB_PASSWORD=hunter2\n"),
    (".env.test", "STRIPE_KEY=sk_test_" + "4eC39HqLyjWZp7" + "dcBQwX\n"),
    (".env.test", "DATABASE_URL=postgres://app:S3cr3t-pa55@db.internal/app\n"),
    (".env.test", "SESSION=" + "Zm9vYmFyYmF6cXV4" + "MTIzNDU2Nzg5MA\n"), (".env.test", "just a line\n"),
    (".env.test", "AWS_ID=" + "AK" + "IA" + "Q" * 16 + "\n"), (".env.test", PRIVATE),
)


class ByContent(RepoCase):
    """The content rule, and each place that refuses a secret-like name."""

    def change(self, path, text, old=None):
        """Return the guard's secret-file findings for one added (or, with old, modified) file."""
        return secret_file_name([ChangedFile(path, old, text, "added" if old is None else "modified")])

    def test_a_harmless_file_with_an_ambiguous_name_is_not_a_secret_file(self):
        for path, text in ALLOWED:
            with self.subTest(path=path, text=text):
                self.assertFalse(secret_content.refused([path], lambda name, text=text: [text.encode()]))
                self.assertEqual(self.change(path, text), [])

    def test_a_secret_is_still_refused(self):
        for path, text in REFUSED:
            with self.subTest(path=path, text=text):
                self.assertEqual(secret_content.refused([path], lambda name, text=text: [text.encode()]), [path])
                self.assertEqual(len(self.change(path, text)), 1)

    def test_a_file_that_cannot_be_read_is_refused(self):
        self.assertEqual(secret_content.refused(["a.pem"], lambda name: [None]), ["a.pem"])
        self.assertEqual(secret_content.refused(["a.pem"], lambda name: []), ["a.pem"])

    def test_a_harmless_file_that_becomes_a_secret_is_reported_and_an_old_secret_edit_is_not(self):
        self.assertEqual(len(self.change("certs/public.pem", PRIVATE, old=PUBLIC)), 1)
        self.assertEqual(self.change("certs/public.pem", PRIVATE + "\n", old=PRIVATE), [])
        self.assertEqual(self.change("certs/public.pem", PUBLIC + PUBLIC, old=PUBLIC), [])

    def test_the_gate_lets_the_harmless_ones_be_committed_and_refuses_the_rest(self):
        for path, text in ALLOWED[:5]:
            write(self.repo, path, text)
        loop_gate.git(self.repo, "add", "-A", "-f")
        self.assertEqual(gate_rules_refs.rule_no_secret_files(self.repo), [])
        write(self.repo, ".env", "APP_ENV=test\n")
        write(self.repo, "certs/public.pem", PRIVATE)
        loop_gate.git(self.repo, "add", "-A", "-f")
        found = gate_rules_refs.rule_no_secret_files(self.repo)
        self.assertEqual(len(found), 1)
        self.assertIn(".env, certs/public.pem would be added", found[0])
        self.assertNotIn(".env.test,", found[0])

    def test_the_staged_content_is_judged_as_well_as_the_work_tree(self):
        write(self.repo, "certs/public.pem", PRIVATE)
        loop_gate.git(self.repo, "add", "-A")
        write(self.repo, "certs/public.pem", PUBLIC)
        self.assertEqual(len(gate_rules_refs.rule_no_secret_files(self.repo)), 1)

    def test_a_committed_harmless_file_may_not_turn_into_a_private_key(self):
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

    def test_a_harmless_file_passes_the_range_check(self):
        write(self.repo, "a.txt", "a\n")
        base = self.commit("start")
        write(self.repo, "certs/public.pem", PUBLIC)
        head = self.commit("a certificate")
        self.assertEqual(gate_rules_refs.rule_no_secret_files(self.repo, base, head), [])

    def test_git_add_of_an_untracked_file_is_judged_by_its_content(self):
        write(self.repo, "certs/public.pem", PUBLIC)
        write(self.repo, "certs/other.pem", PRIVATE)
        self.assertEqual(gate_gitrepo_paths.sweep(["certs/public.pem"], self.repo), [])
        self.assertEqual(gate_gitrepo_paths.sweep(["certs/other.pem"], self.repo), ["certs/other.pem"])
        self.assertEqual(gate_gitrepo_paths.sweep(["-A"], self.repo), ["certs/other.pem"])

    @unittest.skipUnless(SYMLINKS, "symbolic links are not available")
    def test_a_link_with_an_ambiguous_name_is_refused(self):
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
