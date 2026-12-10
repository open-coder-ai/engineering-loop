"""Tests that no agent file dictates a model and the model groups cover exactly the plugin's agents."""
import json
import os
import re
import sys
import unittest

from test_check_packs import PLUGIN, agent_files, read

sys.path.insert(0, os.path.join(PLUGIN, "scripts"))
import collect_run_summary  # noqa: E402


class Models(unittest.TestCase):
    """The plugin dictates no model."""

    def test_every_agent_file_says_model_inherit(self):
        files = agent_files()
        self.assertEqual(len(files), 15)
        for name, path in files.items():
            frontmatter = re.match(r"---\n(.*?)\n---\n", read(path), re.DOTALL).group(1)
            self.assertIn("model: inherit", frontmatter.splitlines(), name)

    def test_the_groups_cover_exactly_the_agents_in_the_manifest(self):
        manifest = json.loads(read(os.path.join(PLUGIN, ".claude-plugin", "plugin.json")))
        listed = sorted(os.path.basename(path)[: -len(".md")] for path in manifest["agents"])
        grouped = [agent for agents in collect_run_summary.MODEL_GROUPS.values() for agent in agents]
        self.assertEqual(sorted(grouped), listed)
        self.assertEqual(len(grouped), len(set(grouped)))


if __name__ == "__main__":
    unittest.main()
