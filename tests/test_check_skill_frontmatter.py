"""tools/check_skill_frontmatter.py: one failing fixture per rule, valid variants pass, the repo's own files pass."""
import importlib.util
import itertools
import os
import subprocess
import sys
import tempfile
import unittest

import helpers

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "tools", "check_skill_frontmatter.py")
spec = importlib.util.spec_from_file_location("check_skill_frontmatter", SCRIPT)
lint = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lint)
GOOD = "---\nname: demo\ndescription: Does a thing.\nargument-hint: \"[idea]\"\n---\nbody\n"
ONE_MIB = 1048576  # written out, so the cap test does not read the constant it checks


def check(text, folder="demo"):
    """Return (refusals, cannot) for text in a folder."""
    return lint.check_text(text, folder)


def messages(result):
    """Return the messages of a list of (line, message)."""
    return [message for _, message in result]


def with_description(value, extra=""):
    """Return a file whose description lines are the given text (already shaped), plus extra frontmatter lines."""
    return f"---\nname: demo\n{value}\n{extra}---\nbody\n"


class Rules(unittest.TestCase):
    """Each rule refuses its own fixture and names the line."""

    def test_a_correct_file_passes(self):
        self.assertEqual(check(GOOD), ([], []))

    def test_no_frontmatter_is_refused(self):
        self.assertIn("does not start", messages(check("# title\n")[0])[0])

    def test_name_missing_is_refused(self):
        self.assertIn("name is missing", messages(check("---\ndescription: x\n---\n")[0])[0])

    def test_name_not_the_folder_is_refused(self):
        self.assertEqual(check(GOOD, folder="other"), ([(2, "name 'demo' is not the folder name 'other'")], []))

    def test_name_with_capitals_or_underscore_is_refused(self):
        for name in ("Demo", "de_mo", "-demo", "demo-", "de mo"):
            refusals, _ = check(f"---\nname: {name}\ndescription: x\n---\n", folder=name)
            self.assertIn("lower-case letters", messages(refusals)[0], name)

    def test_description_missing_or_empty_is_refused(self):
        for block in ("name: demo\n", "name: demo\ndescription:\n"):
            self.assertIn("description is missing", messages(check(f"---\n{block}---\n")[0])[0])

    def test_description_over_the_limit_is_refused_at_1025_and_not_at_1024(self):
        refusals, _ = check(f"---\nname: demo\ndescription: {'x' * 1025}\n---\n")
        self.assertEqual(refusals, [(3, "description is 1025 characters; the limit is 1024")])
        self.assertEqual(check(f"---\nname: demo\ndescription: {'x' * 1024}\n---\n"), ([], []))

    def test_a_description_folded_from_several_lines_is_measured_after_folding(self):
        long = "---\nname: demo\ndescription: >\n" + "".join(f"  {'x' * 99}\n" for _ in range(11)) + "---\n"
        self.assertIn("characters", messages(check(long)[0])[0])
        short = "---\nname: demo\ndescription: >\n" + "".join(f"  {'x' * 99}\n" for _ in range(10)) + "---\n"
        self.assertEqual(check(short), ([], []))

    def test_a_left_angle_bracket_alone_is_refused_in_each_of_the_three_keys(self):
        for key in ("name", "description", "argument-hint"):
            fields = {"name": "demo", "description": "x", "argument-hint": "[x]"}
            fields[key] = "a<b" if key != "name" else "de<mo"
            text = "---\n" + "".join(f"{k}: {v}\n" for k, v in fields.items()) + "---\n"
            refusals, _ = check(text)
            self.assertIn(f"{key} holds an angle bracket <", messages(refusals), key)

    def test_a_right_angle_bracket_alone_is_refused_in_each_of_the_three_keys(self):
        for key in ("name", "description", "argument-hint"):
            fields = {"name": "demo", "description": "x", "argument-hint": "[x]"}
            fields[key] = "a>b" if key != "name" else "de>mo"
            text = "---\n" + "".join(f"{k}: {v}\n" for k, v in fields.items()) + "---\n"
            refusals, _ = check(text)
            self.assertIn(f"{key} holds an angle bracket >", messages(refusals), key)

    def test_a_bracket_in_a_key_the_lint_does_not_read_is_not_refused(self):
        self.assertEqual(check(GOOD.replace("---\nbody", "tools: <a>\n---\nbody")), ([], []))

    def test_an_invisible_character_is_refused_with_its_line(self):
        for char in ("\u200b", "\u200d", "\u200c", "\u202e", "\x07", "\ufeff"):
            refusals, _ = check(f"---\nname: demo\ndescription: a{char}b\n---\n")
            self.assertEqual([line for line, _ in refusals], [3], repr(char))
        self.assertEqual(check("---\nname: demo\ndescription: a\tb\n---\n"), ([], []))

    def test_an_invisible_character_in_a_key_the_lint_does_not_read_is_refused(self):
        refusals, _ = check("---\nname: demo\ndescription: x\ntools: a\u200bb\n---\n")
        self.assertEqual([line for line, _ in refusals], [4])

    def test_a_nul_byte_is_refused(self):
        self.assertEqual(messages(check("---\nname: demo\x00\ndescription: x\n---\n")[0]), ["the file holds a NUL byte"])

    def test_a_duplicate_checked_key_is_refused_with_the_second_line(self):
        for key, value in (("name", "demo"), ("description", "y"), ("argument-hint", "[z]")):
            refusals, _ = check(GOOD.replace("---\nbody", f"{key}: {value}\n---\nbody"))
            self.assertEqual(messages(refusals), [f"{key} appears twice"], key)
            self.assertEqual(refusals[0][0], 5, key)

    def test_a_duplicate_of_a_key_the_lint_does_not_read_is_not_refused(self):
        self.assertEqual(check(GOOD.replace("---\nbody", "model: a\nmodel: b\n---\nbody")), ([], []))

    def test_a_quoted_value_that_is_not_closed_is_refused(self):
        refusals, _ = check('---\nname: demo\ndescription: "never closed\n---\n')
        self.assertEqual(messages(refusals), ["description: a quoted value is not closed"])

    def test_double_quoted_escapes_are_read_before_the_rules_apply(self):
        self.assertEqual(lint.unquote('"a \\"b\\" c"'), 'a "b" c')
        self.assertEqual(lint.unquote("'it''s'"), "it's")
        self.assertEqual(check('---\nname: demo\ndescription: "say \\"hi\\" then stop"\n---\n'), ([], []))
        refusals, _ = check('---\nname: demo\ndescription: "say \\"<\\" then stop"\n---\n')
        self.assertEqual(messages(refusals), ["description holds an angle bracket <"])

    def test_a_block_that_is_not_closed_is_cannot_check(self):
        self.assertEqual(check("---\nname: demo\n")[1], [(1, "the --- frontmatter block is not closed")])


class Variants(unittest.TestCase):
    """Valid frontmatter in every form the reader must accept is never refused."""

    DESCRIPTIONS = (
        "description: Does a thing, then another.",
        'description: "Does a thing: then another."',
        "description: 'Does a thing: it''s fine.'",
        "description: >\n  Does a thing,\n  then another.",
        "description: >-\n  Does a thing,\n  then another.",
        "description: |\n  Does a thing,\n  then another.",
        "description: |+\n  Does a thing.\n\n  Then another.",
        "description: Does a thing,\n  then another on a second line.",
        'description: "Does a thing,\n  then another on a second line."',
        "description: 'Does a thing,\n  then another on a second line.'",
        "description: Does a thing. # a comment",
        'description: "Does a thing." # a comment',
    )
    EXTRAS = (
        "",
        "tools: Read, Grep, Glob\n",
        "allowed-tools:\n  - Read\n  - Grep\n",
        "hooks:\n  PreToolUse:\n    - matcher: Bash\n      hooks:\n        - type: command\n          command: echo hi\n",
        "# a comment line\nmodel: inherit\n",
        '"quoted-key": value\nmetadata: {a: 1, b: [2, 3]}\n',
        "context: fork\nwhen_to_use: when asked\ndisable-model-invocation: true\n",
    )

    def variants(self):
        """Yield (label, text) for every combination of the forms."""
        for bom, newline, spaces, description, extra in itertools.product(
                ("", "\ufeff"), ("\n", "\r\n"), ("", "  "), self.DESCRIPTIONS, self.EXTRAS):
            body = f"---{spaces}\nname: demo\n{description}\nargument-hint: \"[idea]\"\n{extra}---{spaces}\nbody\n"
            yield (bom != "", newline, spaces, description, extra), bom + body.replace("\n", newline)

    def test_at_least_two_hundred_valid_variants_have_no_finding(self):
        count = 0
        for label, text in self.variants():
            self.assertEqual(check(text), ([], []), label)
            count += 1
        self.assertGreaterEqual(count, 200)

    def test_the_same_variants_with_a_bracket_in_the_description_are_all_refused(self):
        for label, text in self.variants():
            refusals, cannot = check(text.replace("Does a thing", "Does <a thing", 1))
            self.assertEqual((messages(refusals), cannot), (["description holds an angle bracket <"], []), label)
            refusals, _ = check(text.replace("Does a thing", "Does a\u200bthing", 1))
            self.assertEqual(len(refusals), 1, label)


class Command(unittest.TestCase):
    """The command's exit code, its output cap and its handling of files that are not plain files."""

    def run_on(self, *paths):
        """Return the finished process of the command on the given paths."""
        return subprocess.run([sys.executable, SCRIPT, *paths], capture_output=True, text=True, timeout=30, check=False)

    def skill(self, base, folder, text):
        """Write base/folder/SKILL.md and return its path."""
        os.makedirs(os.path.join(base, folder), exist_ok=True)
        path = os.path.join(base, folder, "SKILL.md")
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        return path

    def test_exit_codes_pass_refuse_and_cannot_check(self):
        with tempfile.TemporaryDirectory() as base:
            good = self.skill(base, "demo", GOOD)
            bad = self.skill(base, "bad", GOOD)
            odd = self.skill(base, "odd", "---\nname: odd\n")
            self.assertEqual(self.run_on(good).returncode, 0)
            result = self.run_on(bad)
            self.assertEqual(result.returncode, 1)
            self.assertIn(f"{bad}:2: refused", result.stdout)
            self.assertEqual(self.run_on(odd).returncode, 2)
            self.assertEqual(self.run_on(good, bad, odd).returncode, 2)

    def test_with_no_path_and_no_skill_file_the_exit_is_2(self):
        with tempfile.TemporaryDirectory() as base:
            old, lint.ROOT = lint.ROOT, base
            try:
                self.assertEqual(lint.main([]), 2)
            finally:
                lint.ROOT = old

    def test_with_no_path_the_repo_itself_is_checked(self):
        self.assertEqual(lint.main([]), 0)

    def test_files_under_skips_git_and_node_modules_and_takes_agent_files(self):
        with tempfile.TemporaryDirectory() as base:
            wanted = [self.skill(base, "a", GOOD), os.path.join(base, "a", "agents", "x-agent.md")]
            os.makedirs(os.path.dirname(wanted[1]))
            open(wanted[1], "w", encoding="utf-8").close()
            for skipped in ("node_modules/p", ".git/q"):
                self.skill(base, skipped, GOOD)
            open(os.path.join(base, "a", "notes.md"), "w", encoding="utf-8").close()
            self.assertEqual(lint.files_under(base), sorted(wanted))

    def test_an_agent_file_name_must_equal_its_file_name(self):
        with tempfile.TemporaryDirectory() as base:
            folder = os.path.join(base, "s", "agents")
            os.makedirs(folder)
            path = os.path.join(folder, "x-agent.md")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("---\nname: x-agent\ndescription: y\n---\n")
            self.assertEqual(self.run_on(path).returncode, 0)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("---\nname: other-agent\ndescription: y\n---\n")
            self.assertEqual(self.run_on(path).returncode, 1)

    def test_the_output_stops_at_50_findings_and_says_how_many_there_were(self):
        with tempfile.TemporaryDirectory() as base:
            paths = [self.skill(base, f"s{i}", "no frontmatter\n") for i in range(60)]
            result = self.run_on(*paths)
            self.assertEqual(result.returncode, 1)
            lines = result.stdout.splitlines()
            self.assertEqual(len(lines), 51)
            self.assertEqual(lines[-1], "checked 60 files: 60 findings, first 50 shown")

    def test_a_fifo_a_directory_and_a_missing_file_are_cannot_check_and_do_not_hang(self):
        with tempfile.TemporaryDirectory() as base:
            fifo = os.path.join(base, "SKILL.md")
            helpers.mkfifo(fifo)
            for path in (fifo, base, os.path.join(base, "none.md")):
                result = self.run_on(path)
                self.assertEqual(result.returncode, 2, path)
                self.assertIn("cannot check", result.stdout)

    def test_a_symlink_invalid_utf8_and_an_oversized_file_are_cannot_check(self):
        with tempfile.TemporaryDirectory() as base:
            real = self.skill(base, "demo", GOOD)
            link = os.path.join(base, "link.md")
            os.symlink(real, link)
            self.assertEqual(self.run_on(link).returncode, 2)
            padded = "---\nname: big\ndescription: x\n---\n"
            big = self.skill(base, "big", padded + "x" * (ONE_MIB + 1 - len(padded)))
            self.assertEqual(os.path.getsize(big), ONE_MIB + 1)
            self.assertEqual(self.run_on(big).returncode, 2)
            head = padded.replace("big", "exact")
            exact = self.skill(base, "exact", head + "x" * (ONE_MIB - len(head)))
            self.assertEqual(os.path.getsize(exact), ONE_MIB)
            self.assertEqual(self.run_on(exact).returncode, 0)
            with open(os.path.join(base, "bad.md"), "wb") as handle:
                handle.write(b"---\nname: bad\xff\n---\n")
            self.assertEqual(self.run_on(os.path.join(base, "bad.md")).returncode, 2)


class OwnFiles(unittest.TestCase):
    """The repo's own skill and agent files pass."""

    def test_every_skill_and_agent_file_passes(self):
        result = subprocess.run([sys.executable, SCRIPT], capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual((result.returncode, result.stdout.splitlines()[:-1]), (0, []), result.stdout)
        self.assertGreater(len(lint.files_under(os.path.join(ROOT, "plugins"))), 20)


if __name__ == "__main__":
    unittest.main()
