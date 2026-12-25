"""A new package alone orders the second reader, in every manifest the loop knows; a raised version is none."""
import os
import subprocess
import sys
import tempfile
import time
import unittest

from helpers import SCRIPTS, rmtree, write

sys.path.insert(0, SCRIPTS)
import lean_new_packages  # noqa: E402
import lean_reader  # noqa: E402
import lean_reader_reply  # noqa: E402

CSPROJ = '<Project><ItemGroup>\n%s</ItemGroup></Project>\n'
REF = '<PackageReference Include="%s" Version="%s" />\n'
POM = "<project><dependencies>\n%s</dependencies></project>\n"
DEP = "<dependency><groupId>%s</groupId><artifactId>%s</artifactId><version>%s</version></dependency>\n"

# manifest -> (before, the same packages at a raised version, with one new package, the new name)
CASES = {
    "package.json": ('{"dependencies": {"left": "1.0.0"}}', '{"dependencies": {"left": "2.0.0"}}',
                     '{"dependencies": {"left": "1.0.0", "right": "1.0.0"}}', "right"),
    "pyproject.toml": ('[project]\ndependencies = ["left==1"]\n', '[project]\ndependencies = ["left==2"]\n',
                       '[project]\ndependencies = ["left==1", "right"]\n', "right"),
    "requirements.txt": ("left==1\n", "left>=2\n", "left==1\nright\n", "right"),
    "pom.xml": (POM % DEP % ("org.a", "left", "1"), POM % DEP % ("org.a", "left", "2"),
                POM % (DEP % ("org.a", "left", "1") + DEP % ("org.a", "right", "1")), "org.a:right"),
    "build.gradle": ("dependencies {\n  implementation 'org.a:left:1'\n}\n",
                     "dependencies {\n  implementation 'org.a:left:2' // implementation 'org.a:gone:1'\n}\n",
                     "dependencies {\n  implementation 'org.a:left:1'\n  testImplementation(\"org.a:right:1\")\n}\n",
                     "org.a:right"),
    "go.mod": ("module m\nrequire example.com/left v1.0.0\n", "module m\nrequire example.com/left/v2 v2.0.0\n",
               "module m\nrequire (\n\texample.com/left v1.0.0\n\texample.com/right v1.0.0\n)\n", "example.com/right"),
    "Cargo.toml": ('[dependencies]\nleft = "1"\n', '[dependencies]\nleft = "2"\n',
                   '[dependencies]\nleft = "1"\nright = "1"\n', "right"),
    "composer.json": ('{"require": {"a/left": "^1"}}', '{"require": {"a/left": "^2", "php": ">=8.1", "ext-json": "*"}}',
                      '{"require": {"a/left": "^1"}, "require-dev": {"a/right": "^1"}}', "a/right"),
    "app/App.csproj": (CSPROJ % REF % ("Left", "1"), CSPROJ % REF % ("left", "2"),
                       CSPROJ % (REF % ("Left", "1") + REF % ("Right", "1")), "right"),
}


class Repo(unittest.TestCase):
    def setUp(self):
        self.repo = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.repo)
        self.git("init", "-q")

    def git(self, *args):
        done = subprocess.run(["git", "-C", self.repo, "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                              check=True, capture_output=True, text=True)
        return done.stdout.strip()

    def commit(self, files):
        for name, text in files.items():
            if text is None:
                os.remove(os.path.join(self.repo, name))
            else:
                write(self.repo, name, text)
        self.git("add", "-A")
        self.git("commit", "-qm", "c", "--allow-empty")
        return self.git("rev-parse", "HEAD")

    def new(self, before, after):
        base = self.commit(before)
        added, cannot = lean_new_packages.find(self.repo, base, self.commit(after))
        self.assertEqual(cannot, [])
        return sorted(name for _, name in added)


class Manifests(Repo):
    def test_a_new_package_is_seen_and_a_raised_version_is_none(self):
        for path, (before, raised, more, name) in CASES.items():
            with self.subTest(path=path):
                self.assertEqual(self.new({path: before}, {path: raised}), [])
                self.assertEqual(self.new({path: before}, {path: more}), [name])

    def test_a_move_to_the_catalog_or_between_builds_is_none(self):
        inline = 'dependencies { implementation("org.a:left:1") }\n'
        catalog = '[libraries]\na-left = { module = "org.a:left", version = "1" }\n'
        self.assertEqual(self.new({"build.gradle.kts": inline},
                                  {"build.gradle.kts": "dependencies { implementation(libs.a.left) }\n",
                                   "gradle/libs.versions.toml": catalog}), [])
        self.assertEqual(self.new({"pom.xml": POM % DEP % ("org.a", "left", "1"), "build.gradle.kts": None},
                                  {"pom.xml": None, "build.gradle": inline}), [])

    def test_an_npm_override_is_none_and_an_alias_is_one(self):
        before = {"package.json": '{"dependencies": {"left": "1"}}'}
        self.assertEqual(self.new(before, {"package.json": '{"dependencies": {"left": "1"}, "overrides": {"x": "2"}}'}),
                         [])
        aliased = '{"dependencies": {"left": "1", "x": "npm:other@1"}}'
        self.assertEqual(self.new(before, {"package.json": aliased}), ["other"])

    def test_a_manifest_that_cannot_be_read_is_said(self):
        base = self.commit({"composer.json": "{}"})
        added, cannot = lean_new_packages.find(self.repo, base, self.commit({"composer.json": "{"}))
        self.assertEqual((added, [path for path, _ in cannot]), ([], ["composer.json"]))


class Wanted(unittest.TestCase):
    def facts(self, new):
        return {"files": {"changed": ["pom.xml"]}, "signals": ["package"], "new_packages": new,
                "old_tests": {"changed": []}}

    def test_a_new_package_alone_orders_the_reader(self):
        points = "Files: pom.xml\nTouches: none\n"
        self.assertIn("new package", lean_reader.wanted(points, self.facts(["org.a:right (pom.xml)"]), "", {}))
        self.assertNotIn("new package", lean_reader.wanted(points, self.facts([]), "", {}))


# name -> (head, the piece repeated): texts that cost a backtracking pattern minutes
HOSTILE = {"exclusions": ("", "<exclusions>"), "dependency": ("", "<dependency>"),
           "group": ("", "<dependency><groupId>"), "closers": ("<a>" * 20000, "</b>"), "open tag": ("<", "a"),
           "comments": ("", "<!--"), "element": ("", "<PackageReference "), "include": ("<PackageReference ", "Include "),
           "quote": ('"', "a."), "single": ("'", "a-"), "escapes": ('"', '\\"'), "use": ("", "implementation "),
           "call": ("", "implementation("), "blocks": ("", "/*"), "triple": ("", '"""'),
           "spaces": ("implementation", " "), "brackets": ("implementation", "("), "id": ("", "id "),
           "gap": ("group", " "), "word": ("", "a"), "marks": ("", "."), "I": ("", "I "), "unread": ("I", " "),
           "form": ("ROW", " "), "bar": ("BLOCK or NOTE", " ")}


def echoes(text, _catalog):
    """The reply's two patterns, on one line of a reply."""
    return lean_reader_reply.no_reading([text])


class Hostile(unittest.TestCase):
    """A manifest is a stranger's file: no text may hold the check up."""

    def test_every_reader_is_done_in_its_time(self):
        readers = [lean_new_packages.pom, lean_new_packages.gradle, lean_new_packages.dotnet,
                   echoes]
        for size, most in ((200_000, 1.0), (1_000_000, 3.0)):
            for name, (head, piece) in HOSTILE.items():
                text = (head + piece * (size // len(piece) + 1))[:size]
                for read in readers:
                    with self.subTest(text=name, size=size, read=read.__name__):
                        began = time.process_time()
                        read(text, {})
                        self.assertLess(time.process_time() - began, most)


class TooLarge(Repo):
    def test_a_manifest_over_the_limit_is_said(self):
        base = self.commit({"pom.xml": POM % ""})
        added, cannot = lean_new_packages.find(self.repo, base, self.commit({"pom.xml": POM % (" " * 1_000_001)}))
        self.assertEqual((added, [path for path, _ in cannot]), ([], ["pom.xml"]))
        self.assertIn("too large", cannot[0][1])


if __name__ == "__main__":
    unittest.main()
