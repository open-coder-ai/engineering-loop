"""Tests the version check: must-rise while the phase is open, pinned to one version while it is frozen."""
import importlib.util
import json
import os
import subprocess
import tempfile
import unittest
import helpers  # noqa: F401  (sets the suite's own HOME and git config)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("build_packaging", os.path.join(ROOT, "tools", "build_packaging.py"))
packaging = importlib.util.module_from_spec(spec)
spec.loader.exec_module(packaging)
MANIFEST = '{"version": "1.0.0"}\n'
PHASE = "tools/release_phase.json"


def phase_text(phase, frozen="1.0.0"):
    """Return the text of a phase file."""
    return '{"release_phase": "%s", "frozen_version": "%s"}\n' % (phase, frozen)


class Repo(unittest.TestCase):
    """A throwaway repo whose main holds a plugin at 1.0.0; subclasses set the phase."""

    phase = "open"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.addCleanup(self.tmp.cleanup)
        self.git("init", "-q", "-b", "main")
        self.write("plugins/engineering-loop/.claude-plugin/plugin.json", MANIFEST)
        self.write("plugins/engineering-loop/scripts/a.py", "a = 1\n")
        self.write("other.txt", "x\n")
        self.write(PHASE, phase_text(self.phase))
        self.commit("base")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.git("checkout", "-q", "-b", "work")

    def git(self, *args):
        """Run git in the throwaway repo."""
        subprocess.run(["git", "-C", self.root, "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True,
                       capture_output=True)

    def write(self, path, text):
        """Write a file in the throwaway repo."""
        full = os.path.join(self.root, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as handle:
            handle.write(text)

    def commit(self, message):
        """Commit everything."""
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)


class OpenPhase(Repo):
    """The open phase: a plugin change must raise the version."""

    def test_a_plugin_change_without_a_bump_fails_and_names_file_and_field(self):
        self.write("plugins/engineering-loop/scripts/a.py", "a = 2\n")
        self.commit("change")
        status, message = packaging.version_check(self.root, "origin/main")
        self.assertEqual(status, "fail")
        self.assertIn("plugins/engineering-loop/scripts/a.py", message)
        self.assertIn('"version" in plugins/engineering-loop/.claude-plugin/plugin.json', message)

    def test_a_plugin_change_with_a_bump_passes(self):
        self.write("plugins/engineering-loop/scripts/a.py", "a = 2\n")
        self.write("plugins/engineering-loop/.claude-plugin/plugin.json", '{"version": "1.0.1"}\n')
        self.commit("change")
        self.assertEqual(packaging.version_check(self.root, "origin/main")[0], "ok")

    def test_a_change_outside_the_plugin_passes(self):
        self.write("other.txt", "y\n")
        self.commit("change")
        self.assertEqual(packaging.version_check(self.root, "origin/main")[0], "ok")

    def test_main_against_itself_passes(self):
        self.assertEqual(packaging.version_check(self.root, "origin/main")[0], "ok")

    def test_no_base_ref_skips(self):
        status, message = packaging.version_check(self.root, "origin/nowhere")
        self.assertEqual(status, "skip")
        self.assertIn("skipped", message)

    def test_an_explicit_missing_base_fails(self):
        status, message = packaging.version_check(self.root, "origin/nowhere", explicit=True)
        self.assertEqual(status, "fail")
        self.assertIn("failed", message)

    def test_a_version_that_goes_down_fails_and_names_both_versions(self):
        self.write("plugins/engineering-loop/.claude-plugin/plugin.json", '{"version": "0.9.0"}\n')
        self.commit("change")
        status, message = packaging.version_check(self.root, "origin/main")
        self.assertEqual(status, "fail")
        self.assertIn("has 1.0.0, found 0.9.0", message)

    def test_dotted_numbers_compare_as_numbers(self):
        self.write("plugins/engineering-loop/.claude-plugin/plugin.json", '{"version": "1.0.10"}\n')
        self.commit("change")
        self.assertEqual(packaging.version_check(self.root, "origin/main")[0], "ok")

    def test_a_pre_release_or_a_short_version_is_refused_and_a_plain_patch_step_passes(self):
        for version in ("1.0.1-rc.1", "1.0.1rc1", "1.1", "v1.0.1", "1.0.1.0", ""):
            with self.subTest(version=version):
                self.write("plugins/engineering-loop/.claude-plugin/plugin.json", '{"version": "%s"}\n' % version)
                self.commit("change " + version)
                status, message = packaging.version_check(self.root, "origin/main")
                self.assertEqual(status, "fail")
                self.assertIn("three dotted numbers", message)
        self.write("plugins/engineering-loop/.claude-plugin/plugin.json", '{"version": "1.0.1"}\n')
        self.commit("plain")
        self.assertEqual(packaging.version_check(self.root, "origin/main")[0], "ok")

    def test_no_git_skips_by_default_and_fails_when_explicit(self):
        original = packaging.subprocess.run
        self.addCleanup(setattr, packaging.subprocess, "run", original)

        def broken(*args, **kwargs):
            raise FileNotFoundError("git")
        packaging.subprocess.run = broken
        self.assertEqual(packaging.version_check(self.root, "origin/main")[0], "skip")
        self.assertEqual(packaging.version_check(self.root, "origin/main", explicit=True)[0], "fail")

    def test_an_unknown_phase_fails(self):
        self.write(PHASE, phase_text("later"))
        self.assertEqual(packaging.version_check(self.root, "origin/main")[0], "fail")


class FrozenPhase(Repo):
    """The same repo with the phase frozen at 1.0.0: only that version passes, a change needs no rise."""

    phase = "frozen"

    def test_a_plugin_change_with_the_version_unchanged_passes(self):
        self.write("plugins/engineering-loop/scripts/a.py", "a = 2\n")
        self.commit("change")
        status, message = packaging.version_check(self.root, "origin/main")
        self.assertEqual((status, "frozen at 1.0.0" in message), ("ok", True))

    def test_a_different_version_fails_and_names_the_file_to_unfreeze(self):
        for found in ("1.0.1", "0.9.0"):
            with self.subTest(found=found):
                self.write("plugins/engineering-loop/.claude-plugin/plugin.json", '{"version": "%s"}\n' % found)
                status, message = packaging.version_check(self.root, "origin/main")
                self.assertEqual(status, "fail")
                self.assertIn("frozen at 1.0.0 until release preparation", message)
                self.assertIn(f"found {found}", message)
                self.assertIn(PHASE, message)

    def test_an_unresolved_base_is_skipped_by_default_and_fails_when_explicit(self):
        self.assertEqual(packaging.version_check(self.root, "origin/nowhere")[0], "ok")
        self.assertEqual(packaging.version_check(self.root, "origin/nowhere", explicit=True)[0], "fail")

    def test_a_head_frozen_at_another_version_than_a_frozen_base_fails_naming_both(self):
        self.write(PHASE, phase_text("frozen", "2.0.0"))
        self.write("plugins/engineering-loop/.claude-plugin/plugin.json", '{"version": "2.0.0"}\n')
        self.commit("refreeze")
        status, message = packaging.version_check(self.root, "origin/main")
        self.assertEqual(status, "fail")
        self.assertIn("1.0.0", message)
        self.assertIn("2.0.0", message)
        self.assertIn(PHASE, message)

    def test_opening_the_phase_with_a_rise_passes(self):
        self.write(PHASE, phase_text("open"))
        self.write("plugins/engineering-loop/.claude-plugin/plugin.json", '{"version": "1.1.0"}\n')
        self.commit("release preparation")
        self.assertEqual(packaging.version_check(self.root, "origin/main")[0], "ok")

    def test_a_base_without_a_phase_file_passes(self):
        self.git("checkout", "-q", "main")
        self.git("rm", "-q", PHASE)
        self.commit("main has no phase file")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.git("checkout", "-q", "work")
        self.git("merge", "-q", "-s", "ours", "--no-edit", "main")
        self.assertEqual(packaging.version_check(self.root, "origin/main")[0], "ok")


class BadPhaseFile(Repo):
    """A phase file that is missing or unusable fails in one line that names it."""

    def assert_one_line_failure(self):
        """The check fails with a single line that names the phase file."""
        status, message = packaging.version_check(self.root, "origin/main")
        self.assertEqual(status, "fail")
        self.assertIn(PHASE, message)
        self.assertNotIn("\n", message)

    def test_a_missing_file(self):
        os.remove(os.path.join(self.root, PHASE))
        self.assert_one_line_failure()

    def test_an_empty_file(self):
        self.write(PHASE, "")
        self.assert_one_line_failure()

    def test_malformed_json(self):
        self.write(PHASE, "{not json")
        self.assert_one_line_failure()

    def test_not_an_object(self):
        self.write(PHASE, "[1, 2]\n")
        self.assert_one_line_failure()

    def test_a_missing_frozen_version(self):
        self.write(PHASE, '{"release_phase": "frozen"}\n')
        self.assert_one_line_failure()

    def test_a_missing_release_phase(self):
        self.write(PHASE, '{"frozen_version": "1.0.0"}\n')
        self.assert_one_line_failure()


class TheRepoPhase(unittest.TestCase):
    """The phase file this repository ships."""

    def test_the_shipped_phase_file_holds_the_manifest_version_while_frozen(self):
        phase, frozen = packaging.phase(ROOT)
        self.assertIn(phase, ("frozen", "open"))
        if phase == "frozen":
            manifest = os.path.join(ROOT, "plugins", "engineering-loop", ".claude-plugin", "plugin.json")
            with open(manifest, encoding="utf-8") as handle:
                self.assertEqual(json.load(handle)["version"], frozen)

    def test_while_open_the_frozen_version_is_a_plain_number_not_above_the_manifest(self):
        phase, frozen = packaging.phase(ROOT)
        if phase != "open":
            self.skipTest("the phase is frozen: the test above holds the version to it")
        manifest = os.path.join(ROOT, "plugins", "engineering-loop", ".claude-plugin", "plugin.json")
        with open(manifest, encoding="utf-8") as handle:
            version = json.load(handle)["version"]
        self.assertLessEqual(packaging.numbers(frozen), packaging.numbers(version), "frozen_version is stale or ahead")

    def test_the_phase_is_open_so_a_plugin_change_must_raise_the_version(self):
        phase, _ = packaging.phase(ROOT)
        self.assertEqual(phase, "open")

    def test_this_checkout_raises_the_version_when_it_changes_the_plugin_against_origin_main(self):
        if packaging.merge_base(ROOT, "origin/main") is None:
            self.skipTest("no origin/main ref or no git here, so there is no base to compare the version with")
        status, message = packaging.version_check(ROOT, "origin/main", True)
        self.assertEqual(status, "ok", message)


if __name__ == "__main__":
    unittest.main()
