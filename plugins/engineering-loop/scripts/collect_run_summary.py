"""Record what happened in a run, and collect it into run-summary.md."""
import argparse
import os
import sys

import records_step
from loop_md import console_replace
from collect_run_summary_agent import begin, end, save_evidence, save_findings
from collect_run_summary_budget import budget, budget_lock, commit_id, positive, whole  # noqa: F401
from collect_run_summary_findings import (  # noqa: F401
    blocking_lines, check_findings, digest, findings, findings_rel, findings_target, plain_count_line, round_number,
)
from collect_run_summary_log import (  # noqa: F401
    MODEL_GROUPS, PLUGIN_DIR, REQUIRED, REVIEWERS, STAGES, load_or_empty, repair,
)
from collect_run_summary_progress import TASK_STATES, progress, read_ruled_out  # noqa: F401
from collect_run_summary_record import record, test_name  # noqa: F401
from collect_run_summary_review import recheck, send_back, triage
from collect_run_summary_tool import fingerprint, red_runs, write


def main(argv=None):
    """Run record, write, budget or findings; exit 0 when done, 1 when a limit or count is not met, 2 on bad input."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    rec = commands.add_parser("record", help="append one event to .run/run-log.jsonl")
    rec.add_argument("spec_dir", help="the spec folder in the specs repo")
    special = {"fingerprint", "triage", "recheck", "send-back", "repair", "usage", "fix-task"}
    rec.add_argument("kind", choices=sorted(set(REQUIRED) - special),
                     help="cancelled: a started agent you stopped before it returned; stage: a stage that ran")
    rec.add_argument("--stage", choices=STAGES)
    rec.add_argument("--agent", help="agent name, for example reviewer-agent")
    rec.add_argument("--task", help="task ID, for example T01")
    rec.add_argument("--why", help="skip: why the agent was not started")
    rec.add_argument("--blocking", type=whole, help="agent: blocking findings it returned")
    rec.add_argument("--non-blocking", type=whole, help="agent: non-blocking findings it returned")
    rec.add_argument("--tokens", type=whole, help="agent: tokens the tool reported for the run; omit if none")
    rec.add_argument("--model", help="start, agent: the model the agent was started with, or 'inherit'")
    rec.add_argument("--wrong-report", action="store_true", help="agent: your own check showed its report was wrong")
    rec.add_argument("--policy", help="refusal: the Chock policy that refused")
    rec.add_argument("--where", choices=("pre-tool", "commit", "CI"), help="refusal: where it fired")
    rec.add_argument("--rounds", type=int, help="refusal: fix rounds it took")
    rec.add_argument("--needed-person", action="store_true", help="refusal: only a person could clear it")
    rec.add_argument("--path", help="task: small, full, or 'escalated: why'")
    rec.add_argument("--declared", type=int, help="task: files in the sizing block")
    rec.add_argument("--actual", type=int, help="task: files the diff changed")
    rec.add_argument("--commit", action="append", help="task: a commit hash; repeat for more")
    rec.add_argument("--repo", default=".", help="task: the production repo (default: current directory)")
    rec.add_argument("--policies", help="guardrails: the armed policies, or 'none (instructions only)'")
    rec.add_argument("--test", help="red: the locked test, file and name")
    rec.add_argument("--output", help="red: the runner's own failing line for that test, observed in step 3")
    rec.add_argument("--stub", action="append", help="red: a skeleton file the tests import (needed when the failure "
                     "is NotImplementedError; every body must be exactly `raise NotImplementedError`); repeat for more")
    rec.add_argument("--reproduced", type=int, help="finding-check: blocking findings you reproduced (0 if none)")
    rec.add_argument("--security-routed", type=int, help="finding-check: security findings routed without reproduction")
    rec.add_argument("--sent-back", type=int, help="finding-check: findings you did not reproduce and sent back")
    rec.add_argument("--count", type=positive, help="question: how many were asked in the batch (default 1)")
    rec.add_argument("--pack-item", action="append", help="finding-check: the check-pack item of a finding; repeat")
    rec.set_defaults(run=record)
    wri = commands.add_parser("write", help="write run-summary.md from the run log")
    wri.add_argument("spec_dir", help="the spec folder in the specs repo")
    wri.add_argument("--result", default="[merged #PR | PR open #PR | stopped: reason]")
    wri.add_argument("--left-open", help="the list of non-blocking findings left open, for the CI line")
    wri.add_argument("--plugin-dir", default=PLUGIN_DIR, help="the plugin folder the Tool line reads")
    wri.add_argument("--repo", default=".", help="the production repo whose gate refusals the Gate line counts")
    wri.add_argument("--session-result", action="append", help="an item session's JSON result: its spend, when the "
                     "Agent results carried none; repeat")
    wri.add_argument("--ci-state", choices=("passed", "failed", "not-run", "unknown"), help="how CI ended, from "
                     "ship's CI watch or preflight check 5; `passed` only when a CI run passed; with none, a line that "
                     "claims a pass becomes `unknown`")
    wri.add_argument("--ci-detail", help="a few words for the CI line, such as the run, or why CI did not run")
    stopped = wri.add_mutually_exclusive_group()
    stopped.add_argument("--failed", metavar="WHY", help="the run failed: write the summary all the same, with why")
    stopped.add_argument("--parked", metavar="WHY", help="the run is parked: write the summary all the same")
    wri.set_defaults(run=write)
    bud = commands.add_parser("budget", help="compare the run so far with its budget; exit 1 when a limit is reached")
    bud.add_argument("spec_dir", help="the spec folder in the specs repo")
    bud.add_argument("--runs", type=whole, help="agent runs allowed; may only lower the settings file's limit")
    bud.add_argument("--tokens", type=whole, help="tokens allowed; may only lower the settings file's limit")
    bud.add_argument("--settings",
                     help="the settings file (default: beside the spec folder; a single split's: the project's)")
    bud.set_defaults(run=budget)
    fnd = commands.add_parser("findings", help="check a saved findings file against the agent's own count line")
    fnd.add_argument("file", help="the findings file saved from an agent's reply")
    fnd.set_defaults(run=findings)
    bgn = commands.add_parser("begin", help="check the budget, then record an agent's start; exit 1 if reached")
    end_ = commands.add_parser("end", help="record an agent's return; with --findings-file check its count first")
    sav = commands.add_parser("save-findings", help="save a findings reply read from stdin to the file begin named")
    for command in (bgn, end_):
        command.add_argument("spec_dir", help="the spec folder in the specs repo")
        command.add_argument("--stage", choices=STAGES, required=True)
        command.add_argument("--agent", required=True, help="agent name, for example reviewer-agent")
        command.add_argument("--task", help="task ID, for example T01")
        command.add_argument("--model", help="the model the agent was started with, or 'inherit'")
        command.add_argument("--head", type=commit_id, help="the commit the agent reviewed (close_review.py reads it)")
        command.add_argument("--findings-file", help=(
            "begin: the one findings-*.md under [spec-folder]/.run/handoff/ the agent may save; end: the saved file, "
            "its count is checked and recorded"))
    sav.add_argument("spec_dir", help="the spec folder in the specs repo")
    sav.add_argument("file", help="the exact findings file the orchestrator gave you")
    sav.add_argument("--file", dest="source", metavar="PATH", help=(
        "the reply as a file in [spec-folder]/.run (write it with the file-writing tool); default: stdin"))
    sav.set_defaults(run=save_findings)
    evi = commands.add_parser("save-evidence", help="save a diff evidence listing read from stdin as yagni-evidence.md")
    evi.add_argument("spec_dir", help="the spec folder in the specs repo")
    evi.add_argument("--file", dest="source", metavar="PATH", help=(
        "the listing as a file in [spec-folder]/.run (write it with the file-writing tool); default: stdin"))
    evi.set_defaults(run=save_evidence)
    rpr = commands.add_parser("repair", help="drop a cut last line of the run log; say which")
    rpr.add_argument("spec_dir", help="the spec folder in the specs repo")
    rpr.set_defaults(run=repair)
    bgn.add_argument("--runs", type=whole, help="agent runs allowed; may only lower the settings file's limit")
    bgn.add_argument("--tokens", type=whole, help="tokens allowed; may only lower the settings file's limit")
    bgn.add_argument("--settings",
                     help="the settings file (default: beside the spec folder; a single split's: the project's)")
    bgn.set_defaults(run=begin)
    end_.add_argument("--tokens", type=whole, help="tokens the tool reported for the run; omit if none")
    end_.add_argument("--wrong-report", action="store_true", help="your own check showed its report was wrong")
    end_.add_argument("--amend", action="store_true",
                      help="record no return; mark the latest one of this agent a wrong report (--wrong-report)")
    end_.add_argument("--blocking", type=whole, help="blocking findings, when there is no findings file")
    end_.add_argument("--non-blocking", type=whole, help="non-blocking findings, when there is no findings file")
    end_.set_defaults(run=end)
    fpr = commands.add_parser("fingerprint", help="record a task's failure fingerprint; exit 1 on the same one twice")
    fpr.add_argument("spec_dir", help="the spec folder in the specs repo")
    fpr.add_argument("--task", required=True, help="task ID, for example T01")
    fpr.add_argument("--file", help="the failing check output (default: stdin)")
    fpr.set_defaults(run=fingerprint)

    tri = commands.add_parser("triage", help="check the branch review verdicts on non-blocking lines")
    tri.add_argument("spec_dir", help="the spec folder in the specs repo")
    tri.set_defaults(run=triage)
    snd = commands.add_parser("send-back", help="record blocking findings sent back to their reviewer, at send time")
    snd.add_argument("spec_dir", help="the spec folder in the specs repo")
    snd.add_argument("--task", required=True, help="task ID, for example T01")
    snd.add_argument("--findings", required=True, help="the findings file the findings came from")
    snd.add_argument("--row", type=int, action="append", required=True, help="a blocking row number (1 is the first)")
    snd.set_defaults(run=send_back)
    rck = commands.add_parser("recheck", help="check a reviewer's reply to findings sent back once; record withdrawals")
    rck.add_argument("spec_dir", help="the spec folder in the specs repo")
    rck.add_argument("--task", required=True, help="task ID, for example T01")
    rck.add_argument("--findings", required=True, help="the findings file the sent-back findings came from")
    rck.add_argument("--reply", required=True, help="the findings file the reviewer saved as its reply")
    rck.add_argument("--pack-item", action="append", help="the check-pack item of a withdrawn finding; repeat")
    rck.set_defaults(run=recheck)
    red = commands.add_parser("red-runs", help="print the red runs recorded for the locked tests")
    red.add_argument("spec_dir", help="the spec folder in the specs repo")
    red.set_defaults(run=red_runs)

    prg = commands.add_parser("progress", help="set the facts line and Ruled out: block of .run/progress.md")
    prg.add_argument("spec_dir", help="the spec folder in the specs repo")
    prg.add_argument("--repo", default=".", help="the production repo (default: current directory)")
    prg.add_argument("--stage", choices=STAGES, help="the stage now running; seeds a new file, the agent keeps it")
    prg.add_argument("--task", help="task ID of --ruled-out")
    prg.add_argument("--ruled-out", help="an approach tried and ruled out, with its reason; needs --task")
    prg.add_argument("--fingerprint", help="the failing output's fingerprint for --ruled-out")
    prg.add_argument("--render", action="store_true", help="render the whole file from the log and plan.md; no agent")
    for flag, what in (("state", "State"), ("cycle", "cycle, n of 2"), ("verification", "Verification"),
                       ("pull-request", "pull request"), ("merge-policy", "merge policy"),
                       ("in-progress", "the operation in progress")):
        prg.add_argument("--set-" + flag, help="--render: the " + what + " (else the file's, else unknown)")
    prg.add_argument("--compare", action="store_true", help="compare the file with git; write nothing")
    prg.set_defaults(run=progress)
    args = parser.parse_args(argv)
    place = os.path.abspath(getattr(args, "spec_dir", None) or args.file)
    records_step.before(place)
    try:
        return args.run(args)
    finally:
        records_step.after(place, args.command)


if __name__ == "__main__":
    sys.exit(main())
