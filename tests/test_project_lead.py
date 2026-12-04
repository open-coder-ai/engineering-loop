"""Tests that the item-worker sub-agent is an item session's twin and the project-lead skill runs every item through the steps."""
import json
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")
AGENT = os.path.join(PLUGIN, "agents", "item-worker-agent.md")
SKILL = os.path.join(PLUGIN, "skills", "project-lead", "SKILL.md")


def read(path):
    """Return a file's text."""
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def frontmatter(path):
    """Return the keys and values of a file's frontmatter block."""
    block = re.match(r"---\n(.*?)\n---\n", read(path), re.DOTALL).group(1)
    return dict((key.strip(), value.strip()) for key, value in
                (line.split(":", 1) for line in block.splitlines() if re.match(r"^[\w-]+:", line)))


def flat(path):
    """Return a file's text with its line breaks and runs of spaces made single spaces."""
    return " ".join(read(path).split())


class ItemWorker(unittest.TestCase):
    """The sub-agent one item runs as."""

    def test_it_inherits_the_model_and_its_tools_are_no_wider_than_an_item_sessions(self):
        meta = frontmatter(AGENT)
        self.assertEqual(meta["name"], "item-worker-agent")
        self.assertEqual(meta["model"], "inherit")
        headless = json.loads(read(os.path.join(PLUGIN, "scripts", "headless.json")))["claude"]
        session = set(headless["tools"]) | {"Bash"}  # Bash only through the driver's per-session allow rules
        tools = {name.strip() for name in meta["tools"].split(",")}
        self.assertLessEqual(tools, session)

    def test_it_runs_the_run_skill_with_the_arguments_the_driver_gives_an_item_session(self):
        driver = read(os.path.join(PLUGIN, "scripts", "project_run.py"))
        self.assertRegex(driver, r'f"/engineering-loop:run --item \{[^}]+\} --base \{[^}]+\} --no-questions"')
        text = flat(AGENT)
        self.assertIn("`engineering-loop:run`", text)
        self.assertRegex(text, r"`--item \[item ID\] --base \[project branch\] --no-questions`")
        self.assertIn("`project-mode.md`", text)

    def test_it_never_moves_the_project_branch_or_runs_a_persons_or_the_leads_step(self):
        text = flat(AGENT)
        self.assertIn("`project_step.py deliver`, run by the lead, is the only step that delivers an item", text)
        for step in ("`project_step.py`", "`project_run.py`", "`approve`", "`unpark`", "`accept`"):
            self.assertIn(step, text.split("## You must not", 1)[1])

    def test_the_manifest_lists_it(self):
        manifest = json.loads(read(os.path.join(PLUGIN, ".claude-plugin", "plugin.json")))
        self.assertIn("./agents/item-worker-agent.md", manifest["agents"])


class ProjectLead(unittest.TestCase):
    """The skill that leads a project from the person's session."""

    def test_its_name_is_its_folder(self):
        self.assertEqual(frontmatter(SKILL)["name"], "project-lead")

    def test_each_item_is_begun_then_given_to_a_fresh_item_worker_then_delivered(self):
        text = flat(SKILL)
        begin = text.index('project_step.py" begin --item [W00N]')
        worker = text.index("`engineering-loop:item-worker-agent`")
        deliver = text.index('project_step.py" deliver --item [W00N] --session [sub-agent id]')
        self.assertLess(begin, worker)
        self.assertLess(worker, deliver)

    def test_it_handles_each_exit_of_deliver_and_puts_unpark_to_the_person(self):
        text = flat(SKILL)
        for exit_line in ("exit 0: delivered", "exit 1, a stop it names", "exit 2: refused"):
            self.assertIn(exit_line, text)
        self.assertIn("project_run.py unpark --item [W00N] --repo [production repo]", text)
        self.assertIn("so the person allows it at the prompt", text)

    def test_it_checks_before_the_first_item_and_finishes_with_a_judged_record(self):
        text = flat(SKILL)
        for step in ('check_backlog.py" verify-approval [project]', 'preflight.py" check [project]',
                     'project_run.py" status', 'project_run.py" finish', 'project_verify.py" check [project folder]',
                     "the judging sub-agent"):
            self.assertIn(step, text)
        self.assertLess(text.index('project_run.py" finish'), text.index('project_verify.py" check'))

    def test_it_never_moves_a_branch_itself_or_opens_the_final_pull_request(self):
        text = flat(SKILL)
        self.assertIn("you never move the project branch: only `deliver` does", text)
        self.assertIn("Only a person opens and merges the final pull request; you run neither", text)
        for command in ("git merge", "git push", "gh pr create", "gh pr merge"):
            self.assertNotIn(command, text)


if __name__ == "__main__":
    unittest.main()
