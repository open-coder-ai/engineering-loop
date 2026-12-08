"""The READMEs say what the code does: the preflight probe in the stage tables, and the merge policy's conditions."""
import contextlib
import io
import os
import re
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import loop_gate  # noqa: E402
import merge_policy  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
READMES = [os.path.join(ROOT, "README.md"), os.path.join(ROOT, "plugins", "engineering-loop", "README.md")]


def read(path):
    """Return a file's text."""
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def section(text, heading):
    """Return the text under a '## heading' up to the next '## ' heading."""
    return re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## )", text, re.M | re.S).group(1)


class StageTables(unittest.TestCase):
    """The preflight row names the model session check 11 starts, and when it is skipped."""

    def test_the_preflight_row_names_the_probe_and_its_skips(self):
        for path in READMES:
            row = next(line for line in read(path).splitlines() if line.startswith("| 8 | Preflight |"))
            agents = row.split("|")[5]
            self.assertNotEqual(agents.strip(), "none", path)
            for needle in ("probe agent (check 11)", "paid and counted like an item session", "skipped at `finish`",
                           "no agent tool is on PATH", "#project-steps-project_steppy"):
                self.assertIn(needle, agents, path)


class MergePolicySection(unittest.TestCase):
    """The plugin README's merge-policy section lists the conditions merge_policy.py checks, and no others."""

    def setUp(self):
        """Read the section."""
        self.text = section(read(READMES[1]), "Merge policy")

    def test_no_condition_the_code_does_not_check_is_listed(self):
        for stale in ("Verification check", "Verification app", "enforce_admins", "`strict`", "merge queue rule",
                      "says `Merge policy: auto`;", "bypass"):
            self.assertNotIn(stale, self.text)

    def test_each_condition_the_code_checks_is_listed(self):
        for needle in ("Item merges: auto", "approval.json", "on a loop branch", "git-hooks install",
                       "hook-seen.json", "last 12 hours", "at least one status check on the project branch",
                       "--pr-only", "merge-policy.md"):
            self.assertIn(needle, self.text)

    def test_the_rule_file_and_the_section_agree_auto_is_only_for_an_item(self):
        rule = read(os.path.join(ROOT, "plugins", "engineering-loop", "skills", "rules", "merge-policy.md"))
        self.assertIn('"auto" is only ever the answer for an item into its project', rule)
        self.assertIn("or for a run that is not an item of a project, it says `pr-only`", self.text)

    def test_the_dead_settings_parts_are_gone_from_the_code(self):
        self.assertFalse(hasattr(merge_policy, "POLICY"))
        answer = {"protection": {"required_status_checks": {"enforcement_level": "everyone", "contexts": ["ci"]}}}
        self.assertEqual(merge_policy.required_by_branch(answer), [("ci", None)])
        rules = [{"type": "merge_queue", "ruleset_id": 1}, {"type": "required_status_checks", "parameters": {
            "required_status_checks": [{"context": "ci", "integration_id": 5}]}}]
        self.assertEqual(merge_policy.required_by_rules(rules), [[("ci", 5)]])


class PermissionAndMatcherClaims(unittest.TestCase):
    """Review 3, findings 3 and 9: the docs claim no more for strict mode and the hook matcher than the vendor notes
    and the gate support."""

    DOCS = [os.path.join(ROOT, "SECURITY.md"), os.path.join(ROOT, "docs", "STANDARDS.md"), READMES[1],
            os.path.join(ROOT, "plugins", "engineering-loop", "skills", "rules", "gate-layers.md")]

    def test_strict_mode_is_not_described_as_the_only_grant(self):
        basis = read(os.path.join(SCRIPTS, "headless.json"))
        self.assertIn("'tools pre-approved via /permissions or permissions.allow rules' still run", basis)
        for path in self.DOCS:
            text = read(path)
            for stale in ("a tool not on it is denied", "only the listed tools and commands run",
                          "may run only the listed tools", "a call off the allow list is denied"):
                self.assertNotIn(stale, text, path)
            self.assertIn("the person's own Claude Code", text, path)

    def test_a_tool_added_to_the_matcher_is_said_to_need_a_path_extractor(self):
        self.assertEqual(loop_gate.FILE_TOOLS, ("Write", "Edit", "MultiEdit", "NotebookEdit"))
        for path in self.DOCS[:2] + self.DOCS[3:]:
            self.assertIn("path extractor", read(path), path)

    def test_strict_mode_is_experimental_and_auto_recommended(self):
        template = read(os.path.join(ROOT, "plugins", "engineering-loop", "skills", "rules", "templates",
                                     "project-preflight.md"))
        for path, text in [(path, read(path)) for path in self.DOCS] + [("template", template)]:
            self.assertRegex(text, r"[Ss]trict[^.]*experimental", path)
            self.assertRegex(text, r"[Aa]uto[^.]*recommended", path)
            self.assertNotIn("is three layers", text, path)


class CarbonReview3(unittest.TestCase):
    """Carbon review 3, findings 9, 10 and 14: the chock page, the verifier's mutation command and the plan areas."""

    SKILLS = os.path.join(ROOT, "plugins", "engineering-loop", "skills")

    def test_the_chock_page_says_a_person_arms_a_clone_and_the_loop_never_syncs(self):
        text = read(os.path.join(ROOT, "docs", "chock-integration.md"))
        for stale in ("arms a fresh clone at the start of a run", "arms itself", "arm (`chock sync --committed`)",
                      "arms it with `chock sync --committed`. No manual step"):
            self.assertNotIn(stale, text)
        self.assertIn("the loop checks it and never syncs", text)

    def test_the_verifier_is_given_a_runnable_mutation_command_and_the_fixed_command_limit(self):
        for path in (os.path.join(self.SKILLS, "verify", "SKILL.md"),
                     os.path.join(self.SKILLS, "verify", "agents", "verifier-agent.md")):
            text = re.sub(r"\s+", " ", read(path))
            command = "[checkout folder] python -m unittest discover -s build/scratch/tests -t build/scratch"
            self.assertIn(command, text, path)
            self.assertIn("(npm's test script, an exact entry point)", text, path)

    def test_the_plan_template_lists_the_same_areas_as_the_planner(self):
        template = read(os.path.join(self.SKILLS, "rules", "templates", "plan.md"))
        planner = read(os.path.join(self.SKILLS, "plan", "agents", "planner-agent.md"))
        listed = re.search(r"<!-- areas: ([a-z, ]+)\.", template).group(1).split(", ")
        named = re.search(r"area a task can touch: ([a-z, ]+)\)", planner).group(1).split(", ")
        checks = os.path.join(self.SKILLS, "rules", "checks")
        packs = sorted(name[:-3] for name in os.listdir(checks) if name.endswith(".md"))
        self.assertEqual(sorted(listed), sorted(named))
        self.assertEqual(sorted(listed), packs)


class PlatformSupport(unittest.TestCase):
    """Owner decision 2026-12-01: Linux is supported, macOS is untested, and Windows is not supported yet."""

    def test_each_page_that_states_platform_support_says_windows_is_not_supported_yet(self):
        for name in ("README.md", "plugins/engineering-loop/README.md", "docs/compatibility.md",
                     "docs/installation.md", "docs/getting-started.md"):
            text = re.sub(r"\s+", " ", read(os.path.join(ROOT, *name.split("/"))))
            self.assertRegex(text, r"Linux( is supported)?[.;] macOS is untested", name)
            self.assertNotRegex(text, r"Linux (and|or) macOS", name)
            self.assertRegex(text, r"Windows is not supported yet[^.]*test suite and strict mode are not green", name)


class DriverModeDocs(unittest.TestCase):
    """RB: a preflight with no Permissions line runs in auto, and a custom agent command takes __MODE__."""

    def test_the_template_and_the_reference_say_what_the_driver_does(self):
        template = read(os.path.join(ROOT, "plugins", "engineering-loop", "skills", "rules", "templates",
                                     "project-preflight.md"))
        self.assertIn("Leave the line out for auto.", template)
        self.assertNotIn("Leave the line out for strict", template)
        reference = re.sub(r"\s+", " ", read(os.path.join(ROOT, "docs", "reference.md")))
        self.assertIn("a strict run with this override is refused unless the command contains `__MODE__`", reference)


class QuickStartHookLine(unittest.TestCase):
    """W2-25: one sentence says only Claude Code (the one hook file) gets a pre-action hook; READMEs link to it."""

    PAGE = os.path.join(ROOT, "docs", "getting-started.md")
    OPENING = "Only Claude Code gets a pre-action hook"

    def test_the_sentence_is_in_the_getting_started_page_once_and_claims_no_ci_check(self):
        text = re.sub(r"\s+", " ", section(read(self.PAGE), "Which agents get a hook"))
        sentence = re.search(re.escape(self.OPENING) + r".*?\.(?= |$)", text).group(0)
        for needle in ("stops a command the loop's gate refuses before it runs", "every other agent has none",
                       "after the fact", "loop's git hooks", "`loop_gate.py check pr`", "`check merge`",
                       "no CI job runs them"):
            self.assertIn(needle, sentence)
        hooks = os.path.join(ROOT, "plugins", "engineering-loop", "hooks")
        self.assertEqual(sorted(os.listdir(hooks)), ["claude-hooks.json"])

    def test_one_copy_only_and_both_readmes_link_to_it(self):
        pages = READMES + [os.path.join(ROOT, "docs", name) for name in sorted(os.listdir(os.path.join(ROOT, "docs")))
                           if name.endswith(".md")]
        copies = sum(re.sub(r"\s+", " ", read(path)).count(self.OPENING) for path in pages)
        self.assertEqual(copies, 1)
        self.assertIn("(docs/getting-started.md#which-agents-get-a-hook)", read(READMES[0]))
        self.assertIn("(https://github.com/open-coder-ai/engineering-loop/blob/main/docs/getting-started.md"
                      "#which-agents-get-a-hook)", read(READMES[1]))


class RunInCheckoutRow(unittest.TestCase):
    """W2-26: the run_in_checkout.py row states the script's deadline, what it ends and its exit codes."""

    def row(self):
        """Return the Check scripts row of run_in_checkout.py, whitespace folded."""
        text = re.sub(r"[ \t]+", " ", read(READMES[1]))
        return re.search(r"^\| `run_in_checkout\.py` \|.*$", text, re.M).group(0)

    def test_the_row_gives_the_deadline_the_grace_and_the_exit_codes_the_code_uses(self):
        import loop_md
        import project_run
        source = read(os.path.join(SCRIPTS, "run_in_checkout.py"))
        self.assertIn("run_bounded(words, checkout, project_run.COMMAND_SECONDS)", source)
        self.assertIn("project_run.end_group(process)\n        stop(", source)
        row = self.row()
        self.assertIn(f"It gives the command {project_run.COMMAND_SECONDS} s (`project_run.COMMAND_SECONDS`)", row)
        self.assertIn(f"whole process group (its own session; TERM, then KILL after {project_run.GRACE} s)", row)
        self.assertIn("and exits 2 (cannot check)", row)
        self.assertIn("exits with the command's code", row)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            loop_md.stop("x")  # the stop the deadline takes
        self.assertEqual(caught.exception.code, 2)


class SkillEvalsRows(unittest.TestCase):
    """W2-27: the docs index and the root README's file table name the skill evals, and every path they name exists."""

    def rows(self):
        """Return the two rows that name tools/skill_eval.py or docs/SKILL_EVALS.md, with the file each is in."""
        found = []
        for name in ("README.md", os.path.join("docs", "README.md")):
            lines = [line for line in read(os.path.join(ROOT, name)).splitlines()
                     if line.startswith("|") and "SKILL_EVALS.md" in line]
            self.assertEqual(len(lines), 1, name)
            found.append((name, lines[0]))
        return found

    def test_each_index_has_one_row_that_says_what_runs_without_a_model_and_who_runs_the_paid_arms(self):
        for name, row in self.rows():
            for needle in ("`check`" if name == "README.md" else "skill_eval.py check", "no model", "--confirm-paid", "owner"):
                self.assertIn(needle, row, name)
            self.assertNotRegex(row, r"\d+ of \d+|passed|graded PASS", name)  # no result is claimed

    def test_every_path_the_rows_name_exists(self):
        for name, row in self.rows():
            base = os.path.dirname(os.path.join(ROOT, name))
            targets = re.findall(r"\]\(([^)#]+)\)", row) + re.findall(r"`((?:tools|docs)/[^`\s]+)`", row)
            self.assertTrue(targets, name)
            for target in targets:
                path = os.path.normpath(os.path.join(base, target)) if "](" + target in row else \
                    os.path.join(ROOT, target)
                self.assertTrue(os.path.exists(path), f"{name}: {target}")

    def test_the_commands_the_rows_name_are_real_subcommands(self):
        source = read(os.path.join(ROOT, "tools", "skill_eval.py"))
        for needle in ('"check"', '"--confirm-paid"'):
            self.assertIn(needle, source)


if __name__ == "__main__":
    unittest.main()
