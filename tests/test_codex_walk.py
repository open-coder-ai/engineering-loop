"""A light run as a person with Codex would have it: Codex's variable, its hook's input and answers, no named helpers.

Codex itself runs nowhere here. The hook's input is written from openai/codex codex-rs/hooks/schema/generated."""
import json
import os
import re
import subprocess
import tempfile
import unittest

from helpers import SH, write
from lean_walk import CLEAN, CODE, SESSION, LeanWalk, named, next_line
from test_run_log_clients import HELPER, said

DOCS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs")
UNREAD = "Nobody but the author read this change"


class CodexWalk(LeanWalk):
    """The walk of lean_walk.py with every call past the gate as Codex's hook hands it over."""

    def setUp(self):
        super().setUp()
        self.env.update(CLAUDE_CODE_SESSION_ID="", CODEX_THREAD_ID=SESSION, CODEX_HOME=self.env["ENGINEERING_LOOP_HOME"])

    def event(self, tool, command):
        """Return what Codex's hook gives for one call."""
        return {"hook_event_name": "PreToolUse", "turn_id": "t1", "transcript_path": None, "model": "m",
                "permission_mode": "default", "tool_name": tool, "tool_input": {"command": command},
                "tool_use_id": "c1"}

    def gate(self, line, folder=None):
        return self.hook("loop_gate.py", self.event("Bash", line), "hook", "--agent", "codex", folder=folder)

    def put(self, path, text):
        super().put(path, text)
        lines = "".join(f"+{line}\n" for line in text.splitlines())
        patch = f"*** Begin Patch\n*** Add File: {path}\n{lines}*** End Patch"
        self.assertEqual(self.hook("loop_gate.py", self.event("apply_patch", patch), "hook", "--agent", "codex"), "")

    def helper_ends(self, out, reply):
        """End the helper a step orders, as SubagentStop tells it."""
        prompt = out[out.index("RUN-LOG: "):].split("\nNEXT: ")[0]
        source = {"subagent": {"thread_spawn": {"parent_thread_id": SESSION, "depth": 1}}}
        rows = [{"type": "session_meta", "payload": {"id": HELPER, "source": source}}, said(prompt)]
        path = write(self.env["ENGINEERING_LOOP_HOME"], "rollout.jsonl", "".join(json.dumps(row) + "\n" for row in rows))
        self.hook("run_log_hook.py", {
            "hook_event_name": "SubagentStop", "agent_id": HELPER, "agent_type": "default",
            "agent_transcript_path": path, "last_assistant_message": reply}, "stop", "--agent", "codex")


class Walks(CodexWalk):
    def test_a_small_task_goes_to_its_end_and_the_session_builds_it(self):
        out = self.small_task()
        self.assertIn("The run is over.", out)
        self.assertIn("this session's own model builds", "".join(self.printed))
        self.assertNotRegex("".join(self.printed), r"engineering-loop:\w+-agent|haiku|sonnet")

    def to_reader(self):
        """Take a run whose change needs a reader to the step that orders one."""
        out = self.step(self.first())
        self.points(out, touches="public")
        out = self.step(next_line(out))
        self.build(out)
        out = self.step(next_line(out))
        self.assertIn("DO: start one helper with spawn_agent, no agent_type, fork_turns none", out)
        return out

    def test_a_reader_whose_end_codex_tells_is_counted(self):
        out = self.to_reader()
        self.helper_ends(out, CLEAN)
        self.assertNotIn(UNREAD, " ".join(self.finish(out).split()))

    def test_a_reader_whose_end_nobody_tells_is_not(self):
        self.assertIn(UNREAD, " ".join(self.finish(self.to_reader()).split()))


class Page(CodexWalk):
    """What docs/try-in-codex.md tells a person to type."""

    def setUp(self):
        super().setUp()
        with open(os.path.join(DOCS, "try-in-codex.md"), encoding="utf-8") as handle:
            self.text = handle.read()

    def test_the_pages_project_and_wish_go_to_the_end_with_no_pull_request(self):
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        people = {f"GIT_{role}_{what}": value for role in ("AUTHOR", "COMMITTER")
                  for what, value in (("NAME", "Pat"), ("EMAIL", "test@example.com"))}
        self.env.update(people, ENGINEERING_LOOP_SPECS="", HOME=place.name, USERPROFILE=place.name)
        block = re.search(r"(?s)```\n(mkdir .*?)```", self.text).group(1)
        subprocess.run([SH, "-ec", block], cwd=place.name, env={**os.environ, **self.env}, check=True, capture_output=True)
        self.repo = os.path.join(place.name, "try-loop")
        out = self.step(self.first(), code=1)
        self.assertIn("Not set up", out)
        self.assertIn("`.engineering-loop/` in this project", out)
        out = self.shell(next_line(out))
        wish = re.search(r"\$engineering-loop:run (.+)", self.text).group(1)
        self.put(named(out, "points.md"), f"Request:\n{wish}\nP1: Make slugify join words with hyphens.\nFiles: slug.py, "
                 "tests/test_slug.py\nTouches: none\nLimits: no pull request\nAssumed: none\n")
        out = self.step(next_line(out))
        self.build(out, code=CODE)
        end = self.finish(self.step(next_line(out)))
        self.assertIn("done, shown by", end)
        self.assertNotIn("github.com", end)
        made = set(os.listdir(place.name))  # the folder the page has a person open to Codex's sandbox, and no other
        self.assertEqual(made, {"try-loop", ".engineering-loop"})

    def test_the_guards_trial_command_is_refused_and_sends_nothing_if_it_is_not(self):
        line = re.search(r"(?m)^ +(git push .*)$", self.text).group(1)
        self.assertIn("--dry-run", line)
        self.step(self.first())
        answer = json.loads(self.gate(line))["hookSpecificOutput"]
        self.assertEqual(answer["permissionDecision"], "deny")
        self.assertTrue(answer["permissionDecisionReason"].startswith("Engineering loop: refused."))
        self.assertEqual(self.gate("git status"), "")

    def test_the_words_the_page_quotes_are_the_programs(self):
        self.assertIn(f'"{UNREAD}"', " ".join(self.text.split()))
        self.assertIn("lean_step.py", self.text)


if __name__ == "__main__":
    unittest.main()
