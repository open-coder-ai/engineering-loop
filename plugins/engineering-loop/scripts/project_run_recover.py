"""What a resume and a person's accept find after a crash: dead runs, zombies, a deleted status.json."""
import os

import project_trust


def zombie(pid):
    """Say whether a process has ended: a zombie or dead (Linux; else False): it is no live session."""
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8") as handle:
            return handle.read().rpartition(")")[2].split()[0] in ("Z", "X", "x")
    except (OSError, IndexError):
        return False


def committed_status(ctx):
    """Return status.json as the specs repo's last commit holds it, or None (no git there, or never committed)."""
    import project_run as run
    if not ctx.get("specs") or ctx.get("folder_mode"):
        return None
    rel = os.path.relpath(ctx["status"], ctx["specs"]).replace(os.sep, "/")
    code, text = run.run_git(ctx["specs"], "show", "HEAD:" + rel)
    return text + "\n" if code == 0 and text.strip() else None


def missing_status_way(ctx):
    """Return how to go on without status.json: accept restores the committed copy, else start again."""
    from project_run_base import WHERE
    if committed_status(ctx):
        return (f"status.json is missing; the specs repo holds its last copy: a person runs project_run.py accept "
                f"{WHERE}, which restores it, then project_step.py resume")
    return "status.json is missing and the specs repo holds no copy: start the project again with start"


def reap_dead_runs(status, alive):
    """Drop the claim of each run whose processes have ended and put its running item back to ready; return the names.

    A killed run leaves its claim and the item `running` in status.json until something touches it: `run` already
    takes such an item over, so the record is brought in line (a live run is never touched).
    """
    reaped = []
    for name, one in list((status.get("runs") or {}).items()):
        one = one if isinstance(one, dict) else {}
        if any(project_trust.same_process(proc.get("pid"), proc.get("start"), alive)
               for proc in (one, one.get("session") or {}) if isinstance(proc, dict)):
            continue
        status["runs"].pop(name)
        reaped.append(name)
    for name in reaped:
        entry = (status.get("items") or {}).get(name)
        if isinstance(entry, dict) and entry.get("state") == "running":
            entry["state"] = "ready"
    for name, entry in (status.get("items") or {}).items():  # a running item with no claim at all: no run holds it
        if entry.get("state") == "running" and name not in (status.get("runs") or {}) and name not in reaped \
                and not (status.get("repair") or {}).get("item") == name:
            entry["state"] = "ready"
            reaped.append(name)
    if reaped:
        print(f"resume: {', '.join(sorted(reaped))}: the run ended without finishing, so the item is ready again")


def running_now(status, alive):
    """Return the items whose run or session process is alive according to status.json's claims."""
    return [name for name, one in ((status or {}).get("runs") or {}).items() if isinstance(one, dict)
            and any(project_trust.same_process(proc.get("pid"), proc.get("start"), alive)
                    for proc in (one, one.get("session") or {}) if isinstance(proc, dict))]


def failure_note(ctx, item, entry):
    """Print where a failed item's last session wrote its own text (stdout only: status.md holds no path)."""
    last = ctx.get("last_session") or {}
    if entry["state"] == "failed" and last.get("item") == item and ctx.get("sessions_dir"):
        stem = os.path.join(ctx["sessions_dir"], f"session-{last['number']:04d}")
        print(f"{item}: the last session's own text is in {stem}.err and {stem}.out (read the end of .err first)")


def mark_streak(status, item, state):
    """Layout 1: keep which items the streak holds, so a retry takes its own back out of the count."""
    if state == "merged":
        for entry in status["items"].values():
            entry.pop("in_streak", None)
    elif item in status["items"]:
        status["items"][item]["in_streak"] = True
