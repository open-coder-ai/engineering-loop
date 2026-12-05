"""Tests that CI's version check has a real base on a push, and that the pack and README text match what ships."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
import helpers  # noqa: F401  (sets the suite's own HOME and git config)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")
STEP = "- name: Generated manifests are current"
ZEROS = "0" * 40


def read(*parts):
    """Return a repository file's text."""
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as handle:
        return handle.read()


def manifest_step():
    """Return (env lines, run script) of the CI step that runs the packaging and version check."""
    lines = read(".github", "workflows", "ci.yml").splitlines()
    start = next(number for number, line in enumerate(lines) if line.strip() == STEP)
    indent = len(lines[start]) - len(lines[start].lstrip())
    body = []
    for line in lines[start + 1:]:
        if line.strip() and len(line) - len(line.lstrip()) <= indent:
            break
        body.append(line)
    text = "\n".join(body)
    found = re.search(r"(?m)^(\s*)run: \|\n((?:\1  .*\n?|\s*\n)+)", text + "\n")
    script = "\n".join(line[len(found.group(1)) + 2:] for line in found.group(2).splitlines())
    return [line.strip() for line in body], script


class VersionCheckBase(unittest.TestCase):
    """The step's shell script, run with the values GitHub gives each event and a stand-in python3."""

    def base_for(self, event, base_ref="main", before=""):
        """Run the step's script and return the --base value it hands build_packaging.py."""
        with tempfile.TemporaryDirectory() as folder:
            stub = os.path.join(folder, "python3")
            with open(stub, "w", encoding="utf-8", newline="\n") as handle:
                handle.write('#!/bin/sh\nprintf "%s\\n" "$@"\n')
            os.chmod(stub, 0o755)
            env = {**os.environ, "PATH": folder + os.pathsep + os.environ["PATH"], "EVENT": event,
                   "BASE_REF": base_ref, "BEFORE": before}
            done = subprocess.run([shutil.which("bash"), "-e", "-c", manifest_step()[1]], capture_output=True,
                                  text=True, env=env, check=True)
        words = done.stdout.splitlines()
        self.assertEqual(words[:2], ["tools/build_packaging.py", "--check"])
        return words[words.index("--base") + 1]

    def test_the_step_reads_the_event_the_base_branch_and_the_commit_before_a_push(self):
        env, _ = manifest_step()
        for line in ("EVENT: ${{ github.event_name }}", "BASE_REF: ${{ github.base_ref || 'main' }}",
                     "BEFORE: ${{ github.event.before }}"):
            self.assertIn(line, env)

    @unittest.skipUnless(shutil.which("bash") and os.name != "nt", "needs bash and a POSIX stand-in python3")
    def test_a_push_compares_with_the_commit_before_it_and_a_pull_request_with_its_base(self):
        self.assertEqual(self.base_for("push", before="a" * 40), "a" * 40)
        self.assertEqual(self.base_for("push", before=ZEROS), "HEAD~1")
        self.assertEqual(self.base_for("push", before=""), "HEAD~1")
        self.assertEqual(self.base_for("pull_request", base_ref="release"), "origin/release")
        self.assertEqual(self.base_for("workflow_dispatch"), "origin/main")


class ShippedText(unittest.TestCase):
    """What a pack and the plugin README say matches what ships."""

    def test_a_pack_in_report_mode_does_not_say_it_refuses(self):
        packs = json.loads(read("plugins", "engineering-loop", "guardrails", "packs.json"))["packs"]
        for pack in packs:
            if pack["mode"] == "report":
                self.assertFalse(pack["purpose"].lower().startswith("refuses"), pack["id"])
                self.assertIn("Guard scan: enforce", pack["purpose"], pack["id"])

    def test_the_readme_file_tree_names_each_skill_folder_that_exists(self):
        text = read("plugins", "engineering-loop", "README.md")
        tree = text[text.index("```\nskills/\n") + len("```\nskills/\n"):]
        tree = tree[:tree.index("\nscripts/")]
        named = re.findall(r"(?m)^  ([\w-]+)/ +SKILL\.md", tree)
        folders = sorted(name for name in os.listdir(os.path.join(PLUGIN, "skills"))
                         if os.path.isfile(os.path.join(PLUGIN, "skills", name, "SKILL.md")))
        self.assertEqual(sorted(named), folders)


if __name__ == "__main__":
    unittest.main()
