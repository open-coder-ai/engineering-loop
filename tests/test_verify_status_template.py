"""Structural tests of the workflow template a person installs in the specs repo (no YAML parser: stdlib only)."""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATE = os.path.join(ROOT, "plugins", "engineering-loop", "skills", "setup", "templates", "verify-status.yml")
PLACEHOLDER = "__ENGINEERING_LOOP_REF__"


def lines():
    """Return the template's lines without comment-only lines."""
    with open(TEMPLATE, encoding="utf-8") as handle:
        return [line.rstrip("\n") for line in handle if not line.lstrip().startswith("#")]


def run_blocks():
    """Return the text of every `run:` block: the lines indented deeper than the key."""
    blocks, found = [], None
    for line in lines():
        indent = len(line) - len(line.lstrip())
        if found is not None and (not line.strip() or indent > found[0]):
            found[1].append(line)
            continue
        found = None
        match = re.match(r"^(\s*)(?:- )?run:\s*(.*)$", line)
        if match:
            found = (len(match.group(1)) + (2 if line.lstrip().startswith("- ") else 0), [match.group(2)])
            blocks.append(found[1])
    return ["\n".join(block) for block in blocks]


class VerifyStatusTemplate(unittest.TestCase):
    """The installed workflow runs the pinned scripts with least privilege and no script injection."""

    def test_every_action_is_pinned_to_a_full_commit(self):
        used = [line for line in lines() if re.match(r"^\s*(- )?uses:", line)]
        uses = [re.sub(r"^\s*(- )?uses:\s*", "", line).split()[0] for line in used]
        self.assertGreaterEqual(len(uses), 2)
        for value in uses:
            self.assertRegex(value, rf"^[\w./-]+@(?:[0-9a-f]{{40}}|{PLACEHOLDER})$")

    def test_the_plugin_scripts_come_from_a_pinned_ref_of_the_plugin_repo_not_the_specs_repo(self):
        text = "\n".join(lines())
        self.assertIn("repository: open-coder-ai/engineering-loop", text)
        refs = re.findall(r"^\s*ref:\s*(\S+)", text, re.MULTILINE)
        self.assertEqual(len(refs), 1)
        self.assertRegex(refs[0], rf"^(?:[0-9a-f]{{40}}|{PLACEHOLDER})$")
        script = [line for line in lines() if "verify_record.py" in line][0]
        self.assertIn("loop-scripts/", script)
        self.assertEqual(len(re.findall(r"^\s*(?:- )?path: specs$", text, re.MULTILINE)), 1)
        self.assertEqual(text.count("ci-status"), 3)
        self.assertNotRegex(text, r"python3? +(?!\"\$script\")(?!-)\S*specs/")

    def test_permissions_are_exactly_contents_read_at_the_top_and_in_the_job(self):
        found = re.findall(r"^( *)permissions:\n((?:\1 +\S.*\n)+)", "\n".join(lines()) + "\n", re.MULTILINE)
        self.assertEqual([body.strip() for _, body in found], ["contents: read", "contents: read"])
        self.assertEqual(len(re.findall(r"^\s*permissions:", "\n".join(lines()), re.MULTILINE)), 2)

    def test_no_expression_is_inside_a_run_block_and_none_of_the_dangerous_triggers_is_used(self):
        blocks = run_blocks()
        self.assertEqual(len(blocks), 1)
        for block in blocks:
            self.assertNotIn("${{", block)
            self.assertIn("ci-status", block)
        text = "\n".join(lines())
        self.assertNotIn("pull_request_target", text)
        self.assertNotRegex(text, r"(?m)^\s*pull_request\s*:")

    def test_the_token_reaches_the_step_only_through_env_and_is_never_echoed(self):
        text = "\n".join(lines())
        self.assertEqual(text.count("secrets."), 1)
        self.assertIn("ENGINEERING_LOOP_STATUS_TOKEN: ${{ secrets.ENGINEERING_LOOP_STATUS_TOKEN }}", text)
        for block in run_blocks():
            self.assertNotRegex(block, r"echo|printenv|\benv\b|set -x|STATUS_TOKEN")

    def test_F2_the_job_uses_the_environment_and_runs_only_on_the_default_branch_for_both_events(self):
        text = "\n".join(lines())
        self.assertEqual(len(re.findall(r"^\s+environment: engineering-loop$", text, re.MULTILINE)), 1)
        conditions = re.findall(r"^\s+if: (.*)$", text, re.MULTILINE)
        self.assertEqual(conditions, ["github.ref_name == github.event.repository.default_branch"])
        self.assertNotIn("workflow_dispatch ||", text)
        job = text[text.index("verify-status:"):]
        self.assertLess(job.index("environment: engineering-loop"), job.index("secrets."))
        self.assertEqual(text[: text.index("verify-status:")].count("secrets."), 0)
        self.assertIn("ENGINEERING_LOOP_PROJECTS: ${{ vars.ENGINEERING_LOOP_PROJECTS }}", text)
        self.assertNotIn("--changed-since", text)

    def test_R3_a_forced_push_is_passed_through_env_and_selects_history_rewritten_with_no_expression_in_run(self):
        text = "\n".join(lines())
        self.assertIn("FORCED: ${{ github.event.forced }}", text)
        block = run_blocks()[0]
        self.assertNotIn("${{", block)
        self.assertRegex(block, r'if \[ "\$FORCED" = "true" \]; then\n\s+python3 "\$script" ci-status .*--history-rewritten')

    def test_it_runs_on_a_push_of_the_records_and_by_hand_with_one_folder(self):
        text = "\n".join(lines())
        paths = ["**/verify.md", "**/tests-lock.json", "**/spec.md", "**/.production-key"]
        self.assertRegex(text, r"paths:\n" + r"\n".join(rf'\s+- "{re.escape(path)}"' for path in paths))
        self.assertIn("workflow_dispatch:", text)
        self.assertIn("spec_folder:", text)
        self.assertIn("github.event.repository.default_branch", text)
        self.assertIn("fetch-depth: 0", text)
        self.assertEqual(text.count("persist-credentials: false"), 2)

    def test_the_only_placeholder_is_the_pinned_ref(self):
        text = "\n".join(lines())
        self.assertEqual(set(re.findall(r"__[A-Z_]+__", text)), {PLACEHOLDER})


if __name__ == "__main__":
    unittest.main()
