"""The answer for a code host's MCP write tools, as the hook would ask for it once its matcher names them."""
import os
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import gate_ghwrites

REFUSED = [
    ("mcp__github__merge_pull_request", {"owner": "o", "repo": "r", "pullNumber": 5}),
    ("mcp__b74efc84__push_files", {"owner": "o", "repo": "r", "branch": "main"}),
    ("mcp__github__create_or_update_file", {"owner": "o", "repo": "r", "path": "a"}),
    ("mcp__github__delete_file", {"owner": "o", "repo": "r", "path": "a"}),
    ("mcp__github__pull_request_review_write", {"method": "create", "event": "APPROVE"}),
    ("mcp__gitlab__merge_merge_request", {"project_id": "1"}),
    ("mcp__gitlab__approve_merge_request", {"project_id": "1"}),
    ("mcp__github__update_pull_request_branch", {"owner": "o", "repo": "r"}),
    ("mcp__github__create_repository", {"name": "demo"}),
    ("mcp__github__actions_run_trigger", {"method": "run_workflow"}),
]
PASSED = [
    ("mcp__github__pull_request_read", {"owner": "o", "repo": "r"}),
    ("mcp__github__list_commits", {"owner": "o", "repo": "r"}),
    ("mcp__github__create_pull_request", {"owner": "o", "repo": "r"}),
    ("mcp__github__create_repository", {"name": "demo", "private": True}),
    ("mcp__drive__delete_file", {"fileId": "x"}),
    ("Bash", {"command": "git status"}),
]


class McpWrites(unittest.TestCase):
    """Writes are named; reads and other servers' tools are not."""

    def test_a_write_on_a_code_host_is_refused_with_who_does_it(self):
        for tool, given in REFUSED:
            with self.subTest(tool=tool):
                self.assertIn("a person merges", gate_ghwrites.mcp_refusal(tool, given))

    def test_a_read_and_another_servers_tool_pass(self):
        for tool, given in PASSED:
            with self.subTest(tool=tool):
                self.assertEqual(gate_ghwrites.mcp_refusal(tool, given), "")


if __name__ == "__main__":
    unittest.main()
