"""The build and verify skills give the guard scan command and one rule for its rows, pinned in both directions."""
import os
import re
import unittest

from guard_fixtures import ALL, AWS, GitCase
from test_skill_commands import SKILLS, read

STEPS = (("build", "5a. **Guard scan.**", "--repo . --base [base]", "(step 7)"),
         ("verify", "5b. **Guard scan.**", "--repo [checkout folder] --base [where the branch left the default branch]",
          "fail in step 6"))
ROW = r"starts `{}`"


def step(name, marker):
    """Return the skill's guard scan step as one line of text."""
    text = read(os.path.join(SKILLS, name, "SKILL.md"))
    start = text.index(marker)
    found = " ".join(re.split(r"\n\d+[a-z]?\. \*\*", text[start:], maxsplit=1)[0].split())
    if "`guard-scan.md`" in found:  # verify's step names the file that holds it
        found = " ".join(read(os.path.join(SKILLS, name, "guard-scan.md")).split())
    return found


def sentences(text):
    """Return the text cut into sentences."""
    return re.split(r"(?<=[.:;]) (?=[A-Z`(])", text)


def problems(text, blocker_words, command):
    """Return what is wrong with a step's text: the command, the skip, the two row rules and the error rule."""
    found = []
    if 'guard_scan.py" scan ' + command + " --head HEAD --packs [ids, comma-separated]" not in text:
        found.append("the exact command is missing")
    for word in ("`Packs: none`", "`Guard scan: off`", "never a refusal"):
        if word not in text:
            found.append(f"the skip rule lacks {word}")
    blocking = [s for s in sentences(text) if re.search(ROW.format("blocking:"), s)]
    advisory = [s for s in sentences(text) if re.search(ROW.format("non-blocking:"), s)]
    if not any("blocker finding" in s and blocker_words in text for s in blocking):
        found.append("a `blocking:` row is no longer a blocker finding")
    if not advisory or any("fail" in s.replace("never a fail", "") or "blocker" in s or re.search(
            r"(?<!never )(?<!never start a )fix round", s.replace("never starts a fix round", ""))
            for s in advisory):
        found.append("a `non-blocking:` row makes a blocker, a fail or a fix round")
    if advisory and not any("information only" in s for s in advisory):
        found.append("a `non-blocking:` row is not information only")
    if "that is not a `none:`" in text:
        found.append("every row that is not none: is a blocker")
    if "is never counted as a clean result" not in text or "exit 2" not in text:
        found.append("a scan error may count as clean")
    return found


class SkillText(unittest.TestCase):
    """What each skill's step says, and that the check above catches the two ways to get the rule wrong."""

    def test_the_text_keeps_every_rule(self):
        """Each step gives the command, the skip, blocking rows as blockers, non-blocking rows as information."""
        for name, marker, command, blocker in STEPS:
            self.assertEqual(problems(step(name, marker), blocker, command), [], name)

    def test_a_non_blocking_row_made_a_blocker_fails(self):
        """The text that sends a non-blocking row to a fix round or a verify fail is caught."""
        for name, marker, command, blocker in STEPS:
            text = step(name, marker)
            wrong = text.replace("is information only", "is a blocker finding")
            wrong = wrong.replace("it is never a fail", "it is a fail")
            wrong = wrong.replace("it never starts a fix round", "it starts a fix round")
            self.assertNotEqual(wrong, text, name)
            self.assertTrue(problems(wrong, blocker, command), name)
            every = text.replace("A row that starts `blocking:`", "Every row that is not a `none:` line")
            self.assertIn("that is not a `none:`", every)
            self.assertTrue(problems(every, blocker, command), name)

    def test_a_blocking_row_no_longer_a_blocker_fails(self):
        """Deleting the blocking-row sentence, the skip line or the exit 2 rule is caught."""
        for name, marker, command, blocker in STEPS:
            text = step(name, marker)
            for old in ("is a blocker finding", "`Guard scan: off`", "never a refusal", "is never counted as a clean"):
                gone = text.replace(old, "is something", 1)
                self.assertNotEqual(gone, text, f"{name}: {old}")
                self.assertTrue(problems(gone, blocker, command), f"{name}: {old}")

    def test_the_verify_fail_rule_is_in_the_decision(self):
        """Step 6 sends a `blocking:` guard-scan row back to the plan stage and does not name a non-blocking one."""
        text = read(os.path.join(SKILLS, "verify", "SKILL.md"))
        self.assertIn("or a `blocking:` guard-scan row →", text)

    def test_the_errors_name_an_unknown_pack(self):
        """Each step says an unknown or data-only pack gives exit 2 and is reported."""
        for name, marker, _, _ in STEPS:
            self.assertIn("data-only pack id such as `prevent`", step(name, marker), name)


class SeededScan(GitCase):
    """The command each skill gives, run on a seeded diff and on a clean one."""

    def test_one_finding_is_one_row_and_clean_is_none(self):
        """A diff that adds one credential prints one row, `non-blocking:` in report mode; a clean diff prints none:."""
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"app.py": f'KEY = "{AWS}"\n'}, "adds a key")
        code, out, _ = self.scan(base, head, "--no-header", packs=ALL)
        rows = [line for line in out.splitlines() if line.startswith(("blocking:", "non-blocking:"))]
        self.assertEqual(code, 0, out)
        self.assertEqual(len(rows), 1, out)
        self.assertTrue(rows[0].startswith("non-blocking:"), rows)
        self.assertIn("would block in enforce mode", rows[0])
        self.assertIn("[secrets/credential-pattern] app.py:1", rows[0])
        self.assertIn("findings: 0 blocking, 1 non-blocking", out)
        clean = self.commit({"notes.txt": "plain text\n"}, "clean")
        code, out, _ = self.scan(head, clean, "--no-header", packs=ALL)
        self.assertEqual(code, 0, out)
        self.assertEqual([x for x in out.splitlines() if x.startswith(("blocking:", "non-blocking:"))], [])
        self.assertIn("none:", out)
        self.assertIn("findings: 0 blocking, 0 non-blocking", out)

    def test_an_enforce_pack_gives_a_blocking_row(self):
        """With the pack in enforce mode the same diff prints a `blocking:` row and exits 1."""
        index = os.path.join(self.repo, "enforce.json")
        with open(index, "w", encoding="utf-8") as handle:
            handle.write(read(os.path.join(os.path.dirname(SKILLS), "guardrails", "packs.json")).replace(
                '"mode": "report"', '"mode": "enforce"'))
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"app.py": f'KEY = "{AWS}"\n'}, "adds a key")
        code, out, _ = self.scan(base, head, "--no-header", "--index", index, packs=ALL)
        rows = [line for line in out.splitlines() if line.startswith(("blocking:", "non-blocking:"))]
        self.assertEqual(code, 1, out)
        self.assertEqual(len(rows), 1, out)
        self.assertTrue(rows[0].startswith("blocking:"), rows)

    def test_a_scan_error_is_exit_2_and_not_clean(self):
        """An unknown pack ends in exit 2 and `guardrails: not run`, never a none: line."""
        base = self.git("rev-parse", "HEAD")
        code, out, _ = self.scan(base, base, packs="no-such-pack")
        self.assertEqual(code, 2)
        self.assertIn("guardrails: not run", out)
        self.assertNotIn("none:", out)
        code, out, _ = self.scan(base, base, packs="prevent")
        self.assertEqual(code, 2)
        self.assertNotIn("none:", out)


if __name__ == "__main__":
    unittest.main()
