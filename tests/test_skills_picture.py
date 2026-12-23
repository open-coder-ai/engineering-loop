"""Tests that the picture of every skill and agent (docs/assets/skills-and-agents.*) is the plugin's own, unclipped."""
import hashlib
import json
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, "docs", "assets")
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")
SKILLS = os.path.join(PLUGIN, "skills")
sys.path.insert(0, os.path.join(ROOT, "tools"))
import gen_skills_picture as gen  # noqa: E402

REGENERATE = ("run python3 tools/gen_skills_picture.py, node docs/assets/engineering-loop.mjs skills-and-agents, then "
              "python3 tools/gen_skills_picture.py --record")
CHAR = 0.55  # the widest an average character of the figure's sans font is, in em (the renderer measures for real)


def read(*parts):
    """Return the text of a file."""
    with open(os.path.join(*parts), encoding="utf-8") as handle:
        return handle.read()


def picture():
    """Return the parsed json of the picture."""
    return json.loads(read(ASSETS, gen.NAME + ".json"))


def sha(path):
    """Return the sha256 of a file."""
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


class Picture(unittest.TestCase):
    """The json is what the plugin gives now."""

    def test_the_json_is_what_the_generator_gives_from_the_plugin_now(self):
        now = json.dumps(gen.build(), indent=1, ensure_ascii=False) + "\n"
        self.assertEqual(read(ASSETS, gen.NAME + ".json"), now, f"a skill or an agent changed: {REGENERATE}")

    def test_every_skill_and_every_agent_of_the_plugin_is_drawn_once(self):
        skills = sorted(n for n in os.listdir(SKILLS) if os.path.isfile(os.path.join(SKILLS, n, "SKILL.md")))
        agents = sorted(re.search(r"^name: (.+)$", read(SKILLS, n, "agents", f), re.M).group(1)
                        for n in os.listdir(SKILLS) if os.path.isdir(os.path.join(SKILLS, n, "agents"))
                        for f in os.listdir(os.path.join(SKILLS, n, "agents")))
        figure = picture()
        self.assertEqual(sorted(b["name"] for b in figure["skills"]), skills)
        self.assertEqual(sorted(c["name"] for c in figure["agents"]), agents)
        self.assertEqual(figure["counts"], {"skills": len(skills), "agents": len(agents)})

    def test_the_skills_are_numbered_in_the_order_a_person_meets_them(self):
        names = [b["name"] for b in picture()["skills"]]
        self.assertEqual([b["n"] for b in picture()["skills"]], list(range(1, len(names) + 1)))
        self.assertEqual(names[:10], ["setup", "idea-to-pr", "run", "quick", "project-lead",
                                      "spec", "plan", "build", "verify", "ship"])
        self.assertEqual(names[10:], ["dry-run", "retro", "import-spec", "rules"])

    def test_each_agent_stands_under_the_skill_it_lives_in_with_the_group_the_models_file_gives(self):
        groups = gen.groups_of_agents()
        for chip in picture()["agents"]:
            self.assertTrue(os.path.isfile(os.path.join(SKILLS, chip["skill"], "agents", chip["name"] + ".md")))
            self.assertEqual(chip["group"], groups[chip["name"]])
            self.assertIn(chip["group"], ("explore", "write", "review"))

    def test_the_groups_are_explore_write_review_and_lead_and_the_picture_names_no_model(self):
        figure = picture()
        self.assertEqual(sorted(figure["groups"]), ["explore", "lead", "review", "write"])
        self.assertEqual(len(set(figure["groups"].values())), 4)
        text = json.dumps(figure).lower()
        for word in ("opus", "sonnet", "haiku", "claude", "fable", "gpt", "gemini", "session_", "http"):
            self.assertNotIn(word, text)


class Words(unittest.TestCase):
    """A skill's few words end on a whole phrase, never on a joining word or a cut."""

    def test_no_skill_text_ends_on_a_joining_word_or_an_ellipsis(self):
        joining = {"a", "an", "the", "of", "to", "and", "or", "in", "on", "for", "with", "by", "into", "from", "short"}
        for box in picture()["skills"]:
            text = " ".join(box["lines"])
            self.assertNotIn("...", text, box["name"])
            self.assertNotIn(text.split()[-1].lower(), joining, text)
            self.assertNotIn(text[-1], ",;:", text)

    def test_the_cut_keeps_the_object_the_first_sentence_gives(self):
        said = {box["name"]: " ".join(box["lines"]) for box in picture()["skills"]}
        self.assertEqual(said["spec"], "Turn an idea or issue into a short, testable spec.md")
        self.assertEqual(said["project-lead"], "Lead an approved split from this session")
        self.assertEqual(said["run"], "Run the whole engineering loop end to end")
        self.assertEqual(said["retro"], "Review how the engineering loop itself is performing")

    def test_the_rule_cuts_before_a_comma_then_before_a_joining_word_and_never_mid_phrase(self):
        text = "Do a very long thing with the first part, then a second part that is far too long to ever fit here"
        self.assertEqual(" ".join(gen.few_words(text)), "Do a very long thing with the first part")
        self.assertEqual(" ".join(gen.few_words("Do one thing for people who like many other things very much")),
                         "Do one thing")


class Guards(unittest.TestCase):
    """The row of guard counts says what the guardrail files say, so it cannot go stale."""

    def test_the_row_counts_the_refuses_rows_and_the_scan_pack_checks_read_from_the_json_files(self):
        guardrails = os.path.join(PLUGIN, "guardrails")
        refuses = json.loads(read(guardrails, "prevent.json"))["refuses"]
        packs = {pack["id"]: pack for pack in json.loads(read(guardrails, "packs.json"))["packs"]}
        checks = packs[gen.PACK]["checks"]
        row = picture()["guards"]
        self.assertEqual(row["text"], f"{len(refuses)} always-on guards \u00b7 {len(checks)} scan checks")
        self.assertEqual(row["counts"], {"guards": len(refuses), "checks": len(checks)})

    def test_the_guards_are_the_gate_tier_rules_of_never_rules_and_the_ci_tier_is_left_out(self):
        rules = json.loads(read(PLUGIN, "scripts", "never_rules.json"))["rules"]
        gate = [rule for rule in rules if rule["tier"] == "gate"]
        self.assertEqual(len(gate), picture()["guards"]["counts"]["guards"])
        self.assertNotIn("CI", picture()["guards"]["text"])

    def test_the_row_is_under_every_skill_and_agent(self):
        figure = picture()
        lowest = max(box["y"] + box["h"] for box in figure["skills"] + figure["agents"])
        self.assertGreater(figure["guards"]["y"], lowest)


class Png(unittest.TestCase):
    """The png is drawn from that json."""

    def test_the_png_is_the_recorded_drawing_of_the_current_json_renderer_and_palette(self):
        recorded = json.loads(read(ASSETS, gen.NAME + ".hash.json"))
        self.assertEqual(recorded["source"], gen.source_hash(), f"the json, renderer or palette changed: {REGENERATE}")
        png = sha(os.path.join(ASSETS, gen.NAME + ".png"))
        self.assertEqual(recorded["png"], png, f"the png is not the recorded one: {REGENERATE}")

    def test_the_png_is_the_pictures_size_at_twice_the_density(self):
        with open(os.path.join(ASSETS, gen.NAME + ".png"), "rb") as handle:
            head = handle.read(24)
        width, height = int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")
        figure = picture()
        self.assertEqual((width, height), (2 * figure["width"], 2 * figure["height"]))


class Clipping(unittest.TestCase):
    """Every box and every word is inside the image and inside its own box."""

    def test_every_box_is_inside_the_image(self):
        figure = picture()
        for box in figure["skills"] + figure["agents"] + [figure["key"], figure["guards"]]:
            self.assertTrue(0 <= box["x"] and box["x"] + box["w"] <= figure["width"], box)
            self.assertTrue(0 <= box["y"] and box["y"] + box["h"] <= figure["height"], box)

    def test_no_two_boxes_overlap(self):
        figure = picture()
        boxes = figure["skills"] + figure["agents"] + [figure["key"], figure["guards"]]
        for at, one in enumerate(boxes):
            for two in boxes[at + 1:]:
                apart = (one["x"] + one["w"] <= two["x"] or two["x"] + two["w"] <= one["x"]
                         or one["y"] + one["h"] <= two["y"] or two["y"] + two["h"] <= one["y"])
                self.assertTrue(apart, (one, two))

    def test_every_word_fits_its_box_by_a_safe_estimate_of_its_width(self):
        figure = picture()
        for box in figure["skills"]:
            self.assertLessEqual(len(box["lines"]), gen.MAX_LINES)
            self.assertLessEqual(len(box["name"]) * 14.5 * 0.62, box["w"] - 46, box["name"])
            for at, line in enumerate(box["lines"]):
                self.assertLessEqual(len(line) * 13 * CHAR, box["w"] - 20, line)
                self.assertLess(gen.SKILL_TOP + at * gen.LINE_H + 4, box["h"], line)
        for chip in figure["agents"]:
            for line in chip["lines"]:
                self.assertLessEqual(len(line) * 13 * CHAR, chip["w"] - 30, line)
            self.assertLessEqual(len(chip["lines"]) * 14 + 8, chip["h"], chip["name"])

    def test_the_renderer_measures_every_text_and_refuses_one_wider_than_its_box(self):
        code = read(ASSETS, "engineering-loop.mjs")
        self.assertIn("getComputedTextLength() > +t.dataset.w", code)
        self.assertIn("text wider than its box", code)


class Readme(unittest.TestCase):
    """The overview shows the picture once, with an alt text, and the root README links to it."""

    def test_the_overview_shows_it_under_its_heading_with_an_alt_text_that_counts_what_it_shows(self):
        text = read(ROOT, "docs", "overview.md")
        found = re.findall(r'<img src="assets/skills-and-agents.png"[^>]*alt="([^"]+)"', text)
        self.assertEqual(len(found), 1)
        counts = picture()["counts"]
        self.assertIn(f'{counts["skills"]} skills', found[0])
        self.assertIn(f'{counts["agents"]} agents', found[0])
        self.assertLess(text.index("## Skills and agents"), text.index("skills-and-agents.png"))
        self.assertLess(text.index("skills-and-agents.png"), text.index("## Supported agents"))

    def test_the_readme_links_to_it_below_the_video_and_does_not_show_it(self):
        text = read(ROOT, "README.md")
        link = "(docs/overview.md#skills-and-agents)"
        self.assertEqual(text.count(link), 1)
        self.assertNotIn("skills-and-agents.png", text)
        self.assertLess(text.index("<!-- video: how-it-works -->"), text.index(link))
        self.assertLess(text.index(link), text.index("## What you get"))


if __name__ == "__main__":
    unittest.main()
