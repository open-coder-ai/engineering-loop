"""Tests that the check packs, their areas and the agents that apply them agree."""
import glob
import json
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")
RULES = os.path.join(PLUGIN, "skills", "rules")
PACKS = os.path.join(RULES, "checks")
sys.path.insert(0, os.path.join(PLUGIN, "scripts"))
import check_backlog  # noqa: E402

SECTIONS = ["Plan", "Tests", "Code", "Review", "Verify"]
PERSONAS = ("you are a senior", "senior backend", "senior frontend", "years of experience", "world-class", "expert in")
APPLY_PACKS = (
    "planner", "plan-challenger", "test-author", "builder", "implementer", "reviewer", "verifier", "security-reviewer",
)
SAVES_ITS_OWN = ("reviewer", "security-reviewer")
SIZING_FLAGS = {"public_interface", "data_or_migration", "config_or_ci"}


def read(path):
    """Return the text of a file."""
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def agent_files():
    """Return {agent name without '-agent': path} for every agent file in the plugin."""
    paths = glob.glob(os.path.join(PLUGIN, "skills", "*", "agents", "*-agent.md"))
    return {os.path.basename(path)[: -len("-agent.md")]: path for path in paths}


class CheckPacks(unittest.TestCase):
    """The packs under skills/rules/checks against check_areas.json and the agent files."""

    def setUp(self):
        """Read the areas file and list the packs."""
        with open(os.path.join(PLUGIN, "scripts", "check_areas.json"), encoding="utf-8") as handle:
            self.areas = json.load(handle)
        self.packs = {name[: -len(".md")]: os.path.join(PACKS, name) for name in os.listdir(PACKS) if name.endswith(".md")}

    def test_every_area_has_a_pack_and_every_pack_an_area(self):
        self.assertEqual(set(self.areas), set(self.packs))

    def test_every_pack_has_the_five_sections_in_order_each_with_a_bullet(self):
        for name, path in self.packs.items():
            parts = re.split(r"^## (.+)$", read(path), flags=re.MULTILINE)
            self.assertEqual(parts[1::2], SECTIONS, name)
            for index in range(1, len(parts), 2):
                self.assertRegex(parts[index + 1], re.compile(r"^- \S", re.MULTILINE), f"{name}: {parts[index]}")

    def test_no_pack_or_agent_file_uses_a_job_title_persona(self):
        for path in [*self.packs.values(), *agent_files().values()]:
            text = read(path).lower()
            for phrase in PERSONAS:
                self.assertNotIn(phrase, text, os.path.relpath(path, ROOT))

    def test_agents_that_apply_packs_say_so(self):
        agents = agent_files()
        for name in APPLY_PACKS:
            self.assertIn(name, agents)
            self.assertIn("check pack", read(agents[name]).lower(), name)

    def test_findings_agents_are_read_only_and_their_reply_is_saved_by_the_orchestrator_or_by_save_findings(self):
        agents = agent_files()
        for name in ("spec-critic", "plan-challenger", "security-reviewer", "reviewer"):
            text = read(agents[name])
            tools = re.search(r"^tools:(.*)$", text.split("---\n")[1], re.MULTILINE)
            self.assertIsNotNone(tools, name)
            granted = {tool.strip() for tool in tools.group(1).split(",")}
            self.assertNotIn("Edit", granted, name)
            self.assertNotIn("Write", granted, name)
            if name in SAVES_ITS_OWN:
                self.assertIn("Bash", granted, name)
                flat = " ".join(text.split())
                self.assertIn("Write or edit any file except through the `save-findings` command", flat, name)
                self.assertIn("Your reply is only the one line it prints", flat, name)
            else:
                self.assertIn("your whole reply is the findings", text.lower(), name)
                self.assertIn("the orchestrator agent saves it", text, name)
            self.assertRegex(text, r"findings-\w+\.md", name)

    def tools_of(self, name):
        """Return the set of tools an agent file's frontmatter grants, or None when it has no tools line."""
        tools = re.search(r"^tools:(.*)$", read(agent_files()[name]).split("---\n")[1], re.MULTILINE)
        return None if tools is None else {tool.strip() for tool in tools.group(1).split(",")}

    def test_every_agent_file_declares_its_tools(self):
        for name in agent_files():
            self.assertIsNotNone(self.tools_of(name), f"{name} inherits every tool of the session")

    def test_agents_that_only_report_have_no_shell_and_cannot_write(self):
        for name in ("explorer", "spec-critic", "plan-challenger"):
            self.assertEqual(self.tools_of(name), {"Read", "Grep", "Glob"}, name)

    def test_the_explorer_reply_is_the_current_state_and_the_plan_skill_saves_it(self):
        text = read(agent_files()["explorer"])
        self.assertIn("Your whole reply is the current state", text)
        self.assertIn("you write no file", text)
        plan = read(os.path.join(PLUGIN, "skills", "plan", "SKILL.md"))
        self.assertRegex(plan, r"explorer-agent`\. It cannot write files")
        self.assertIn("save it, unchanged and in full, to `[spec-folder]/.run/handoff/current-state.md`", plan)
        self.assertIn("one plain\n   write (not `save-findings`", plan)
        self.assertIn("Hard limit: 120 lines", text)

    def test_agents_that_write_name_only_what_they_need(self):
        for name in ("test-author", "implementer", "builder"):
            self.assertEqual(self.tools_of(name), {"Read", "Grep", "Glob", "Bash", "Edit", "Write"}, name)
        self.assertEqual(self.tools_of("planner"), {"Read", "Grep", "Glob", "Write", "Edit"})
        for name in ("reviewer", "security-reviewer"):
            self.assertEqual(self.tools_of(name), {"Read", "Grep", "Glob", "Bash"}, name)

    def test_the_count_line_is_shown_without_backticks_the_check_script_would_refuse(self):
        shared = " ".join(read(os.path.join(PLUGIN, "skills", "rules", "findings-format.md")).split())
        self.assertIn("findings: N blocking, M non-blocking (findings: 0 blocking, 0 non-blocking when", shared)
        self.assertNotIn("`findings: N", shared)
        for name in ("spec-critic", "plan-challenger", "reviewer", "security-reviewer"):
            self.assertIn("`findings-format.md`", read(agent_files()[name]), name)

    def test_each_agent_is_handed_only_the_pack_section_it_applies(self):
        wanted = {"planner": "**Plan** section", "plan-challenger": "**Plan** section", "test-author": "**Tests** section",
                  "implementer": "**Code** section", "builder": "**Tests** section", "reviewer": "**Review** section",
                  "security-reviewer": "**Review** section", "verifier": "**Verify** section"}
        agents = agent_files()
        for name, section in wanted.items():
            given = " ".join(read(agents[name]).split("## You are given", 1)[1].split("\n## ", 1)[0].split())
            self.assertIn(section, given, name)
            self.assertNotIn("folder of check packs", given, name)

    def test_the_evidence_marks_are_in_one_file_and_the_findings_format_points_to_it(self):
        rules = os.path.join(PLUGIN, "skills", "rules")
        self.assertIn("**proven**", read(os.path.join(rules, "evidence.md")))
        self.assertNotIn("**proven**", read(os.path.join(rules, "findings-format.md")))
        self.assertIn("`evidence.md`", read(os.path.join(rules, "findings-format.md")))
        for name in ("planner", "implementer", "verifier"):
            self.assertIn("`evidence.md`", read(agent_files()[name]), name)
            self.assertNotIn("`findings-format.md`", read(agent_files()[name]), name)

    def test_the_eight_built_in_areas_are_named_the_same_wherever_they_are_listed(self):
        names = ["api", "ui", "data", "security", "infra", "dependencies", "ai", "docs"]
        self.assertEqual(sorted(self.areas), sorted(names))
        self.assertEqual(sorted(check_backlog.AREAS), sorted(names))
        listed = ", ".join(names[:-1]) + " and " + names[-1]
        self.assertIn(f"The eight check packs in `checks/` are {listed}", read(os.path.join(RULES, "SKILL.md")))
        self.assertIn("There are eight, in `checks/`", read(os.path.join(RULES, "check-packs.md")))
        self.assertIn("There are eight, one per", read(os.path.join(PLUGIN, "README.md")))
        self.assertIn("| `ai` |", read(os.path.join(PLUGIN, "README.md")))
        self.assertIn("Areas: " + ", ".join(names) + ", a pack", read(os.path.join(RULES, "templates", "project-backlog.md")))

    def test_the_ai_pack_names_its_sources_and_no_vendor_or_model(self):
        text = read(self.packs["ai"])
        self.assertIn("OWASP Top 10 for LLM Applications 2025", text)
        self.assertIn("NIST AI 600-1", text)
        for name in ("openai", "anthropic", "claude", "gpt", "gemini", "llama"):
            self.assertNotIn(name, text.lower(), name)

    def test_sizing_flags_are_ones_the_sizing_check_parses_and_signals_compile(self):
        for name, area in self.areas.items():
            if "sizing" in area:
                self.assertIn(area["sizing"], SIZING_FLAGS, name)
            for signal in area["signals"]:
                re.compile(signal)


if __name__ == "__main__":
    unittest.main()
