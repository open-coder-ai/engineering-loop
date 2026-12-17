"""dry_run.py repeat: K x variants agent-led dry runs of one case, one at a time, with measured spend, a total cap."""
import argparse
import contextlib
import io
import json
import os
import shlex
import tempfile

import dry_run_agent
import loop_paths
import model_choice
import project_run

VARIANTS = "variants.json"
REPORT = "repeat-report.json"
UNMEASURED = "unmeasured"
KEEPS = ("__FOLDER__", "__PRODUCTION__", "__SPLITS__", "__STEP__ start --split", "__STEP__ run --feature",
         "__STEP__ tip", "__STEP__ finish", "__STEP__ resume")
MODEL_ARGS = ("model_agents", *(f"model_{group}" for group in model_choice.ALL))
SESSION = "00000000-0000-0000-0000-000000000000"  # what a dry print shows where a real run draws a fresh session id


def add_parser(commands, dry):
    """Add the repeat command to dry_run.py's subparsers; `dry` is the dry_run module that owns them."""
    rep = commands.add_parser("repeat", help="run an agent-led project case K times per wording, with a total cap")
    rep.add_argument("--case", default="project-three-items", help="the case (default: project-three-items)")
    rep.add_argument("--runs", type=int, default=1, help="K: runs of each variant (default: 1)")
    rep.add_argument("--variants", help="comma-separated names from the case's variants.json (default: all)")
    rep.add_argument("--model", help="the lead session's model, passed to each lead (as lead --model)")
    rep.add_argument("--usd", type=dry.positive, default=dry_run_agent.USD, help="each lead session's own budget cap "
                     f"(default: {dry_run_agent.USD:g})")
    rep.add_argument("--hours", type=dry.positive, default=dry_run_agent.HOURS, help="each lead session's time limit "
                     f"(default: {dry_run_agent.HOURS:g})")
    rep.add_argument("--total-usd", type=dry.positive, help="the cap on all runs together: a run is not started when "
                     "the spend so far plus its --usd would cross it (required unless --dry)")
    rep.add_argument("--dir", help="the folder for the sandboxes and the JSON report (default: a new temp folder)")
    rep.add_argument("--permissions", choices=project_run.PERMISSIONS, help="the mode of the item sessions "
                     "(default: the case's own)")
    rep.add_argument("--agent-command", help="the lead session's command instead of claude -p, as lead --agent-command")
    model_choice.add_flags(rep)  # the person's answers: each lead is told them, to pass to project_step.py start
    rep.add_argument("--dry", action="store_true", help="print every run's command and caps, and start nothing")
    rep.set_defaults(run=lambda args: repeat(args, dry))


def load_variants(dry, name):
    """Return {variant name: request template} from the case's variants.json, or stop; 2 or 3 of them, each keeping the
    four placeholders and the step commands, so every variant leads the same split, features and order."""
    path = os.path.join(dry.CASES, name, VARIANTS)
    try:
        with open(path, encoding="utf-8") as handle:
            found = json.load(handle).get("variants")
    except (OSError, ValueError, AttributeError) as error:
        raise dry.Stop(f"{name} has no usable {VARIANTS}, so it has no variants to repeat: {error}") from error
    if not isinstance(found, dict) or not 2 <= len(found) <= 3:
        raise dry.Stop(f"{VARIANTS} of {name} must hold 2 or 3 variants")
    for key, text in found.items():
        lacks = [part for part in KEEPS if not isinstance(text, str) or part not in text]
        if lacks:
            raise dry.Stop(f"variant {key} of {name} must keep: {', '.join(lacks)}")
    return found


def schedule(names, runs):
    """Return the runs in order, one at a time: the repeat number outside, the variants inside."""
    return [(number, name, repeat) for number, (repeat, name) in enumerate(
        ((repeat, name) for repeat in range(1, runs + 1) for name in names), 1)]


def planned_command(dry, case, sandbox, args, request=None):
    """Return (the lead's command line as run would build it for this sandbox, its mode) without starting anything.

    Built from the case's own files, so no sandbox is needed; the lead's settings file is written to a temp folder
    and shown at the sandbox's own path. The session id is the one fixed placeholder."""
    inner = os.path.join(dry.CASES, case["name"], case["project_folder"])
    splits = sorted(name for name in os.listdir(inner) if loop_paths.split_kind(os.path.join(inner, name)) == "project")
    with open(os.path.join(inner, splits[0], "preflight.md"), encoding="utf-8") as handle:
        text = handle.read()
    mode = args.permissions or project_run.read_preflight(text)["permissions"]
    folder, specs = os.path.join(sandbox, "specs", case["name"]), os.path.join(sandbox, "specs")
    request = None if request is None else request + model_choice.lead_note(model_choice.from_args(args))
    prompt = dry_run_agent.lead_prompt(folder, os.path.join(sandbox, "production"), splits, request,
                                       dry_run_agent.features_sentence(inner, splits))
    with tempfile.TemporaryDirectory() as scratch:
        where = {"session_id": SESSION, "specs": specs, "settings": os.path.join(scratch, "settings.json")}
        argv, word = dry_run_agent.lead_argv(prompt, mode, text, where, args.agent_command, args.usd, args.model)
        shown = [part.replace(where["settings"], os.path.join(sandbox, dry_run_agent.FOLDER, "settings.json"))
                 for part in argv]
    return shown, mode, word


def print_dry(dry, case, args, order, folder, words):
    """repeat --dry: print each run's commands and caps and the sum of the caps; start nothing and write nothing."""
    tool = "dry_run.py"
    print(f"dry run of repeat: nothing is started (no claude -p, no sandbox, no record, no cost); folder {folder}")
    for number, name, again in order:
        sandbox = os.path.join(folder, f"run-{number:02d}-{name}")
        argv, mode, word = planned_command(dry, case, sandbox, args, words[name])
        extra = (["--permissions", args.permissions] if args.permissions else [])
        print(f"run {number} of {len(order)}: variant {name}, repeat {again} of {args.runs}")
        print(f"  start: {tool} start --dir {shlex.quote(sandbox)} --case {case['name']} --layout 2 --lead agent"
              + "".join(f" {part}" for part in extra) + "")
        print(f"  lead: {tool} lead {shlex.quote(sandbox)} --usd {args.usd:g} --hours {args.hours:g}"
              + (f" --model {args.model}" if args.model else ""))
        print(f"  lead session command: {shlex.join(argv)}")
        print(f"  caps: budget {args.usd:g} usd, time limit {args.hours:g} hour(s), permission mode {mode} "
              f"({word or 'set by the command itself'})")
        print(f"  report: the checks of dry_run.py report {shlex.quote(sandbox)} --lead agent, read in code")
    total = sum(args.usd for _ in order)
    print(f"sum of the caps: {len(order)} run(s) x {args.usd:g} usd = {total:g} usd (item sessions keep the "
          "preflight's caps and are not in this sum)")
    if args.total_usd:
        fits = min(len(order), int(args.total_usd // args.usd))
        print(f"total cap {args.total_usd:g} usd: {fits} of {len(order)} run(s) can start under it "
              f"({'all fit' if fits == len(order) else 'the rest would be refused'})")
    return 0


def item_costs(sandbox):
    """Return each item session's own total_cost_usd (None for a session whose output has none), over every split."""
    found = []
    for split in sorted(loop_paths.split_dirs(loop_paths.resolve(os.path.join(sandbox, "production")))):
        ask = argparse.Namespace(repo=os.path.join(sandbox, "production"), specs=None, agent="claude", gh="gh",
                                 agent_command=None, backlog_check=None, preflight=None, gate_check=None, split=split)
        try:
            folder = project_run.context(ask)["sessions_dir"]
            names = sorted(one for one in os.listdir(folder) if one.startswith("session-") and one.endswith(".out"))
        except (project_run.Refused, OSError):
            continue
        found += [project_run.cost_of(project_run.output_of(os.path.join(folder, one))) for one in names]
    return found


def run_cost(sandbox):
    """Return the spend of one run from its sessions' own figures: usd is None ("unmeasured") unless every session
    found has one and at least one session ran; measured_usd is the sum of the figures that exist."""
    try:
        lead, items = dry_run_agent.lead_costs(sandbox), item_costs(sandbox)
    except (loop_paths.NotSet, project_run.Refused, OSError, ValueError):
        lead, items = dry_run_agent.lead_costs(sandbox), []
    figures = lead + items
    missing = sum(1 for one in figures if one is None)
    seen = round(sum(one for one in figures if one is not None), 6)
    return {"usd": seen if figures and not missing else None, "measured_usd": seen, "lead_sessions": len(lead),
            "item_sessions": len(items), "sessions_without_a_figure": missing}


def shown(usd):
    """Return a spend as the report prints it: the number, or unmeasured."""
    return UNMEASURED if usd is None else f"{usd:.4f} usd"


def start_and_lead(dry, case, args, sandbox, request):
    """Run start and then the lead, with the variant's request, in one fresh sandbox; return the lead's exit status."""
    quiet, answers = io.StringIO(), {name: getattr(args, name, None) for name in MODEL_ARGS}
    with contextlib.redirect_stdout(quiet):
        dry.start(argparse.Namespace(dir=sandbox, case=case["name"], permissions=args.permissions, layout=2,
                                     lead="agent", **answers))
        return dry.lead(argparse.Namespace(dir=sandbox, agent_command=args.agent_command, hours=args.hours,
                                           usd=args.usd, model=args.model, dry=False, request=request, **answers))


def tally(report):
    """Fill the report's per-check counts: for each check, how many runs passed it in all and for each variant."""
    labels = list(dict.fromkeys(label for one in report["runs"] for label in one.get("checks", {})))
    started = {name: sum(1 for one in report["runs"] if one["variant"] == name) for name in report["variants"]}
    report["per_check"] = {label: {
        "passed": sum(1 for one in report["runs"] if one.get("checks", {}).get(label)), "of": len(report["runs"]),
        "by_variant": {name: {"passed": sum(1 for one in report["runs"] if one["variant"] == name
                              and one.get("checks", {}).get(label)), "of": count}
                       for name, count in started.items()}} for label in labels}
    spent = [one["cost"]["usd"] for one in report["runs"]]
    report["spent_usd"] = round(sum(one for one in spent if one is not None), 6) if any(
        one is not None for one in spent) else None
    report["runs_unmeasured"] = sum(1 for one in spent if one is None)


def save(report, folder):
    """Write the report as JSON beside the sandboxes."""
    with open(os.path.join(folder, REPORT), "w", encoding="utf-8", newline="\n") as handle:
        json.dump(report, handle, indent=1)
        handle.write("\n")


def charged(report, args):
    """Return the spend the total cap counts so far: a run's measured figure; for a run with any session lacking one,
    its measured sum plus that run's own cap (the known spend, and a cap for the unknown)."""
    return sum(one["cost"]["usd"] if one["cost"]["usd"] is not None else one["cost"]["measured_usd"] + args.usd
               for one in report["runs"])


def print_report(report, folder):
    """Print the per-check counts, the spend of each run and in all, and where the JSON is."""
    names = report["variants"]
    print(f"repeat report: {report['case']}, {report['runs_each']} run(s) of each of {len(names)} variant(s), model "
          f"{report['model'] or 'not set'}; {len(report['runs'])} of {report['planned']} run(s) started")
    print("per check, runs that passed it of runs started: in all, then per variant (" + ", ".join(names) + ")")
    for label, row in report["per_check"].items():
        cells = "  ".join(f"{row['by_variant'][name]['passed']} of {row['by_variant'][name]['of']}" for name in names)
        print(f"  {row['passed']} of {row['of']}  |  {cells}  |  {label}")
    for one in report["runs"]:
        cost = one["cost"]
        extra = f" ({cost['sessions_without_a_figure']} session(s) with no figure)" if cost[
            "sessions_without_a_figure"] else ""
        print(f"run {one['n']} {one['variant']}: {shown(cost['usd'])}{extra}; lead exit {one.get('lead_exit')}; "
              f"checks passed {one.get('passed', 'none')}" + (f"; error: {one['error']}" if one.get("error") else ""))
    note = f"; {report['runs_unmeasured']} run(s) unmeasured" if report["runs_unmeasured"] else ""
    print(f"spend in all: {shown(report['spent_usd'])} measured{note}; total cap {report['total_usd']:g} usd")
    if report["stopped_for_cap"]:
        print(f"stopped: run {report['stopped_for_cap']} would have crossed the total cap; "
              "it and every run after it were not started")
    if report["crashed"]:
        print(f"stopped: run {report['crashed']} crashed; no further run was started")
    print("each run's sandbox is kept: remove each with dry_run.py clean <its folder>, e.g. "
          + (f"dry_run.py clean {shlex.quote(report['runs'][0]['sandbox'])}" if report["runs"] else "none were made"))
    print(f"report: {os.path.join(folder, REPORT)}")


def repeat(args, dry):
    """Run the repeat: K x variants runs, one at a time, each in a fresh sandbox; exit 0 when every run was made."""
    case = dry.layered(dry.load_case(args.case), dry.case_layout(dry.load_case(args.case), 2))
    if case.get("kind") != "project":
        raise dry.Stop(f"{case['name']} is not a project case")
    words = load_variants(dry, case["name"])
    names = list(dict.fromkeys(args.variants.split(","))) if args.variants else list(words)
    unknown = [name for name in names if name not in words]
    if unknown or args.runs < 1:
        raise dry.Stop(f"no variant named {', '.join(unknown)}; the case has: {', '.join(words)}" if unknown
                       else "--runs must be 1 or more")
    if not args.dry and args.total_usd is None:
        raise dry.Stop("--total-usd is required unless --dry: the cap on all runs together")
    if not args.dry:
        try:
            model_choice.require(model_choice.from_args(args), "this repeat")  # the lead's first step would refuse
        except project_run.Refused as error:
            raise dry.Stop(str(error)) from error
    order = schedule(names, args.runs)
    folder = os.path.realpath(args.dir) if args.dir else "<a new temp folder>"
    try:
        for number, name, _ in order:  # every command is built first, so a refusal (a model name) comes before a run
            planned_command(dry, case, os.path.join(folder, f"run-{number:02d}-{name}"), args, words[name])
    except (project_run.Refused, OSError, ValueError) as error:
        raise dry.Stop(f"the lead session could not be planned: {error}") from error
    if args.dry:
        return print_dry(dry, case, args, order, folder, words)
    if args.dir:
        if os.path.exists(folder) and os.listdir(folder):
            raise dry.Stop(f"{folder} is not empty; name a new folder")
        os.makedirs(folder, exist_ok=True)
    else:
        folder = os.path.realpath(tempfile.mkdtemp(prefix="engineering-loop-dry-run-repeat-"))
    report = {"case": case["name"], "runs_each": args.runs, "variants": names, "model": args.model,
              "usd_per_run_cap": args.usd, "total_usd": args.total_usd, "planned": len(order), "runs": [],
              "stopped_for_cap": None, "crashed": None}
    for number, name, again in order:
        if round(charged(report, args) + args.usd, 6) > args.total_usd:
            report["stopped_for_cap"] = number
            break
        sandbox = os.path.join(folder, f"run-{number:02d}-{name}")
        entry = {"n": number, "variant": name, "repeat": again, "sandbox": sandbox}
        report["runs"].append(entry)
        try:
            entry["lead_exit"] = start_and_lead(dry, case, args, sandbox, words[name])
            results = dry.in_home(sandbox, dry.checks, sandbox, "agent")
            entry["checks"] = {what: bool(passed) for what, passed, _ in results}
            entry["passed"] = f"{sum(entry['checks'].values())} of {len(results)}"
        except (dry.Stop, OSError, project_run.Refused, loop_paths.NotSet) as error:
            entry["error"] = str(error)
        except Exception as error:  # fail closed on spend: record it, save, and start no further run
            entry["error"], report["crashed"] = f"{type(error).__name__}: {error}", number
        keep_unless_passed(dry, sandbox, entry)
        try:
            entry["cost"] = dry.in_home(sandbox, run_cost, sandbox) if os.path.isdir(sandbox) else run_cost_none()
        except Exception:  # a cost that cannot be read is unmeasured, and the run is charged its cap
            entry["cost"] = run_cost_none()
        tally(report)
        save(report, folder)
        if report["crashed"]:
            break
    tally(report)
    save(report, folder)
    print_report(report, folder)
    return 1 if report["stopped_for_cap"] or any(one.get("error") for one in report["runs"]) else 0


def keep_unless_passed(dry, sandbox, entry):
    """Record the run's result in the person's record as report does, so a plain clean keeps a run that did not pass."""
    passed = bool(entry.get("checks")) and all(entry["checks"].values()) and not entry.get("error")
    if not os.path.isdir(sandbox):
        return
    try:
        dry.in_home(sandbox, dry.note_report, sandbox, not passed)
    except (dry.Stop, OSError, ValueError) as error:
        entry.setdefault("error", f"the result could not be recorded: {error}")


def run_cost_none():
    """Return the spend of a run whose sandbox was never built: nothing ran, so nothing is measured."""
    return {"usd": None, "measured_usd": 0, "lead_sessions": 0, "item_sessions": 0, "sessions_without_a_figure": 0}
