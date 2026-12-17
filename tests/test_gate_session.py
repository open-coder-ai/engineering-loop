"""gate_session: the specs repo an item session owns is read only from the launch environment and the person's saved
link, never from the checkout. The module had no tests of its own."""
import os
import sys
import tempfile
from unittest import mock

from helpers import RepoCase, SCRIPTS, run_script

sys.path.insert(0, SCRIPTS)
import gate_session  # noqa: E402
import loop_paths  # noqa: E402


class OwnSpecs(RepoCase):
    """A production repo, a specs repo, a loop home, and the two places a session's specs repo can be named."""

    def setUp(self):
        """Make the specs repo and an empty loop home."""
        super().setUp()
        self.specs, self.folder = self.specs_repo()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = os.path.realpath(home.name)
        self.env = {loop_paths.ENV_HOME: self.home}

    def settings(self, **extra):
        """Set the environment of a session: the loop home, and no specs variable unless one is given."""
        patched = mock.patch.dict(os.environ, {**self.env, **extra})
        patched.start()
        self.addCleanup(patched.stop)
        if loop_paths.ENV_SPECS not in extra:
            os.environ.pop(loop_paths.ENV_SPECS, None)

    def link(self):
        """Save the person's link from this production repo to the specs repo, as `loop_paths.py set` does."""
        code, out, err = run_script("loop_paths.py", "set", "--specs", self.specs, cwd=self.repo,
                                    env={**self.env, "HOME": self.home})
        self.assertEqual(code, 0, out + err)

    def test_the_launch_environment_names_the_specs_repo_as_a_real_path(self):
        self.settings(**{loop_paths.ENV_SPECS: self.specs})
        self.assertEqual(gate_session.own_specs(self.repo), {os.path.realpath(self.specs)})
        self.assertEqual(gate_session.own_specs(None), {os.path.realpath(self.specs)})

    def test_the_saved_link_names_it_for_the_production_repo_it_was_saved_for(self):
        self.settings()
        self.link()
        self.assertEqual(gate_session.own_specs(self.repo), {os.path.realpath(self.specs)})

    def test_nothing_set_and_a_folder_that_is_no_repo_give_none(self):
        self.settings()
        self.assertEqual(gate_session.own_specs(self.repo), set())
        with tempfile.TemporaryDirectory() as elsewhere:
            self.assertEqual(gate_session.own_specs(elsewhere), set())

    def test_the_specs_repo_is_the_sessions_own_and_another_repo_or_a_plain_folder_is_not(self):
        self.settings(**{loop_paths.ENV_SPECS: self.specs})
        self.assertTrue(gate_session.is_own_specs(self.specs, self.repo))
        self.assertFalse(gate_session.is_own_specs(self.repo, self.repo))
        with tempfile.TemporaryDirectory() as elsewhere:
            self.assertFalse(gate_session.is_own_specs(elsewhere, self.repo))
        self.assertFalse(gate_session.is_own_specs(os.path.join(self.repo, "missing"), self.repo))

    def test_a_checkout_cannot_name_its_own_specs_repo(self):
        """A file the checkout holds is not read: only the environment and the saved link name a specs repo."""
        self.settings()
        with open(os.path.join(self.repo, "engineering-loop.md"), "w", encoding="utf-8") as handle:
            handle.write(f"- Specs repo: {self.specs}\n")
        self.assertEqual(gate_session.own_specs(self.repo), set())
        self.assertFalse(gate_session.is_own_specs(self.specs, self.repo))
