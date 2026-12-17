"""dry_run.py repeat's report: the per-check counts, the charged spend, the saved JSON and the printed summary."""
import json
import os
import shlex

REPORT = "repeat-report.json"
UNMEASURED = "unmeasured"


def shown(usd):
    """Return a spend as the report prints it: the number, or unmeasured."""
    return UNMEASURED if usd is None else f"{usd:.4f} usd"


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
