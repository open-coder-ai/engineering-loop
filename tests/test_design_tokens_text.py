"""W2-33b: the skill and template text describe the shape-only design.tokens.json that check_backlog.py builds."""
import json
import os
import re
import unittest

from helpers import SCRIPTS, run_script, write
from test_backlog_design import TWO_COMPONENTS, read
from test_check_backlog import PERSON, edit
from test_check_backlog_layout2 import LOCK, Layout2, run

TEMPLATE = ("skills", "rules", "templates", "project-design.md")
MODE = ("skills", "rules", "project-mode.md")
TOKENS = {"color": {"ink": {"$type": "color", "$value": "#112233"}}, "space": {"base": {"$value": "8px"}}}


class Text(unittest.TestCase):
    """The words the template and the Design step use, read from the files."""

    def test_the_template_points_colour_type_spacing_and_radius_at_the_token_file(self):
        text = read(*TEMPLATE)
        for name in ("Colour", "Type", "Spacing", "Radius"):
            line = re.search(rf"- {name}: (.*?) - ", text + " - ")
            self.assertIn("design.tokens.json", line.group(1) if line else "", name)
        self.assertIn("color.ink", text)

    def test_no_token_line_of_the_template_is_wholly_a_placeholder(self):
        with open(os.path.join(os.path.dirname(SCRIPTS), *TEMPLATE), encoding="utf-8") as handle:
            lines = [each for each in handle.read().splitlines() if each.startswith(("- Colour", "- Type", "- Spacing"))]
        for line in lines:
            self.assertNotRegex(line.split(": ", 1)[1], r"^\[[^\]]*\]$", line)

    def test_the_design_step_says_what_is_handed_on_and_what_the_loop_cannot_tell(self):
        text = read(*MODE)
        for words in ("design.tokens.json", "## Tokens", "[split]/design.tokens.json", "shape only",
                      "cannot tell that a built screen uses a token"):
            self.assertIn(words, text)


class SplitTokens(Layout2):
    """A split with a design and a token file beside it, as the text says."""

    def setUp(self):
        super().setUp()
        write(self.split, "design.md", edit(TWO_COMPONENTS, "- Colour:", "- Colour: tokens in design.tokens.json (color.ink); "))
        write(self.split, "lock-key/feature.md", edit(LOCK, "- Areas: security, model-gate\n",
                                                      "- Areas: ui, security, model-gate\n- Screens: S1\n"))
        write(self.split, "design/S1-keys.html", "<p>x</p>")

    def test_a_feature_is_handed_the_tokens_its_design_names_and_check_accepts_the_file(self):
        write(self.split, "design.tokens.json", json.dumps(TOKENS))
        out = run_script("check_backlog.py", "design", self.split, "--feature", "lock-key", env=PERSON)[1]
        self.assertIn("## Tokens", out)
        self.assertIn("design.tokens.json", out)
        self.assertIn("color.ink", out)

    def test_a_token_file_that_is_not_json_is_refused_in_a_split(self):
        write(self.split, "design.tokens.json", "{not json")
        self.assertEqual(run("check", self.split)[0], 1)


if __name__ == "__main__":
    unittest.main()
