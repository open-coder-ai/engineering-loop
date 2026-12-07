"""tools/check_skill_frontmatter.py: one failing fixture per rule, and the repo's own files pass."""
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "tools", "check_skill_frontmatter.py")
spec = importlib.util.spec_from_file_location("check_skill_frontmatter", SCRIPT)
lint = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lint)
KEYS = lint.allowed_keys()
GOOD = "---\nname: demo\ndescription: Does a thing.\nargument-hint: \"[idea]\"\n---\nbody\n"


def check(text, folder="demo"):
    """Return (refusals, cannot) for text in a folder."""
    return lint.check_text(text, folder, KEYS)


def messages(result):
    """Return the messages of a list of (line, message)."""
    return [message for _, message in result]


class Rules(unittest.TestCase):
    """Each rule refuses its own fixture and names the line."""

    def test_a_correct_file_passes(self):
        self.assertEqual(check(GOOD), ([], []))

    def test_no_frontmatter_is_refused(self):
        self.assertIn("does not start", messages(check("# title\n")[0])[0])

    def test_name_missing_is_refused(self):
        self.assertIn("name is missing", messages(check("---\ndescription: x\n---\n")[0])[0])

    def test_name_not_the_folder_is_refused(self):
        refusals, cannot = check(GOOD, folder="other")
        self.assertEqual((refusals, cannot), ([(2, "name 'demo' is not the folder name 'other'")], []))

    def test_name_with_capitals_or_underscore_is_refused(self):
        for name in ("Demo", "de_mo", "-demo", "demo-", "de mo"):
            refusals, _ = check(f"---\nname: {name}\ndescription: x\n---\n", folder=name)
            self.assertIn("lower-case letters", messages(refusals)[0], name)

    def test_description_missing_or_empty_is_refused(self):
        for block in ("name: demo\n", "name: demo\ndescription:\n"):
            self.assertIn("description is missing", messages(check(f"---\n{block}---\n")[0])[0])

    def test_description_over_the_limit_is_refused(self):
        refusals, _ = check(f"---\nname: demo\ndescription: {'x' * 1025}\n---\n")
        self.assertEqual(refusals, [(3, "description is 1025 characters; the limit is 1024")])
        self.assertEqual(check(f"---\nname: demo\ndescription: {'x' * 1024}\n---\n"), ([], []))

    def test_description_over_several_lines_is_not_a_pass(self):
        refusals, cannot = check("---\nname: demo\ndescription: >\n  two\n  lines\n---\n")
        self.assertTrue(cannot)
        self.assertEqual(refusals, [])

    def test_angle_brackets_are_refused_in_the_three_keys(self):
        for key, value in (("name", "<demo>"), ("description", "Use <this>"), ("argument-hint", '"[<x>]"')):
            fields = {"name": "demo", "description": "x", "argument-hint": "[x]"}
            fields[key] = value
            text = "---\n" + "".join(f"{k}: {v}\n" for k, v in fields.items()) + "---\n"
            refusals, _ = check(text)
            self.assertTrue(any("angle bracket" in m for m in messages(refusals)), key)

    def test_an_invisible_character_is_refused_with_its_line(self):
        for char in ("\u200b", "\u202e", "\x07", "\ufeff"):
            refusals, _ = check(f"---\nname: demo\ndescription: a{char}b\n---\n")
            self.assertEqual([line for line, _ in refusals], [3], repr(char))
        self.assertEqual(check("---\nname: demo\ndescription: a\tb\n---\n"), ([], []))

    def test_an_unknown_key_is_refused(self):
        refusals, _ = check("---\nname: demo\ndescription: x\nallowed-tools: Read\n---\n")
        self.assertEqual(refusals, [(4, "unknown frontmatter key 'allowed-tools'")])

    def test_a_shape_that_does_not_parse_is_cannot_check(self):
        for body in ("name: demo\n  indented: x\n", "name: demo\n- item\n", "name: demo\n\ndescription: x\n"):
            self.assertTrue(check(f"---\n{body}---\n")[1], body)
        self.assertTrue(check("---\nname: demo\n")[1])

    def test_a_crlf_file_is_read(self):
        self.assertEqual(check(GOOD.replace("\n", "\r\n")), ([], []))


class Command(unittest.TestCase):
    """The command's exit code and its handling of files that are not plain files."""

    def run_on(self, *paths):
        """Return the finished process of the command on the given paths."""
        return subprocess.run([sys.executable, SCRIPT, *paths], capture_output=True, text=True, timeout=30, check=False)

    def skill(self, base, folder, text):
        """Write base/folder/SKILL.md and return its path."""
        os.makedirs(os.path.join(base, folder), exist_ok=True)
        path = os.path.join(base, folder, "SKILL.md")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def test_exit_codes_pass_refuse_and_cannot_check(self):
        with tempfile.TemporaryDirectory() as base:
            good = self.skill(base, "demo", GOOD)
            bad = self.skill(base, "bad", GOOD)
            odd = self.skill(base, "odd", "---\nname: odd\n  x\n---\n")
            self.assertEqual(self.run_on(good).returncode, 0)
            result = self.run_on(bad)
            self.assertEqual(result.returncode, 1)
            self.assertIn(f"{bad}:2: refused", result.stdout)
            self.assertEqual(self.run_on(odd).returncode, 2)
            self.assertEqual(self.run_on(good, bad, odd).returncode, 2)

    def test_a_fifo_a_directory_and_a_missing_file_are_cannot_check_and_do_not_hang(self):
        with tempfile.TemporaryDirectory() as base:
            fifo = os.path.join(base, "SKILL.md")
            os.mkfifo(fifo)
            for path in (fifo, base, os.path.join(base, "none.md")):
                result = self.run_on(path)
                self.assertEqual(result.returncode, 2, path)
                self.assertIn("cannot check", result.stdout)

    def test_a_symlink_and_an_oversized_file_are_cannot_check(self):
        with tempfile.TemporaryDirectory() as base:
            real = self.skill(base, "demo", GOOD)
            link = os.path.join(base, "link.md")
            os.symlink(real, link)
            self.assertEqual(self.run_on(link).returncode, 2)
            big = self.skill(base, "big", GOOD + "x" * (lint.MAX_BYTES + 1))
            self.assertEqual(self.run_on(big).returncode, 2)


class OwnFiles(unittest.TestCase):
    """The repo's own skill and agent files pass."""

    def test_every_skill_and_agent_file_passes(self):
        result = subprocess.run([sys.executable, SCRIPT], capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual((result.returncode, result.stdout.splitlines()[:-1]), (0, []), result.stdout)
        found = lint.files_under(os.path.join(ROOT, "plugins"))
        self.assertGreater(len(found), 20)

    def test_the_key_file_holds_exactly_the_keys_the_files_use(self):
        used = set()
        for path in lint.files_under(os.path.join(ROOT, "plugins")):
            for line in lint.read_bounded(path).split("\n")[1:]:
                if line.rstrip("\r") == "---":
                    break
                used.add(line.split(":")[0])
        self.assertEqual(used, KEYS)


if __name__ == "__main__":
    unittest.main()
