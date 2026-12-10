"""The ruleset JSON blocks in docs/installation.md parse and carry the keys the create-ruleset call needs."""
import json
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REQUIRED = ("name", "target", "enforcement", "conditions", "rules")
BLOCK = re.compile(r"^```json\n(.*?)^```$", re.S | re.M)


def blocks():
    """Return the parsed json blocks of docs/installation.md."""
    with open(os.path.join(ROOT, "docs", "installation.md"), encoding="utf-8") as handle:
        return [json.loads(text) for text in BLOCK.findall(handle.read())]


class InstallationRulesets(unittest.TestCase):
    """Each json block of the page is a ruleset an adopter can paste."""

    def test_the_page_has_one_block_for_the_default_branch_and_one_for_the_project_branches(self):
        patterns = [block["conditions"]["ref_name"]["include"] for block in blocks()]
        self.assertEqual(patterns, [["~DEFAULT_BRANCH"], ["refs/heads/project/*"]])

    def test_each_block_has_the_required_keys_and_no_bypass_actor(self):
        for block in blocks():
            for key in REQUIRED:
                self.assertIn(key, block)
            self.assertEqual(block["target"], "branch")
            self.assertIn(block["enforcement"], ("active", "evaluate", "disabled"))
            self.assertEqual(block.get("bypass_actors"), [])
            self.assertTrue(block["rules"])

    def test_each_rule_is_one_the_rest_docs_name_with_its_required_parameters(self):
        needed = {"deletion": set(), "non_fast_forward": set(),
                  "pull_request": {"required_approving_review_count", "dismiss_stale_reviews_on_push",
                                   "require_code_owner_review", "require_last_push_approval",
                                   "required_review_thread_resolution"},
                  "required_status_checks": {"required_status_checks", "strict_required_status_checks_policy"}}
        for block in blocks():
            for rule in block["rules"]:
                self.assertIn(rule["type"], needed)
                self.assertTrue(needed[rule["type"]] <= set(rule.get("parameters", {})), rule["type"])
                for check in rule.get("parameters", {}).get("required_status_checks", []):
                    self.assertIsInstance(check["context"], str)
                    self.assertIsInstance(check["integration_id"], int)

    def test_the_page_tags_its_github_claims(self):
        with open(os.path.join(ROOT, "docs", "installation.md"), encoding="utf-8") as handle:
            text = re.sub(r"\s+", " ", handle.read())
        self.assertIn("vendor docs, untested here", text)
        self.assertNotRegex(text, r"(?i)\b(is|are) (now )?(protected|secure|enforced)\b")


if __name__ == "__main__":
    unittest.main()
