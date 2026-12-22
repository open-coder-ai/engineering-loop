"""The quick path's records, kept in the loop's home where the gate refuses every session a write.

`start SPEC --repo R --base B`, run when the run opts in, records that the run is on the quick path, so the gate knows
it before there is any brief. `full SPEC --by NAME` is a person's step (person_step) that leaves the quick path: it
removes the records and sets the critic's review aside; no agent's shell runs it without the person's grant.
`approve SPEC --by NAME` (reached through `check_backlog.py approve`) is a person's step: it records the sha256 of
spec.md and plan.md the person approved, once the critic's review is sealed to that text. In an agent's shell it runs
only on the grant the person gave at the app's permission prompt (person_step). `check SPEC` exits 1 when there is no
approval, or spec.md or plan.md changed after it: build commits are refused then (gate_rules_quick).
`trigger SPEC --repo R --base B [--head H]` records, for the commit H, whether select_checks' diff picks the security
or dependencies area, which is what starts a security review. `check-pr SPEC --head H` exits 1 when that record is
missing, is for another commit or another base than the run's, or says triggered and no finished close review of H
is recorded (an open blocking row, or no review at all). A run is on the quick path when its critic review is sealed
in its .run folder, or a record names it.
"""
import argparse
import json
import os
import sys
import time

import check_backlog_scope
import check_coverage_quick as critic
import close_witness
import gate_records
import loop_paths
import person_step
import select_checks
from collect_run_summary_log import load, log_path
from gate_base import CannotCheck, git, secret_paths
from loop_md import console_replace, read_text, stop, untracked, write_atomic
from loop_paths_records import sandbox_held

STARTED, APPROVED, TRIGGER = "quick_started", "quick_approved", "quick_trigger"  # keys of close_witness.path()
AT_OPEN = "untracked-at-open"  # in .run: the untracked files the repository held when the run started
LEFT = "critic-review.left.json"  # where `full` sets the critic's review aside


def is_brief(path):
    """Say whether a folder is a quick brief (spec, plan, critic review; a feature.md one: single split and started)."""
    return all(os.path.isfile(os.path.join(path, name)) for name in ("spec.md", "plan.md", ".run/critic-review.json")) \
        and not any(os.path.exists(os.path.join(path, name)) for name in ("split.md", "brief.md")) \
        and (not os.path.exists(os.path.join(path, "feature.md")) or single(path) and bool(entry(path, STARTED)))


def single(path):
    """Say whether a feature folder's split says `kind: single`: a project split's feature has its own approval."""
    return os.path.isfile(split := os.path.join(path, os.pardir, "split.md")) and "kind: single\n" in read_text(split)


def entry(spec_dir, key):
    """Return what the record holds for a spec folder under a key, or None; stop when the record is unreadable."""
    try:
        found = close_witness.held().get(key, {}).get(os.path.realpath(spec_dir))
        if found or key != STARTED or not loop_paths.SANDBOX_LINKS:  # only STARTED: it can only add rules
            return found
        return sandbox_held(loop_paths.home(), gate_records.ACCEPT_RECORD, key, spec_dir)
    except (ValueError, TypeError, AttributeError) as error:
        stop(f"cannot read the quick path's record in the loop's home ({error}); a person fixes or removes it")


def is_quick(spec_dir):
    """Say whether a run is on the quick path: a sealed critic review in .run, or one of the records."""
    return os.path.exists(critic.review_path(spec_dir)) or any(
        entry(spec_dir, key) for key in (STARTED, APPROVED, TRIGGER))


def save(spec_dir, key, record):
    """Write one spec folder's record under a key; every other key is written back as it was read."""
    with loop_paths.exclusive(loop_paths.home(), "the accept record"):
        held = close_witness.held()
        held.setdefault(key, {})[os.path.realpath(spec_dir)] = record
        person_step.write_file(close_witness.path(), held, gate_records.ACCEPT_RECORD)


def start(spec_dir, repo, base):
    """Record that the run of this spec folder is on the quick path; a run started before keeps its first record."""
    if not os.path.isdir(spec_dir):
        stop(f"{spec_dir} is not a folder; reserve the feature before the quick path starts")
    held = entry(spec_dir, STARTED)
    if held:
        return held["base"]
    base = git(repo, "rev-parse", "--verify", base + "^{commit}").strip().lower()
    os.makedirs(os.path.join(spec_dir, ".run"), exist_ok=True)  # names only: what was there before the run
    there = [name for name in untracked(repo) if not secret_paths([name])]
    write_atomic(os.path.join(spec_dir, ".run", AT_OPEN), "\0".join(there))
    save(spec_dir, STARTED, {"base": base, "at": time.time()})
    return base


def forget(spec_dir):
    """Remove the spec folder's quick records and set the critic's review aside."""
    with loop_paths.exclusive(loop_paths.home(), "the accept record"):
        held = close_witness.held()
        for key in (STARTED, APPROVED, TRIGGER):
            held.get(key, {}).pop(os.path.realpath(spec_dir), None)
        person_step.write_file(close_witness.path(), held, gate_records.ACCEPT_RECORD)
    review = critic.review_path(spec_dir)
    if os.path.exists(review):
        os.replace(review, os.path.join(os.path.dirname(review), LEFT))


def leave(path, who, words):
    """Take the run off the quick path on the person's word; return the exit code."""
    signal = check_backlog_scope.agent_signal()
    if signal:
        why = person_step.use_grant("quick_record.py", words)
        if why:
            print(f"REFUSED: {person_step.refusal('full', signal, why)}. Leaving the quick path is yours to decide.")
            return 1
    if not who.strip():
        print("REFUSED: --by needs the name of the person deciding")
        return 1
    if not is_quick(path):
        print("REFUSED: this run is not on the quick path")
        return 1
    forget(path)
    print(f"full path: {path} is no longer on the quick path, decided by {who.strip()}; take the full path from plan")
    return 0


def approval_findings(spec_dir):
    """Return why a build commit is refused on the quick path: no approval of this spec and plan, or an edit after."""
    record = entry(spec_dir, APPROVED)
    if not isinstance(record, dict):
        return ["quick path: the person has not approved this brief (quick_record.py approve, at the permission "
                "prompt); nothing is built before it"]
    now = critic.hashes(spec_dir)
    changed = [name for name in ("spec", "plan") if record.get(f"{name}_sha256") != now[f"{name}_sha256"]]
    return [f"quick path: {' and '.join(f'{name}.md' for name in changed)} changed after the person approved the "
            "brief; the critic and the person look again (seal, then approve)"] * bool(changed)


def approve(path, who, words=None, names=None):
    """Record the person's approval of this brief; return the exit code (agent shells need the prompt's grant)."""
    signal = check_backlog_scope.agent_signal()
    if signal:
        why = person_step.use_grant("check_backlog.py", words or ["approve", path, "--by", who])
        if why:
            print(f"REFUSED: {person_step.refusal('approve', signal, why)}. The brief is yours to approve.")
            return 1
    if names is not None:
        print("REFUSED: --features goes with a split, and a quick brief is not one")
        return 1
    if not who.strip():
        print("REFUSED: --by needs the name of the person approving")
        return 1
    held = critic.critic_findings(path, read_text(os.path.join(path, "plan.md")))
    if held:
        print("REFUSED: the critic's review does not clear this brief: " + "; ".join(held))
        return 1
    save(path, APPROVED, {**critic.hashes(path), "by": who.strip(), "at": time.time()})
    print(f"approved: the quick brief in {path} (spec.md and plan.md as they are now) by {who.strip()}")
    return 0


def triggered(repo, base, head):
    """Return the areas of the diff base..head that start a security review (select_checks' own list), sorted."""
    select_checks.ROOTS.append(os.path.realpath(repo))
    areas = select_checks.load_areas(select_checks.AREAS_FILE, select_checks.project_checks(repo, None))
    sensitive = select_checks.sensitive_paths(repo, None)
    found = select_checks.areas_of_diff(areas, repo, base, head, sensitive)
    return sorted(set(found) & set(select_checks.OWN_SESSION))


def record_trigger(spec_dir, repo, base, head):
    """Record whether the diff base..head triggers a security review, for the full commit id of head; return it."""
    head, base = (git(repo, "rev-parse", "--verify", ref + "^{commit}").strip().lower() for ref in (head, base))
    areas = triggered(repo, base, head)
    save(spec_dir, TRIGGER, {"head": head, "base": base, "triggered": bool(areas), "areas": areas, "at": time.time()})
    return bool(areas), areas, head


def reviewed(spec_dir, head):
    """Return the heads (full or shortened) a close security review is recorded for that name this commit."""
    if not os.path.exists(log_path(spec_dir)) or not os.path.getsize(log_path(spec_dir)):
        return []
    return sorted({event.get("head") for event in load(spec_dir) if event["kind"] == "agent" and event.get("read")
                   and event.get("agent") == close_witness.AGENT and event.get("task") == close_witness.TASK
                   and len(event.get("head") or "") >= 7 and head.startswith(event["head"])})


def trigger_findings(spec_dir, head, base=None):
    """Return why a standalone quick run's pull request is refused: no record for this head and base, or triggered
    and not reviewed to the end. head is the full commit id; base, when known, the commit the run left its base at."""
    record = entry(spec_dir, TRIGGER)
    if not isinstance(record, dict) or not isinstance(record.get("triggered"), bool):
        return ["quick path: no security trigger record (quick_record.py trigger) for this run; run it on the final "
                "commit"]
    if record.get("head") != head:
        return [f"quick path: the security trigger record is for {str(record.get('head'))[:12]}, not for head "
                f"{head[:12]}; record it again on the final commit"]
    if base and record.get("base") != base:
        return [f"quick path: the security trigger record was made against {str(record.get('base'))[:12]}, not the "
                f"run's base {base[:12]}; record it again"]
    if not record["triggered"]:
        return []
    import close_review  # here, not at the top: close_review imports check_backlog, which imports this module
    try:
        if not reviewed(spec_dir, head):
            return [f"quick path: the trigger record says a security review is needed ({', '.join(record['areas'])})"
                    f" but no close security review is recorded for head {head[:12]}; run it (ship step 5)"]
        return close_review.pr_findings(spec_dir, head)
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise CannotCheck("the close security review could not be read (run log, findings or accept record)") from error


def main(argv=None):
    """Run start, full, check, check-pr or trigger; exit 0 when it holds or is recorded, 1 when refused."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    starting = commands.add_parser("start", help="record that this run is on the quick path, before anything else")
    starting.add_argument("spec_dir")
    starting.add_argument("--repo", default=".")
    starting.add_argument("--base", default="HEAD", help="the commit the run left the default branch at")
    leaving = commands.add_parser("full", help="a person's step: leave the quick path for the full one")
    leaving.add_argument("spec_dir")
    leaving.add_argument("--by", required=True, help="the name of the person deciding")
    commands.add_parser("check", help="the approval holds for the current spec.md and plan.md").add_argument("spec_dir")
    pull = commands.add_parser("check-pr", help="the trigger record is for this head, and a review is done if needed")
    pull.add_argument("spec_dir")
    pull.add_argument("--head", required=True, help="the commit the pull request is for")
    pull.add_argument("--repo", default=".")
    trigger = commands.add_parser("trigger", help="record whether the diff base..head triggers a security review")
    trigger.add_argument("spec_dir")
    trigger.add_argument("--repo", default=".")
    trigger.add_argument("--base", required=True, help="the commit the run left the default branch at")
    trigger.add_argument("--head", default="HEAD")
    args = parser.parse_args(argv)
    if args.command == "start":
        print(f"quick path: started at base {start(args.spec_dir, args.repo, args.base)[:12]}; the gate now holds "
              "this run to the quick path's rules")
        return 0
    if args.command == "full":
        return leave(args.spec_dir, args.by, list(sys.argv[1:] if argv is None else argv))
    if args.command == "trigger":
        found, areas, head = record_trigger(args.spec_dir, args.repo, args.base, args.head)
        print(f"trigger: {head[:12]} " + (f"TRIGGERED ({', '.join(areas)}): a close security review is required"
                                         if found else "not triggered"))
        return 0
    if args.command == "check-pr":
        head = git(args.repo, "rev-parse", "--verify", args.head + "^{commit}").strip().lower()
        findings = trigger_findings(args.spec_dir, head)
    else:
        findings = approval_findings(args.spec_dir)
    for finding in findings:
        print(f"REFUSED: {finding}")
    print(f"quick_record {args.command}: " + ("refused" if findings else "pass"))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
