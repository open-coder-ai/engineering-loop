"""F-EL-ONBOARD: gh's credential helper works in a specs repo's git, in the spelling `gh auth setup-git` writes now."""
import os
import sys
import tempfile
import unittest
from unittest import mock

import helpers  # noqa: F401  (sets the suite's own HOME and git config)
from helpers import SCRIPTS, write

sys.path.insert(0, SCRIPTS)
import loop_paths
import loop_paths_gh
from test_specs_routing import AccountConfig

FAKE_GH = '#!/bin/sh\n[ "$1 $2 $3" = "auth git-credential get" ] || exit 1\n' \
          '[ -f "$GH_CONFIG_DIR/hosts.yml" ] || exit 1\nprintf "username=u\\npassword=secret\\n"\n'


class GhHelper(AccountConfig):
    """AccountConfig with a fake gh on PATH that finds its login only through GH_CONFIG_DIR."""

    def setUp(self):
        """Put a fake gh first on PATH and a gh login in the account's config folder."""
        super().setUp()
        self.bin = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.bin, True))
        self.gh = os.path.join(self.bin, "gh")
        write(self.bin, "gh", FAKE_GH)
        os.chmod(self.gh, 0o755)
        path = mock.patch.dict(os.environ, {"PATH": self.bin + os.pathsep + os.environ["PATH"]})
        path.start()
        self.addCleanup(path.stop)
        write(os.path.join(self.account, ".config", "gh"), "hosts.yml", "github.com: {}\n")
        loop_paths_gh.PASSED.clear()
        self.addCleanup(loop_paths_gh.PASSED.clear)

    def passed(self, helper):
        """Return the credential helpers account_args passes for a config holding this one helper line."""
        self.account_config(f"[credential]\n\thelper = {helper}\n")
        loop_paths.ACCOUNT.clear()
        loop_paths.REPORTED.clear()
        return [word for word in loop_paths.account_args(loop_paths.specs_top(self.specs)) if word.startswith("cred")]

    def test_gh_written_with_its_absolute_path_is_passed_and_quoted_too(self):
        for helper in (f"!{self.gh} auth git-credential", f"\"!'{self.gh}' auth git-credential\""):
            with self.subTest(helper=helper):
                self.assertEqual(len(self.passed(helper)), 1)

    def test_another_program_a_relative_path_a_second_gh_and_extra_arguments_are_still_dropped(self):
        other = os.path.join(self.account, "gh")
        write(self.account, "gh", FAKE_GH)
        os.chmod(other, 0o755)
        for helper in (f"!{other} auth git-credential", "!./gh auth git-credential", f"!{self.gh} auth git-credential x",
                       f"!{self.gh} auth x", f"!{self.program} auth git-credential", f"!{self.gh}"):
            with self.subTest(helper=helper):
                self.assertEqual(self.passed(helper), [])

    def test_an_empty_reset_and_the_gh_helper_print_no_not_passed_line(self):
        self.git("remote", "add", "origin", "https://x.invalid/specs.git", repo=self.specs)
        self.account_config(f"[credential \"https://gist.github.com\"]\n\thelper =\n\thelper = !{self.gh} auth git-credential\n")
        self.assertEqual(self.notice(), "")

    def test_a_passed_gh_helper_finds_its_login_although_xdg_is_null(self):
        self.account_config(f"[credential]\n\thelper = !{self.gh} auth git-credential\n")
        loop_paths.ACCOUNT.clear()
        done = loop_paths.run_in(self.specs, ["credential", "fill"], input="protocol=https\nhost=github.com\n\n",
                                 capture_output=True, text=True, check=False,
                                 env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
        self.assertIn("password=secret", done.stdout + done.stderr)

    def test_no_gh_folder_is_given_when_no_gh_helper_was_passed(self):
        self.account_config("[credential]\n\thelper = store\n")
        loop_paths.ACCOUNT.clear()
        loop_paths_gh.PASSED.clear()
        loop_paths.account_args(loop_paths.specs_top(self.specs))
        self.assertNotIn("GH_CONFIG_DIR", loop_paths.specs_env())


if __name__ == "__main__":
    unittest.main()
