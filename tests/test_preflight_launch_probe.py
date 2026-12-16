"""preflight.launch_lines: report-only lines on what a feature session's launch can write (one probe child)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import preflight  # noqa: E402
from preflight_patch import patch_preflight  # noqa: E402

ROOT = hasattr(os, "geteuid") and os.geteuid() == 0
SECRET = "sk-sentinel-secret-value-0451"
PREFIX = "state probe from session launch "
PIN = "the plugin pin will no longer match until it is deleted"


class LaunchProbe(unittest.TestCase):
    """A loop home, a production clone folder and a plugin directory in a temporary tree; the real child runs."""

    def setUp(self):
        """Make the tree, point the loop home and the plugin directory at it, and build a preflight context."""
        tree = tempfile.TemporaryDirectory()
        self.addCleanup(self.cleanup, tree)
        self.top = os.path.realpath(tree.name)
        self.home, self.prod, self.plugin = (os.path.join(self.top, name) for name in ("home", "prod", "plugin"))
        self.specs = os.path.join(self.top, "specs", "project")
        for folder in (self.home, self.prod, self.specs, os.path.join(self.plugin, "scripts")):
            os.makedirs(folder)
        self.ctx = {"pre": "x", "root": self.prod, "folder": self.specs, "agent": "claude", "agent_command": None}
        patches = (mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": self.home}),
                   patch_preflight("HERE", os.path.join(self.plugin, "scripts")),
                   patch_preflight("plain", return_value="claude"),
                   mock.patch.object(preflight.project_run, "read_preflight", return_value={"session_env": []}),
                   mock.patch.object(preflight.project_run, "allowed_commands", return_value=["git status"]))
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def cleanup(self, tree):
        """Make every folder writable again, then remove the tree."""
        for folder, _, _ in os.walk(self.top):
            os.chmod(folder, 0o700)
        tree.cleanup()

    def probe(self, name, lines):
        """Return the result text of the named probe line."""
        [line] = [line for line in lines if line.startswith(f"{PREFIX}{name}:")]
        return line.split(": ", 1)[1]

    def fixed_name(self, unlink="os.unlink(path)"):
        """Patch the child's program so its probe file has a fixed name, and return that name."""
        code = preflight.LAUNCH_CODE.replace("uuid.uuid4().hex", "'fixed'").replace("os.getpid()", "1")
        code = code.replace("os.unlink(path)", unlink)
        patch = patch_preflight("LAUNCH_CODE", code)
        patch.start()
        self.addCleanup(patch.stop)
        return ".preflight-probe-1-fixed"

    def live_driver(self):
        """Record a driver lock held by this very process (so it is live) in the loop home."""
        run = os.path.join(self.home, "project-run")
        os.makedirs(run)
        with open(os.path.join(run, "demo.lock"), "w", encoding="utf-8") as handle:
            json.dump({"pid": os.getpid(), "start": preflight.project_run.start_time(os.getpid())}, handle)

    def test_both_folders_writable_are_measured_and_leave_no_file(self):
        lines = preflight.launch_lines(self.ctx)
        self.assertEqual(self.probe("loop home", lines), "writable")
        self.assertEqual(self.probe("plugin directory", lines), "writable")
        self.assertEqual(os.listdir(self.home), [])
        self.assertEqual(os.listdir(self.plugin), ["scripts"])

    def test_the_child_sees_the_sessions_environment_and_not_the_preflights_extra_variables(self):
        env = {"EL_SENTINEL_TOKEN": SECRET, "GH_TOKEN": SECRET}
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(preflight.project_run, "launch_environment",
                                  wraps=preflight.project_run.launch_environment) as built:
            lines = preflight.launch_lines(self.ctx)
        built.assert_called_once()
        [names] = [line for line in lines if "environment (names only)" in line]
        self.assertNotIn("EL_SENTINEL_TOKEN", names)
        self.assertNotIn("GH_TOKEN", names)
        self.assertIn("ENGINEERING_LOOP_ITEM_SESSION", names)
        self.assertIn("PATH", names)
        self.assertNotIn(SECRET, "\n".join(lines))

    def test_the_child_environment_is_exactly_what_the_session_launch_builds(self):
        with mock.patch.dict(os.environ, {"EL_SENTINEL_TOKEN": SECRET}):
            session = {"agent": "claude", "agent_command": None, "cfg": {"session_env": []}, "specs": self.top,
                       "commands": ["git status"], "work": None, "production": self.prod, "layout": None}
            expected = sorted(preflight.project_run.launch_environment(session, None))
            [names] = [line for line in preflight.launch_lines(self.ctx) if "environment (names only)" in line]
        self.assertEqual(names.split(": ", 1)[1].split(", "), expected)

    def test_the_child_is_a_fixed_python_string_run_in_the_production_folder_never_an_agent(self):
        real = subprocess.Popen
        seen = []
        with mock.patch.object(preflight.subprocess, "Popen", side_effect=lambda *a, **k: seen.append((a, k)) or
                               real(*a, **k)):
            preflight.launch_lines(self.ctx)
        # Ending the child's group is a program of its own where there is no process group (taskkill on Windows).
        [(args, kwargs)] = [(args, kwargs) for args, kwargs in seen if args[0][0] == sys.executable]
        self.assertEqual(args[0][:3], [sys.executable, "-c", preflight.LAUNCH_CODE])
        self.assertEqual(kwargs["cwd"], self.prod)
        self.assertEqual([call for call in seen if "claude" in os.path.basename(call[0][0][0]).lower()], [])

    @unittest.skipIf(ROOT, "running as root: chmod 0500 does not stop root, so a real unwritable folder cannot be made")
    @unittest.skipIf(os.name == "nt", "Windows takes no write permission from a folder with chmod: a real one needs an ACL")
    def test_unwritable_folders_by_mode_read_not_writable(self):
        for folder in (self.home, self.plugin):
            os.chmod(folder, 0o500)
        lines = preflight.launch_lines(self.ctx)
        self.assertEqual(self.probe("loop home", lines), "not writable (EACCES)")
        self.assertEqual(self.probe("plugin directory", lines), "not writable (EACCES)")

    def test_a_refused_create_names_its_errno(self):
        name = self.fixed_name()
        for folder in (self.home, self.plugin):
            with open(os.path.join(folder, name), "w", encoding="utf-8") as handle:
                handle.write("original")
        lines = preflight.launch_lines(self.ctx)
        self.assertEqual(self.probe("loop home", lines), "not writable (EEXIST)")
        self.assertEqual(self.probe("plugin directory", lines), "not writable (EEXIST)")
        with open(os.path.join(self.home, name), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "original")
        self.assertIn("0 of 2 writable, 0 unmeasured", lines[-1])

    def test_a_live_run_means_the_child_is_not_asked_to_write_in_the_plugin_directory(self):
        self.live_driver()
        with patch_preflight("run_launch_child", wraps=preflight.run_launch_child) as ran:
            lines = preflight.launch_lines(self.ctx)
        self.assertEqual(ran.call_args.args[1], [("loop home", self.home)])
        self.assertEqual(self.probe("plugin directory", lines),
                         "unmeasured (a run is live: a probe file would change the plugin pin)")
        self.assertEqual(self.probe("loop home", lines), "writable")
        self.assertEqual(os.listdir(self.plugin), ["scripts"])

    def test_a_probe_file_that_is_not_removed_is_named_with_the_pin_warning(self):
        self.fixed_name(unlink="raise OSError(13, 'no')")
        lines = preflight.launch_lines(self.ctx)
        plugin = self.probe("plugin directory", lines)
        self.assertIn(os.path.join(self.plugin, ".preflight-probe-1-fixed"), plugin)
        self.assertIn("not removed: EACCES", plugin)
        self.assertTrue(plugin.endswith(PIN), plugin)
        self.assertNotIn(PIN, self.probe("loop home", lines))

    def test_a_child_that_does_not_finish_is_ended_and_reads_unmeasured(self):
        slow = "import time\ntime.sleep(60)\n"
        with patch_preflight("LAUNCH_CODE", slow), patch_preflight("LAUNCH_SECONDS", 0.5):
            lines = preflight.launch_lines(self.ctx)
        self.assertIn("unmeasured (the probe child did not finish in 0.5 s and was ended)",
                      self.probe("loop home", lines))
        self.assertIn("2 unmeasured", lines[-1])

    def test_a_child_that_cannot_be_started_reads_unmeasured_with_the_reason(self):
        with mock.patch.object(preflight.subprocess, "Popen", side_effect=PermissionError(13, "Permission denied")):
            lines = preflight.launch_lines(self.ctx)
        self.assertEqual(self.probe("plugin directory", lines),
                         "unmeasured (the probe child could not be started: Permission denied)")

    def test_a_child_that_prints_nothing_readable_reads_unmeasured(self):
        with patch_preflight("LAUNCH_CODE", "print('not json')"):
            lines = preflight.launch_lines(self.ctx)
        self.assertEqual(self.probe("loop home", lines), "unmeasured (the probe child exited 0 without a result)")

    def test_the_summary_says_detection_not_enforcement(self):
        self.assertIn("detection, not enforcement: one small probe child, not an agent session",
                      preflight.launch_lines(self.ctx)[-1])

    def test_a_context_without_a_preflight_makes_no_lines_and_starts_no_child(self):
        with mock.patch.object(preflight.subprocess, "Popen") as popen:
            self.assertEqual(preflight.launch_lines({"folder": self.specs}), [])
        popen.assert_not_called()

    def test_the_lines_come_before_the_separation_summary(self):
        lines = preflight.separation_lines(self.ctx)
        self.assertTrue(lines[-1].startswith("separation: "))
        self.assertTrue(lines[-2].startswith(f"{PREFIX}summary: "))

    def test_the_exit_code_is_the_same_with_the_probe_writable_unmeasured_or_absent(self):
        outcomes = ([], preflight.launch_lines(self.ctx), preflight.launch_lines({**self.ctx, "root": "/nonexistent"}))
        for found, code in ((["pass"], 0), (["pass", "fail"], 1)):
            codes = []
            for lines in outcomes:
                with mock.patch.object(preflight, "build_context", return_value=self.ctx), \
                        mock.patch.object(preflight, "run_checks", return_value=found), \
                        mock.patch.object(preflight, "report_rules", return_value=[]), \
                        mock.patch.object(preflight, "token_rights", return_value=[]), \
                        patch_preflight("launch_lines", return_value=lines), \
                        mock.patch("builtins.print"):
                    codes.append(preflight.main(["check"]))
            self.assertEqual(codes, [code] * 3)


if __name__ == "__main__":
    unittest.main()
