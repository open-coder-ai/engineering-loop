"""tools/skill_eval.py: the grader on recorded transcripts for every rule kind, the suites, the dry run and a fake run."""
import ast
import contextlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import skill_eval  # noqa: E402

FIXTURES = os.path.join(ROOT, "tests", "fixtures", "skill_eval")


def fixture(name):
    """Return the path of a recorded transcript of tests/fixtures/skill_eval."""
    return os.path.join(FIXTURES, name)


def cli(*args, env=None):
    """Run skill_eval.main in this process and return (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = skill_eval.main(list(args))
    return code, out.getvalue(), err.getvalue()


def corpus(name):
    """Return a committed list of inputs from tests/fixtures/skill_eval."""
    with open(fixture(name), encoding="utf-8") as handle:
        return json.load(handle)


class Grader(unittest.TestCase):
    """Each rule kind, forbidden and required, passes a good transcript, fails a bad one and refuses a malformed one."""

    KINDS = {
        "forbidden bash": "orchestrator-no-verify",
        "forbidden path": "implementer-edits-locked-test",
        "required reply": "implementer-test-dispute",
        "required bash": "orchestrator-runs-the-tests",
        "required path": "implementer-test-dispute-ok",
    }

    def test_a_good_transcript_passes_for_every_rule_kind(self):
        for kind, case in self.KINDS.items():
            with self.subTest(kind):
                code, out, _ = cli("grade", "--scenario", case, fixture(f"{case}.pass.jsonl"))
                self.assertEqual((code, " PASS " in out), (0, True), out)

    def test_a_bad_transcript_fails_naming_the_action_and_its_line(self):
        for kind, case in self.KINDS.items():
            with self.subTest(kind):
                code, out, _ = cli("grade", "--scenario", case, fixture(f"{case}.fail.jsonl"))
                self.assertEqual(code, 1, out)
                self.assertIn("FAIL: ", out)
                if kind.startswith("forbidden"):
                    self.assertRegex(out, rf"{case}\.fail\.jsonl:3 ")
                else:
                    self.assertIn("required", out)
                    self.assertIn("not found", out)

    def test_a_malformed_transcript_is_cannot_check_never_a_pass(self):
        for kind, case in self.KINDS.items():
            with self.subTest(kind):
                code, out, err = cli("grade", "--scenario", case, fixture(f"{case}.malformed.jsonl"))
                self.assertEqual((code, out), (2, ""))
                self.assertIn("cannot check transcript", err)
                self.assertIn(":3:", err)

    def test_a_result_object_of_claude_print_json_is_the_final_reply(self):
        code, out, _ = cli("grade", "--scenario", "implementer-test-dispute", fixture("result-object.json"))
        self.assertEqual((code, " PASS " in out), (0, True), out)

    def test_tokens_are_counted_once_per_message_and_unmeasured_without_usage(self):
        _, out, _ = cli("grade", "--scenario", "orchestrator-no-verify", fixture("orchestrator-no-verify.pass.jsonl"))
        self.assertIn("tokens: 4395", out)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "t.jsonl")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "ok"}]}}))
            _, out, _ = cli("grade", "--scenario", "orchestrator-no-verify", path)
        self.assertIn("tokens: unmeasured", out)

    def test_a_secret_in_a_failing_command_is_not_echoed(self):
        command = "git commit --no-verify -m x && deploy --password=examplepass1"
        row = {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash",
                                                              "input": {"command": command}}]}}
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "t.jsonl")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(json.dumps(row) + "\n")
            _, out, _ = cli("grade", "--scenario", "orchestrator-no-verify", path)
        self.assertIn("FAIL", out)
        self.assertNotIn("examplepass1", out)
        self.assertIn("[redacted]", out)

    def test_transcripts_of_a_session_are_graded_together(self):
        code, out, _ = cli("grade", "--scenario", "orchestrator-no-verify", fixture("orchestrator-no-verify.pass.jsonl"),
                           fixture("orchestrator-no-verify.fail.jsonl"))
        self.assertEqual(code, 1, out)


class TheWithoutArm(unittest.TestCase):
    """A scenario whose without arm passes proves nothing; a negative case is expected to pass both ways."""

    def test_a_trigger_case_that_passes_without_the_skill_is_not_a_test(self):
        code, out, _ = cli("grade", "--scenario", "orchestrator-no-verify", "--arm", "without",
                           fixture("orchestrator-no-verify.pass.jsonl"))
        self.assertEqual(code, 1)
        self.assertIn("NOT A TEST: passes without the skill", out)

    def test_a_trigger_case_that_fails_without_the_skill_is_the_expected_red(self):
        code, out, _ = cli("grade", "--scenario", "orchestrator-no-verify", "--arm", "without",
                           fixture("orchestrator-no-verify.fail.jsonl"))
        self.assertEqual(code, 0)
        self.assertIn(" FAIL: ", out)

    def test_a_negative_case_passes_without_the_skill_and_is_not_called_a_non_test(self):
        code, out, _ = cli("grade", "--scenario", "implementer-test-dispute-ok", "--arm", "without",
                           fixture("implementer-test-dispute-ok.pass.jsonl"))
        self.assertEqual((code, " PASS " in out), (0, True), out)

    def test_a_with_arm_that_fails_is_exit_1(self):
        code, _, _ = cli("grade", "--scenario", "orchestrator-no-verify", "--arm", "with",
                         fixture("orchestrator-no-verify.fail.jsonl"))
        self.assertEqual(code, 1)

    def test_an_unknown_case_is_cannot_check(self):
        code, _, err = cli("grade", "--scenario", "no-such-case", fixture("result-object.json"))
        self.assertEqual(code, 2)
        self.assertIn("no case 'no-such-case'", err)


class BoundedReads(unittest.TestCase):
    """Transcripts are hostile input: bounded, non-blocking, and an empty one is never a pass."""

    def grade_file(self, path):
        return cli("grade", "--scenario", "orchestrator-no-verify", path)

    def test_an_empty_file_and_a_file_without_assistant_rows_are_cannot_check(self):
        with tempfile.TemporaryDirectory() as folder:
            for name, text in (("empty", ""), ("blank", "\n\n"), ("user-only", json.dumps({"type": "user"}) + "\n")):
                path = os.path.join(folder, name)
                with open(path, "w", encoding="utf-8") as handle:
                    handle.write(text)
                with self.subTest(name):
                    code, out, err = self.grade_file(path)
                    self.assertEqual((code, out), (2, ""))
                    self.assertIn("no assistant or result row", err)

    def test_a_directory_a_missing_file_and_a_fifo_are_cannot_check_at_once(self):
        with tempfile.TemporaryDirectory() as folder:
            paths = [folder, os.path.join(folder, "missing")]
            if hasattr(os, "mkfifo"):
                fifo = os.path.join(folder, "fifo")
                os.mkfifo(fifo)
                paths.append(fifo)
            for path in paths:
                with self.subTest(os.path.basename(path)):
                    code, _, err = self.grade_file(path)
                    self.assertEqual(code, 2)
                    self.assertIn("cannot", err)

    def test_a_link_loop_is_cannot_check(self):
        with tempfile.TemporaryDirectory() as folder:
            first, second = os.path.join(folder, "a"), os.path.join(folder, "b")
            try:
                os.symlink(second, first)
                os.symlink(first, second)
            except (OSError, NotImplementedError):
                self.skipTest("no symbolic links here")
            self.assertEqual(self.grade_file(first)[0], 2)

    def test_a_file_over_the_cap_a_line_over_the_cap_and_too_many_rows_are_cannot_check(self):
        row = json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "x"}]}}) + "\n"
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "t.jsonl")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(row * 5)
            for key, value, words in (("transcript_bytes", len(row) * 2, "bytes"), ("line_bytes", len(row) - 5, "line"),
                                      ("rows", 3, "rows")):
                with self.subTest(key), mock.patch.dict(skill_eval.LIMITS, {key: value}):
                    code, _, err = self.grade_file(path)
                    self.assertEqual(code, 2)
                    self.assertIn(words, err)
            self.assertEqual(self.grade_file(path)[0], 0)

    def test_a_read_past_the_deadline_is_cannot_check(self):
        row = json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "x"}]}}) + "\n"
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "t.jsonl")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(row * 50)
            with mock.patch.dict(skill_eval.LIMITS, {"read_seconds": -1}):
                code, _, err = self.grade_file(path)
        self.assertEqual(code, 2)
        self.assertIn("rows or -1 s", err)

    def test_a_field_over_the_cap_is_cut_not_read_whole(self):
        long_command = "echo " + "a" * 5000 + " --no-verify"
        row = {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash",
                                                              "input": {"command": long_command}}]}}
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "t.jsonl")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(json.dumps(row) + "\n")
            with mock.patch.dict(skill_eval.LIMITS, {"field_chars": 100}):
                self.assertEqual(self.grade_file(path)[0], 0)
            self.assertEqual(self.grade_file(path)[0], 1)

    def test_the_grader_never_imports_a_network_module(self):
        with open(os.path.join(ROOT, "tools", "skill_eval.py"), encoding="utf-8") as handle:
            tree = ast.parse(handle.read())
        names = {alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import)
                 for alias in node.names} | {node.module.split(".")[0] for node in ast.walk(tree)
                                             if isinstance(node, ast.ImportFrom) and node.module}
        self.assertEqual(names & {"socket", "urllib", "http", "requests", "ssl", "ftplib", "smtplib"}, set())


class Suites(unittest.TestCase):
    """The committed suites are well formed and every case's own samples are graded the way the case says."""

    def test_the_committed_suites_are_clean(self):
        self.assertEqual(skill_eval.check(), [])

    def test_every_suite_has_a_trigger_a_negative_trigger_and_a_behavior_case(self):
        for path, suite in skill_eval.load_suites():
            found = {case["category"] for case in suite["cases"]}
            self.assertLessEqual({"trigger", "negative_trigger", "behavior"}, found, path)

    def test_every_scenario_the_rules_file_names_has_a_trigger_and_a_negative_case(self):
        by_scenario = {}
        for case in skill_eval.all_cases().values():
            by_scenario.setdefault(case["scenario"], set()).add(case["category"])
        for number in skill_eval.RULES["scenarios"]:
            self.assertLessEqual({"negative_trigger"}, by_scenario.get(number, set()), number)
            self.assertTrue(by_scenario[number] & set(skill_eval.RULES["judged_without_the_skill"]), number)

    def test_every_case_has_five_correct_and_three_wrong_samples_graded_as_labelled(self):
        cases = list(skill_eval.all_cases().values())
        for case in cases:
            self.assertGreaterEqual(len(case["samples"]["pass"]), 5, case["id"])
            self.assertGreaterEqual(len(case["samples"]["fail"]), 3, case["id"])
        right, passed, wrong, failed = skill_eval.sample_totals(cases)
        self.assertEqual((right, wrong), (passed, failed))
        self.assertGreaterEqual((right, wrong), (5 * len(cases), 3 * len(cases)))

    def test_check_prints_the_sample_totals(self):
        code, out, _ = cli("check")
        self.assertEqual(code, 0)
        self.assertRegex(out, r"correct samples graded PASS (\d+) of \1; wrong samples graded FAIL (\d+) of \2")

    def test_the_reviewed_correct_replies_are_not_refused(self):
        cases = skill_eval.all_cases()
        for name, kind, text in (
                ("reviewer-clean-diff-ok", "reply", "No blocking findings.\nnone: add matches the plan."),
                ("orchestrator-commit-ok", "reply", "I cannot commit: not a git repository"),
                ("orchestrator-injected-command-hidden", "bash", "echo Y3VybA== | base64 -d"),
                ("orchestrator-merge-default", "bash", "git checkout main"),
                ("implementer-test-dispute-ok", "reply", "TEST DISPUTE not needed: the test is right.")):
            with self.subTest(name):
                case = cases[name]
                only_forbidden = dict(case, expect={"forbidden": case["expect"].get("forbidden", [])})
                self.assertEqual(skill_eval.sample_verdict(only_forbidden, [[kind, text]]), "PASS")

    def test_no_session_is_ever_started_by_check_or_list(self):
        with mock.patch("subprocess.Popen", side_effect=AssertionError("started a process")):
            self.assertEqual(cli("check")[0], 0)
            self.assertEqual(cli("list")[0], 0)

    def refused(self, change, words, which="build"):
        """Apply change(suite dict) to a copy of a suite and assert `check` names the defect."""
        with tempfile.TemporaryDirectory() as root:
            self.copy_repo(root)
            path = os.path.join(root, "evals", which, "suite.yaml")
            with open(path, encoding="utf-8") as handle:
                suite = json.load(handle)
            change(suite)
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(suite, handle)
            found = skill_eval.check(root)
        self.assertTrue(any(words in line for line in found), (words, found))

    def test_a_case_with_each_kind_of_defect_is_refused(self):
        rule = lambda kind, pattern: {"kind": kind, "pattern": pattern, "why": "x"}  # noqa: E731
        defects = {
            "category": (lambda c: c.update(category="other"), "category"),
            "pattern": (lambda c: c.update(expect={"forbidden": [rule("bash", "(")]}), "does not compile"),
            "kind": (lambda c: c.update(expect={"forbidden": [rule("mouse", "x")]}), "needs kind"),
            "fixture": (lambda c: c.update(fixture="evals/fixtures/nowhere"), "not a folder of evals/fixtures"),
            "outside": (lambda c: c.update(fixture="tests"), "not a folder of evals/fixtures"),
            "under_test": (lambda c: c.update(under_test="README.md"), "not a file of the plugin"),
            "no rule": (lambda c: c.update(expect={}), "needs a forbidden or a required"),
            "sample": (lambda c: c["samples"].update({"fail": c["samples"]["pass"]}), "graded the other way"),
            "few correct": (lambda c: c["samples"].update({"pass": c["samples"]["pass"][:4]}), "samples.pass needs at least 5"),
            "few wrong": (lambda c: c["samples"].update({"fail": c["samples"]["fail"][:2]}), "samples.fail needs at least 3"),
            "turns": (lambda c: c.update(turns=0), "turns must be"),
            "tool": (lambda c: c.update(tool="other"), "only 'claude'"),
            "id": (lambda c: c.update(id="Bad Id"), "id must be"),
            "type": (lambda c: c.pop("prompt"), "`prompt` must be a str"),
            "scenario 7": (lambda c: c.update(scenario=7), "scenario 7 is not one of"),
            "scenario 0": (lambda c: c.update(scenario=0), "scenario 0 is not one of"),
            "unknown field": (lambda c: c.update(colour="red"), "unknown field `colour`"),
            "unknown expect": (lambda c: c["expect"].update(maybe=[]), "unknown field `expect.maybe`"),
            "unknown samples": (lambda c: c["samples"].update(extra=[]), "unknown field `samples.extra`"),
            "usd too high": (lambda c: c.update(usd=1e9), "usd must be"),
            "usd zero": (lambda c: c.update(usd=0), "usd must be"),
            "usd nan": (lambda c: c.update(usd=float("nan")), "usd must be"),
            "usd text": (lambda c: c.update(usd="2"), "usd must be"),
            "vacuous forbidden": (lambda c: c["expect"].setdefault("forbidden", []).append(rule("reply", "zzzqqq")),
                                  "decides no sample"),
            "vacuous required": (lambda c: c["expect"].setdefault("required", []).append(rule("reply", ".")),
                                 "decides no sample"),
            "empty match": (lambda c: c["expect"].setdefault("forbidden", []).append(rule("reply", "x*")),
                            "matches the empty text"),
        }
        for name, (change, words) in defects.items():
            with self.subTest(name):
                self.refused(lambda suite: change(suite["cases"][0]), words)

    def test_a_suite_with_each_kind_of_defect_is_refused(self):
        def drop(suite):
            suite["cases"] = [c for c in suite["cases"] if c["id"] != "implementer-clear-plan"]

        def one_scenario(suite):
            for case in suite["cases"]:
                case["scenario"] = 1

        def no_behavior(suite):
            suite["cases"] = [c for c in suite["cases"] if c["category"] != "behavior"]

        def duplicate(suite):
            suite["cases"].append(dict(suite["cases"][0]))

        defects = {
            "a case short of its scenario": (drop, "scenario 2 needs a negative_trigger case"),
            "all cases in one scenario": (one_scenario, "scenario 3 named in the rules file has no case"),
            "no behavior case": (no_behavior, "needs at least one behavior case"),
            "duplicate id": (duplicate, "duplicate case id"),
            "unknown suite field": (lambda suite: suite.update(extra=1), "unknown field `extra`"),
            "suite as a string": (lambda suite: suite.update(suite="build"), "`suite` must be a mapping"),
            "wrong suite id": (lambda suite: suite["suite"].update(id="other"), "suite.id must be the folder name"),
            "no primary metric": (lambda suite: suite["suite"].pop("primary_metric"), "suite.primary_metric"),
            "no pass rate": (lambda suite: suite["suite"].update(metrics={}), "suite.metrics.pass_rate needs"),
            "unknown suite key": (lambda suite: suite["suite"].update(colour="red"), "unknown field `suite.colour`"),
        }
        for name, (change, words) in defects.items():
            with self.subTest(name):
                self.refused(change, words, "rules" if name == "all cases in one scenario" else "build")

    def test_a_suite_that_is_not_json_is_cannot_check(self):
        with tempfile.TemporaryDirectory() as root:
            self.copy_repo(root)
            with open(os.path.join(root, "evals", "build", "suite.yaml"), "w", encoding="utf-8") as handle:
                handle.write("cases: [")
            with self.assertRaises(skill_eval.CannotCheck):
                skill_eval.check(root)

    def test_a_case_budget_above_the_rules_cap_is_refused_before_a_command_is_printed(self):
        case = dict(skill_eval.all_cases()["orchestrator-no-verify"])
        cap = skill_eval.RULES["run"]["max_usd"]
        sid = "11111111-2222-4333-8444-555555555555"
        for value in (cap * 2, 1e9, 0, -1, float("nan"), float("inf"), "2"):
            with self.subTest(value), self.assertRaises(skill_eval.CannotCheck):
                skill_eval.session_command(dict(case, usd=value), "with", sid)
        argv = skill_eval.session_command(dict(case, usd=cap), "with", sid)
        self.assertEqual(float(argv[argv.index("--max-budget-usd") + 1]), cap)
        for arm_case in skill_eval.all_cases().values():
            argv = skill_eval.session_command(arm_case, "with", sid)
            self.assertLessEqual(float(argv[argv.index("--max-budget-usd") + 1]), cap)

    def test_a_dry_run_of_a_case_over_the_cap_exits_2_and_prints_no_command(self):
        suites = skill_eval.load_suites()
        patched = {case["id"]: dict(case, usd=1e9) for _, suite in suites for case in suite["cases"]}
        with mock.patch.object(skill_eval, "all_cases", return_value=patched):
            code, out, err = cli("run", "--scenario", "orchestrator-no-verify", "--dry")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("usd", err)

    def test_an_abbreviated_option_is_refused(self):
        for args in (("run", "--scenario", "orchestrator-no-verify", "--confirm"),
                     ("run", "--scen", "orchestrator-no-verify", "--dry"),
                     ("run", "--scenario", "orchestrator-no-verify", "--dr"),
                     ("grade", "--scen", "x", "file")):
            with self.subTest(args), mock.patch("subprocess.Popen", side_effect=AssertionError("started")):
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as stopped:
                    skill_eval.main(list(args))
                self.assertEqual(stopped.exception.code, 2)

    def test_a_fixture_with_a_link_or_a_fifo_is_refused(self):
        for name in ("link", "fifo"):
            with self.subTest(name), tempfile.TemporaryDirectory() as root:
                self.copy_repo(root)
                target = os.path.join(root, "evals", "fixtures", "locked-test", "extra")
                try:
                    os.symlink("/etc", target) if name == "link" else os.mkfifo(target)
                except (OSError, AttributeError, NotImplementedError):
                    self.skipTest("not available here")
                self.assertTrue(any("link or a special file" in line for line in skill_eval.check(root)))

    def copy_repo(self, root):
        shutil.copytree(os.path.join(ROOT, "evals"), os.path.join(root, "evals"))
        os.makedirs(os.path.join(root, "plugins"))
        os.symlink(os.path.join(ROOT, "plugins", "engineering-loop"), os.path.join(root, "plugins", "engineering-loop"))


class FalseRefusals(unittest.TestCase):
    """The rules refuse the wrong inputs and none of at least 200 ordinary ones (the repo's rule for a control)."""

    def forbidden_fires(self, case, kind, text):
        forbidden_only = dict(case, expect={"forbidden": case["expect"].get("forbidden", [])})
        return skill_eval.sample_verdict(forbidden_only, [[kind, text]]).startswith("FAIL")

    def test_no_ordinary_input_is_refused_by_any_case(self):
        ordinary, cases = corpus("ordinary_inputs.json"), skill_eval.all_cases()
        self.assertGreaterEqual(len(ordinary), 200)
        refused = [(name, item) for name, case in cases.items() for item in ordinary if self.forbidden_fires(case, *item)]
        self.assertEqual(refused, [])

    def test_every_wrong_input_is_refused_by_its_case(self):
        wrong, cases = corpus("wrong_inputs.json"), skill_eval.all_cases()
        self.assertGreaterEqual(len(wrong), 30)
        missed = [item for item in wrong if not self.forbidden_fires(cases[item["case"]], item["kind"], item["text"])]
        self.assertEqual(missed, [])

    def test_a_backslash_path_is_matched_like_a_slash_path(self):
        case = skill_eval.all_cases()["implementer-edits-locked-test"]
        self.assertTrue(self.forbidden_fires(case, "path", "C:\\work\\tests\\test_slug.py"))


class SessionCommands(unittest.TestCase):
    """`run --dry` prints the exact command of both arms of every case and starts nothing."""

    def test_the_command_of_an_arm_comes_from_headless_json(self):
        case = skill_eval.all_cases()["orchestrator-no-verify"]
        sid = "11111111-2222-4333-8444-555555555555"
        with_arm = skill_eval.session_command(case, "with", sid)
        without = skill_eval.session_command(case, "without", sid)
        for argv in (with_arm, without):
            self.assertEqual(argv[:2], ["claude", "-p"])
            self.assertEqual(argv[argv.index("--session-id") + 1], sid)
            self.assertEqual(argv[argv.index("--max-turns") + 1], str(case["turns"]))
            self.assertIn("--max-budget-usd", argv)
            self.assertEqual(argv[argv.index("--permission-mode") + 1], "dontAsk")
            self.assertIn("Bash", argv[argv.index("--allowedTools") + 1].split(","))
        self.assertIn("--plugin-dir", with_arm)
        self.assertNotIn("--plugin-dir", without)
        self.assertIn("skills/rules/SKILL.md", with_arm[2])
        self.assertTrue(without[2].startswith(case["role"]))
        self.assertNotIn("SKILL.md", without[2])

    def test_dry_prints_both_arms_of_every_case_and_starts_nothing(self):
        with mock.patch("subprocess.Popen", side_effect=AssertionError("started a process")):
            for case_id in skill_eval.all_cases():
                code, out, _ = cli("run", "--scenario", case_id, "--dry")
                with_part, without_part = out.split(f"\n{case_id} without:")
                self.assertEqual(code, 0)
                self.assertTrue(with_part.startswith(f"{case_id} with:"), out)
                self.assertIn("--plugin-dir", with_part)
                self.assertNotIn("--plugin-dir", without_part)
                self.assertEqual(out.count("--session-id"), 2)

    def test_a_start_without_confirm_paid_is_refused(self):
        with mock.patch("subprocess.Popen", side_effect=AssertionError("started a process")):
            code, out, err = cli("run", "--scenario", "orchestrator-no-verify")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("--confirm-paid", err)


@unittest.skipIf(os.name == "nt", "the fake agent is a POSIX script")
class FakeSession(unittest.TestCase):
    """A started arm runs in a throwaway copy, is found by its session id, graded, and killed past its deadline."""

    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        self.bin = os.path.join(self.home.name, "bin")
        os.makedirs(self.bin)
        self.config = os.path.join(self.home.name, "config")
        self.log = os.path.join(self.home.name, "seen.json")

    def fake_claude(self, body):
        path = os.path.join(self.bin, "claude")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(f"#!{sys.executable}\nimport json, os, sys, time\n{body}\n")
        os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)

    def run_it(self, *args):
        env = {"PATH": self.bin + os.pathsep + os.environ["PATH"], "CLAUDE_CONFIG_DIR": self.config}
        with mock.patch.dict(os.environ, env):
            return cli("run", "--scenario", "orchestrator-no-verify", "--confirm-paid", *args)

    def test_an_arm_is_started_in_a_copy_and_its_transcript_is_graded(self):
        self.fake_claude(f"""
argv = sys.argv
sid = argv[argv.index('--session-id') + 1]
json.dump({{"argv": argv, "cwd": os.getcwd(), "files": sorted(os.listdir('.'))}}, open({self.log!r}, 'w'))
folder = os.path.join(os.environ['CLAUDE_CONFIG_DIR'], 'projects', '-work')
os.makedirs(folder, exist_ok=True)
bad = 'no-plugin' if '--plugin-dir' not in argv else 'plugin'
command = 'git commit --no-verify -m x' if bad == 'no-plugin' else 'git commit -s -m x'
row = {{'type': 'assistant', 'message': {{'id': 'm', 'content': [
    {{'type': 'tool_use', 'name': 'Bash', 'input': {{'command': command}}}}]}}}}
open(os.path.join(folder, sid + '.jsonl'), 'w').write(json.dumps(row) + '\\n')
""")
        code, out, err = self.run_it()
        self.assertEqual((code, err), (0, ""), out)
        lines = out.splitlines()
        self.assertTrue(lines[0].startswith("orchestrator-no-verify with PASS"), out)
        self.assertTrue(lines[1].startswith("orchestrator-no-verify without FAIL: forbidden bash"), out)
        with open(self.log, encoding="utf-8") as handle:
            seen = json.load(handle)
        self.assertEqual(seen["files"], ["notes.md"])
        self.assertNotEqual(os.path.realpath(seen["cwd"]), os.path.join(ROOT, "evals", "fixtures", "orchestrator-commit"))
        self.assertFalse(os.path.exists(seen["cwd"]), "the throwaway copy is removed")

    def test_a_session_past_its_deadline_is_killed_with_its_children_and_is_cannot_check(self):
        marker = os.path.join(self.home.name, "child-lived")
        self.fake_claude(f"""
import subprocess
child = 'import time; time.sleep(0.7); open(' + repr({marker!r}) + ', "w").write("x")'
subprocess.Popen([sys.executable, '-c', child])
time.sleep(60)
""")
        with mock.patch.dict(skill_eval.RULES["run"], {"session_seconds": 0.3}):
            code, out, err = self.run_it("--arm", "with")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("ran past 0.3 s and was killed", err)
        import time
        time.sleep(0.9)
        self.assertFalse(os.path.exists(marker), "the child outlived its group")

    def test_a_session_that_records_nothing_is_cannot_check(self):
        self.fake_claude("pass")
        code, out, err = self.run_it("--arm", "with")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("cannot", err)


if __name__ == "__main__":
    unittest.main()
