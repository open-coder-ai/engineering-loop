"""What a path or a command becomes in an allow rule that setup offers (onboard_rules.py)."""
import sys
import tempfile
import unittest

from helpers import SCRIPTS, write

sys.path.insert(0, SCRIPTS)
import onboard_rules  # noqa: E402

LABELS = ("Unit tests", "Integration tests", "End-to-end tests", "Lint / format / type check")


class Rules(unittest.TestCase):
    """What a path or a command becomes in an offered rule."""

    def test_an_absolute_folder_in_each_system(self):
        self.assertEqual(onboard_rules.rule_path("/home/a b/x"), "//home/a b/x")
        self.assertEqual(onboard_rules.rule_path("C:\\Users\\a\\x"), "//c/Users/a/x")
        self.assertEqual(onboard_rules.rule_path("/srv/x (1)"), "")

    def test_an_edit_rule_is_never_offered_without_the_two_ask_rules_before_it(self):
        for specs, project in (("/s", "p"), ("/s (1)", "p"), ("/s", "p[1]"), ("C:\\s", "p")):
            with self.subTest(specs=specs, project=project):
                allow, ask, edit = onboard_rules.more_rules([], specs, project)
                self.assertEqual([rule for rule in allow if rule.startswith("Edit(")], [])
                lines = [line.strip() for line in onboard_rules.rules_block([], specs, project)]
                offered = [at for at, line in enumerate(lines) if line.startswith("Edit(") and line in edit]
                if not offered:
                    self.assertEqual(edit, [])
                    continue
                for name in (".run/handoff/baseline.md)", ".run/reply-*)", "findings-*)", "critic-review.json)",
                             ".run/prompts/**)"):
                    (at,) = [at for at, line in enumerate(lines) if line.startswith("Edit(") and line.endswith(name)]
                    self.assertLess(at, min(offered), name)
                self.assertIn("under ASK, not Allow", " ".join(lines))

    def test_only_a_plain_test_command_gets_a_rule_and_never_an_interpreter_alone(self):
        given = ["make test", "python3", "bash", "gh run", "cd x && pytest", "pytest tests/*", "npm test"]
        rules = onboard_rules.more_rules(given, "/specs", "p")[0]
        self.assertEqual([r for r in rules if r.startswith("Bash(") and "scripts" not in r and "git" not in r],
                         ["Bash(make test *)", "Bash(npm test *)"])

    def test_the_settings_lines_commands(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "s.md", "- Unit tests: `a -q`, then `b`   <!-- `c` -->\n- Integration tests: `none`\n"
                                         "- End-to-end tests: [to detect]\n- Lint / format / type check: ruff check\n"
                                         + "- Install: " + "`" * 60_000 + "\n")
            self.assertEqual(onboard_rules.settings_commands(path, LABELS), ["a -q", "b", "ruff check"])


if __name__ == "__main__":
    unittest.main()
