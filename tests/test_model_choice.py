"""The model for each group of agents is the person's mandatory answer: refused when missing, carried into headless."""
import argparse
import os
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import dry_run  # noqa: E402
import model_choice  # noqa: E402
import project_run  # noqa: E402
import project_run_base  # noqa: E402

CHOSEN = {"explore": "haiku", "write": "sonnet", "review": "opus", "lead": "fable"}
SPECS = os.path.join(os.sep, "specs-repo")


def parsed(*words):
    """Return the namespace the driver's model flags parse into."""
    parser = argparse.ArgumentParser()
    model_choice.add_flags(parser)
    return parser.parse_args(list(words))


class Refusal(unittest.TestCase):
    """No answer, no run: a missing group is refused in one line, and nothing is defaulted."""

    def test_no_flag_at_all_is_refused_naming_each_group(self):
        with self.assertRaises(project_run_base.Refused) as caught:
            model_choice.require(model_choice.from_args(parsed()))
        text = str(caught.exception)
        self.assertEqual(text.count("\n"), 0)
        for group in model_choice.ALL:
            self.assertIn(group, text)

    def test_one_missing_group_is_refused_and_named(self):
        with self.assertRaises(project_run_base.Refused) as caught:
            model_choice.require(model_choice.from_args(parsed("--model-explore", "haiku", "--model-write", "sonnet")))
        self.assertIn("review, lead groups", str(caught.exception))

    def test_the_agents_shortcut_never_sets_the_lead(self):
        named = model_choice.from_args(parsed("--model-agents", "sonnet"))
        self.assertNotIn("lead", named)
        with self.assertRaises(project_run_base.Refused) as caught:
            model_choice.require(named)
        self.assertIn("no model chosen for the lead group", str(caught.exception))

    def test_inherit_and_unset_are_no_answer(self):
        for value in ("inherit", "unset", "", "none"):
            with self.subTest(value=value), self.assertRaises(project_run_base.Refused):
                model_choice.require({**CHOSEN, "write": value})

    def test_a_value_that_is_not_a_model_name_is_refused(self):
        with self.assertRaises(project_run_base.Refused):
            model_choice.require({**CHOSEN, "review": "opus; rm x"})

    def test_all_three_groups_named_pass_through_unchecked_against_a_list(self):
        named = {"explore": "claude-haiku-5-5", "write": "my-own-model", "review": "opus[1m]", "lead": "x.y_z:1"}
        self.assertEqual(model_choice.require(named), named)


class Flags(unittest.TestCase):
    """The existing flags are the person's explicit answer."""

    def test_the_group_flags_are_the_answer(self):
        args = parsed("--model-explore", "haiku", "--model-write", "sonnet", "--model-review", "opus",
                      "--model-lead", "fable")
        self.assertEqual(model_choice.require(model_choice.from_args(args)), CHOSEN)

    def test_agents_flag_sets_all_three_and_a_group_flag_beats_it(self):
        self.assertEqual(model_choice.from_args(parsed("--model-agents", "sonnet")),
                         {"explore": "sonnet", "write": "sonnet", "review": "sonnet"})
        self.assertEqual(model_choice.from_args(parsed("--model-agents", "sonnet", "--model-review", "opus"))["review"],
                         "opus")


class Resume(unittest.TestCase):
    """A resumed run uses what the run recorded; with nothing recorded and nothing given it refuses."""

    def test_resume_uses_the_recorded_choice(self):
        self.assertEqual(model_choice.for_resume({"models": CHOSEN}, {}), CHOSEN)

    def test_a_flag_given_again_replaces_that_group_only(self):
        got = model_choice.for_resume({"models": CHOSEN}, {"review": "sonnet"})
        self.assertEqual(got, {**CHOSEN, "review": "sonnet"})

    def test_resume_with_no_recorded_answer_refuses(self):
        for status in ({}, {"models": {}}, {"models": {"explore": "haiku"}}):
            with self.subTest(status=status), self.assertRaises(project_run_base.Refused):
                model_choice.for_resume(status, {})


class HeadlessLaunch(unittest.TestCase):
    """Every headless session starts on the write model and its prompt carries all three answers."""

    def argv(self, models, **more):
        """Return the claude session's command line for the given recorded answers."""
        return project_run.session_argv("claude", "PROMPT", ["git status"], None, None, SPECS, None, "sid",
                                        models=models, **more)

    def test_the_session_is_launched_with_the_lead_model(self):
        argv = self.argv(CHOSEN)
        self.assertEqual(argv[argv.index("--model") + 1], "fable")

    def test_no_choice_adds_no_model_flag(self):
        self.assertNotIn("--model", self.argv(None))

    def test_a_custom_command_carries_the_model_only_where_it_writes_it(self):
        words = project_run.session_argv("claude", "PROMPT", [], "tool run __PROMPT__ --m __MODEL__", None, None,
                                         None, None, permissions="auto", models=CHOSEN)
        self.assertEqual(words, ["tool", "run", "PROMPT", "--m", "fable"])
        plain = project_run.session_argv("claude", "PROMPT", [], "tool run __PROMPT__", None, None, None, None,
                                         permissions="auto", models=CHOSEN)
        self.assertEqual(plain, ["tool", "run", "PROMPT"])

    def test_the_item_prompt_carries_each_group_flag(self):
        status = {"branch": "project/demo", "items": {"W001": {}}, "models": CHOSEN}
        prompt = project_run_base.item_prompt(status, "W001")
        for group, model in CHOSEN.items():
            self.assertIn(f"--model-{group} {model}", prompt)
        layout2 = project_run_base.item_prompt({**status, "ended": []}, "alpha")
        self.assertTrue(layout2.endswith("--model-review opus --model-lead fable"), layout2)

    def test_a_repair_prompt_carries_them_too(self):
        status = {"branch": "b", "items": {}, "models": CHOSEN, "repair": {"item": "R001", "prompt": "/x --no-questions"}}
        self.assertEqual(project_run_base.item_prompt(status, "R001"),
                         "/x --no-questions --model-explore haiku --model-write sonnet --model-review opus "
                         "--model-lead fable")

    def test_a_session_with_no_recorded_answer_does_not_start(self):
        ctx = {"agent": "claude", "commands": [], "agent_command": None, "specs": SPECS, "sessions_dir": "/s",
               "cfg": {"session_limits": {"turns": None, "usd": None}}}
        with self.assertRaises(project_run_base.Refused) as caught:
            project_run.run_session(ctx, {"totals": {"sessions": 0}}, "p")
        self.assertIn("no model chosen", str(caught.exception))


class DryRunLead(unittest.TestCase):
    """The dry run's lead session is told the person's answers to pass to project_step.py start."""

    def test_the_lead_request_carries_the_answers_and_none_adds_nothing(self):
        flags = parsed("--model-explore", "haiku", "--model-write", "sonnet", "--model-review", "opus",
                       "--model-lead", "fable")
        for layout in (1, 2):
            request = dry_run.lead_request(flags, {"layout": layout})
            self.assertIn("`--model-explore haiku --model-write sonnet --model-review opus --model-lead fable`", request)
        self.assertIsNone(dry_run.lead_request(parsed(), {"layout": 2}))


class Skills(unittest.TestCase):
    """The skills ask once and say there is no default."""

    def read(self, *parts):
        """Return a skill file's text."""
        root = os.path.join(os.path.dirname(SCRIPTS), "skills")
        with open(os.path.join(root, *parts), encoding="utf-8") as handle:
            return handle.read()

    def test_models_rule_makes_the_choice_mandatory(self):
        text = " ".join(self.read("rules", "models.md").split())
        self.assertIn("The choice is mandatory", text)
        self.assertIn("four groups", text)
        self.assertIn("never apply it without the person's answer", text)
        self.assertNotIn("else `inherit`", text)

    def test_intake_and_run_ask_the_person(self):
        for path in (("idea-to-pr", "SKILL.md"), ("run", "references", "full.md")):
            self.assertIn("AskUserQuestion", self.read(*path), path[0])

    def test_setup_picks_no_model(self):
        self.assertNotIn("[inherit]", self.read("setup", "SKILL.md"))
        self.assertNotIn("[inherit]", self.read("rules", "templates", "config.md"))


if __name__ == "__main__":
    unittest.main()
