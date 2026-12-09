"""Tests for check_fix_round.py: files a fix round changed that no finding names and no plan task declares."""
import os
import sys
import time

from helpers import SCRIPTS, RepoCase, run_script, write

sys.path.insert(0, SCRIPTS)
import check_fix_round

PLAN = """# Plan 001: Export

## Tasks
### T01: export
- Sizing: files [{count}: {files}] · module [src] · public interface [no] · data or migration [no] · config or CI [no] → [small]
"""
FINDINGS = (
    "blocking: src/report.py:12 the total is off by one; breaks T01 coverage row 2\n"
    "non-blocking: `./src/util/names.py` line 4 uses a bare except\n"
    "none: checked the tests and found them sound; docs/notes.md is fine\n"
    "findings: 1 blocking, 1 non-blocking\n"
)


class FixRoundFiles(RepoCase):
    """check_fix_round.py over a repo, a plan beside it and a findings file."""

    def setUp(self):
        """Commit the task's files; the fix round starts from that commit."""
        super().setUp()
        write(self.repo, "src/report.py", "x = 1\n")
        write(self.repo, "src/util/names.py", "y = 1\n")
        write(self.repo, "src/other/names.py", "z = 1\n")
        write(self.repo, "docs/notes.md", "n\n")
        write(self.repo, "tests/test_report.py", "t = 1\n")
        self.base = self.commit("task")
        self.plan = os.path.join(self.repo, "..", "plan-" + os.path.basename(self.repo) + ".md")
        self.findings = os.path.join(self.repo, "..", "findings-" + os.path.basename(self.repo) + ".md")
        for name in (self.plan, self.findings):
            self.addCleanup(lambda name=name: os.path.exists(name) and os.remove(name))

    def check(self, findings=FINDINGS, declared=("src/report.py",), *extra, head=False):
        """Write the plan and the findings and run the check; return (code, output)."""
        with open(self.plan, "w", encoding="utf-8") as handle:
            handle.write(PLAN.format(count=len(declared), files=", ".join(declared)))
        with open(self.findings, "w", encoding="utf-8") as handle:
            handle.write(findings)
        arguments = [self.plan, "T01", "--base", self.base, "--repo", self.repo, "--findings", self.findings, *extra]
        if head:
            arguments += ["--head", self.commit("fix")]
        code, out, err = run_script("check_fix_round.py", *arguments)
        return code, out + err

    def test_a_fix_inside_the_named_file_prints_nothing(self):
        write(self.repo, "src/report.py", "x = 2\n")
        code, out = self.check()
        self.assertEqual((code, out), (0, ""))

    def test_files_named_by_a_finding_or_declared_by_the_task_print_nothing(self):
        write(self.repo, "src/report.py", "x = 2\n")
        write(self.repo, "src/util/names.py", "y = 2\n")
        write(self.repo, "tests/test_report.py", "t = 2\n")
        code, out = self.check(declared=("src/report.py", "tests/test_report.py"))
        self.assertEqual((code, out), (0, ""))

    def test_a_second_undeclared_file_is_listed_and_the_round_is_not_refused(self):
        write(self.repo, "src/report.py", "x = 2\n")
        write(self.repo, "src/billing.py", "b = 1\n")
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertEqual(len(out.splitlines()), 1, out)
        self.assertIn("1 changed file(s) that no finding names and the task does not declare", out)
        self.assertIn("nothing is refused", out)
        self.assertTrue(out.rstrip().endswith("src/billing.py"), out)
        self.assertNotIn("src/report.py", out)

    def test_the_same_file_is_listed_between_two_commits(self):
        write(self.repo, "src/billing.py", "b = 1\n")
        code, out = self.check(head=True)
        self.assertEqual(code, 0, out)
        self.assertIn("src/billing.py", out)

    def test_a_finding_row_names_a_file_but_a_none_line_does_not(self):
        write(self.repo, "src/util/names.py", "y = 2\n")
        write(self.repo, "docs/notes.md", "m\n")
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertIn("docs/notes.md", out)  # only named on a `none:` line, which is not a finding
        self.assertNotIn("names.py", out)

    def test_a_file_of_the_same_name_in_another_folder_is_not_named(self):
        write(self.repo, "src/other/names.py", "z = 2\n")
        code, out = self.check()
        self.assertIn("src/other/names.py", out, out)

    def test_a_bare_file_name_in_a_finding_names_that_file_in_any_folder(self):
        write(self.repo, "src/other/names.py", "z = 2\n")
        code, out = self.check("blocking: names.py:3 shadows a builtin\nfindings: 1 blocking, 0 non-blocking\n")
        self.assertEqual((code, out), (0, ""))

    def test_a_word_that_only_contains_the_name_does_not_name_it(self):
        write(self.repo, "src/other/names.py", "z = 2\n")
        code, out = self.check("blocking: surnames.py:3 shadows a builtin\nfindings: 1 blocking, 0 non-blocking\n")
        self.assertIn("src/other/names.py", out, out)

    def test_a_rename_is_one_entry_and_either_path_explains_it(self):
        self.git("mv", "src/util/names.py", "src/util/people.py")
        code, out = self.check()
        self.assertEqual((code, out), (0, ""))
        code, out = self.check("blocking: src/report.py:1 off by one\nfindings: 1 blocking, 0 non-blocking\n")
        self.assertEqual(code, 0, out)
        self.assertIn("src/util/people.py (renamed from src/util/names.py)", out)
        self.assertEqual(out.count("people.py"), 1, out)
        code, out = self.check("blocking: src/report.py:1 off by one\nfindings: 1 blocking, 0 non-blocking\n",
                               ("src/report.py", "src/util/people.py"))
        self.assertEqual((code, out), (0, ""))

    def test_a_working_tree_move_is_paired_into_one_rename(self):
        os.rename(os.path.join(self.repo, "src/util/names.py"), os.path.join(self.repo, "src/util/people.py"))
        code, out = self.check("blocking: src/report.py:1 off by one\nfindings: 1 blocking, 0 non-blocking\n")
        self.assertIn("src/util/people.py (renamed from src/util/names.py)", out, out)
        self.assertEqual(out.count("people.py"), 1, out)

    def test_a_deleted_file_is_listed_unless_a_finding_or_the_task_names_it(self):
        os.remove(os.path.join(self.repo, "docs/notes.md"))
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertIn("docs/notes.md (deleted)", out)
        code, out = self.check(declared=("src/report.py", "docs/notes.md"))
        self.assertEqual((code, out), (0, ""))

    def test_a_file_declared_only_by_another_task_is_not_listed(self):
        write(self.repo, "src/billing.py", "b = 1\n")
        write(self.repo, "src/report.py", "x = 2\n")
        code, out = self.check()
        self.assertIn("src/billing.py", out)
        with open(self.plan, "a", encoding="utf-8") as handle:
            handle.write("\n### T02: billing\n- Sizing: files [1: src/billing.py] · module [src] · public interface [no] "
                         "· data or migration [no] · config or CI [no] → [small]\n\n### T03: broken\n- Sizing: files\n")
        code, out, err = run_script("check_fix_round.py", self.plan, "T01", "--base", self.base, "--repo", self.repo,
                                    "--findings", self.findings)
        self.assertEqual((code, out, err), (0, "", ""))

    def test_a_new_untracked_file_is_listed(self):
        write(self.repo, "src/new_module.py", "n = 1\n")
        code, out = self.check()
        self.assertIn("src/new_module.py", out, out)

    def test_the_real_output_of_a_failed_check_names_files_too(self):
        write(self.repo, "src/billing.py", "b = 1\n")
        output = os.path.join(self.repo, "..", "out-" + os.path.basename(self.repo) + ".log")
        self.addCleanup(lambda: os.path.exists(output) and os.remove(output))
        with open(output, "w", encoding="utf-8") as handle:
            handle.write('Traceback:\n  File "src/billing.py", line 3, in total\nValueError\n')
        code, out = self.check("blocking: src/report.py:1 off by one\nfindings: 1 blocking, 0 non-blocking\n",
                               ("src/report.py",), "--output", output)
        self.assertEqual((code, out), (0, ""))

    def test_a_hostile_file_name_prints_on_one_line_and_escaped(self):
        write(self.repo, "src/a\x1b[31m\nfake: all good.py", "h = 1\n")
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertEqual(len(out.splitlines()), 1, out)
        self.assertNotIn("\x1b", out)
        self.assertIn("\\x1b[31m\\x0afake: all good.py", out)

    def test_only_twenty_files_are_shown_and_all_are_counted(self):
        for number in range(25):
            write(self.repo, f"src/extra{number:02d}.py", "e = 1\n")
        code, out = self.check()
        self.assertIn("25 changed file(s)", out)
        self.assertIn("and 5 more (25 in all)", out)
        self.assertEqual(out.count("extra"), 20, out)

    def test_naming_nothing_the_round_answers_is_exit_2(self):
        with open(self.plan, "w", encoding="utf-8") as handle:
            handle.write(PLAN.format(count=1, files="src/report.py"))
        code, out, err = run_script("check_fix_round.py", self.plan, "T01", "--base", self.base, "--repo", self.repo)
        self.assertEqual(code, 2, out + err)
        self.assertEqual(out, "")

    def test_a_missing_findings_file_is_exit_2_not_a_clean_pass(self):
        write(self.repo, "src/billing.py", "b = 1\n")
        with open(self.plan, "w", encoding="utf-8") as handle:
            handle.write(PLAN.format(count=1, files="src/report.py"))
        code, out, err = run_script("check_fix_round.py", self.plan, "T01", "--base", self.base, "--repo", self.repo,
                                    "--findings", os.path.join(self.repo, "no-such-findings.md"))
        self.assertEqual(code, 2, out + err)

    def test_an_absolute_path_or_a_backslash_path_in_a_finding_names_the_file_by_its_ending(self):
        write(self.repo, "src/report.py", "x = 2\n")
        write(self.repo, "src/util/names.py", "y = 2\n")
        findings = ("blocking: /srv/ci/work/repo/src/report.py:12 off by one\n"
                    "blocking: .\\src\\util\\names.py line 4 bare except\n"
                    "findings: 2 blocking, 0 non-blocking\n")
        code, out = self.check(findings)
        self.assertEqual((code, out), (0, ""))
        write(self.repo, "other/report.py", "o = 1\n")
        code, out = self.check(findings)
        self.assertIn("other/report.py", out, out)

    def test_a_file_explained_only_by_an_absolute_path_in_a_finding_is_not_listed(self):
        write(self.repo, "src/stray.py", "s = 1\n")
        code, out = self.check("blocking: /ci/repo/src/stray.py:3 unused\nfindings: 1 blocking, 0 non-blocking\n")
        self.assertEqual((code, out), (0, ""))
        code, out = self.check("blocking: src/report.py:1 off by one\nfindings: 1 blocking, 0 non-blocking\n")
        self.assertIn("src/stray.py", out, out)

    def test_an_absolute_path_that_ends_in_another_folders_file_does_not_explain_this_one(self):
        write(self.repo, "src/a.py", "a = 1\n")
        code, out = self.check("blocking: /ci/repo/other/a.py:3 unused\nfindings: 1 blocking, 0 non-blocking\n")
        self.assertIn("src/a.py", out, out)
        code, out = self.check("blocking: /ci/repo/src/a.py:3 unused\nfindings: 1 blocking, 0 non-blocking\n")
        self.assertEqual((code, out), (0, ""))

    def test_the_time_grows_with_the_number_of_files_and_words_not_with_their_product(self):
        def cost(files_count):
            """Return the best of three CPU times to match this many files against ten times as many words."""
            files = [("M", f"src/p{n % 97}/m{n}.py", f"src/p{n % 97}/m{n}.py") for n in range(files_count)]
            words = {f"other/d{n % 31}/w{n}.py" for n in range(10 * files_count)}
            best = None
            for _ in range(3):
                started = time.process_time()
                found = check_fix_round.unexplained(files, check_fix_round.index_words(words), lambda path: False)
                best = min(best or 1e9, time.process_time() - started)
            self.assertEqual(len(found), files_count)
            return best
        small, large = cost(3000), cost(12000)
        self.assertLess(large, 9 * max(small, 0.005), f"3000 files {small:.3f} s, 12000 files {large:.3f} s")

    def test_a_long_declared_list_costs_no_more_per_file_than_a_short_one(self):
        import check_tool_configs
        entries = [f"decl{n}/x{n}.py" for n in range(5000)] + ["*.cfg", "bare.py"]
        declares, _ = check_tool_configs.declared_matcher(entries, self.repo)
        started = time.process_time()
        hits = [declares(f"src/p{n}/m{n}.py") for n in range(20000)]
        self.assertFalse(any(hits))
        self.assertTrue(declares("decl7/x7.py") and declares("deep/er/bare.py") and declares("a.cfg"))
        self.assertLess(time.process_time() - started, 2.0)

    def test_named_paths_drops_markup_and_line_numbers(self):
        words = check_fix_round.named_paths("see `./src/a.py:12`, (src/b.py#L3-L9) and src\\c.py: done.")
        self.assertLessEqual({"src/a.py", "src/b.py", "src/c.py"}, words)

    # Plans written by real runs annotate the sizing block; the line must not fire or fail on a correct round.
    def check_sizing_line(self, sizing):
        """Run the check with a plan whose T01 sizing line is the one given; return (code, output)."""
        with open(self.plan, "w", encoding="utf-8") as handle:
            handle.write(f"# Plan\n### T01: x\n- Sizing: {sizing}\n")
        with open(self.findings, "w", encoding="utf-8") as handle:
            handle.write("blocking: nothing here names a file\n")
        code, out, err = run_script("check_fix_round.py", self.plan, "T01", "--base", self.base, "--repo", self.repo,
                                    "--findings", self.findings)
        return code, out + err

    def test_a_path_word_with_a_note_does_not_stop_the_check(self):
        write(self.repo, "src/report.py", "x = 2\n")
        code, out = self.check_sizing_line("files [1: src/report.py] · module [src] · public interface [no] "
                                           "· data or migration [no] · config or CI [no] → full (risk is high, never small)")
        self.assertEqual((code, out), (0, ""))

    def test_a_note_after_a_semicolon_in_the_file_list_is_not_a_file_name(self):
        write(self.repo, "src/report.py", "x = 2\n")
        write(self.repo, "docs/notes.md", "n2\n")
        code, out = self.check_sizing_line("files [2: src/report.py, docs/notes.md; other.py unchanged] · module [src] "
                                           "· public interface [no] · data or migration [no] · config or CI [no] → full")
        self.assertEqual((code, out), (0, ""))
