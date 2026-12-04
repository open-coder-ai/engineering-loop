"""Tests for project_run.py: the optional `Permissions:` preflight line and the mode word in each session's argv."""
import json
import os
import pathlib
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402
import project_verify  # noqa: E402
from test_project_run import preflight  # noqa: E402

TEMPLATE = os.path.join(os.path.dirname(SCRIPTS), "skills", "rules", "templates", "project-preflight.md")


def mode_of(argv):
    """Return the word after --permission-mode."""
    return argv[argv.index("--permission-mode") + 1]


class Argv(unittest.TestCase):
    """The mode word comes from the vendor entry; everything else on the command line stays the same."""

    def test_strict_and_the_default_are_dont_ask_and_auto_is_auto(self):
        self.assertEqual(mode_of(project_run.session_argv("claude", "p", ["git status"])), "dontAsk")
        self.assertEqual(mode_of(project_run.session_argv("claude", "p", ["git status"], permissions="strict")),
                         "dontAsk")
        self.assertEqual(mode_of(project_run.session_argv("claude", "p", ["git status"], permissions="auto")), "auto")

    def test_auto_keeps_the_settings_file_the_added_folder_and_the_session_id(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            where = os.path.join(tmp, "s.settings.json")
            both = [project_run.session_argv("claude", "p", ["git status"], add_dir=tmp, settings=where,
                                             session_id="6c10ec8f-4129-47da-a649-f3909c399a4a", permissions=mode)
                    for mode in ("strict", "auto")]
            with open(where, encoding="utf-8") as handle:
                self.assertIn("Bash(git status *)", json.load(handle)["permissions"]["allow"])
        strict, auto = both
        self.assertEqual([word for word in auto if word != "auto"], [word for word in strict if word != "dontAsk"])
        for flag in ("--settings", "--add-dir", "--session-id"):
            self.assertIn(flag, auto)

    def test_the_mode_word_lives_in_the_vendor_entry_not_in_the_driver(self):
        with open(project_run.__file__, encoding="utf-8") as handle:
            self.assertNotIn("dontAsk", handle.read())
        entry = json.loads(pathlib.Path(project_run.HEADLESS).read_text(encoding="utf-8"))["claude"]
        self.assertEqual(entry["permission_modes"], {"strict": "dontAsk", "auto": "auto"})
        self.assertIn("auto mode measured working headless with the gate on 2026-11-25", entry["basis"])

    def test_an_agent_command_override_has_no_mode_word(self):
        argv = project_run.session_argv("claude", "p", ["git status"], "echo __PROMPT__", permissions="auto")
        self.assertNotIn("auto", argv)


class Line(unittest.TestCase):
    """Permissions: an optional line, `auto` or `strict`."""

    def test_the_default_is_auto_and_both_words_parse(self):
        self.assertEqual(project_run.read_preflight(preflight())["permissions"], "auto")  # owner, 2026-12-01
        self.assertEqual(project_run.permission_mode(None), "auto")
        self.assertEqual(project_run.read_preflight(preflight(Permissions="strict"))["permissions"], "strict")
        for value, mode in (("auto", "auto"), ("[auto]", "auto"), ("Strict", "strict"), ("`strict`", "strict")):
            self.assertEqual(project_run.read_preflight(preflight(Permissions=value))["permissions"], mode, value)

    def test_any_other_value_is_refused_with_the_value_named(self):
        for bad in ("yolo", "", "dontAsk", "bypassPermissions", "auto strict", "[n]"):
            with self.assertRaises(project_run.Refused, msg=bad) as caught:
                project_run.read_preflight(preflight(Permissions=bad))
            self.assertIn("Permissions", str(caught.exception))

    def test_the_template_documents_the_line_once_and_it_parses(self):
        with open(TEMPLATE, encoding="utf-8") as handle:
            text = handle.read()
        self.assertEqual(text.count("- Permissions:"), 1)
        # Owner decision 2026-12-01: auto is the recommended mode, so the template offers it; strict is experimental.
        self.assertEqual(project_run.permission_mode(project_run.field(text, "Permissions")), "auto")


class Shown(unittest.TestCase):
    """Status and the project record name the mode each session ran in."""

    STATUS = {"project": "demo", "branch": "project/demo", "stopped": None, "items": {},
              "totals": {"started_at": "t", "sessions": 3, "tokens": None, "agent_runs": 0,
                         "modes": {"auto": 2, "strict": 1}}}

    def test_status_text_shows_the_modes(self):
        self.assertIn("permissions auto 2 · permissions strict 1", project_run.render(self.STATUS))

    def test_the_record_header_names_the_modes(self):
        self.assertEqual(project_verify.permissions_line(self.STATUS),
                         "- Permissions: auto (2 sessions), strict (1 sessions)")
        self.assertEqual(project_verify.permissions_line({"totals": {}}), "- Permissions: none yet")


if __name__ == "__main__":
    unittest.main()
