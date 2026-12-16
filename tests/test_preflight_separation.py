"""preflight.separation_lines: report-only lines on whether the loop's state is separated from preflight's identity."""
import errno
import json
import os
import stat
import sys
import tempfile
import types
import unittest
from unittest import mock

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import preflight  # noqa: E402
from preflight_patch import patch_preflight  # noqa: E402

ROOT = hasattr(os, "geteuid") and os.geteuid() == 0
DENIED = PermissionError(errno.EACCES, "Permission denied")
SECRET = "sk-sentinel-secret-value-0451"


class Separation(unittest.TestCase):
    """Three folders (loop home, specs folder, plugin directory) in a temporary tree."""

    def setUp(self):
        """Make the tree and point the loop home and the plugin directory at it."""
        tree = tempfile.TemporaryDirectory()
        self.addCleanup(self.cleanup, tree)
        self.top = os.path.realpath(tree.name)
        self.home, self.specs, self.plugin = (os.path.join(self.top, name) for name in ("home", "specs", "plugin"))
        for folder in (self.home, self.specs, os.path.join(self.plugin, "scripts")):
            os.makedirs(folder)
        patches = (mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": self.home}),
                   patch_preflight("HERE", os.path.join(self.plugin, "scripts")))
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def cleanup(self, tree):
        """Make every folder writable again, then remove the tree."""
        for folder, _, _ in os.walk(self.top):
            os.chmod(folder, 0o700)
        tree.cleanup()

    def lines(self, folder=None):
        """Return separation_lines for the specs folder."""
        return preflight.separation_lines({"folder": self.specs if folder is None else folder})

    def summary(self, lines):
        """Return the verdict word of the last line."""
        return lines[-1].split(";")[0].removeprefix("separation: ")

    def test_every_folder_writable_is_not_separated(self):
        lines = self.lines()
        self.assertEqual(self.summary(lines), "not separated", lines)
        names = ("loop home", "specs folder", "plugin directory")
        self.assertEqual([line for line in lines if line.startswith("state probe")],
                         [f"state probe {name}: writable" for name in names])

    def test_one_writable_folder_is_enough_to_not_be_separated(self):
        with patch_preflight("probe_writable", side_effect=["not writable (EACCES)", "writable",
                                                                         "not writable (EROFS)"]):
            self.assertEqual(self.summary(self.lines()), "not separated")

    def test_nothing_writable_is_separated_and_names_the_errno(self):
        with mock.patch.object(preflight.os, "open", side_effect=DENIED):
            lines = self.lines()
        self.assertEqual(self.summary(lines), "separated", lines)
        self.assertIn("state probe plugin directory: not writable (EACCES)", lines)

    @unittest.skipIf(ROOT, "running as root: chmod 0500 does not stop root, so a real unwritable folder cannot be made")
    @unittest.skipUnless(hasattr(os, "geteuid"), "no uid on this platform")
    def test_unwritable_folders_by_mode_are_not_writable(self):
        for folder in (self.home, self.specs, os.path.join(self.plugin, "scripts"), self.plugin):
            os.chmod(folder, 0o500)
        lines = self.lines()
        self.assertEqual(self.summary(lines), "separated", lines)
        self.assertIn("state probe loop home: not writable (EACCES)", lines)
        self.assertIn("mode 0500", lines[0])

    def test_a_missing_loop_home_is_unmeasured_and_is_not_created(self):
        os.rmdir(self.home)
        with mock.patch.object(preflight.os, "open", side_effect=DENIED):
            lines = self.lines()
        self.assertIn("state probe loop home: unmeasured (folder does not exist)", lines)
        self.assertEqual(self.summary(lines), "unmeasured")
        self.assertFalse(os.path.exists(self.home))

    def test_a_platform_without_uids_is_unmeasured(self):
        with patch_preflight("os", types.SimpleNamespace(name="nt", geteuid=lambda: 0)):  # even a system that has a uid
            self.assertEqual(preflight.uid_line(), f"state loop home owner: {preflight.NO_UID}")
        saved = getattr(os, "geteuid", None)  # Windows has none to remove
        if saved:
            del os.geteuid
        try:
            self.assertEqual(self.lines()[0], "state loop home owner: unmeasured (no uid on this platform)")
        finally:
            if saved:
                os.geteuid = saved

    @unittest.skipUnless(hasattr(os, "geteuid"), "no uid on this platform")
    def test_the_owner_uid_and_mode_are_reported(self):
        os.chmod(self.home, 0o700)
        with mock.patch.object(preflight.os, "geteuid", return_value=os.stat(self.home).st_uid + 1):
            self.assertIn("another uid than preflight", self.lines()[0])
        self.assertIn("the same uid as preflight", self.lines()[0])
        self.assertIn("mode 0700", self.lines()[0])

    def test_the_summary_says_detection_not_enforcement(self):
        self.assertTrue(self.lines()[-1].endswith(
            "; detection, not enforcement: this reports the identity preflight runs as, not an item session's"))

    def test_no_environment_value_is_printed_only_names(self):
        env = {"EL_SENTINEL_TOKEN": SECRET, "GH_SENTINEL": SECRET, "CLAUDE_CODE_REMOTE": SECRET, "PLAIN": SECRET}
        with mock.patch.dict(os.environ, env):
            text = "\n".join(self.lines())
        self.assertNotIn(SECRET, text)
        self.assertIn("CLAUDE_CODE_REMOTE set", text)
        self.assertIn("EL_SENTINEL_TOKEN", text)
        self.assertIn("GH_SENTINEL", text)
        self.assertNotIn("PLAIN", text)

    def test_remote_flag_reads_not_set_when_absent(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("CLAUDE_CODE_REMOTE", None)
            self.assertIn("CLAUDE_CODE_REMOTE not set", "\n".join(self.lines()))

    def test_probes_leave_no_file_and_touch_no_existing_one(self):
        before = {}
        for folder in (self.home, self.specs, os.path.join(self.plugin, "scripts")):
            with open(os.path.join(folder, "keep.txt"), "w", encoding="utf-8") as handle:
                handle.write("original")
            before[folder] = os.listdir(folder)
        self.lines()
        for folder, names in before.items():
            self.assertEqual(os.listdir(folder), names)
            with open(os.path.join(folder, "keep.txt"), encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "original")

    def test_a_probe_never_overwrites_a_file_that_has_its_name(self):
        name = f".preflight-probe-{os.getpid()}-{'ab' * 16}"
        with open(os.path.join(self.specs, name), "w", encoding="utf-8") as handle:
            handle.write("original")
        with mock.patch.object(preflight.uuid, "uuid4", return_value=mock.Mock(hex="ab" * 16)):
            self.assertEqual(preflight.probe_writable(self.specs), "not writable (EEXIST)")
        with open(os.path.join(self.specs, name), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "original")

    def live_driver(self):
        """Record a driver lock held by this very process (so it is live) in the loop home."""
        run = os.path.join(self.home, "project-run")
        os.makedirs(run)
        with open(os.path.join(run, "demo.lock"), "w", encoding="utf-8") as handle:
            json.dump({"pid": os.getpid(), "start": preflight.project_run.start_time(os.getpid())}, handle)

    def test_a_live_driver_means_no_file_is_made_in_the_plugin_directory(self):
        self.live_driver()
        made = []
        real = os.open
        with mock.patch.object(preflight.os, "open", side_effect=lambda path, *a: made.append(path) or real(path, *a)):
            lines = self.lines()
        self.assertIn("state probe plugin directory: unmeasured (a run is live: a probe file would change the plugin "
                      "pin)", lines)
        self.assertFalse([path for path in made if path.startswith(self.plugin)], made)
        self.assertEqual(os.listdir(self.plugin), ["scripts"])
        self.assertEqual(self.summary(lines), "not separated")  # the loop home and specs probes are writable

    def test_a_live_driver_with_the_other_probes_refused_reads_unmeasured_never_separated(self):
        self.live_driver()
        with mock.patch.object(preflight.os, "open", side_effect=DENIED):
            self.assertEqual(self.summary(self.lines()), "unmeasured")

    def test_a_probe_file_that_cannot_be_removed_is_named_with_the_pin_warning(self):
        with mock.patch.object(preflight.os, "unlink", side_effect=PermissionError(errno.EACCES, "denied")):
            lines = self.lines()
        [line] = [line for line in lines if line.startswith("state probe plugin directory")]
        [left] = [name for name in os.listdir(self.plugin) if name.startswith(".preflight-probe-")]
        self.assertIn(os.path.join(self.plugin, left), line)
        self.assertIn("the plugin pin will no longer match until it is deleted", line)
        self.assertEqual(self.summary(lines), "not separated")

    def test_the_pin_walk_includes_dot_files(self):
        """Measured here: project_trust hashes a dot-file in the plugin folder, so a leftover probe changes the pin."""
        with open(os.path.join(self.plugin, ".preflight-probe-x"), "w", encoding="utf-8") as handle:
            handle.write("x")
        names = [os.path.basename(path) for path in preflight.project_run.project_trust.plugin_files(self.plugin)]
        self.assertIn(".preflight-probe-x", names)

    def test_the_exit_code_is_the_same_with_and_without_the_lines(self):
        for found, code in ((["pass"], 0), (["pass", "fail"], 1)):
            codes = []
            for lines in ([], self.lines()):
                with mock.patch.object(preflight, "build_context", return_value={"folder": self.specs}), \
                        mock.patch.object(preflight, "run_checks", return_value=found), \
                        mock.patch.object(preflight, "report_rules", return_value=[]), \
                        mock.patch.object(preflight, "token_rights", return_value=[]), \
                        mock.patch.object(preflight, "separation_lines", return_value=lines), \
                        mock.patch("builtins.print"):
                    codes.append(preflight.main(["check"]))
            self.assertEqual(codes, [code, code])

    def test_the_lines_print_before_the_summary_and_after_the_token_line(self):
        out = []
        with mock.patch.object(preflight, "build_context", return_value={"folder": self.specs}), \
                mock.patch.object(preflight, "run_checks", return_value=["pass"]), \
                mock.patch.object(preflight, "report_rules", return_value=["rule x"]), \
                mock.patch.object(preflight, "token_rights", return_value=["token: unmeasured"]), \
                mock.patch("builtins.print", side_effect=lambda *a, **k: out.append(a[0])):
            preflight.main(["check"])
        self.assertEqual(out[:2], ["rule x", "token: unmeasured"])
        self.assertTrue(out[2].startswith("state loop home owner"))
        self.assertTrue(out[-2].startswith("separation: "))
        self.assertTrue(out[-1].startswith("preflight: "))


if __name__ == "__main__":
    unittest.main()
