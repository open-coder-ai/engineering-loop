"""Tests that docs/STANDARDS.md keeps its three sections, that every 'In use today' row names a basis that exists, and that nothing planned is claimed as in use."""
import glob
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = os.path.join(ROOT, "docs", "STANDARDS.md")
TICKS = re.compile(r"`([^`]+)`")
PRIVATE = re.compile(r"/(?:home|tmp|root)/")


def read(path):
    """Return a file's text."""
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def sections(text):
    """Return {heading: body} for each '## ' section of the page."""
    parts = re.split(r"^## (.+)$", text, flags=re.MULTILINE)
    return {parts[i].strip(): parts[i + 1] for i in range(1, len(parts) - 1, 2)}


def rows(body):
    """Return the cells of each table row of a section body, header and rule rows left out."""
    found = []
    for line in body.splitlines():
        if line.startswith("|") and not re.match(r"^\|[\s|-]+\|$", line):
            found.append([cell.strip() for cell in line.strip().strip("|").split(" | ")])
    return found[1:]


def paths_in(cell):
    """Return the backticked paths in a cell: a token with a slash or a file extension, never a bare word."""
    return [token for token in TICKS.findall(cell) if "/" in token or re.search(r"\.\w+$", token) or token.isupper()]


def paths_in_token(cell):
    """Return the text a row says to look for: the one backticked string of the cell."""
    found = TICKS.findall(cell)
    return found[0] if len(found) == 1 else ""


def text_of(paths):
    """Return the joined text of every file the basis paths name, folders read file by file."""
    found = []
    for path in paths:
        for name in glob.glob(os.path.join(ROOT, path)):
            names = [os.path.join(d, f) for d, _, fs in os.walk(name) for f in fs] if os.path.isdir(name) else [name]
            for item in names:
                try:
                    found.append(read(item))
                except (OSError, UnicodeDecodeError):
                    continue
    return "\n".join(found)


class StandardsPage(unittest.TestCase):
    """The page says what the loop follows, and only what the repo shows."""

    @classmethod
    def setUpClass(cls):
        """Read the page once."""
        cls.text = read(PAGE)
        cls.parts = sections(cls.text)

    def test_the_three_sections_exist(self):
        for name in ("In use today", "Planned", "Deliberately not used"):
            self.assertIn(name, self.parts)

    def test_every_in_use_row_names_a_basis_that_exists_and_a_limit(self):
        table = rows(self.parts["In use today"].split("### ")[0])
        self.assertTrue(table)
        for cells in table:
            self.assertEqual(len(cells), 5, cells)
            basis = paths_in(cells[2])
            self.assertTrue(basis, f"no basis path in the row for {cells[0]}")
            for path in basis:
                self.assertTrue(glob.glob(os.path.join(ROOT, path)), f"{cells[0]}: {path} does not exist")
            self.assertTrue(cells[3], f"{cells[0]} says nothing about what it does not cover")
            token = paths_in_token(cells[4])
            self.assertTrue(token, f"{cells[0]} has no look-for text")
            self.assertIn(token, text_of(basis), f"{cells[0]}: {token!r} is in none of its basis files")

    def test_every_skill_file_has_a_name_that_is_its_folder_and_a_description(self):
        names = glob.glob(os.path.join(ROOT, "plugins", "engineering-loop", "skills", "*", "SKILL.md"))
        self.assertTrue(names)
        for name in names:
            head = re.match(r"---\r?\n(.*?)\r?\n---", read(name), re.DOTALL)
            self.assertTrue(head, name)
            folder = os.path.basename(os.path.dirname(name))
            self.assertRegex(head.group(1), rf"(?m)^name: {re.escape(folder)}\s*$")
            self.assertRegex(head.group(1), r"(?m)^description: \S")

    def test_every_design_pattern_row_names_a_basis_that_exists(self):
        body = self.parts["In use today"].split("### Design patterns, by their common names")[1]
        table = rows(body)
        self.assertTrue(table)
        for cells in table:
            basis = paths_in(cells[2])
            self.assertTrue(basis, f"no basis path in the row for {cells[0]}")
            for path in basis:
                self.assertTrue(glob.glob(os.path.join(ROOT, path)), f"{cells[0]}: {path} does not exist")

    def test_every_planned_row_is_marked_not_built(self):
        table = rows(self.parts["Planned"])
        self.assertTrue(table)
        for cells in table:
            self.assertIn("not built", cells[-1], cells)

    def test_no_planned_standard_is_claimed_as_in_use(self):
        in_use = self.parts["In use today"]
        for cells in rows(self.parts["Planned"]):
            for name in re.split(r"[;,]| with ", cells[1]):
                name = re.sub(r"\s*(\(.*?\)|v?\d[\w.]*)\s*$", "", name.strip()).strip()
                if len(name) > 3:
                    self.assertNotIn(name, in_use, f"{name} is planned but appears under In use today")

    def test_every_not_used_row_gives_a_reason(self):
        table = rows(self.parts["Deliberately not used"])
        self.assertTrue(table)
        for cells in table:
            self.assertTrue(cells[1], cells)

    def test_the_page_names_no_private_path(self):
        self.assertIsNone(PRIVATE.search(self.text))

    def test_the_readme_pages_link_the_page(self):
        self.assertIn("`docs/STANDARDS.md`", read(os.path.join(ROOT, "docs", "overview.md")))


if __name__ == "__main__":
    unittest.main()
