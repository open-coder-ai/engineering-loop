"""The 'Never' blocks of the skills and AGENTS.md match never_rules.json, and each tier a line claims is backed."""
import ast
import json
import os
import sys
import unittest

from helpers import SCRIPTS
from test_gate_trust import TrustBase

TESTS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, os.path.join(ROOT, "tools"))
import gen_never  # noqa: E402

MAX_LINES = 12
SMALLEST = {"rules": 3}
FIELDS = {"id", "action", "why", "tier", "files", "test", "test_kind"}
GATE_TEST = "test_never_rules.GateExamples.test_each_gate_line_is_refused"
COMPLAINT = "Engineering loop: refused."


def read(path):
    """Return the text of a file."""
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def defined(dotted):
    """Say whether tests/<module>.py holds class.method named by 'module.Class.method'."""
    module, klass, method = dotted.split(".")
    tree = ast.parse(read(os.path.join(TESTS, module + ".py")))
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == klass:
            return any(isinstance(item, ast.FunctionDef) and item.name == method for item in node.body)
    return False


class BlocksMatchTheData(unittest.TestCase):
    """A block that differs from what the generator writes from the data fails here."""

    def setUp(self):
        """Load the records."""
        self.rules = gen_never.load()

    def test_every_block_is_what_the_generator_writes(self):
        for name in gen_never.files(self.rules):
            with self.subTest(file=name):
                text = read(gen_never.target(name))
                self.assertEqual(gen_never.current(text), gen_never.block(self.rules, name),
                                 f"run python3 tools/gen_never.py: the block of {name} differs from the data")

    def test_the_check_mode_of_the_generator_passes(self):
        self.assertEqual(gen_never.main(["--check"]), 0)

    def test_a_line_edited_by_hand_is_seen_as_drift(self):
        block = gen_never.block(self.rules, "build")
        text = "# Title\n\nintro\n\n" + block + "\n## Next\n"
        self.assertEqual(gen_never.current(text), block)
        for old, new in (("Never", "Always"), ("refused by the gate", "refused in CI"), ("- ", "")):
            hand = text.replace(old, new, 1) if old != "Never" else text.replace("**Never:**", "**Always:**", 1)
            self.assertNotEqual(gen_never.current(hand), block, (old, new))
        removed = "\n".join(row for row in text.split("\n") if not row.startswith("- Commit production"))
        self.assertNotEqual(gen_never.current(removed), block)

    def test_the_generator_puts_a_new_block_before_the_first_section_and_replaces_it_in_place(self):
        text = "# Title\n\nintro\n\n## One\nbody\n"
        placed = gen_never.place(text, gen_never.block(self.rules, "build"))
        self.assertTrue(placed.index(gen_never.BEGIN) < placed.index("## One"))
        self.assertEqual(gen_never.place(placed, gen_never.block(self.rules, "build")), placed)
        self.assertEqual(gen_never.place(placed, gen_never.block(self.rules, "verify")).count(gen_never.END), 1)

    def test_no_file_holds_a_block_the_data_does_not_name(self):
        named = {gen_never.target(name) for name in gen_never.files(self.rules)}
        skills = os.path.join(ROOT, "plugins", "engineering-loop", "skills")
        for folder in sorted(os.listdir(skills)):
            path = os.path.join(skills, folder, "SKILL.md")
            if os.path.isfile(path) and path not in named:
                self.assertNotIn(gen_never.START, read(path), path)


class RecordsAreSound(unittest.TestCase):
    """Each record is whole, small, and claims a tier that something backs."""

    def setUp(self):
        """Load the records."""
        self.rules = gen_never.load()

    def test_records_have_exactly_the_fields_and_known_values(self):
        ids = [rule["id"] for rule in self.rules]
        self.assertEqual(len(ids), len(set(ids)))
        for rule in self.rules:
            with self.subTest(rule=rule["id"]):
                self.assertEqual(set(rule), FIELDS)
                self.assertIn(rule["tier"], gen_never.TIERS)
                self.assertIn(rule["test_kind"], ("example", "repo", None))
                self.assertTrue(rule["files"])
                for name in rule["files"]:
                    self.assertTrue(os.path.isfile(gen_never.target(name)), name)

    def test_a_line_names_one_action_and_ends_with_its_tier(self):
        for rule in self.rules:
            text = gen_never.line(rule)
            with self.subTest(rule=rule["id"]):
                self.assertTrue(text.endswith(gen_never.TIERS[rule["tier"]] + "."), text)
                self.assertNotIn("`", text)
                self.assertLess(len(text.split()), 30, text)

    def test_every_test_a_record_names_exists(self):
        for rule in self.rules:
            if rule["test"]:
                with self.subTest(rule=rule["id"]):
                    self.assertTrue(defined(rule["test"]), rule["test"])
            else:
                self.assertIsNone(rule["test_kind"], rule["id"])

    def test_each_block_stays_small_and_the_always_loaded_rules_block_smallest(self):
        for name in gen_never.files(self.rules):
            count = sum(1 for rule in self.rules if name in rule["files"])
            self.assertLessEqual(count, SMALLEST.get(name, MAX_LINES), name)

    def test_the_data_is_valid_json_the_generator_reads(self):
        with open(gen_never.DATA, encoding="utf-8") as handle:
            self.assertIn("rules", json.load(handle))
        self.assertTrue(os.path.isfile(os.path.join(SCRIPTS, "never_rules.json")))


class GateExamples(TrustBase):
    """The gate refuses one example of each wrong action a 'refused by the gate' line names, and lets its right twin pass."""

    def examples(self):
        """Return {rule id: (tool, input, text the refusal holds, a correct twin that passes)}."""
        item = os.path.join(self.spec, "item.json")
        ship = "git remote add other https://example.invalid/x.git"
        return {
            "state-files": ("Write", item, "is the loop's own state", ("Read", item)),
            "default-push": ("Bash", "git push origin HEAD:main", "default-merge", ("Bash", "git push origin HEAD")),
            "approve-pr": ("Bash", "gh pr review 1 --approve", "no agent approves", ("Bash", "gh pr review 1 --comment -b ok")),
            "commit-status": ("Bash", "gh api repos/acme/prod/statuses/abc123 -f state=success", "commit status",
                              ("Bash", "gh api repos/acme/prod/pulls/1")),
            "remote-change": ("Bash", ship, "git remote add", ("Bash", "git remote -v")),
            "hooks-path": ("Bash", "git config core.hooksPath hooks-x", "git hooks may only be changed",
                           ("Bash", "git config user.name Someone")),
            "global-config": ("Bash", "git config --global user.name x", "git config --global",
                              ("Bash", "git config --get user.name")),
            "gate-by-hand": ("Bash", "python3 plugins/engineering-loop/scripts/loop_gate.py hook",
                             "loop_gate.py hook is run by the app", ("Bash", "git status")),
            "ssh-option": ("Bash", "git -c core.sshCommand=x fetch origin", "git fetch with -c",
                           ("Bash", "git fetch origin")),
        }

    def ask(self, tool, value):
        """Return the hook's refusal text for one call, or ''."""
        if tool == "Bash":
            return self.bash(value)
        if tool == "Write":
            return self.write_tool(value)
        return self.hook(tool, {"file_path": value})

    def test_each_gate_line_is_refused(self):
        examples = self.examples()
        backed = {rule["id"] for rule in gen_never.load() if rule["test"] == GATE_TEST}
        self.assertEqual(backed, set(examples), "a record names this test without an example, or the reverse")
        for rule_id, (tool, value, text, twin) in sorted(examples.items()):
            self.git("checkout", "-q", "-B", "loop/001-export")
            with self.subTest(rule=rule_id):
                answer = self.ask(tool, value)
                if not answer:
                    import subprocess
                    probe = {c: self.bash(c)[:80] for c in ("git config --system user.name x", "git config --global core.pager x",
                             "git config --global user.name y", "git config --global --add user.name x")}
                    ver = subprocess.run(["git", "--version"], capture_output=True, text=True).stdout
                    self.fail(f"DIAG {ver} {os.environ.get('HOME')} {probe} {self.git('branch', '--show-current')}")
                self.assertIn(COMPLAINT, answer)
                self.assertIn(text, answer)
            with self.subTest(twin=rule_id):
                self.assertNotIn(text, self.ask(*twin))


if __name__ == "__main__":
    unittest.main()
