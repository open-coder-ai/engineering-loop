"""F-EL-SKILLS (M6): prose that only one mode or one stage uses lives in a rules file read only there, and every
stage that needs it names it; nothing a stage needs is left unread."""
import glob
import os
import re
import unittest

from helpers import SCRIPTS

PLUGIN = os.path.dirname(SCRIPTS)
SKILLS = os.path.join(PLUGIN, "skills")
RULES = os.path.join(SKILLS, "rules")


def read(*parts):
    """Return a file under the skills folder."""
    with open(os.path.join(SKILLS, *parts), encoding="utf-8") as handle:
        return handle.read()


def flat(*parts):
    """Return a file with its white space folded to single spaces."""
    return " ".join(read(*parts).split())


class OnDemand(unittest.TestCase):
    """The split files, their pointers and their contents."""

    def test_every_rules_file_is_listed_in_the_rules_core(self):
        core = flat("rules", "SKILL.md")
        for path in sorted(glob.glob(os.path.join(RULES, "*.md"))):
            name = os.path.basename(path)
            if name != "SKILL.md":
                self.assertIn(f"`{name}`", core, name)

    def test_every_rules_file_a_skill_names_exists(self):
        names = {os.path.basename(path) for path in glob.glob(os.path.join(RULES, "*.md"))}
        for path in glob.glob(os.path.join(SKILLS, "**", "*.md"), recursive=True):
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
            for name in re.findall(r"`((?:folder-mode|migration|project-split|project-mode|run-log[a-z-]*)\.md)`", text):
                self.assertIn(name, names, f"{os.path.relpath(path, SKILLS)} names {name}")

    def test_each_of_the_four_stages_keeps_its_one_line_check_and_points_at_its_folder_mode_section(self):
        body = flat("rules", "folder-mode.md")
        for stage in ("spec", "plan", "build", "verify"):
            text = read(stage, "SKILL.md")
            line = next(line for line in text.splitlines() if line.startswith("**Folder mode.**"))
            self.assertIn("folder-check --folder [project folder]", line, stage)
            self.assertIn('stops with "no anchor given"', line, stage)
            self.assertIn(f"read the `{stage}` section of `folder-mode.md`", line, stage)
            self.assertLess(len(line), 700, f"{stage}: the Folder mode line is the check and a pointer, no more")
            self.assertIn(f"## {stage}", read("rules", "folder-mode.md"))
        for kept in ("Step 5a (guard scan) is skipped with the line", "Step 5b (guard scan) is skipped with the line",
                     "check_tests_locked.py\" record --folder [project folder]","never through `loop_git.py` or `git`",
                     "Never run `check_coverage.py --stage verify` here"):
            self.assertIn(kept, body)

    def test_the_build_and_ship_run_log_records_are_in_their_own_files_and_the_stages_name_them(self):
        core, build, ship = (flat("rules", name) for name in ("run-log.md", "run-log-build.md", "run-log-ship.md"))
        for kept in ("**Red record.**", "**Branch triage.**", "**Testing a blocking finding.**",
                     "**Behaviour findings.**"):
            self.assertIn(kept, build)
            self.assertNotIn(kept, core)
        for kept in ("**Close security review.**", "**Kept log.**"):
            self.assertIn(kept, ship)
            self.assertNotIn(kept, core)
        for kept in ("**Agent calls.**", "**Record kinds.**", "**Saving a reply.**", "**Before `write`.**"):
            self.assertIn(kept, core)
        self.assertIn("`run-log-build.md`", flat("build", "SKILL.md").split("from its folder.")[0])
        self.assertIn("`run-log-ship.md`", flat("ship", "SKILL.md").split("beside it;")[0])
        for stage in ("spec", "plan", "verify"):
            self.assertNotIn("run-log-build.md", read(stage, "SKILL.md"))

    def test_an_item_session_reads_no_split_folder_or_amendment_text(self):
        mode = read("rules", "project-mode.md")
        self.assertNotIn("## Split folder (in progress)", mode)
        self.assertNotIn("\n## Changing an approved project", mode)
        self.assertIn("project-split.md", mode)
        self.assertIn("## Changing an approved project", read("rules", "project-split.md"))
        self.assertIn("## Split folder (in progress)", read("rules", "project-split.md"))
        self.assertIn("## Stages in item mode", mode)
        self.assertIn("`project-split.md`", flat("idea-to-pr", "SKILL.md").split("beside it")[0])
        self.assertIn("`project-split.md`", flat("project-lead", "SKILL.md").split("beside it")[0])
        self.assertNotIn("project-split.md", flat("run", "SKILL.md"))

    def test_the_layout_one_migration_steps_are_in_migration_md_with_one_pointer_in_the_core(self):
        core = flat("rules", "SKILL.md")
        self.assertIn("`migration.md`, read only then", flat("rules", "references", "specs-repo.md"))
        self.assertNotIn("Showing the migration plan", core)
        self.assertIn("Showing the migration plan", flat("rules", "migration.md"))
        self.assertIn("Naming a layout-1 project's items", flat("rules", "migration.md"))

    def test_a_refusal_opens_the_short_gate_index_before_anything_else(self):
        for stage in ("build", "ship"):
            text = flat(stage, "SKILL.md")
            self.assertIn("If the gate refuses, open `gate-layers.md` (rules skill) before you try anything else", text, stage)
        self.assertIn("open `gate-layers.md` before you try anything else", flat("rules", "references", "loop-rules.md"))


if __name__ == "__main__":
    unittest.main()
