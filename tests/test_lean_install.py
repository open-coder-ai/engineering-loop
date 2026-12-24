"""In a lean run an install of a package nothing names is refused: its code would run before anybody reads it."""
import os
import unittest

from helpers import write
from lean_walk import LeanWalk, next_line

SAID = "install: "
UNNAMED = ("npm install evil-pkg", "pnpm add evil-pkg", "yarn add evil-pkg", "pip install evil-pkg",
           "python3 -m pip install evil-pkg", "uv add evil-pkg", "cargo add evil-pkg",
           "go get example.com/evil/pkg", "gem install evil-pkg", "npx evil-pkg", "uvx evil-pkg")
NEVER_ASKED = ("npm ci", "npm install", "pip install -r requirements.txt", "pip install -e .", "uv sync",
               "pip install --upgrade pip", "npm install --dry-run evil-pkg", "pip install --dry-run evil-pkg")
REQUEST = "Make slugify join the words with a hyphen, with the help of python-slugify. Thanks!"


class Installing(LeanWalk):
    """The gate's answer to what the builder would type."""

    def building(self, request=REQUEST):
        out = self.step(self.first())
        self.points(out, request=request)
        out = self.step(next_line(out))
        return out

    def test_a_package_nothing_names_is_refused_for_every_installer(self):
        self.building()
        for line in UNNAMED:
            with self.subTest(line):
                self.refused(line, SAID)

    def test_what_fetches_nothing_new_is_let_be(self):
        self.building()
        for line in NEVER_ASKED:
            with self.subTest(line):
                self.judge(line)

    def test_the_persons_words_a_manifest_and_the_test_tool_name_a_package(self):
        write(self.repo, "package.json", '{"dependencies": {"left-pad": "1.0.0"}}\n')
        self.commit("manifest")
        self.git("push", "-q", "origin", "main")
        settings = os.path.join(self.project, "engineering-loop.md")
        with open(settings, encoding="utf-8") as handle:
            text = handle.read()
        write(self.project, "engineering-loop.md", text.replace("`python3 -m unittest discover -s tests -t .`",
                                                                "`python3 -m pytest -q`"))
        self.building()
        for line in ("pip install python-slugify", "pip install python_slugify==8.0", "npm install left-pad",
                     "pip install pytest"):
            with self.subTest(line):
                self.judge(line)
        self.refused("pip install python", SAID)  # only a part of a named package

    def test_the_leads_own_point_names_nothing(self):
        out = self.step(self.first())
        self.points(out)
        path = os.path.join(self.spec(), ".run", "points.md")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        write(os.path.dirname(path), "points.md", text.replace("with a hyphen\nFiles", "with evil-pkg\nFiles"))
        self.step(next_line(out))
        self.refused("pip install evil-pkg", SAID)


def load_tests(loader, tests, pattern):
    """Run this module's cases, not the fixtures they stand on."""
    return loader.loadTestsFromTestCase(Installing)


if __name__ == "__main__":
    unittest.main()
