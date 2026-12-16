"""Tests that the community files exist, the README links them, and none holds private data or a dead link."""
import json
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = (
    "CODE_OF_CONDUCT.md", "CONTRIBUTING.md", "SECURITY.md", "SUPPORT.md", "GOVERNANCE.md", "CITATION.cff",
    "CHANGELOG.md", "CONVENTIONS.md", "AGENTS.md", "CLAUDE.md",
)
LINKED = tuple(name for name in FILES if name != "CLAUDE.md")
ADVISORY = "https://github.com/open-coder-ai/engineering-loop/security/advisories/new"
PRIVATE = (
    re.compile(r"org-plan"),
    re.compile(r"claude\.ai/(?:code|chat)"),
    re.compile(r"session_[0-9A-Za-z]{8,}"),
    re.compile(r"/(?:home|root|Users|tmp)/[\w.-]+"),
    re.compile(r"[A-Za-z]:\\Users\\"),
    re.compile(r"[\w.+-]+@(?!example\.com)[\w-]+\.[\w.-]+"),
    re.compile(r"open-coder-ai/(?!(?:engineering-loop|chock)(?![\w-]))[\w.-]+"),
)
LINK = re.compile(r"\]\(([^)#\s]+)(?:#[^)\s]*)?\)")
CATEGORIES = ("Added", "Changed", "Deprecated", "Removed", "Fixed", "Security")
CATEGORY = re.compile(r"(?m)^### (.*)$")


def unknown_categories(text):
    """Return each `### ` heading of a changelog that is not one of the Keep a Changelog categories."""
    return [heading for heading in CATEGORY.findall(text) if heading not in CATEGORIES]


def read(name):
    """Return the text of a file in the repo root."""
    with open(os.path.join(ROOT, name), encoding="utf-8") as handle:
        return handle.read()


class CommunityFiles(unittest.TestCase):
    """Each community file is there, linked from the README, free of private data and its relative links resolve."""

    def test_every_community_file_exists_and_is_not_empty(self):
        for name in FILES:
            with self.subTest(name=name):
                self.assertTrue(read(name).strip())

    def test_the_readme_links_every_community_file_but_claude(self):
        overview = read("docs/overview.md")  # the README's Project list moved here (ES-4)
        for name in LINKED:
            with self.subTest(name=name):
                self.assertIn(f"](../{name})", overview)

    def test_no_community_file_holds_a_private_path_link_or_address(self):
        for name in FILES:
            text = read(name)
            for pattern in PRIVATE:
                with self.subTest(name=name, pattern=pattern.pattern):
                    self.assertIsNone(pattern.search(text), pattern.search(text))

    def test_the_readme_lines_this_change_added_hold_no_private_data(self):
        text = read("docs/overview.md")
        added = text[text.index("## Project"):]
        for pattern in PRIVATE:
            with self.subTest(pattern=pattern.pattern):
                self.assertIsNone(pattern.search(added))

    def test_every_relative_link_resolves(self):
        for name in LINKED:
            for target in LINK.findall(read(name)):
                if re.match(r"[a-z]+:", target):
                    continue
                with self.subTest(name=name, target=target):
                    self.assertTrue(os.path.exists(os.path.join(ROOT, target)))

    def test_security_reports_go_to_the_private_advisory_form(self):
        for name in ("SECURITY.md", "SUPPORT.md", "CODE_OF_CONDUCT.md"):
            with self.subTest(name=name):
                self.assertIn(ADVISORY, read(name))

    def test_claude_md_points_at_agents_md(self):
        self.assertIn("`AGENTS.md`", read("CLAUDE.md"))
        self.assertIn("`AGENTS.md`", read("CONVENTIONS.md"))

    def test_the_sign_off_and_the_suite_commands_are_the_ones_the_repo_uses(self):
        text = read("CONTRIBUTING.md")
        for command in ("python3 -m unittest discover -s tests", "python3 tools/build_packaging.py --check", "git commit -s"):
            with self.subTest(command=command):
                self.assertIn(command, text)

    def test_the_changelog_keeps_an_unreleased_section_that_names_the_manifest_version(self):
        text = read("CHANGELOG.md")
        self.assertRegex(text, r"(?m)^## Unreleased$")
        with open(os.path.join(ROOT, "plugins", "engineering-loop", ".claude-plugin", "plugin.json"),
                  encoding="utf-8") as handle:
            version = json.load(handle)["version"]
        self.assertIn(f"\nVersion {version}.\n", text.split("## Unreleased", 1)[1])
        for number, rest in re.findall(r"(?m)^## (\d+\.\d+\.\d+)(.*)$", text):
            with self.subTest(version=number):
                self.assertRegex(rest, r"^ - \d{4}-\d{2}-\d{2}")

    def test_every_changelog_category_heading_is_a_keep_a_changelog_category(self):
        text = read("CHANGELOG.md")
        self.assertEqual(unknown_categories(text.replace("\n### Fixed\n", "\n### Misc\n", 1)), ["Misc"])
        self.assertEqual(unknown_categories(text), [])
