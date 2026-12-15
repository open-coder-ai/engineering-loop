"""save-findings and save-evidence take the reply from --file PATH as well as stdin, with the same result."""
import json
import os
import tempfile
import unittest

from helpers import run_script, write

NO_LIMIT = "- Budget per run: [none] agent runs · [none] tokens\n"
ROWS = ("blocking: src/a.py:3 [other] the loop never ends\n"
        "non-blocking: src/a.py:9 a name is misleading\n"
        "findings: 1 blocking, 1 non-blocking\n")
EVIDENCE = "2 items listed\n1. a.py:3 [dead code, tier B] never called\n2. b.py:8 [one-use helper, tier B] used once\n"
EVIDENCE += "## Not checked\n- vendor/\n"


class SaveFromFile(unittest.TestCase):
    """The same reply saved by stdin in one spec folder and by --file in another gives the same bytes and output."""

    def folder(self):
        """Return a new spec folder whose begin named findings-review.md for a build-stage reviewer."""
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        spec = os.path.join(root.name, "001-export")
        os.makedirs(spec)
        write(root.name, "engineering-loop.md", NO_LIMIT)
        target = os.path.join(spec, ".run", "handoff", "T01", "findings-review.md")
        code, out, err = run_script("collect_run_summary.py", "begin", spec, "--stage", "build", "--agent",
                                    "reviewer-agent", "--task", "T01", "--findings-file", target)
        self.assertEqual(code, 0, out + err)
        return spec, target

    def run_save(self, spec, *args, stdin=None):
        """Run collect_run_summary.py save-findings; return (exit code, output with the folder name removed)."""
        code, out, err = run_script("collect_run_summary.py", "save-findings", spec, *args, stdin=stdin)
        return code, (out + err).replace(spec, "SPEC")

    def test_a_file_saves_the_same_bytes_and_prints_the_same_as_stdin(self):
        for reply in (ROWS, ROWS.replace("findings: 1", "﻿findings: 1"), ROWS + "\n\n",
                      "blocking: src/a.py:3 [other] café ✓\n"):
            with self.subTest(reply=reply):
                spec, target = self.folder()
                code, said = self.run_save(spec, target, stdin=reply)
                spec2, target2 = self.folder()
                draft = os.path.join(spec2, ".run", "handoff", "reply-reviewer-agent-round1.md")
                os.makedirs(os.path.dirname(draft), exist_ok=True)
                with open(draft, "w", encoding="utf-8", newline="") as handle:
                    handle.write(reply)
                code2, said2 = self.run_save(spec2, target2, "--file", draft)
                self.assertEqual(code, code2, (said, said2))
                self.assertEqual(said.replace(target, "T"), said2.replace(target2, "T").replace(draft, "D"))
                self.assertEqual(os.path.exists(target), os.path.exists(target2))
                if os.path.exists(target):
                    with open(target, "rb") as one, open(target2, "rb") as two:
                        self.assertEqual(one.read(), two.read())

    def test_a_missing_file_is_refused_by_name_and_writes_nothing(self):
        spec, target = self.folder()
        missing = os.path.join(spec, ".run", "handoff", "reply-gone.md")
        code, said = self.run_save(spec, target, "--file", missing)
        self.assertEqual(code, 1, said)
        self.assertIn("REFUSED", said)
        self.assertIn(missing.replace(spec, "SPEC"), said)
        self.assertIn("does not exist", said)
        self.assertFalse(os.path.exists(target))

    def test_a_file_outside_the_run_folder_is_refused_by_name(self):
        spec, target = self.folder()
        outside = os.path.join(os.path.dirname(spec), "reply.md")
        with open(outside, "w", encoding="utf-8") as handle:
            handle.write(ROWS)
        code, said = self.run_save(spec, target, "--file", outside)
        self.assertEqual(code, 1, said)
        self.assertIn("REFUSED", said)
        self.assertIn(outside, said)
        self.assertIn("is not inside", said)
        self.assertFalse(os.path.exists(target))

    def test_a_folder_is_refused_by_name(self):
        spec, target = self.folder()
        folder = os.path.join(spec, ".run", "handoff")
        os.makedirs(folder, exist_ok=True)
        code, said = self.run_save(spec, target, "--file", folder)
        self.assertEqual(code, 1, said)
        self.assertIn("is not a regular file", said)
        self.assertFalse(os.path.exists(target))

    def test_a_reviewer_reply_through_write_and_file_ends_with_the_same_record_as_stdin(self):
        """begin, save the reply, end: the file and the recorded return match the old stdin path (the hook's job)."""
        ends = []
        for use_file in (False, True):
            spec, target = self.folder()
            draft = os.path.join(spec, ".run", "reply-T01-findings-review.md")
            if use_file:
                with open(draft, "w", encoding="utf-8", newline="") as handle:
                    handle.write(ROWS)
                code, said = self.run_save(spec, target, "--file", draft)
            else:
                code, said = self.run_save(spec, target, stdin=ROWS)
            self.assertEqual(code, 0, said)
            code, out, err = run_script("collect_run_summary.py", "end", spec, "--stage", "build", "--agent",
                                        "reviewer-agent", "--task", "T01", "--findings-file", target)
            self.assertEqual(code, 0, out + err)
            with open(target, "rb") as handle:
                saved = handle.read()
            with open(os.path.join(spec, ".run", "run-log.jsonl"), encoding="utf-8") as handle:
                last = json.loads([line for line in handle if line.strip()][-1])
            last = {key: value for key, value in last.items() if key not in ("t", "ts", "time", "at")}
            ends.append((saved, out.replace(spec, "SPEC"), json.dumps(last, sort_keys=True).replace(spec, "SPEC")))
        self.assertEqual(ends[0], ends[1])

    def test_stdin_still_works_with_no_file_option(self):
        spec, target = self.folder()
        code, said = self.run_save(spec, target, stdin=ROWS)
        self.assertEqual(code, 0, said)
        self.assertTrue(os.path.exists(target))

    def test_save_evidence_from_a_file_is_the_same_as_from_stdin(self):
        results = []
        for use_file in (False, True):
            root = tempfile.TemporaryDirectory()
            self.addCleanup(root.cleanup)
            spec = os.path.join(root.name, "001-export")
            os.makedirs(os.path.join(spec, ".run", "handoff"))
            args, stdin = ["save-evidence", spec], EVIDENCE
            if use_file:
                draft = os.path.join(spec, ".run", "handoff", "reply-lister.md")
                with open(draft, "w", encoding="utf-8", newline="") as handle:
                    handle.write(EVIDENCE)
                args, stdin = [*args, "--file", draft], None
            code, out, err = run_script("collect_run_summary.py", *args, stdin=stdin)
            self.assertEqual(code, 0, out + err)
            with open(os.path.join(spec, ".run", "handoff", "branch", "yagni-evidence.md"), "rb") as handle:
                results.append((out, handle.read()))
        self.assertEqual(results[0], results[1])

    def test_save_evidence_names_a_missing_file(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        spec = os.path.join(root.name, "001-export")
        os.makedirs(os.path.join(spec, ".run"))
        missing = os.path.join(spec, ".run", "nothing.md")
        code, out, err = run_script("collect_run_summary.py", "save-evidence", spec, "--file", missing)
        self.assertEqual(code, 1, out + err)
        self.assertIn(missing, out)
        self.assertFalse(os.path.exists(os.path.join(spec, ".run", "handoff", "branch", "yagni-evidence.md")))


if __name__ == "__main__":
    unittest.main()
