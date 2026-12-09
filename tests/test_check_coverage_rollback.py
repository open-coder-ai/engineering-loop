"""The run log records which plan template a plan-stage agent began from (the plan reviewer agent reads it)."""
import json
import os
import tempfile
import unittest

from helpers import run_script, write
from test_check_coverage import PLAN, SPEC, TASKS

MARK = "<!-- template: rollback-line -->\n"

DATA = TASKS.replace("data or migration [no]", "data or migration [yes]").replace(
    "→ [small]\n- Risk: normal · Checks: none", "→ [full]\n- Risk: high · Checks: data")


if __name__ == "__main__":
    unittest.main()


class MarkerRecordedAtBegin(unittest.TestCase):
    """A plan-stage begin records the template version, for the plan reviewer agent to read."""

    def folder(self, plan=MARK + PLAN + DATA + "Rollback: restore the dump\n"):
        """Return a spec folder holding spec.md and the given plan.md."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        write(folder.name, "spec.md", SPEC)
        write(folder.name, "plan.md", plan)
        return folder.name

    def begin(self, folder, *extra):
        """Record the start of a plan-stage agent in the folder's run log."""
        settings = write(folder, "settings.md", "Budget per run: 50 agent runs \u00b7 none tokens\n")
        code, out, err = run_script("collect_run_summary.py", "begin", folder, "--stage", "plan", "--agent",
                                    "planner-agent", "--settings", settings, *extra, cwd=folder)
        self.assertEqual(code, 0, out + err)

    def test_begin_records_the_template_version_of_a_plan_stage_agent_only(self):
        folder = self.folder()
        self.begin(folder)
        run_script("collect_run_summary.py", "begin", folder, "--stage", "build", "--agent", "builder-agent",
                   "--settings", os.path.join(folder, "settings.md"), cwd=folder)
        with open(os.path.join(folder, ".run", "run-log.jsonl"), encoding="utf-8") as handle:
            events = [json.loads(line) for line in handle if line.strip()]
        self.assertEqual([event.get("plan_template") for event in events], ["rollback-line", None])

    def recorded(self):
        """Return a spec folder whose run log holds a marked plan-stage start."""
        folder = self.folder()
        self.begin(folder)
        return folder
