"""Tests that the README figure names exactly what the plugin ships, and that both READMEs show it."""
import json
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")
ASSETS = os.path.join(ROOT, "docs", "assets")


def figures():
    """Return the stages of the single-run figure and the cards of the project figure."""
    return load(ASSETS, "engineering-loop.json")["stages"], load(ASSETS, "project-loop.json")["cards"]


def load(*parts):
    """Return the parsed JSON file at the path."""
    with open(os.path.join(*parts), encoding="utf-8") as handle:
        return json.load(handle)


LIBRARIES = (
    "loop_md.py", "gate_lines.py", "gate_push.py", "gate_options.py", "gate_wrappers.py", "gate_address.py", "gate_trust.py", "gate_unread.py", "gate_reads.py", "gate_readings.py", "gate_folders.py", "gate_gitargs.py", "gate_config.py", "gate_commands.py", "gate_session.py", "loop_paths.py", "dry_run.py", "backlog_design.py", "backlog_runs_on.py",
    "import_spec_bmad.py", "import_spec_common.py", "import_spec_openspec.py", "import_spec_speckit.py", "import_spec_write.py", "verify_sweep.py",
    "project_guard.py", "project_guard_run.py", "project_guard_text.py", "project_trust.py", "suite_clone.py",
    "hidden_text.py", "project_unpark.py", "person_step.py",  # read by project_verify, project_run and the gate; not drawn alone
    "run_in_checkout.py",  # it runs the verifier's commands in the checkout; it checks nothing, so it is not drawn
)


class Figure(unittest.TestCase):
    """docs/assets/engineering-loop.json against the plugin."""

    def setUp(self):
        """Read the figure's text."""
        self.figure = load(ASSETS, "engineering-loop.json")
        self.stages = self.figure["stages"]

    def test_stages_are_the_five_stage_skills_in_order(self):
        self.assertEqual([stage["id"] for stage in self.stages], ["spec", "plan", "build", "verify", "ship"])
        for stage in self.stages:
            self.assertTrue(os.path.exists(os.path.join(PLUGIN, "skills", stage["id"], "SKILL.md")), stage["id"])

    def test_the_outer_loop_is_the_run_skill_and_every_stage_names_its_inner_loop(self):
        self.assertEqual(self.figure["outer"]["skill"], "/engineering-loop:run")
        self.assertTrue(os.path.exists(os.path.join(PLUGIN, "skills", "run", "SKILL.md")))
        self.assertEqual(self.figure["inner"]["skill"], "/engineering-loop:")
        for stage in self.stages:
            self.assertTrue(stage["loop"], stage["id"])

    def test_agents_are_exactly_the_agents_the_plugin_lists(self):
        drawn = {agent["file"] for stage in self.stages for group in stage["groups"] for agent in group["agents"]}
        drawn |= {agent["file"] for card in figures()[1] for agent in card.get("agents", [])}
        listed = {path[2:] for path in load(PLUGIN, ".claude-plugin", "plugin.json")["agents"]}
        self.assertEqual(drawn, listed)

    def test_each_agent_is_labelled_with_its_own_name(self):
        agents = [agent for stage in self.stages for group in stage["groups"] for agent in group["agents"]]
        agents += [agent for card in figures()[1] for agent in card.get("agents", [])]
        for agent in agents:
            name = os.path.basename(agent["file"])[: -len(".md")].replace("-", " ")
            self.assertEqual(agent["label"], name)

    def test_checks_are_exactly_the_scripts_the_plugin_ships(self):
        drawn = {check["script"] for stage in self.stages for check in stage["checks"]}
        drawn |= {check["script"] for card in figures()[1] for check in card.get("checks", [])}
        shipped = {name for name in os.listdir(os.path.join(PLUGIN, "scripts"))
                   if name.endswith(".py") and name not in LIBRARIES}
        self.assertEqual(drawn, shipped)

    def test_only_the_gate_script_is_drawn_as_a_gate(self):
        checks = [check for stage in self.stages for check in stage["checks"]]
        checks += [check for card in figures()[1] for check in card.get("checks", [])]
        for check in checks:
            self.assertEqual(bool(check.get("gate")), check["script"] == "loop_gate.py", check["label"])

    def test_the_five_rules_are_named(self):
        self.assertEqual(len(self.figure["rules"]), 5)

    def test_both_readmes_show_the_image(self):
        self.assertTrue(os.path.exists(os.path.join(ASSETS, "engineering-loop.png")))
        for readme, link in ((os.path.join(ROOT, "docs", "architecture.md"), "assets/engineering-loop.png"),):
            with open(readme, encoding="utf-8") as handle:
                text = handle.read()
            self.assertTrue(f'src="{link}"' in text or f"]({link})" in text, link)
            self.assertTrue(os.path.exists(os.path.join(os.path.dirname(readme), link)))


class ProjectFigure(unittest.TestCase):
    """docs/assets/project-loop.json against the plugin, and both figures against each other."""

    def setUp(self):
        """Read the project figure's text."""
        self.figure = load(ASSETS, "project-loop.json")
        self.cards = self.figure["cards"]
        self.ids = [card["id"] for card in self.cards]

    def test_it_is_a_project_layout_with_unique_cards(self):
        self.assertEqual(self.figure["layout"], "project")
        self.assertEqual(len(self.ids), len(set(self.ids)))

    def test_every_arrow_and_the_band_join_cards_that_exist(self):
        for arrow in self.figure["arrows"]:
            self.assertIn(arrow["from"], self.ids)
            self.assertIn(arrow["to"], self.ids)
        self.assertIn(self.figure["band"]["from"], self.ids)
        self.assertIn(self.figure["band"]["to"], self.ids)
        self.assertIn(self.figure["intake_band"]["from"], self.ids)
        self.assertIn(self.figure["intake_band"]["to"], self.ids)

    def test_it_names_only_agent_files_and_scripts_that_exist(self):
        for card in self.cards:
            for agent in card.get("agents", []):
                self.assertTrue(os.path.exists(os.path.join(PLUGIN, agent["file"])), agent["file"])
            for check in card.get("checks", []):
                self.assertTrue(os.path.exists(os.path.join(PLUGIN, "scripts", check["script"])), check["script"])

    def test_it_names_the_idea_to_pr_skill_and_the_project_scripts(self):
        self.assertTrue(os.path.exists(os.path.join(PLUGIN, "skills", "idea-to-pr", "SKILL.md")))
        scripts = {check["script"] for card in self.cards for check in card.get("checks", [])}
        self.assertLessEqual({"check_backlog.py", "preflight.py", "project_step.py", "project_run.py",
                              "project_verify.py", "loop_gate.py"}, scripts)

    def test_the_lead_agent_calls_the_step_script_and_the_gate_stands_beside_it(self):
        lead = next(card for card in self.cards if card["id"] == "lead")
        self.assertEqual([check["script"] for check in lead["checks"]], ["project_step.py", "loop_gate.py"])
        for command in ("start", "run --item", "tip", "resume", "finish"):
            self.assertIn(command, lead["checks"][0]["label"])
        self.assertNotIn("driver", [card["id"] for card in self.cards])

    def test_each_item_is_one_run_step_from_its_checks_to_its_delivery(self):
        self.assertEqual(self.figure["band"]["skill"], "project_step.py run --item")
        self.assertEqual((self.figure["band"]["from"], self.figure["band"]["to"]), ("step", "delivery"))
        rows = {card["id"]: card["row"] for card in self.cards}
        self.assertLess(rows["step"], rows["item"])
        self.assertLess(rows["item"], rows["gate"])
        self.assertLess(rows["gate"], rows["delivery"])
        self.assertIn({"from": "delivery", "to": "lead"},
                      [{"from": arrow["from"], "to": arrow["to"]} for arrow in self.figure["arrows"]])

    def test_the_persons_three_steps_are_drawn(self):
        text = {card["id"]: card["line"] for card in self.cards}
        self.assertIn("Your first step", text["folder"])
        self.assertIn("Your second step", text["parked"])
        self.assertIn("Your third step", text["merge"])

    def test_the_single_run_figure_points_to_this_one_and_no_longer_draws_project_only_parts(self):
        single = load(ASSETS, "engineering-loop.json")
        self.assertIn("project-loop.png", single["project_note"])
        drawn = {check["script"] for stage in single["stages"] for check in stage["checks"]}
        self.assertFalse(drawn & {"check_backlog.py", "preflight.py", "project_run.py", "project_verify.py"})
        self.assertNotIn("skills/idea-to-pr/agents/backlog-challenger-agent.md",
                         {agent["file"] for stage in single["stages"] for group in stage["groups"]
                          for agent in group["agents"]})

    def test_both_readmes_show_the_project_image_with_an_alt_text(self):
        self.assertTrue(os.path.exists(os.path.join(ASSETS, "project-loop.png")))
        for readme, link in ((os.path.join(ROOT, "docs", "architecture.md"), "assets/project-loop.png"),):
            with open(readme, encoding="utf-8") as handle:
                text = handle.read()
            found = (re.search(r'<img src="%s" alt="([^"]+)"' % re.escape(link), text)
                     or re.search(r'!\[([^\]]+)\]\(%s\)' % re.escape(link), text))
            self.assertTrue(found, link)
            self.assertGreater(len(found.group(1)), 200)
            self.assertTrue(os.path.exists(os.path.join(os.path.dirname(readme), link)))


if __name__ == "__main__":
    unittest.main()


class OverviewFigure(unittest.TestCase):
    """docs/assets/overview.json: the one picture of the root README."""

    def setUp(self):
        """Read the overview's text."""
        self.figure = load(ASSETS, "overview.json")
        self.ids = {box["id"] for box in self.figure["boxes"]}

    def test_arrows_join_boxes_that_exist_on_a_side_that_exists(self):
        for arrow in self.figure["arrows"]:
            self.assertIn(arrow["from"], self.ids)
            self.assertIn(arrow["to"], self.ids)
            self.assertIn(arrow["fs"], "lrtb")
            self.assertIn(arrow["ts"], "lrtb")
            if arrow.get("route") in ("hvh", "vhv"):
                self.assertIn("mid", arrow)

    def test_it_names_no_script_file_and_no_agent_file(self):
        for box in self.figure["boxes"]:
            for chip in box.get("chips", []):
                self.assertNotIn(".py", chip["label"])
                self.assertIn(chip["kind"], ("gate", "script", "loop"))

    def test_each_stage_it_draws_is_a_stage_skill_and_each_loop_names_a_limit(self):
        names = {box["name"].split(",")[0].lower() for box in self.figure["boxes"]}
        for stage in ("spec", "plan", "build", "verify"):
            self.assertIn(stage, names)
            self.assertTrue(os.path.exists(os.path.join(PLUGIN, "skills", stage, "SKILL.md")), stage)
        loops = [chip["label"] for box in self.figure["boxes"] for chip in box.get("chips", []) if chip["kind"] == "loop"]
        self.assertEqual(len(loops), 5)
        for label in loops:
            self.assertRegex(label, r"at most")

    def test_the_lead_agent_and_the_run_step_are_drawn_each_with_its_actor(self):
        boxes = {box["id"]: box for box in self.figure["boxes"]}
        self.assertEqual(boxes["lead"]["actor"], ["AGENT"])
        self.assertEqual(boxes["step"]["actor"], ["SCRIPT"])
        self.assertIn("project_step.py run", boxes["step"]["line"])
        self.assertNotIn("driver", boxes)
        joined = {(arrow["from"], arrow["to"]) for arrow in self.figure["arrows"]}
        self.assertLessEqual({("lead", "step"), ("step", "lead"), ("step", "pbranch"), ("step", "spec")}, joined)

    def test_the_root_readme_shows_the_overview_then_the_guardrails(self):
        self.assertTrue(os.path.exists(os.path.join(ASSETS, "overview.png")))
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertEqual(re.findall(r'<img src="([^"]+)"', text),
                         ["docs/assets/overview.png", "docs/assets/guardrails.png"])


class GuardrailsFigure(unittest.TestCase):
    """docs/assets/guardrails.json: the figure of what the loop's guardrails protect."""

    def setUp(self):
        """Read the figure's text."""
        self.figure = load(ASSETS, "guardrails.json")
        self.ids = {box["id"] for box in self.figure["boxes"]}

    def test_arrows_join_boxes_that_exist(self):
        for arrow in self.figure["arrows"]:
            self.assertIn(arrow["from"], self.ids)
            self.assertIn(arrow["to"], self.ids)

    def test_every_script_it_names_exists_and_every_chip_has_a_kind(self):
        text = json.dumps(self.figure)
        for name in re.findall(r"[a-z_]+\.py", text):
            self.assertTrue(os.path.exists(os.path.join(PLUGIN, "scripts", name)), name)
        for box in self.figure["boxes"]:
            for chip in box.get("chips", []):
                self.assertIn(chip["kind"], ("gate", "script", "client"))

    def test_the_hook_matcher_it_describes_is_the_one_in_the_hooks_file(self):
        hooks = load(PLUGIN, "hooks", "claude-hooks.json")["hooks"]["PreToolUse"][0]["matcher"]
        hook_line = next(box["line"] for box in self.figure["boxes"] if box["id"] == "hook")
        for tool in hooks.split("|"):
            self.assertIn(tool, hook_line)

    def test_the_run_step_and_the_persons_three_steps_are_drawn(self):
        names = {box["id"]: box["name"] for box in self.figure["boxes"]}
        self.assertEqual([names[one][0] for one in ("approve", "unpark", "merge")], ["1", "2", "3"])
        self.assertIn("project_step.py run", next(box["line"] for box in self.figure["boxes"] if box["id"] == "driver"))
        gate = next(box for box in self.figure["boxes"] if box["id"] == "gate")
        self.assertIn("the project branch moved by an agent's call", [chip["label"] for chip in gate["chips"]])

    def test_the_plugin_readme_shows_the_overview_and_the_guardrails(self):
        with open(os.path.join(PLUGIN, "README.md"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertEqual(re.findall(r'<img src="([^"]+)"', text),
                         ["../../docs/assets/overview.png", "../../docs/assets/guardrails.png"])

    def test_the_image_exists_and_three_places_show_it(self):
        self.assertTrue(os.path.exists(os.path.join(ASSETS, "guardrails.png")))
        for parts in (("README.md",), ("SECURITY.md",), ("docs", "architecture.md")):
            with open(os.path.join(ROOT, *parts), encoding="utf-8") as handle:
                self.assertIn("guardrails.png", handle.read(), parts)
