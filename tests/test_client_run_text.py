"""The run skill's text and the client's name in an agent other than Claude Code."""
import os
import re
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import lean_builder as builder  # noqa: E402
import lean_client  # noqa: E402

SKILL = os.path.join(os.path.dirname(SCRIPTS), "skills", "run")
FOLDER = "${CLAUDE_SKILL_DIR}"


def body():
    """Return the run skill's text as the file holds it: what an agent that fills in no variable shows."""
    with open(os.path.join(SKILL, "SKILL.md"), encoding="utf-8") as handle:
        return handle.read().split("\n---\n", 1)[1]


class SkillText(unittest.TestCase):
    def test_a_folder_name_left_as_typed_is_explained_where_it_stands(self):
        text = " ".join(body().split())
        rule = f"`{FOLDER}/../../scripts`. In every command write the script's path out in full, in double quotes. "
        self.assertIn(rule + "A $ name there is the folder of this SKILL.md, whose path the app shows. ", text)

    def test_that_folder_leads_to_the_script_the_text_runs(self):
        path = re.search(r"`(\$\{CLAUDE_SKILL_DIR\}/\.\./\.\./scripts)`", body()).group(1)
        self.assertTrue(os.path.isfile(os.path.join(path.replace(FOLDER, SKILL), "lean_step.py")))

    def test_filled_in_by_the_client_the_text_holds_whole_paths_and_no_variable(self):
        filled = body().replace("$ARGUMENTS", "add a page").replace(FOLDER, "/p/skills/run")
        self.assertNotRegex(filled, r"\$\{|\$[A-Za-z]")
        self.assertIn("`/p/skills/run/../../scripts`", filled)
        self.assertIn("`/p/skills/run/references/full.md`", filled)


class ClientName(unittest.TestCase):
    VARIABLES = {"claude": "CLAUDE_CODE_SESSION_ID", "codex": "CODEX_THREAD_ID", "copilot": "COPILOT_AGENT_SESSION_ID",
                 "gemini": "GEMINI_CLI", "opencode": "OPENCODE_SESSION_ID"}

    def test_each_client_is_named_by_the_variable_it_gives_its_commands(self):
        for name, key in self.VARIABLES.items():
            with self.subTest(client=name):
                self.assertEqual(builder.client({key: "1"}), name)

    def test_an_unknown_or_empty_variable_names_no_client(self):
        for env in ({}, {"CODEX_THREAD_ID": ""}, {"CODEX_HOME": "/c"}, {"COPILOT_MODEL": "m"}, {"GEMINI_API_KEY": "k"}):
            with self.subTest(env=env):
                self.assertEqual(builder.client(env), "other")

    def test_a_client_that_is_not_measured_builds_with_its_own_model_and_says_so(self):
        for name, key in self.VARIABLES.items():
            with self.subTest(client=name):
                got = builder.choose(["P1"], ["a.py"], (), "", {}, None, builder.client({key: "1"}))
                own = name != "claude"
                self.assertEqual((got["who"], bool(got["model"])), ("self", False) if own else ("helper", True))
                self.assertEqual("this session's own model builds" in got["why"], own)

    def test_every_client_of_the_table_has_a_row_for_its_models(self):
        table = builder.table()
        self.assertLessEqual(set(table["client_env"]), set(table["models"]))

    def test_one_started_from_the_others_shell_is_told_by_the_nearer_program(self):
        both = {"CLAUDE_CODE_SESSION_ID": "a", "CODEX_THREAD_ID": "b"}
        self.assertEqual(builder.client(both, lambda: "codex"), "codex")
        self.assertEqual(builder.client(both, lambda: "claude"), "claude")
        for unknown in ("", "cursor-agent", "gemini"):
            self.assertEqual(builder.client(both, lambda said=unknown: said), "claude")

    def test_the_parents_are_not_read_for_one_client(self):
        def never():
            raise AssertionError("read the parent processes")
        self.assertEqual(builder.client({"CLAUDE_CODE_SESSION_ID": "a"}, never), "claude")
        self.assertEqual(builder.client({}, never), "other")

    def test_the_nearest_agent_is_read_from_the_parents(self):
        import process_ancestry
        chain = {9: (8, ["bash"]), 8: (7, ["codex"]), 7: (6, ["zsh"]), 6: (1, ["claude"])}
        with mock.patch.object(process_ancestry, "reader", return_value=chain.get), \
                mock.patch.object(lean_client.os, "getppid", return_value=9):
            self.assertEqual(lean_client.nearest(), "codex")
            chain[9] = None
            self.assertEqual(lean_client.nearest(), "")
        with mock.patch.object(process_ancestry, "reader", side_effect=process_ancestry.Unreadable("no")):
            self.assertEqual(lean_client.nearest(), "")


if __name__ == "__main__":
    unittest.main()
