"""Keys stay out of the tests, with the box or without; the settings file can name one the tests need."""
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import lean_builder  # noqa: E402
import lean_show  # noqa: E402
import lean_tests  # noqa: E402
import onboard_card  # noqa: E402
import suite_box  # noqa: E402
import suite_clone  # noqa: E402
import verify_box_env  # noqa: E402
import verify_box_scan  # noqa: E402

KEYS = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "AWS_SECRET_ACCESS_KEY", "AZURE_CLIENT_SECRET")
ORDINARY = ("PATH", "HOME", "DATABASE_URL", "TOKENIZERS_PARALLELISM", "GIT_AUTHOR_NAME")


def settings(case, line):
    """Return a settings file holding this line."""
    handle, path = tempfile.mkstemp(suffix=".md")
    case.addCleanup(os.remove, path)
    with os.fdopen(handle, "w", encoding="utf-8") as out:
        out.write(f"- Unit tests: `true`\n{line}\n")
    return path


class Dropped(unittest.TestCase):
    """One list with the box: verify_box.json's, beside git's and GitHub's names."""

    def test_keys_are_not_given_to_the_tests(self):
        env = suite_clone.environment({name: "v" for name in KEYS + ORDINARY})
        self.assertEqual([name for name in KEYS if name in env], [])
        self.assertEqual([name for name in ORDINARY if name not in env], [])

    def test_outside_the_box_only_a_key_by_its_name_goes_never_a_setting(self):
        keys = ("AWS_ACCESS_KEY_ID", "STRIPE_KEY", "db_password", "GOOGLE_APPLICATION_CREDENTIALS", "X_SECRET")
        settings_ = ("AWS_CA_BUNDLE", "AWS_REGION", "AWS_PROFILE", "CLOUDSDK_PROXY_ADDRESS", "CLOUDSDK_PROXY_PORT",
                     "CLOUDSDK_CORE_ACCOUNT", "CLOUDSDK_CORE_CUSTOM_CA_CERTS_FILE", "INGRESS_TOKEN_FILE")
        env = suite_clone.environment({name: "v" for name in keys + settings_})
        self.assertEqual(sorted(name for name in keys + settings_ if name in env), sorted(settings_))
        self.assertEqual(suite_clone.said("s.md", (), {name: "v" for name in settings_}), [])

    def test_a_named_key_is_given(self):
        env = suite_clone.environment({name: "v" for name in KEYS}, keep=("OPENAI_API_KEY",))
        self.assertEqual([name for name in KEYS if name in env], ["OPENAI_API_KEY"])

    def test_no_line_lets_a_git_or_github_credential_or_a_token_through(self):
        never = ("GH_TOKEN", "GITHUB_PAT", "SSH_AUTH_SOCK", "GIT_SSH_COMMAND", "NPM_TOKEN", "MY_PAT")
        env = suite_clone.environment({name: "v" for name in never}, keep=never)
        self.assertEqual([name for name in never if name in env], [])

    def test_the_settings_line_is_read(self):
        path = settings(self, "- Tests keep: `OPENAI_API_KEY`, AWS_REGION   <!-- the tests call it -->")
        self.assertEqual(suite_clone.kept(path), ("OPENAI_API_KEY", "AWS_REGION"))
        self.assertEqual(suite_clone.kept(settings(self, "- Tests keep: none")), ())
        self.assertEqual(suite_clone.kept(path + ".missing"), ())

    def test_the_short_path_reads_the_line_and_runs_with_the_key(self):
        budget = lean_tests.Budget(settings(self, "- Tests keep: OPENAI_API_KEY"))
        with mock.patch.dict(os.environ, {name: "v" for name in KEYS}):
            env = lean_tests.environment(tempfile.gettempdir(), "shims", "report", "origin", budget.keep)
        self.assertEqual([name for name in KEYS if name in env], ["OPENAI_API_KEY"])

    def test_the_box_keeps_a_named_key_and_no_other(self):
        env = {name: "v" for name in KEYS}
        verify_box_env.scrub(env, verify_box_scan.load_policy(), keep=("OPENAI_API_KEY",))
        self.assertEqual(list(env), ["OPENAI_API_KEY"])


class Said(unittest.TestCase):
    """The names are said, never a value, with the line that lets one through."""

    def test_names_and_the_line(self):
        said = suite_clone.said("the/engineering-loop.md", (), {"OPENAI_API_KEY": "value-1", "PATH": "p"})
        self.assertEqual(len(said), 1)
        for part in ("OPENAI_API_KEY", "- Tests keep: NAME", "the/engineering-loop.md"):
            self.assertIn(part, said[0])
        self.assertNotIn("value-1", said[0])

    def test_a_kept_key_is_said_too(self):
        said = suite_clone.said("s.md", ("OPENAI_API_KEY",), {"OPENAI_API_KEY": "value-1"})
        self.assertIn("The tests get OPENAI_API_KEY", " ".join(said))
        self.assertNotIn("value-1", " ".join(said))

    def test_nothing_to_say_without_keys(self):
        self.assertEqual(suite_clone.said("s.md", (), {"PATH": "p", "GITHUB_TOKEN": "x"}), [])


class Card(unittest.TestCase):
    """The short path's build step names them with what it tells the person, and the box is told the named ones."""

    def build(self, line):
        """Return (the build step, the lines owed to the person) for a settings file holding this line."""
        ctx = types.SimpleNamespace(repo="r", feature="f", default="main", spec="s", run="run",
                                    settings=settings(self, line))
        owed = []
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "value-1"}), \
                mock.patch.object(lean_show.lean_told, "owe", lambda _ctx, lines, *_: owed.extend(lines)), \
                mock.patch.object(lean_show.lean_told, "settings", return_value="s.md"), \
                mock.patch.object(lean_show.lean_said, "after_card", return_value=True), \
                mock.patch.object(lean_show.lean_said, "in_terminal", return_value=False), \
                mock.patch.object(onboard_card, "again", return_value=[]), \
                mock.patch.object(lean_show.loop_paths, "locate", return_value={}), \
                mock.patch.object(lean_builder, "order", return_value="DO: build"):
            said = lean_show.build(ctx, {"points": []}, {"why": "why"})[1]
        return said, owed

    def test_the_build_step_names_the_keys_and_the_line(self):
        said, owed = self.build("- Tests keep: none")
        self.assertIn("OPENAI_API_KEY", said)
        self.assertIn("- Tests keep: NAME", said)
        self.assertNotIn("value-1", said)
        self.assertTrue(any("OPENAI_API_KEY" in line for line in owed), owed)

    def test_the_build_step_says_what_the_line_gives(self):
        self.assertIn("The tests get OPENAI_API_KEY", self.build("- Tests keep: OPENAI_API_KEY")[0])

    def test_the_box_is_told_the_named_keys(self):
        with mock.patch.object(suite_box.verify_box, "available", return_value=(True, "")):
            argv = suite_box.box_argv({"keep": ("OPENAI_API_KEY",)}, ["t"], "tree")
        self.assertEqual(argv[argv.index("--keep") + 1], "OPENAI_API_KEY")
        self.assertLess(argv.index("--keep"), argv.index("--"))


if __name__ == "__main__":
    unittest.main()
