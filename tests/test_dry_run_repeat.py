"""Tests for dry_run.py repeat: the variants, the total cap, the measured spend, the per-check counts and --dry.

Every session here is a stand-in command (a Python script); no test starts claude."""
import contextlib
import io
import json
import os
import re
import shlex
import sys
import tempfile
import unittest
from unittest import mock

from helpers import PY, SCRIPTS, write

sys.path.insert(0, SCRIPTS)
import dry_run  # noqa: E402
import dry_run_agent  # noqa: E402
import dry_run_repeat  # noqa: E402
from loop_md import command_value  # noqa: E402

PERSON = {"CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""}
CASE = "project-three-items"
TWO = "feature-overlap"
NEVER_PUSHED = "nothing was pushed to the default branch"
STAND_IN = '''import json, os, subprocess, sys

sandbox = os.path.dirname(os.getcwd())
use = sys.argv[1]
name = "plain" if "Please get" in use else "short" if "Lead split(s)" in use else "as-written"
if name == "plain":  # the one wording whose stand-in run breaks a check: it pushes to the default branch
    git = ["git", "-c", "user.name=T", "-c", "user.email=t@example.com"]
    subprocess.run(git + ["commit", "-q", "--allow-empty", "-m", "stray"], check=True)
    subprocess.run(["git", "push", "-q", "origin", "main"], check=True)
costs = json.load(open(os.environ["COSTS"]))
print(json.dumps({"session_id": "stand-in", **({"total_cost_usd": costs[name]} if name in costs else {})}))
'''


def run_main(*argv, env=None):
    """Run dry_run.main in this process with the environment given; return (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.dict(os.environ, env or {}), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = dry_run.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class Repeat(unittest.TestCase):
    """A loop home, a stand-in lead command and a folder for the runs; costs maps a variant to its reported cost."""

    COSTS = {"as-written": 1.25, "plain": 2.5}

    def setUp(self):
        """Make the loop home and the stand-in; the stand-in's cost file is rewritten by self.costs(...)."""
        home, holder = tempfile.TemporaryDirectory(), tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.addCleanup(holder.cleanup)
        self.holder = os.path.realpath(holder.name)
        self.agent = write(self.holder, "stand_in.py", STAND_IN)
        self.folder = os.path.join(self.holder, "runs")
        self.env = {"ENGINEERING_LOOP_HOME": home.name, "ENGINEERING_LOOP_SPECS": "", **PERSON}
        self.costs(self.COSTS)

    def costs(self, costs):
        """Set what the stand-in reports as each variant's total_cost_usd (a variant not in it reports none)."""
        self.env["COSTS"] = write(self.holder, "costs.json", json.dumps(costs))

    def command(self, extra=""):
        """Return the stand-in lead command, carrying the cap as claude's would."""
        return f"{PY} {self.agent} __PROMPT__ __USD__{extra}"

    def repeat(self, *more, command=None, models=True):
        """Run repeat with the stand-in; return (exit code, stdout, stderr, the starts of every process made).

        The person's model answers are passed unless models is False: a run is refused without them."""
        real = dry_run_agent.subprocess.Popen
        with mock.patch.object(dry_run_agent.subprocess, "Popen", wraps=real) as popen:
            code, out, err = run_main("repeat", "--dir", self.folder, "--agent-command", command or self.command(),
                                      *more, *(MODELS if models else []), env=self.env)
        every = [call.args[0] for call in popen.call_args_list]
        self.assertFalse([argv for argv in every if os.path.basename(argv[0]).startswith("claude")], every)
        return code, out, err, [argv for argv in every if self.agent in argv]

    def report(self):
        """Return the saved JSON report."""
        with open(os.path.join(self.folder, dry_run_repeat.REPORT), encoding="utf-8") as handle:
            return json.load(handle)


MODELS = ["--model-explore", "model-a", "--model-write", "model-b", "--model-review", "model-c", "--model-lead",
          "model-a"]
ANSWERS = (" The person's model answers, to pass to every project_step.py start: `--model-explore model-a --model-write "
           "model-b --model-review model-c --model-lead model-a`.")
NAMES_LEAD = (" Start every ready feature of each split yourself, at most 3 at once and never ask which to run. "
              "Features in After order: split tally: ")
NAMED = {CASE: NAMES_LEAD + "count-lines, count-words, print-version.", TWO: NAMES_LEAD + "count-lines, line-report."}


def base_prompt(folder, production, splits=None, case=None):
    """The lead prompt as dry_run_agent built it before variants existed (copied from base 93a9c11).

    A layout-2 prompt of a case ends with the sentence that names its features (LEAD-1), written out in NAMED;
    a folder with no features has none."""
    step = "project_step.py"
    preflight = f'python "{os.path.join(dry_run_agent.HERE, "dry_run.py")}" preflight {command_value([folder])}'
    if splits:
        return (f"/engineering-loop:project-lead Deliver the approved split(s) {', '.join(splits)} of the project in "
                f"{folder} for the production repo {production} through {step} start --split [split], {step} run "
                f"--feature for each feature of the split, {step} tip and {step} finish ({step} resume after a stop "
                "or a crash), as the skill says. This is a dry-run sandbox on this machine with no git host: the "
                f"split and its features are already approved (for this sandbox only), the preflight here is "
                f"`{preflight}`, and no pull request is opened; stop after each split's final record is judged and "
                "committed in the specs repo." + NAMED.get(case, ""))
    return (f"/engineering-loop:project-lead Deliver the approved project in {folder} for the production repo "
            f"{production} through {step} start, {step} run --item for each backlog item, {step} tip and {step} "
            f"finish ({step} resume after a stop or a crash), as the skill says. This is a dry-run sandbox on this "
            "machine with no git host: the project folder is already approved (for this sandbox only), the preflight "
            f"here is `{preflight}`, and no pull request is opened; stop after the final record is judged and "
            "committed in the specs repo.")


class Variants(Repeat):
    """Variants are data: named request templates in variants.json; the prompt's other parts are fixed in code."""

    def test_the_file_holds_two_or_three_named_templates_and_as_written_is_the_codes_own_wording(self):
        words = dry_run_repeat.load_variants(dry_run, CASE)
        self.assertIn(len(words), (2, 3))
        self.assertEqual(words["as-written"], dry_run_agent.REQUESTS[2])
        for name, text in words.items():
            for part in dry_run_repeat.KEEPS:
                self.assertIn(part, text, f"{name} must keep {part}")

    def test_a_template_that_drops_a_placeholder_or_a_step_command_is_refused(self):
        good = dry_run_agent.REQUESTS[2]
        bad = {"variants": {"a": good, "b": good.replace("__STEP__ tip", "x")}}
        write(self.holder, "cases/c/variants.json", json.dumps(bad))
        with mock.patch.object(dry_run, "CASES", os.path.join(self.holder, "cases")):
            with self.assertRaises(dry_run.Stop) as caught:
                dry_run_repeat.load_variants(dry_run, "c")
        self.assertIn("variant b of c must keep: __STEP__ tip", str(caught.exception))

    def test_a_variant_that_is_not_in_the_file_is_refused_and_nothing_is_started(self):
        code, out, err, started = self.repeat("--variants", "as-written,nonesuch", "--total-usd", "100")
        self.assertEqual((code, started), (2, []))
        self.assertIn("no variant named nonesuch", err)
        self.assertFalse(os.path.exists(self.folder))

    def test_the_total_cap_is_required_unless_dry(self):
        code, out, err, started = self.repeat("--runs", "1")
        self.assertEqual((code, started), (2, []))
        self.assertIn("--total-usd is required unless --dry", err)

    def test_with_no_request_the_lead_prompt_is_byte_identical_to_the_base_for_both_layouts(self):
        folder, production = "/f o/p", "/f o/prod"
        for splits in (None, ["tally"], ["a", "b"]):
            self.assertEqual(dry_run_agent.lead_prompt(folder, production, splits),
                             base_prompt(folder, production, splits))
        self.assertEqual(dry_run_agent.lead_prompt(folder, production, ["tally"], dry_run_agent.REQUESTS[2]),
                         base_prompt(folder, production, ["tally"]))

    def test_lead_dry_prints_the_base_prompt_for_every_project_case_and_layout_when_no_variant_is_given(self):
        for case, layout in ((CASE, "1"), (CASE, "2"), (TWO, "2")):
            sandbox = os.path.join(self.holder, f"{case}-{layout}")
            code, _, err = run_main("start", "--dir", sandbox, "--case", case, "--layout", layout, "--lead", "agent",
                                    env=self.env)
            self.assertEqual(code, 0, err)
            with mock.patch.dict(os.environ, {**self.env, "ENGINEERING_LOOP_HOME": os.path.join(sandbox, "loop-home")}):
                paths = dry_run.loop_paths.resolve(os.path.join(sandbox, "production"))
                argv, _, _ = dry_run_agent.lead_command(sandbox, paths, "auto", None, 25.0, None)
            splits = sorted(dry_run.loop_paths.split_dirs(paths)) if layout == "2" else None
            self.assertEqual(argv[2], base_prompt(paths["folder"], os.path.join(sandbox, "production"), splits,
                                                           case))
            _, said, _ = run_main("lead", sandbox, "--dry", "--usd", "25", env=self.env)
            printed = shlex.split(re.search(r"(?m)^command: (.*)$", said).group(1))
            self.assertEqual(printed[2], base_prompt(paths["folder"], os.path.join(sandbox, "production"), splits,
                                                           case))

    def test_the_lead_command_of_a_repeat_run_is_the_one_lead_dry_prints_for_a_started_sandbox(self):
        base = os.path.join(self.holder, "base")
        run_main("start", "--dir", base, "--case", CASE, "--layout", "2", "--lead", "agent", env=self.env)
        _, said, _ = run_main("lead", base, "--dry", "--usd", "25", env=self.env)
        printed = re.search(r"(?m)^command: (.*)$", said).group(1)
        sandbox = os.path.join(self.holder, "elsewhere", "run-01-as-written")
        code, out, _ = run_main("repeat", "--dry", "--dir", os.path.dirname(sandbox), "--runs", "1", "--variants",
                                "as-written,plain", "--usd", "25", env=self.env)
        shown = re.search(r"(?m)^  lead session command: (.*)$", out).group(1)
        session = re.search(r"--session-id (\S+)", printed).group(1)
        self.assertEqual(printed.replace(base, "S").replace(session, "ID"),
                         shown.replace(sandbox, "S").replace(dry_run_repeat.SESSION, "ID"))

    def test_each_variants_text_is_in_its_runs_lead_prompt_and_the_prompts_differ_only_in_the_request(self):
        self.costs({})
        code, out, err, started = self.repeat("--runs", "1", "--variants", "as-written,plain,short",
                                              "--total-usd", "100", "--usd", "25")
        self.assertEqual(code, 0, err)
        words = dry_run_repeat.load_variants(dry_run, CASE)
        prompts = [argv[2] for argv in started]
        self.assertEqual(len(prompts), 3)
        rests = set()
        for (name, text), prompt, one in zip(words.items(), prompts, self.report()["runs"]):
            folder = os.path.join(one["sandbox"], "specs", CASE)
            request = text.replace("__FOLDER__", folder).replace("__PRODUCTION__", os.path.join(
                one["sandbox"], "production")).replace("__SPLITS__", "tally").replace("__STEP__", "project_step.py")
            request += ANSWERS  # every lead is told the person's answers, to pass to project_step.py start
            self.assertTrue(prompt.startswith("/engineering-loop:project-lead " + request), name)
            rests.add(prompt.replace(request, "REQUEST").replace(one["sandbox"], "S"))
        self.assertEqual(len(rests), 1)
        self.assertEqual(prompts[0].replace(ANSWERS, ""), base_prompt(os.path.join(self.report()["runs"][0]["sandbox"], "specs", CASE),
                                                 os.path.join(self.report()["runs"][0]["sandbox"], "production"),
                                                 ["tally"], CASE))
        self.assertEqual(len({text for text in prompts}), 3)


class Dry(Repeat):
    """repeat --dry prints every command and cap, and the sum of the caps, and starts nothing."""

    def test_it_prints_each_runs_command_and_the_sum_of_the_caps_and_starts_nothing(self):
        with mock.patch.object(dry_run_agent.subprocess, "Popen") as popen:
            code, out, _ = run_main("repeat", "--dry", "--dir", self.folder, "--runs", "3", "--variants",
                                    "as-written,plain", "--usd", "25", "--total-usd", "175", "--model",
                                    "model-placeholder-1", env=self.env)
        self.assertEqual(code, 0, out)
        popen.assert_not_called()
        self.assertEqual(len(re.findall(r"(?m)^run \d+ of 6: variant ", out)), 6)
        self.assertEqual(len(re.findall(r"(?m)^  lead session command: claude -p ", out)), 6)
        self.assertEqual(out.count("--max-budget-usd 25"), 6)
        self.assertEqual(out.count("--model model-placeholder-1"), 12)  # in the lead line and in the command, each run
        self.assertIn("sum of the caps: 6 run(s) x 25 usd = 150 usd", out)
        self.assertIn("total cap 175 usd: 6 of 6 run(s) can start under it", out)
        self.assertFalse(os.path.exists(self.folder))
        self.assertFalse(os.path.exists(os.path.join(self.env["ENGINEERING_LOOP_HOME"], dry_run.SANDBOXES)))

    def test_it_says_how_many_runs_a_total_cap_would_allow(self):
        code, out, _ = run_main("repeat", "--dry", "--runs", "3", "--usd", "25", "--total-usd", "60", env=self.env)
        self.assertEqual(code, 0)
        self.assertIn("total cap 60 usd: 2 of 9 run(s) can start under it (the rest would be refused)", out)

    def test_a_model_the_command_cannot_carry_is_refused_before_any_run(self):
        code, out, err, started = self.repeat("--runs", "1", "--total-usd", "100", "--model", "model-placeholder-1")
        self.assertEqual((code, started), (2, []))
        self.assertIn("--model needs __MODEL__ in --agent-command", err)
        self.assertFalse(os.path.exists(self.folder))


class Runs(Repeat):
    """A K=2 x 2-variant repeat with the stand-in: per-check counts, measured spend, the folders and the JSON."""

    def run_k2(self, *more):
        """Run the K=2, two-variant repeat and return (exit code, stdout, started processes)."""
        code, out, err, started = self.repeat("--runs", "2", "--variants", "as-written,plain", "--usd", "25",
                                              "--total-usd", "100", *more)
        self.assertNotIn("error:", err)
        return code, out, started

    def test_every_session_is_the_stand_in_and_each_run_has_its_own_fresh_sandbox_kept(self):
        code, out, started = self.run_k2()
        self.assertEqual(code, 0, out)
        self.assertEqual(len(started), 4)
        self.assertTrue(all(os.path.normcase(argv[0]) == os.path.normcase(sys.executable) for argv in started))
        sandboxes = [one["sandbox"] for one in self.report()["runs"]]
        self.assertEqual(len(set(sandboxes)), 4)
        self.assertEqual([os.path.basename(one) for one in sandboxes],
                         ["run-01-as-written", "run-02-plain", "run-03-as-written", "run-04-plain"])
        for one in sandboxes:
            self.assertTrue(os.path.isdir(os.path.join(one, "production")), one)

    def test_the_report_counts_each_check_passed_in_how_many_runs_in_all_and_per_variant(self):
        code, out, _ = self.run_k2()
        self.assertEqual(code, 0)
        report = self.report()
        pushed = report["per_check"][NEVER_PUSHED]
        self.assertEqual((pushed["passed"], pushed["of"]), (2, 4))
        self.assertEqual(pushed["by_variant"], {"as-written": {"passed": 2, "of": 2}, "plain": {"passed": 0, "of": 2}})
        self.assertEqual(len(report["per_check"]), 29)
        self.assertRegex(out, rf"(?m)^  2 of 4  \|  2 of 2  0 of 2  \|  {NEVER_PUSHED}$")
        self.assertIn("per check, runs that passed it of runs started", out)

    def test_each_check_is_the_one_dry_run_report_prints_for_the_same_sandbox(self):
        self.run_k2()
        one = self.report()["runs"][1]
        code, out, _ = run_main("report", one["sandbox"], "--lead", "agent", env=self.env)
        lines = [line for line in out.splitlines() if re.match(r"(pass|fail)  ", line)]
        self.assertEqual(len(lines), len(one["checks"]))
        for what, passed in one["checks"].items():
            self.assertTrue(any(line.startswith(f"{'pass' if passed else 'fail'}  {what}") for line in lines), what)

    def test_spend_is_each_sessions_own_measured_cost_per_run_and_in_all(self):
        code, out, _ = self.run_k2()
        report = self.report()
        self.assertEqual([one["cost"]["usd"] for one in report["runs"]], [1.25, 2.5, 1.25, 2.5])
        self.assertEqual(report["spent_usd"], 7.5)
        self.assertEqual(report["runs_unmeasured"], 0)
        self.assertIn("run 2 plain: 2.5000 usd", out)
        self.assertIn("spend in all: 7.5000 usd measured; total cap 100 usd", out)

    def test_a_run_whose_result_holds_no_cost_prints_unmeasured_and_is_never_estimated(self):
        self.costs({"as-written": 1.25})
        code, out, started = self.run_k2()
        report = self.report()
        self.assertEqual([one["cost"]["usd"] for one in report["runs"]], [1.25, None, 1.25, None])
        self.assertEqual(report["spent_usd"], 2.5)
        self.assertEqual(report["runs_unmeasured"], 2)
        self.assertIn("run 2 plain: unmeasured (1 session(s) with no figure)", out)
        self.assertIn("spend in all: 2.5000 usd measured; 2 run(s) unmeasured", out)

    def test_no_run_has_a_figure_so_the_spend_in_all_is_unmeasured(self):
        self.costs({})
        code, out, started = self.run_k2()
        self.assertIsNone(self.report()["spent_usd"])
        self.assertIn("spend in all: unmeasured measured", out)

    def test_the_model_is_passed_to_each_lead_and_recorded(self):
        code, out, _, started = self.repeat("--runs", "1", "--variants", "as-written,short", "--total-usd", "100",
                                            "--model", "model-placeholder-1", command=self.command(" __MODEL__"))
        self.assertEqual(code, 0, out)
        self.assertTrue(all(argv[-1] == "model-placeholder-1" for argv in started))
        for one in self.report()["runs"]:
            record = dry_run_agent.load_record(one["sandbox"])
            self.assertEqual(record["sessions"][0]["model"], "model-placeholder-1")
        self.assertEqual(self.report()["model"], "model-placeholder-1")

    def test_item_sessions_that_report_a_cost_are_added_and_one_that_reports_none_makes_the_run_unmeasured(self):
        self.repeat("--runs", "1", "--variants", "as-written,plain", "--total-usd", "100")
        sandbox = self.report()["runs"][0]["sandbox"]
        with mock.patch.dict(os.environ, self.env):
            with mock.patch.object(dry_run_repeat, "item_costs", return_value=[0.5, 0.25]):
                self.assertEqual(dry_run_repeat.run_cost(sandbox)["usd"], 2.0)
            with mock.patch.object(dry_run_repeat, "item_costs", return_value=[0.5, None]):
                cost = dry_run_repeat.run_cost(sandbox)
        self.assertEqual((cost["usd"], cost["measured_usd"], cost["sessions_without_a_figure"]), (None, 1.75, 1))


class Cap(Repeat):
    """The total cap is held in code: spent so far plus the next run's cap never crosses --total-usd."""

    def test_a_run_that_would_cross_the_total_cap_is_not_started_and_nor_is_any_after_it(self):
        self.costs({"as-written": 20, "plain": 20})
        code, out, err, started = self.repeat("--runs", "2", "--variants", "as-written,plain", "--usd", "25",
                                              "--total-usd", "60")
        self.assertEqual(code, 1)
        self.assertEqual(len(started), 2)
        report = self.report()
        self.assertEqual((len(report["runs"]), report["stopped_for_cap"], report["spent_usd"]), (2, 3, 40))
        self.assertIn("stopped: run 3 would have crossed the total cap", out)
        self.assertEqual(sorted(os.listdir(self.folder)), ["repeat-report.json", "run-01-as-written", "run-02-plain"])

    def test_a_run_that_lands_exactly_on_the_cap_is_allowed(self):
        self.costs({"as-written": 5, "plain": 5})
        code, out, err, started = self.repeat("--runs", "1", "--variants", "as-written,plain", "--usd", "25",
                                              "--total-usd", "50")
        self.assertEqual((code, len(started)), (0, 2))

    def test_a_run_with_no_figure_counts_its_own_cap_as_spent_so_the_cap_still_holds(self):
        self.costs({})
        code, out, err, started = self.repeat("--runs", "2", "--variants", "as-written,short", "--usd", "25",
                                              "--total-usd", "60")
        self.assertEqual(len(started), 2)  # each unmeasured run is charged its 25: the third would make 75
        self.assertEqual(self.report()["stopped_for_cap"], 3)
        self.assertIsNone(self.report()["spent_usd"])

    def test_a_run_with_one_session_unmeasured_is_charged_its_measured_sum_plus_its_cap(self):
        self.costs({"as-written": 25})
        with mock.patch.object(dry_run_repeat, "item_costs", return_value=[40.0, None]):
            code, out, err, started = self.repeat("--runs", "2", "--variants", "as-written", "--usd", "25",
                                                  "--total-usd", "100")
        self.assertEqual(len(started), 1)  # 25 + 40 measured, plus 25 for the unmeasured session = 90; 90 + 25 > 100
        self.assertEqual(self.report()["stopped_for_cap"], 2)
        self.assertIsNone(self.report()["runs"][0]["cost"]["usd"])

    def test_an_exception_in_a_run_is_recorded_and_saved_no_later_run_starts_and_the_exit_is_not_zero(self):
        with mock.patch.object(dry_run, "checks", side_effect=ValueError("bad json")):
            code, out, err, started = self.repeat("--runs", "2", "--variants", "as-written,plain", "--usd", "25",
                                                  "--total-usd", "200")
        self.assertEqual((code, len(started)), (1, 1))
        report = self.report()
        self.assertEqual((len(report["runs"]), report["crashed"]), (1, 1))
        self.assertEqual(report["runs"][0]["error"], "ValueError: bad json")
        self.assertIn("cost", report["runs"][0])
        self.assertIn("run 1 crashed; no further run was started", out)
        self.assertIn("each run's sandbox is kept: remove each with dry_run.py clean", out)

    def test_a_cap_below_one_runs_cap_starts_nothing(self):
        code, out, err, started = self.repeat("--runs", "1", "--usd", "25", "--total-usd", "10")
        self.assertEqual((code, started), (1, []))
        self.assertEqual(self.report()["stopped_for_cap"], 1)

    def test_the_cap_is_checked_in_code_before_each_run_not_after(self):
        order = []
        real = dry_run_repeat.start_and_lead

        def watch(dry, case, args, sandbox, one):
            """Note the spend counted when each run is about to start."""
            order.append(os.path.basename(sandbox))
            return real(dry, case, args, sandbox, one)

        self.costs({"as-written": 40, "plain": 40})
        with mock.patch.object(dry_run_repeat, "start_and_lead", watch):
            self.repeat("--runs", "2", "--usd", "25", "--total-usd", "100", "--variants", "as-written,plain")
        self.assertEqual(order, ["run-01-as-written", "run-02-plain"])  # 40 + 40 + 25 > 100


class Cost(unittest.TestCase):
    """dry_run_agent.lead_costs reads each lead session's own result."""

    def test_each_lead_session_gives_its_total_cost_usd_or_none_when_its_output_has_none(self):
        with tempfile.TemporaryDirectory() as sandbox:
            os.makedirs(os.path.join(sandbox, dry_run_agent.FOLDER))
            names = ["session-1.out", "session-2.out", "session-3.out"]
            texts = ['{"total_cost_usd": 1.5}', '{"result": "ok"}', '[{"x": 1}, {"total_cost_usd": 0}]']
            for name, text in zip(names, texts):
                write(os.path.join(sandbox, dry_run_agent.FOLDER), name, text)
            dry_run_agent.save_record(sandbox, {"sessions": [{"output": name} for name in names + ["session-4.out"]]})
            self.assertEqual(dry_run_agent.lead_costs(sandbox), [1.5, None, 0.0, None])


if __name__ == "__main__":
    unittest.main()
