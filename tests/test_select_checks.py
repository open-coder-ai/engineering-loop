"""Tests for select_checks.py: check packs picked from the plan and from the real diff."""
import os
import sys
import time
import unittest

try:
    import resource
except ImportError:  # Windows
    resource = None

from helpers import SCRIPTS, SYMLINKS, RepoCase, can_symlink, run_script, write

sys.path.insert(0, SCRIPTS)
import select_checks

SYMLINKS_OK = can_symlink()

PLAN = """# Plan 001: Export

## Tasks
### T01: export endpoint
- Sizing: files [2: src/reports/export.py, tests/test_export.py] · module [src/reports] · public interface [yes] · data or migration [no] · config or CI [no] → [full]

### T02: plain refactor
- Sizing: files [1: src/reports/rows.py] · module [src/reports] · public interface [no] · data or migration [no] · config or CI [no] → [small]

### T03: sign-in page
- Sizing: files [3: src/auth/login.py, web/pages/login.html, package.json] · module [src/auth] · public interface [no] · data or migration [no] · config or CI [no] → [full]
"""


class SelectChecks(RepoCase):
    """select_checks.py against a plan in a specs repo and a diff in the production repo."""

    def setUp(self):
        """Put the plan in a specs repo."""
        super().setUp()
        self.specs, self.project = self.specs_repo()
        self.plan = write(self.project, "001-export/plan.md", PLAN)
        self.env = {"ENGINEERING_LOOP_SPECS": "", "ENGINEERING_LOOP_HOME": os.path.join(self.specs, ".none")}
        write(self.repo, "src/billing/charge.py", "def charge(user):\n    if not user.active:\n        raise Refused()\n")
        write(self.repo, "src/reports/guard.py", "def guard(user):\n    verify_password(user)\n    return True\n")
        self.base = self.commit("existing code")

    def diff(self, *extra):
        """Run the diff selection against the working tree."""
        return run_script("select_checks.py", "diff", "--base", self.base, "--repo", self.repo, *extra, env=self.env)

    def sensitive(self, text="- Sensitive paths: [src/billing/*, payments.py]\n"):
        """Write a settings file listing sensitive paths, outside the project folder, and return its path."""
        return write(self.specs, "elsewhere.md", text)

    def test_a_deletion_only_change_in_a_sensitive_path_selects_security_and_its_reviewer(self):
        write(self.repo, "src/billing/charge.py", "def charge(user):\n    pass\n")
        _, out, _ = self.diff("--settings", self.sensitive())
        self.assertIn("- security: sensitive path (settings file): src/billing/charge.py", out)
        self.assertIn("security reviewer agent: yes (security)", out)
        os.remove(os.path.join(self.repo, "src/billing/charge.py"))
        self.assertIn("sensitive path (settings file)", self.diff("--settings", self.sensitive())[1])
        self.assertIn("checks (diff): none", self.diff()[1])

    def test_a_removed_line_matching_a_signal_selects_security_and_says_removes(self):
        write(self.repo, "src/reports/guard.py", "def guard(user):\n    return True\n")
        _, out, _ = self.diff()
        self.assertIn("- security: src/reports/guard.py removes: verify_password(user)", out)

    def test_area_paths_match_whatever_the_case_of_the_changed_path(self):
        write(self.repo, "src/AUTH/Login.py", "def enter():\n    return 1\n")
        write(self.repo, "dockerfile", "FROM scratch\n")
        _, out, _ = self.diff()
        self.assertIn("- security: changed file src/AUTH/Login.py", out)
        self.assertIn("- infra: changed file dockerfile", out)

    def test_documentation_mentioning_a_security_word_selects_only_docs(self):
        write(self.repo, "README.md", "start\nSet your password and api_key in the environment.\n")
        write(self.repo, "docs/guide.md", "DROP TABLE is never run.\n")
        _, out, _ = self.diff()
        self.assertIn("checks (diff): docs\n", out)
        self.assertIn("security reviewer agent: no", out)

    def test_sensitive_paths_are_read_from_the_settings_file_in_the_specs_repo(self):
        write(self.project, "engineering-loop.md", "- Sensitive paths: [src/billing/*]   <!-- owner list -->\n")
        write(self.repo, "src/billing/charge.py", "def charge(user):\n    pass\n")
        env = {**self.env, "ENGINEERING_LOOP_SPECS": self.specs}
        _, out, _ = run_script("select_checks.py", "diff", "--base", self.base, "--repo", self.repo, env=env)
        self.assertIn("sensitive path (settings file): src/billing/charge.py", out)

    def test_a_sensitive_file_declared_by_the_plan_selects_security(self):
        plan = write(self.project, "001-export/plan2.md", PLAN.replace("src/reports/rows.py", "src/billing/charge.py"))
        args = ("select_checks.py", "plan", plan, "--task", "T02", "--repo", self.repo)
        self.assertIn("checks T02 (plan): none", run_script(*args, env=self.env)[1])
        _, out, _ = run_script(*args, "--settings", self.sensitive(), env=self.env)
        self.assertIn("- security: sensitive path (settings file): src/billing/charge.py", out)

    def test_no_settings_file_and_a_list_of_none_are_not_errors(self):
        write(self.repo, "src/billing/charge.py", "def charge(user):\n    pass\n")
        code, out, err = self.diff()
        self.assertEqual((code, err), (0, ""), out)
        code, out, _ = self.diff("--settings", self.sensitive("- Sensitive paths: [none]\n"))
        self.assertEqual(code, 0)
        self.assertIn("checks (diff): none", out)
        self.assertEqual(self.diff("--settings", os.path.join(self.specs, "missing.md"))[0], 0)

    def test_plan_picks_areas_from_the_sizing_flags_and_the_declared_files(self):
        code, out, _ = run_script("select_checks.py", "plan", self.plan)
        self.assertEqual(code, 0, out)
        self.assertIn("checks T01 (plan): api", out)
        self.assertIn("checks T02 (plan): none", out)
        self.assertIn("checks T03 (plan): dependencies, security, ui", out)

    def test_every_pack_it_names_exists(self):
        _, out, _ = run_script("select_checks.py", "plan", self.plan)
        packs = [line.split("pack: ", 1)[1] for line in out.splitlines() if "pack: " in line]
        self.assertTrue(packs)
        for pack in packs:
            self.assertTrue(os.path.exists(pack), pack)

    def test_a_separate_security_review_runs_only_for_security_or_dependencies(self):
        _, out, _ = run_script("select_checks.py", "plan", self.plan, "--task", "T01")
        self.assertIn("security reviewer agent: no", out)
        _, out, _ = run_script("select_checks.py", "plan", self.plan, "--task", "T03")
        self.assertIn("security reviewer agent: yes (dependencies, security)", out)

    def test_a_plain_change_picks_nothing(self):
        write(self.repo, "src/reports/rows.py", "def rows():\n    return [1, 2]\n")
        code, out, _ = self.diff("--plan", self.plan, "--task", "T02")
        self.assertEqual(code, 0, out)
        self.assertIn("checks (diff): none", out)

    def test_diff_picks_areas_from_changed_paths(self):
        write(self.repo, "migrations/0002_add.sql", "select 1;\n")
        write(self.repo, "web/components/Table.tsx", "export {}\n")
        _, out, _ = self.diff()
        self.assertIn("checks (diff): data, ui", out)

    def test_diff_picks_security_from_what_a_line_adds_and_shows_the_line(self):
        write(self.repo, "src/reports/rows.py", "import os\nos.system('ls ' + name)\n")
        _, out, _ = self.diff()
        self.assertIn("- security: src/reports/rows.py adds: os.system('ls ' + name)", out)

    def test_the_diff_is_read_whatever_prefixes_and_quoting_the_users_git_config_asks_for(self):
        self.git("config", "diff.mnemonicPrefix", "true")
        write(self.repo, "src/reports/guard.py", "def guard(user):\n    return True\n")
        _, out, _ = self.diff()
        self.assertIn("- security: src/reports/guard.py removes: verify_password(user)", out)
        self.assertIn("security reviewer agent: yes (security)", out)

    def test_a_file_name_with_a_space_and_a_non_ascii_letter_is_read(self):
        self.git("config", "diff.mnemonicPrefix", "true")
        name = "src/reports/r\u00e9sum\u00e9 export.py"
        write(self.repo, name, "def r():\n    verify_password(1)\n")
        self.base = self.commit("a file with a name that git quotes")
        write(self.repo, name, "def r():\n    pass\n")
        _, out, _ = self.diff()
        self.assertIn(f"- security: {name} removes: verify_password(1)", out)

    def test_N3_a_removed_sql_comment_is_a_line_and_not_a_file_header(self):
        write(self.repo, "src/reports/query.sql", "-- header\nselect 1;\n-- verify_password(user)\nselect 2;\n")
        self.base = self.commit("a query")
        write(self.repo, "src/reports/query.sql", "select 1;\nselect 2;\n")
        _, out, _ = self.diff()
        self.assertIn("- security: src/reports/query.sql removes: -- verify_password(user)", out)

    def test_N3_a_removed_line_that_looks_like_a_diff_header_changes_no_file(self):
        write(self.repo, "src/reports/query.sql", "a\n-- a/other.py\n++ b/other.py\nverify_password(user)\n")
        self.base = self.commit("a query")
        write(self.repo, "src/reports/query.sql", "a\n")
        _, out, _ = self.diff()
        self.assertIn("- security: src/reports/query.sql removes: verify_password(user)", out)

    def test_N3_a_file_name_that_git_quotes_for_a_tab_or_a_quote_keeps_its_removed_lines(self):
        for name in ("src/reports/ta\tb.py", 'src/reports/qu"ote.py', "src/reports/back\\slash.py"):
            write(self.repo, name, "def r():\n    verify_password(1)\n")
            self.base = self.commit("a file with a name that git quotes")
            write(self.repo, name, "def r():\n    pass\n")
            _, out, _ = self.diff()
            self.assertIn(f"- security: {name} removes: verify_password(1)", out, repr(name))
            self.git("checkout", "--", ".")

    def test_a_user_diff_tool_and_noprefix_config_do_not_change_the_result(self):
        self.git("config", "diff.noprefix", "true")
        self.git("config", "diff.external", "false")
        write(self.repo, "src/reports/guard.py", "def guard(user):\n    return True\n")
        self.assertIn("- security: src/reports/guard.py removes:", self.diff()[1])

    def test_diff_picks_ai_from_a_model_client_import_or_call_and_shows_the_line(self):
        write(self.repo, "src/reports/summary.py", "import openai\n\n\ndef summarise(text):\n    return text\n")
        write(self.repo, "src/reports/ask.py", "def ask(client, text):\n    return client.chat.completions.create(text)\n")
        write(self.repo, "web/lib/ask.js", "import OpenAI from 'openai'\n")
        _, out, _ = self.diff()
        self.assertIn("checks (diff): ai", out)
        self.assertIn("- ai: src/reports/ask.py adds: return client.chat.completions.create(text)", out)

    def test_diff_picks_ai_from_a_removed_call_and_from_a_prompt_or_evaluation_path(self):
        write(self.repo, "src/reports/ask.py", "def ask(client, text):\n    return client.chat.completions.create(text)\n")
        self.base = self.commit("a call")
        write(self.repo, "src/reports/ask.py", "def ask(client, text):\n    return text\n")
        self.assertIn("- ai: src/reports/ask.py removes: return client.chat.completions.create(text)", self.diff()[1])
        for name in ("prompts/system.txt", "app/prompts/system.txt", "summary.prompt", "evals/cases.json",
                     "evaluations/cases.json"):
            self.commit("clean")
            self.base = self.git("rev-parse", "HEAD")
            write(self.repo, name, "x\n")
            self.assertIn("- ai: changed file " + name, self.diff()[1], name)

    def test_a_change_with_no_model_call_does_not_pick_ai(self):
        write(self.repo, "README.md", "We call openai and anthropic here; see api.openai.com.\n")
        write(self.repo, "src/sms.py", "def send(client):\n    return client.messages.create(to='1', body='hi')\n")
        write(self.repo, "src/prompt_utils.py", "from openai_compat import x\nPROMPTS = []\n")
        write(self.repo, "src/evaluate.py", "def evaluate(items):\n    return len(items)\n")
        _, out, _ = self.diff()
        self.assertIn("checks (diff): docs", out)
        self.assertNotIn("- ai:", out)

    def test_an_ai_pack_the_plan_did_not_declare_is_reported_and_one_it_declared_is_not(self):
        write(self.repo, "src/reports/ask.py", "def ask(client, text):\n    return client.chat.completions.create(text)\n")
        code, out, _ = self.diff("--plan", self.plan, "--task", "T02")
        self.assertEqual((code, "UNDECLARED by the plan for T02: ai" in out), (1, True), out)
        declared = PLAN.replace("### T02: plain refactor", "### T02: plain refactor\n- Checks: ai")
        code, out, _ = self.diff("--plan", write(self.project, "001-export/plan.md", declared), "--task", "T02")
        self.assertEqual(code, 0, out)

    def test_a_word_that_only_looks_risky_does_not_pick_security(self):
        write(self.repo, "src/lexer.py", "def next_token(text):\n    return text.split()[0]\n")
        write(self.repo, "src/authors.py", "AUTHORS = ['a']\n")
        _, out, _ = self.diff()
        self.assertIn("checks (diff): none", out)

    def test_an_area_the_plan_did_not_declare_is_reported(self):
        write(self.repo, "src/reports/rows.py", "password = input()\n")
        code, out, _ = self.diff("--plan", self.plan, "--task", "T02")
        self.assertEqual(code, 1)
        self.assertIn("UNDECLARED by the plan for T02: security", out)

    def test_an_area_the_task_lists_on_its_checks_line_is_declared(self):
        plan = write(self.project, "001-export/plan-checks.md", PLAN + "\n### T04: guard\n"
                     "- Sizing: files [1: src/reports/rows.py] · module [src/reports] · public interface [no] · "
                     "data or migration [no] · config or CI [no] → [small]\n- Risk: high · Checks: Security, `docs`\n")
        write(self.repo, "src/reports/rows.py", "password = input()\n")
        code, out, _ = self.diff("--plan", plan, "--task", "T04")
        self.assertEqual(code, 0, out)
        self.assertIn("- security: src/reports/rows.py adds: password = input()", out)
        code, out, _ = run_script("select_checks.py", "plan", plan, "--task", "T04", "--repo", self.repo, env=self.env)
        self.assertIn("checks T04 (plan): docs, security", out)
        code, out, _ = self.diff("--plan", plan, "--task", "T02")
        self.assertEqual(code, 1, out)

    def test_a_declared_area_is_not_reported(self):
        write(self.repo, "src/reports/api/export.py", "def export(): return 1\n")
        code, out, _ = self.diff("--plan", self.plan, "--task", "T01")
        self.assertEqual(code, 0, out)

    def test_committed_range_is_checked_with_head(self):
        write(self.repo, "package.json", "{}\n")
        head = self.commit("[001] T03: deps")
        _, out, _ = self.diff("--head", head)
        self.assertIn("checks (diff): dependencies", out)

    def test_unknown_task_is_an_input_error(self):
        self.assertEqual(run_script("select_checks.py", "plan", self.plan, "--task", "T09")[0], 2)

    def test_a_pyc_under_a_pack_folder_selects_nothing(self):
        write(self.repo, "migrations/__pycache__/0001.cpython-313.pyc", "bytes")
        write(self.repo, "src/reports/rows.py", "def rows():\n    return [1, 2]\n")
        code, out, _ = self.diff("--plan", self.plan, "--task", "T02")
        self.assertEqual(code, 0, out)
        self.assertIn("checks (diff): none", out)

    def pack(self, name, header, folder="packs"):
        """Write a project check pack with this first line and return the folder of packs."""
        write(os.path.join(self.specs, folder), name, header + "\n# Checks: model\n")
        return os.path.join(self.specs, folder)

    def test_a_project_pack_is_selected_by_its_own_paths_and_signals_and_named_by_its_own_file(self):
        folder = self.pack("model-gate.md", '<!-- area: {"paths": ["src/gate/*"], "signals": ["call_model\\\\("]} -->')
        write(self.repo, "src/gate/model.py", "x = 1\n")
        write(self.repo, "src/reports/rows.py", "def rows():\n    call_model(1)\n")
        code, out, err = self.diff("--project-checks", folder)
        self.assertEqual(code, 0, out + err)
        self.assertIn("checks (diff): model-gate", out)
        self.assertIn("- model-gate: changed file src/gate/model.py", out)
        self.assertIn(f"pack: {os.path.join(folder, 'model-gate.md')}", out)

    def test_a_project_pack_is_found_in_the_project_folder_without_an_argument(self):
        write(self.project, "project/checks/model-gate.md",
              '<!-- area: {"paths": ["src/gate/*"], "signals": []} -->\n# Checks: model\n')
        write(self.repo, "src/gate/model.py", "x = 1\n")
        env = {**self.env, "ENGINEERING_LOOP_SPECS": self.specs}
        _, out, _ = run_script("select_checks.py", "diff", "--base", self.base, "--repo", self.repo, env=env)
        self.assertIn("checks (diff): model-gate", out)

    def test_a_malformed_project_pack_is_refused_with_a_line_naming_it(self):
        bad = {
            "no-header.md": "# Checks: model",
            "not-json.md": "<!-- area: {paths} -->",
            "extra.md": '<!-- area: {"paths": ["a"], "signals": [], "color": "red"} -->',
            "paths-not-list.md": '<!-- area: {"paths": "a/*", "signals": []} -->',
            "empty-entry.md": '<!-- area: {"paths": [], "signals": []} -->',
            "bad-regex.md": '<!-- area: {"paths": [], "signals": ["("]} -->',
            "bad-sizing.md": '<!-- area: {"paths": ["a"], "sizing": "bogus"} -->',
            "security.md": '<!-- area: {"paths": ["a"], "signals": []} -->',
        }
        for name, header in bad.items():
            folder = self.pack(name, header, folder="bad-" + name)
            code, out, err = self.diff("--project-checks", folder)
            self.assertEqual(code, 2, (name, out, err))
            self.assertIn(os.path.join(folder, name), out + err)

    def test_a_pack_named_like_a_built_in_in_another_letter_case_is_refused(self):
        for number, name in enumerate(("Security.md", "SECURITY.md", "Data.md")):  # folder names unique in any case
            folder = self.pack(name, '<!-- area: {"paths": ["a"], "signals": []} -->', folder=f"case-{number}")
            code, out, err = self.diff("--project-checks", folder)
            self.assertEqual(code, 2, (name, out, err))
            self.assertIn(os.path.join(folder, name), out + err)

    @SYMLINKS
    def test_a_symbolic_link_in_the_packs_folder_is_no_pack(self):
        folder = self.pack("model-gate.md", '<!-- area: {"paths": ["src/gate/*"], "signals": []} -->')
        outside = write(self.specs, "elsewhere/linked.md", '<!-- area: {"paths": ["src/gate/*"], "signals": []} -->\n')
        os.symlink(outside, os.path.join(folder, "linked.md"))
        write(self.repo, "src/gate/model.py", "x = 1\n")
        code, out, err = self.diff("--project-checks", folder)
        self.assertEqual(code, 0, out + err)
        self.assertIn("checks (diff): model-gate", out)
        self.assertNotIn("linked", out)

    def test_without_project_packs_the_built_in_areas_alone_are_read(self):
        write(self.repo, "migrations/0002_add.sql", "select 1;\n")
        _, out, _ = self.diff()
        self.assertIn("checks (diff): data", out)

    def test_section_prints_only_that_section_of_each_selected_pack_and_only_limits_it(self):
        write(self.repo, "migrations/0002_add.sql", "select 1;\n")
        write(self.repo, "src/reports/guard.py", "def guard(user):\n    return True\n")
        _, out, _ = self.diff("--section", "Review")
        self.assertIn("data pack, Review section (", out)
        self.assertIn("security pack, Review section (", out)
        self.assertNotIn("## ", out)
        self.assertNotIn("Verify section", out)
        self.assertNotIn("Apply the migration to a fresh database", out)
        _, out, _ = self.diff("--section", "Review", "--only", "security")
        self.assertIn("security pack, Review section (", out)
        self.assertNotIn("data pack, Review section", out)
        self.assertIn("  pack: ", out)

    def test_section_given_twice_prints_both_sections_of_each_pack(self):
        write(self.repo, "src/reports/guard.py", "def guard(user):\n    return True\n")
        code, out, err = self.diff("--section", "Code", "--section", "Review", "--only", "security")
        self.assertEqual(code, 0, out + err)
        self.assertIn("security pack, Code section (", out)
        self.assertIn("security pack, Review section (", out)
        self.assertNotIn("Verify section", out)

    def test_only_naming_an_unknown_area_is_refused_with_a_line_naming_it(self):
        write(self.repo, "src/reports/guard.py", "def guard(user):\n    return True\n")
        code, out, err = self.diff("--section", "Review", "--only", "securty")
        self.assertEqual(code, 2, out + err)
        self.assertIn("securty", err)
        self.assertEqual(out, "")
        code, _, err = run_script("select_checks.py", "plan", self.plan, "--task", "T01", "--repo", self.repo,
                                  "--section", "Review", "--only", "api,nope", env=self.env)
        self.assertEqual(code, 2)
        self.assertIn("nope", err)

    def test_only_without_section_is_refused(self):
        code, out, err = self.diff("--only", "security")
        self.assertEqual(code, 2, out + err)
        self.assertIn("--section", err)

    def test_without_section_the_report_is_unchanged_and_a_plan_task_can_print_its_section(self):
        _, out, _ = self.diff()
        self.assertNotIn("section (", out)
        code, out, err = run_script("select_checks.py", "plan", self.plan, "--task", "T01", "--repo", self.repo,
                                    "--section", "Tests", env=self.env)
        self.assertEqual(code, 0, out + err)
        self.assertIn("api pack, Tests section (", out)
        self.assertNotIn("Plan section", out)

    def test_packs_prints_the_named_section_of_every_pack_and_nothing_else(self):
        code, out, err = run_script("select_checks.py", "packs", "--section", "Plan", "--repo", self.repo, env=self.env)
        self.assertEqual(code, 0, out + err)
        for area in ("api", "ui", "data", "security", "infra", "dependencies", "ai", "docs"):
            self.assertIn(f"{area} pack, Plan section (", out)
        for other in ("Tests", "Code", "Review", "Verify"):
            self.assertNotIn(f"{other} section", out)

    def test_packs_includes_a_project_pack_and_says_when_it_lacks_the_section(self):
        folder = self.pack("model-gate.md", '<!-- area: {"paths": ["src/gate/*"], "signals": []} -->')
        code, out, err = run_script("select_checks.py", "packs", "--section", "Plan", "--project-checks", folder,
                                    "--repo", self.repo, env=self.env)
        self.assertEqual(code, 0, out + err)
        self.assertIn("model-gate pack, Plan section (", out)
        self.assertIn("(this pack has no Plan section: read the file)", out)

    def cannot_check(self, make):
        """Make a manifest with make(path), run `plan` on it, and assert exit 2 naming it, fast and small."""
        path = os.path.join(self.specs, "bad-plan.md")
        make(path)
        start = time.monotonic()
        code, out, err = run_script("select_checks.py", "plan", path, "--repo", self.repo, env=self.env)
        seconds = time.monotonic() - start
        self.assertEqual(code, 2, out + err)
        self.assertIn(path, err)
        self.assertLess(seconds, 2)
        if resource:
            self.assertLess(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss, 200 * 1024)

    def test_a_sparse_manifest_over_the_cap_cannot_be_checked(self):
        def make(path):
            with open(path, "wb") as handle:
                handle.truncate(1 << 30)
        self.cannot_check(make)

    @unittest.skipUnless(os.path.exists("/dev/zero") and SYMLINKS_OK, "needs /dev/zero and symbolic links")
    def test_a_manifest_that_links_to_dev_zero_cannot_be_checked(self):
        self.cannot_check(lambda path: os.symlink("/dev/zero", path))

    @unittest.skipUnless(hasattr(os, "mkfifo"), "needs named pipes")
    def test_a_manifest_that_is_a_fifo_cannot_be_checked(self):
        self.cannot_check(os.mkfifo)

    def test_a_manifest_that_is_a_directory_cannot_be_checked(self):
        self.cannot_check(os.mkdir)

    @unittest.skipUnless(SYMLINKS_OK, "needs symbolic links")
    def test_a_manifest_that_links_to_a_regular_file_cannot_be_checked(self):
        self.cannot_check(lambda path: os.symlink(self.plan, path))

    @unittest.skipUnless(os.path.exists("/dev/zero") and SYMLINKS_OK, "needs /dev/zero and symbolic links")
    def test_an_untracked_link_to_dev_zero_in_the_diff_cannot_be_checked(self):
        os.symlink("/dev/zero", os.path.join(self.repo, "zero.txt"))
        code, out, err = self.diff()
        self.assertEqual(code, 2, out + err)
        self.assertIn("zero.txt", err)

    def test_a_manifest_just_under_the_cap_is_still_read(self):
        path = write(self.specs, "big-plan.md", PLAN + "x" * (select_checks.MAX_BYTES - len(PLAN.encode("utf-8"))))
        code, out, err = run_script("select_checks.py", "plan", path, "--task", "T01", "--repo", self.repo, env=self.env)
        self.assertEqual(code, 0, out + err)
        self.assertIn("checks T01 (plan):", out)


if __name__ == "__main__":
    import unittest

    unittest.main()
