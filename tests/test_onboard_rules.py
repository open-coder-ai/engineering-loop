"""Which commands the settings file's lines name (onboard_rules.settings_commands)."""
import sys
import tempfile
import unittest

from helpers import SCRIPTS, write

sys.path.insert(0, SCRIPTS)
import onboard_rules  # noqa: E402

LABELS = ("Unit tests", "Integration tests", "End-to-end tests", "Lint / format / type check")


class Commands(unittest.TestCase):
    """The commands the settings file names."""

    def test_the_settings_lines_commands(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "s.md", "- Unit tests: `a -q`, then `b`   <!-- `c` -->\n- Integration tests: `none`\n"
                                         "- End-to-end tests: [to detect]\n- Lint / format / type check: ruff check\n"
                                         + "- Install: " + "`" * 60_000 + "\n")
            self.assertEqual(onboard_rules.settings_commands(path, LABELS), ["a -q", "b", "ruff check"])


if __name__ == "__main__":
    unittest.main()
