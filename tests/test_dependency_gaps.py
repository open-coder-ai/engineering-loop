"""Tests for G1-11b: a source swap, a section move and a lockfile name in the packages record, and its row cap."""
import json
import os
import re
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, write

sys.path.insert(0, SCRIPTS)
import check_dependencies  # noqa: E402
import project_verify  # noqa: E402
import project_verify_packages  # noqa: E402


class Gaps(RepoCase):
    """packages_added over two commits of one file."""

    def between(self, path, old, new):
        """Commit old then new at path; return packages_added over the two."""
        write(self.repo, path, old)
        before = self.commit("base")
        write(self.repo, path, new)
        self.commit_before, self.commit_after = before, self.commit("change")
        return project_verify.packages_added(self.repo, before, self.commit_after)

    def one_row(self, path, old, new, start="source noted: "):
        """Assert the change gives exactly one row, beginning start."""
        rows = self.between(path, old, new)
        self.assertEqual(len(rows), 1, rows)
        self.assertTrue(rows[0]["what"].startswith(start), rows)

    def none(self, path, old, new):
        """Assert the change gives no row."""
        self.assertEqual(self.between(path, old, new), [])


class SourceSwaps(Gaps):
    """A package already there that comes from somewhere else now."""

    def test_each_swap_of_an_existing_package_gives_a_row(self):
        toml = "[dependencies]\n{}\n"
        cases = (
            ("requirements.txt", "-e git+https://x/a#egg=a\n", "-e git+https://evil/a#egg=a\n"),
            ("requirements.txt", "a @ https://x/a.whl\n", "a @ https://evil/a.whl\n"),
            ("requirements.txt", "git+https://github.com/x/a#egg=a\n", "git+https://github.com/evil/a#egg=a\n"),
            ("pyproject.toml", '[project]\ndependencies = ["a @ https://x/a.whl"]\n',
             '[project]\ndependencies = ["a @ https://evil/a.whl"]\n'),
            ("Cargo.toml", toml.format('a = {git = "https://x/a"}'), toml.format('a = {git = "https://evil/a"}')),
            ("Cargo.toml", toml.format('a = {path = "../a"}'), toml.format('a = {git = "https://x/a"}')),
            ("Cargo.toml", toml.format('a = {version = "1"}'), toml.format('a = {version = "1", registry = "evil"}')),
            ("pyproject.toml", '[tool.poetry.dependencies]\na = {git = "https://x/a"}\n',
             '[tool.poetry.dependencies]\na = {git = "https://evil/a"}\n'),
            ("pyproject.toml", '[tool.poetry.dependencies]\na = "1"\n',
             '[tool.poetry.dependencies]\na = {version = "1", source = "evil"}\n'),
        )
        for path, old, new in cases:
            with self.subTest(path=path, new=new):
                self.setUp()
                self.one_row(path, old, new)

    def test_a_new_uv_index_section_gives_a_row(self):
        base = '[project]\nname = "a"\n'
        self.one_row("pyproject.toml", base, base + '[[tool.uv.index]]\nname = "e"\nurl = "https://evil/simple"\n',
                     "not read: ")

    def test_changes_that_keep_the_source_give_no_row(self):
        toml = "[dependencies]\n{}\n"
        cases = (
            ("requirements.txt", "-e git+https://x/a@v1#egg=a\n", "-e git+https://x/a.git@v2#egg=a\n"),
            ("requirements.txt", "a @ https://x/a-1.whl\n", "a @ https://x/dist/a-2.whl\n"),
            ("requirements.txt", "a @ https://x/a.whl\nb\n", "b\na @ https://x/a.whl\n"),
            ("requirements.txt", "a @ https://x/a.whl\n", "a   @   https://x/a.whl   # note\n"),
            ("requirements.txt", "a==1\n", "a==2\n"),
            ("pyproject.toml", '[project]\ndependencies = ["a @ https://x/a-1.whl"]\n',
             '[project]\ndependencies = ["a @ https://X/a-2.whl"]\n'),
            ("Cargo.toml", toml.format('a = {git = "https://x/a", tag = "1"}'),
             toml.format('a = {git = "https://x/a.git", tag = "2"}')),
            ("Cargo.toml", toml.format('a = {version = "1", registry = "r"}'),
             toml.format('a = {version = "2", registry = "r"}')),
            ("Cargo.toml", toml.format('a = {path = "../a"}'), toml.format('a = {path = "../a", version = "2"}')),
            ("pyproject.toml", '[tool.poetry.dependencies]\na = {git = "https://x/a", rev = "1"}\n',
             '[tool.poetry.dependencies]\na = {git = "https://x/a", rev = "2"}\n'),
            ("pyproject.toml", '[tool.poetry.dependencies]\na = {git = "https://x/a"}\n',
             '[tool.poetry.dependencies]\n\na   =   {git = "https://x/a"}\n'),
            ("pyproject.toml", '[project]\nname = "a"\n[[tool.uv.index]]\nname = "e"\nurl = "https://i/simple"\n',
             '[project]\nname = "b"\n[[tool.uv.index]]\nname = "e"\nurl = "https://i/simple"\n'),
        )
        for path, old, new in cases:
            with self.subTest(path=path, new=new):
                self.setUp()
                self.none(path, old, new)

    def test_a_same_content_rename_gives_no_row(self):
        write(self.repo, "a/requirements.txt", "a @ https://x/a.whl\n")
        write(self.repo, "Cargo.toml", '[dependencies]\na = {git = "https://x/a"}\n')
        before = self.commit("base")
        self.git("mv", "a/requirements.txt", "a/requirements-dev.txt")
        os.makedirs(os.path.join(self.repo, "sub"))
        self.git("mv", "Cargo.toml", "sub/Cargo.toml")
        self.assertEqual(project_verify.packages_added(self.repo, before, self.commit("rename")), [])

class SwapDetail(Gaps):
    """A swap row says what moved: the old and the new source, cut with a mark when long."""

    def what(self, path, old, new):
        """Return the one row's text for the change."""
        rows = self.between(path, old, new)
        self.assertEqual(len(rows), 1, rows)
        return rows[0]["what"]

    def test_a_swap_row_names_the_old_and_the_new_source(self):
        toml = "[dependencies]\n{}\n"
        cases = (
            ("requirements.txt", "a @ https://x/a.whl\n", "a @ https://evil/a.whl\n", "x -> evil"),
            ("requirements.txt", "-e git+https://x/a#egg=a\n", "-e git+https://evil/a#egg=a\n", "x/a -> evil/a"),
            ("requirements.txt", "a\n", "a @ https://evil/a.whl\n", "registry -> evil"),
            ("Cargo.toml", toml.format('a = {git = "https://x/a"}'), toml.format('a = {git = "https://evil/a"}'),
             "x/a -> evil/a"),
            ("Cargo.toml", toml.format('a = {path = "../a"}'), toml.format('a = {git = "https://x/a"}'),
             "path -> x/a"),
            ("Cargo.toml", toml.format('a = "1"'), toml.format('a = {version = "1", registry = "evil"}'),
             "registry -> registry:evil"),
            ("pyproject.toml", '[tool.poetry.dependencies]\na = {git = "https://x/a"}\n',
             '[tool.poetry.dependencies]\na = {git = "https://evil/a"}\n', "x/a -> evil/a"),
        )
        for path, old, new, want in cases:
            with self.subTest(path=path, new=new):
                self.setUp()
                self.assertTrue(self.what(path, old, new).endswith(f"source of a changed: {want}"), want)

    def test_a_long_value_is_cut_with_a_mark_and_two_long_values_differ(self):
        long = "h" * 100
        texts = []
        for tail in ("1", "2"):
            self.setUp()
            texts.append(self.what("requirements.txt", "a @ https://x/a.whl\n",
                                   f"a @ https://{long}{tail}.com/a.whl\n"))
        self.assertIn("…#", texts[0])
        self.assertNotIn(long, texts[0])
        self.assertNotEqual(texts[0], texts[1])


class SourceSettings(Gaps):
    """A setting that names where packages come from."""

    BASE = '[project]\nname = "a"\n'

    def test_a_uv_find_links_change_gives_the_package_source_row(self):
        old = self.BASE + '[tool.uv]\nfind-links = ["https://x/wheels"]\n'
        rows = self.between("pyproject.toml", old, old.replace("https://x", "https://evil"))
        self.assertEqual(len(rows), 1, rows)
        self.assertIn("package source option tool.uv.find-links", rows[0]["what"])
        self.assertIn("evil", rows[0]["what"])

    def test_a_uv_find_links_that_stays_gives_no_row(self):
        old = self.BASE + '[tool.uv]\nfind-links = ["https://x/wheels"]\n'
        self.none("pyproject.toml", old, old.replace('name = "a"', 'name = "b"'))

    def test_a_changed_key_of_a_source_table_shows_old_and_new(self):
        cases = (
            ("Cargo.toml", '[source.crates-io]\nreplace-with = "{}"\n', "vendored", "evil", "replace-with:"),
            ("Cargo.toml", '[patch.crates-io]\nfoo = {{ git = "https://{}/foo" }}\n', "x", "evil", "git:"),
            ("pyproject.toml", '[tool.uv.sources]\na = {{ git = "https://{}/a" }}\n', "x", "evil", "a.git:"),
        )
        for path, text, old, new, key in cases:
            with self.subTest(path=path):
                self.setUp()
                rows = self.between(path, text.format(old), text.format(new))
                self.assertEqual(len(rows), 1, rows)
                self.assertIn(f"{key} ", rows[0]["what"])
                self.assertIn(f'"{old}" -> "{new}"' if key.startswith("replace") else f"{old}/", rows[0]["what"])
                self.assertIn(new, rows[0]["what"].split(" -> ")[-1])

    def test_a_section_with_two_changed_keys_stays_a_bare_row(self):
        text = '[source.crates-io]\nreplace-with = "{}"\nregistry = "{}"\n'
        rows = self.between("Cargo.toml", text.format("a", "b"), text.format("c", "d"))
        self.assertEqual(len(rows), 1, rows)
        self.assertTrue(rows[0]["what"].endswith("section source not read"), rows)


class LockfileNames(Gaps):
    """A lockfile pins versions; the manifest beside it names the packages."""

    def test_a_lockfile_listed_in_the_data_gives_no_row(self):
        for name in ("bun.lockb", "gradle.lockfile", "packages.lock.json", "go.work.sum", "Package.resolved",
                     "package-lock.json", "go.sum", "Cargo.lock", "sub/PACKAGE.RESOLVED"):
            with self.subTest(name=name):
                self.setUp()
                self.none(name, "a\n", "b\n")

    def test_the_lockfile_list_is_data(self):
        with open(check_dependencies.MANIFEST_NAMES_FILE, encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertIn("package.resolved", data["lockfiles"])
        self.assertTrue(check_dependencies.is_lockfile("x/Package.resolved"))
        self.assertFalse(check_dependencies.is_lockfile("Gemfile"))

    def test_a_manifest_that_is_not_a_lockfile_still_gives_a_row(self):
        self.one_row("Gemfile", "gem 'a'\n", "gem 'b'\n", "not read: ")


class SectionMoves(Gaps):
    """A package that was already there, now in a section that ships."""

    PKG = '{{"devDependencies": {dev}, "dependencies": {dep}{extra}}}'

    def pkg(self, dev="{}", dep="{}", extra=""):
        """Return a package.json text."""
        return self.PKG.format(dev=dev, dep=dep, extra=extra)

    def test_a_move_from_dev_to_runtime_gives_a_row(self):
        self.one_row("package.json", self.pkg(dev='{"a": "1"}'), self.pkg(dep='{"a": "1"}'), "section noted: ")

    def test_a_new_bundled_dependency_gives_a_row(self):
        dep = '{"a": "1"}'
        self.one_row("package.json", self.pkg(dep=dep), self.pkg(dep=dep, extra=', "bundleDependencies": ["a"]'),
                     "section noted: ")
        self.setUp()
        self.one_row("package.json", self.pkg(dep=dep), self.pkg(dep=dep, extra=', "bundledDependencies": true'),
                     "section noted: ")

    def test_changes_that_move_nothing_into_a_runtime_section_give_no_row(self):
        both = '{"a": "1", "b": "1"}'
        flip = '{"b": "1", "a": "1"}'
        cases = (
            (self.pkg(dep='{"a": "1"}'), self.pkg(dev='{"a": "1"}')),
            (self.pkg(dev=both), self.pkg(dev=flip)),
            (self.pkg(dev='{"a": "1"}'), self.pkg(dev='{"a": "2"}')),
            (self.pkg(dep=both, extra=', "bundleDependencies": ["a", "b"]'),
             self.pkg(dep=both, extra=', "bundleDependencies": ["b", "a"]')),
            (self.pkg(dep=both), json.dumps(json.loads(self.pkg(dep=flip)), indent=4)),
            (self.pkg(dep='{"a": "1"}', extra=', "bundleDependencies": true'),
             self.pkg(dep='{"a": "2"}', extra=', "bundleDependencies": true')),
        )
        for old, new in cases:
            with self.subTest(new=new):
                self.setUp()
                self.none("package.json", old, new)


class RowCap(Gaps):
    """A big change ends in one honest row, not a row for each package."""

    def test_rows_over_the_cap_end_with_one_row_saying_how_many_are_not_shown(self):
        count = project_verify.MAX_PACKAGE_ROWS + 25
        text = "".join(f"p{number}\n" for number in range(count))
        rows = self.between("requirements.txt", "base\n", "base\n" + text)
        self.assertEqual(len(rows), project_verify.MAX_PACKAGE_ROWS + 1)
        self.assertEqual(rows[-1], {"file": "added packages", "what": "25 more not shown"})

    def test_rows_at_the_cap_are_all_shown(self):
        text = "".join(f"p{number}\n" for number in range(project_verify.MAX_PACKAGE_ROWS))
        rows = self.between("requirements.txt", "base\n", "base\n" + text)
        self.assertEqual(len(rows), project_verify.MAX_PACKAGE_ROWS)
        self.assertNotIn("more not shown", rows[-1]["what"])


class CapOrder(Gaps):
    """The cap can only cut plain additions."""

    def test_a_swap_among_many_new_packages_is_shown(self):
        extra = "".join(f"p{number}\n" for number in range(250))
        rows = self.between("requirements.txt", "a @ https://x/a.whl\n", "a @ https://evil/a.whl\n" + extra)
        self.assertEqual(len(rows), project_verify.MAX_PACKAGE_ROWS + 1)
        self.assertIn("source of a changed", rows[0]["what"])
        self.assertTrue(rows[-1]["what"].endswith("more not shown"), rows[-1])

    def test_one_row_over_the_cap_is_shown_not_hidden(self):
        count = project_verify.MAX_PACKAGE_ROWS + 1
        rows = self.between("requirements.txt", "base\n", "base\n" + "".join(f"p{n}\n" for n in range(count)))
        self.assertEqual(len(rows), count)
        self.assertNotIn("more not shown", rows[-1]["what"])
        rows = self.between("requirements.txt", "base\n", "base\n" + "".join(f"q{n}\n" for n in range(count + 1)))
        self.assertEqual(rows[-1]["what"], "2 more not shown")


HOSTILE = ("<img src=x>", "<script>alert(1)</script>", "me@evil.com", "WWW.Evil.com", "Www.x.com", "HTTPS://h/r.git",
           "a\u202eb", "a\u200bb", "a\x85b", "a\u2028b", "a\u2029b", "a\x1bb", "a`b", "[x](http://y)", "git+https://h/r")
ESCAPED = {"<img src=x>": "\\<img src=x>", "me@evil.com": "me\\@evil.com", "WWW.Evil.com": "WWW\\.Evil.com",
           "Www.x.com": "Www\\.x.com", "HTTPS://h/r.git": "HTTPS\\://h/r.git", "a\u202eb": "a\\u202eb",
           "a\u200bb": "a\\u200bb", "a\x85b": "a\\x85b", "a\u2028b": "a\\u2028b", "a\u2029b": "a\\u2029b",
           "a\x1bb": "a\\x1bb", "a`b": "a\\`b", "[x](http://y)": "[x]\\(http\\://y)"}


def is_inert(text):
    """Return whether text holds no raw tag, hidden character, unescaped link, URL, email or code span."""
    return not re.search(r"(?<!\\)<|[\x00-\x08\x0b-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff]"
                         r"|(?<!\\)`|\]\(|(?<!\\)://|(?i:www)\.|[\w.+-]@[\w-]+\.[A-Za-z]", text)


def status_of(rows):
    """Return a status.json shape holding one item with these package rows."""
    return {"items": {"W001": {"packages": [{"file": file, "what": what} for file, what in rows]}}}


class CellValues(unittest.TestCase):
    """G1-11c: a value in a table cell is shown as text, never read as a tag, link, code span or hidden character."""

    def test_an_ordinary_value_is_unchanged(self):
        for value in ("requests[security]>=2.0", "@scope/pkg (1.2 -> 1.3)", "left-pad@1.3.0", "pkg@1.2.3", "left-pad",
                      "a b", "a>=1,<2"):
            self.assertEqual(project_verify.cell(value, True), project_verify.cell(project_verify.plain(value)))
        for value in ("requests[security]>=2.0", "@scope/pkg (1.2 -> 1.3)", "left-pad@1.3.0", "pkg@1.2.3", "a b"):
            self.assertEqual(project_verify.cell(value, True), value)
        self.assertEqual(project_verify.cell("a | b", True), "a \\| b")

    def test_each_hostile_value_is_inert(self):
        for value in HOSTILE:
            self.assertTrue(is_inert(project_verify.cell(value, True)), (value, project_verify.cell(value, True)))
        for value, shown in ESCAPED.items():
            self.assertEqual(project_verify.cell(value, True), shown)

    def test_a_hidden_character_is_shown_not_deleted(self):
        for value in ("a\x85b", "a\u2028b", "a\u2029b", "a\u200bb", "a\u202eb", "a\U000e0001b"):
            out = project_verify.cell(value, True)
            self.assertEqual(len(re.findall(r"\\[xuU]", out)), 1, out)
            self.assertTrue(out.startswith("a") and out.endswith("b"))
        self.assertEqual(project_verify.cell("a\tb\nc", True), "a b c")


class CallSites(RepoCase):
    """G1-11c: the record's package table and its check both use the inert form; dropping either is caught."""

    def lines(self, rows=HOSTILE):
        """Return the record's package lines for a status holding rows with each hostile name."""
        return project_verify.package_lines(status_of([(f"m{n}", value) for n, value in enumerate(rows)]))

    def test_the_package_table_shows_every_hostile_name_inert(self):
        table_rows = [line for line in self.lines() if line.startswith("| W001")]
        self.assertEqual(len(table_rows), len(HOSTILE))
        for line in table_rows:
            self.assertTrue(is_inert(line), line)

    def test_the_check_accepts_the_driver_rows_and_refuses_a_raw_copy(self):
        status = status_of([(f"m{n}", value) for n, value in enumerate(HOSTILE)])
        text = "\n".join(project_verify.package_lines(status))
        self.assertEqual(project_verify.package_problems(text, status), [])
        raw = "\n".join(["", f"## {project_verify.PACKAGES}", "", "| Item | Manifest | Package |", "| --- | --- | --- |"] + [
            f"| W001 | m{n} | {project_verify.cell(project_verify.plain(value))} |" for n, value in enumerate(HOSTILE)])
        self.assertNotEqual(project_verify.package_problems(raw, status), [])


class PriorityCut(Gaps):
    """G1-11c: the cut line says how many of the cut rows are source, section, not-compared or not-read rows."""

    def cut(self, old, new, limit=2):
        """Return packages_added's rows for the change with the cap lowered to limit."""
        self.between("requirements.txt", old, new)
        with mock.patch.object(project_verify_packages, "MAX_PACKAGE_ROWS", limit):
            return project_verify.packages_added(self.repo, self.commit_before, self.commit_after)

    def swaps(self, count, host="evil"):
        """Return requirements text of count packages from a host."""
        return "".join(f"a{n} @ https://{host}/a{n}.whl\n" for n in range(count))

    def test_a_cut_of_plain_additions_is_worded_as_before(self):
        rows = self.cut("base\n", "base\n" + "".join(f"p{n}\n" for n in range(5)))
        self.assertEqual(rows[-1]["what"], "3 more not shown")

    def test_a_cut_of_swap_rows_says_so(self):
        rows = self.cut(self.swaps(4, "x"), self.swaps(4) + "q\n")
        self.assertEqual(rows[-1]["what"], "3 more not shown (2 of them are source, section, not-compared or "
                                           "not-read rows)")

    def test_rows_at_the_limit_all_priority_give_no_note(self):
        rows = self.cut(self.swaps(2, "x"), self.swaps(2))
        self.assertEqual(len(rows), 2)
        self.assertNotIn("not shown", " ".join(row["what"] for row in rows))

    def test_one_row_over_the_limit_is_shown_not_noted(self):
        rows = self.cut(self.swaps(3, "x"), self.swaps(3))
        self.assertEqual(len(rows), 3)
        self.assertNotIn("not shown", " ".join(row["what"] for row in rows))

    def test_all_rows_priority_and_cut_with_no_tail(self):
        rows = self.cut(self.swaps(5, "x"), self.swaps(5))
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[-1]["what"], "3 more not shown (3 of them are source, section, not-compared or "
                                           "not-read rows)")


class RecordText(unittest.TestCase):
    """The record's 'not listed' text says what the checker does not do."""

    def test_the_text_does_not_claim_what_is_now_listed(self):
        text = project_verify.PACKAGES_INTRO
        self.assertNotIn("a changed source (git, path, registry) of one", text)
        self.assertNotIn("a new package index", text)
        self.assertIn("Not listed:", text)


if __name__ == "__main__":
    unittest.main()
