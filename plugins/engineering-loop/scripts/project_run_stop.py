"""Split states, the person's stop request and the park an item stops at."""
import contextlib
import os

import check_backlog
import loop_paths
import project_trust
import project_unpark
from project_run_base import FULL, Refused, Stopped, WHERE, layout2, now, read, spec_dir


def item_words(ctx, item):
    """Return the words that name an item in a person's command: --item W001 in layout 1, --feature name in layout 2."""
    return f"--feature {item}" if layout2(ctx or {}) else f"--item {item}"


def check_orphans(status):
    """Raise Stopped when processes kept starting under the driver after a step ended, past the sweep's limit.

    The note is also kept in status["orphans"], which resume does not clear, so the final record names it.
    """
    unsettled = project_trust.ADOPTED.pop("unsettled", None)
    if unsettled:
        status.setdefault("orphans", []).append({"at": now(), "what": unsettled})
        raise Stopped(unsettled, "a person to find and end the processes the last session or check left running, "
                                 "then remove the entry from \"orphans\" in status.json and run project_run.py accept")


def registered_repair(status, item):
    """Say whether the item is the repair item the driver registered (status["repair"]), not a name that looks so."""
    return (status.get("repair") or {}).get("item") == item


def unpark_accepts(ctx, item, entry):
    """Say whether `unpark` is for this park: a tests-lock park, a spec folder, a full commit, an approved lock."""
    if ctx.pop("lock_park", None) != item:
        return False
    spec = spec_dir(ctx, entry["spec"]) if entry.get("spec") else ""
    if not (os.path.isdir(spec) and FULL.match(str(entry.get("commit") or "").lower())):
        return False
    try:
        project_unpark.approved_lock(spec, item)
    except ValueError:
        return False
    return True


def stop_at_park(ctx, status, item):
    """Raise Stopped when the item just ended parked, whatever `Stop after` says; a failed item goes on (the streak).

    The project branch then stays where the park left it, so after unpark and resume the item's checks see the same
    tip and the later items run after it.
    """
    entry = status["items"][item]
    if entry["state"] != "parked":
        ctx.pop("lock_park", None)
        return
    if entry.get("moved"):  # the project branch moved on: ordinary work, this feature alone waits for its catch-up
        print(f"{item} is parked: the project branch moved on; next: project_step.py run {item_words(ctx, item)} "
              "(a catch-up session merges the branch in)")
        return
    approval = unpark_accepts(ctx, item, entry)
    entry["approval"] = True if approval else None  # kept on the item: the loop clears the stop, this stays
    needs = f"the lead: project_step.py resume, then project_step.py retry {item_words(ctx, item)}"
    if approval:  # its change needs a person's approval: the lead reports it and stops, never resumes around it
        needs = (f"a person to read the reason; once its change is approved, a person runs project_run.py unpark "
                 f"{item_words(ctx, item)} {WHERE}, then project_step.py resume (the lead) or project_run.py resume "
                 "(the driver)")
    print(f"{item} is parked: to run it again from the start, project_step.py resume, then project_step.py "
          f"retry {item_words(ctx, item)}")
    reason = f"{item} is parked: {entry.get('reason') or 'its result.json gives no reason'}"
    if status["streak"] >= ctx["cfg"]["stop_after"]:  # the Stop after run is reached too: the record says both
        reason += f"; {status['streak']} items in a row are failed or parked"
    raise Stopped(reason, needs, person=bool(approval) or status["streak"] >= ctx["cfg"]["stop_after"],
                  item=item if approval else None)


STREAK_WORDS = "the run stopped after"  # the words of the `Stop after` stop, whoever raises it


def streak_stop(ctx, status):
    """Raise Stopped when the failed or parked items in a row reach `Stop after`: name them and the way on.

    The stop is a person's brake: only the person's `project_step.py resume` lifts it (lift_streak).
    """
    if status["streak"] < ctx["cfg"]["stop_after"]:
        return
    raise Stopped(f"{STREAK_WORDS} {status['streak']} failed or parked features ({', '.join(counted(status))})",
                  "a person to read the reasons, then run project_step.py resume --lift-stop to go on", person=True)


def approval_hold(ctx, status, doing):
    """Refuse, in an agent's shell, to go past an approval park that stands (its item parked, its change not yet
    approved by a person's unpark): whatever the path, the driver's resume or a lead's step. A person's own terminal,
    and a lead's `resume --lift-stop` (ctx["lift_stop"], its grant checked), are free."""
    if ctx.get("lift_stop") or not check_backlog.agent_signal():
        return
    held = [name for name, entry in status["items"].items() if entry.get("state") == "parked" and entry.get("approval")]
    if held:
        raise Refused(f"{', '.join(held)} is parked and its change needs a person's approval: a person runs "
                      f"project_run.py unpark for it before {doing}; never go around it")


def person_hold(status):
    """Return the reason of a stop only a person lifts, else None: the `Stop after` brake, or an approval park that
    still stands (its item parked); an approval park whose item was unparked no longer holds."""
    stop = status.get("stopped")
    if not isinstance(stop, dict):
        return None
    item = stop.get("item")
    if item and (status["items"].get(item) or {}).get("state") != "parked":
        return None
    if stop.get("person") or str(stop.get("reason")).startswith(STREAK_WORDS):
        return stop["reason"]
    return None


def counted(status):
    """Return the names of the failed or parked items, in the order status.json lists them."""
    return [name for name, entry in status["items"].items() if entry["state"] in ("failed", "parked")]


def lift_streak(status):
    """Lift the `Stop after` stop (a resume): the items now failed or parked no longer count; return their names.

    Layout 2 appends a `lifted` ending for each (the streak is derived from the endings); layout 1 clears its counter.
    """
    names = counted(status)
    if status.get("ended") is not None:
        for name in names:
            status["ended"].append({"feature": name, "state": "lifted", "ended_at": loop_paths.utc_now(fraction=True)})
        status["ended"].sort(key=project_trust.ended_key)
        status["streak"] = project_trust.derived_streak(status["ended"])
    else:
        status["streak"] = 0
        for entry in status["items"].values():
            entry.pop("in_streak", None)
    return names


def split_state(status):
    """Return open, closed (finish wrote the record for a head) or shipped (its final pull request merged)."""
    return "shipped" if status.get("shipped") else "closed" if status.get("closed") else "open"


def refuse_closed(status, doing):
    """Raise Refused while a layout-2 split is closed or shipped: no run, delivery or new feature moves its branch.

    A record and a pull request describe the head finish wrote them for, so nothing may move it until a person
    reopens the split. A shipped split is over: its final pull request merged.
    """
    state = split_state(status)
    if state == "open":
        return
    head = (status.get("closed") or {}).get("head")
    if state == "shipped":
        raise Refused(f"the split is shipped, so {doing} is refused: its final pull request merged")
    raise Refused(f"the split is closed at {str(head)[:12]}, so {doing} is refused: a person runs `reopen` to start "
                  "work on it again (its final record describes that head)")


def next_repair(status):
    """Return the next repair item's id: R001 in layout 1, repair-1 in layout 2 (a name no feature may take)."""
    if status.get("ended") is not None:
        return f"repair-{sum(1 for name in status['items'] if name.startswith('repair-')) + 1}"
    return f"R{sum(1 for name in status['items'] if name.startswith('R')) + 1:03d}"


def close_split(status, head):
    """Record that finish wrote the final record for this head: the split is closed at it until a person reopens it.

    Closing the same head again keeps the first time, so a finish run twice leaves one mark.
    """
    if (status.get("closed") or {}).get("head") != head:
        status["closed"] = {"head": head, "at": now()}


def reopen_split(ctx, status):
    """Reverse finish: clear the close so runs may start again, and keep the head the record was written for.

    Only a closed split reopens, a shipped one never does. The record stays on disk as the history of that head; it
    describes a head the branch is about to leave, so the final pull request is refused until finish writes a new one.
    """
    if status.get("shipped"):
        raise Refused("the split is shipped: its final pull request merged, and a shipped split is never reopened")
    if not status.get("closed"):
        raise Refused("the split is open: there is no finish to reverse")
    status.setdefault("reopened", []).append({**status["closed"], "reopened_at": now()})
    status.pop("closed")


def ship_split(status):
    """Record that the split's final pull request merged: it takes no feature and no run from now on.

    Only a closed split ships (open to closed to shipped); the person says the pull request merged, the driver asks
    GitHub nothing.
    """
    if status.get("shipped"):
        raise Refused("the split is shipped already")
    if not status.get("closed"):
        raise Refused("the split is open: run finish first, open the final pull request, then ship once it merged")
    status["shipped"] = {"head": status["closed"]["head"], "at": now()}


PERSON = "person"  # in a stop request: a person left it, from their own terminal
PERSON_STOP = "person_stop"  # in status.json: a person stopped the project; no later stop or resume removes it


def stop_requested(ctx, status):
    """Raise the stop a stop request asks for, and remove the request.

    A person's request is recorded as a fact of its own (status[PERSON_STOP]), apart from the latest stop's reason:
    whatever stops or parks the project afterwards, it stays until that person lifts it.
    """
    if not os.path.exists(ctx["stop_file"]):
        return
    person = PERSON in (read(ctx["stop_file"]) or "").split()
    with contextlib.suppress(OSError):
        os.remove(ctx["stop_file"])
    if person:
        status[PERSON_STOP] = {"at": now()}
    raise Stopped("a stop request was left by a person" if person else "a stop request was left",
                  f"the person to run project_run.py resume --lift-stop {WHERE} at the app's "
                  "permission prompt; then resume" if person else "a person to resume")


def refuse_amending(status):
    """Raise Refused while an amendment is open: no item starts and no resume goes on until a person re-pins."""
    if isinstance(status.get("amending"), dict):
        raise Refused("an amendment is open: finish it, approve, then `project_run.py resume --approval <hash>`")


def plugin_files_now():
    """Return {path: sha256} of the plugin's files as they are; raise Refused when one cannot be read."""
    try:
        return project_trust.plugin_hashes()
    except OSError as error:
        raise Refused(f"the plugin's files cannot be read to pin them: {error}")


def named_item(ctx, args):
    """Return the item a person's command names: --feature in layout 2, --item in layout 1; the other one refuses."""
    feature, item = getattr(args, "feature", None), getattr(args, "item", None)
    if layout2(ctx):
        if item or not feature:
            raise Refused("this project is laid out in splits: name the feature with --feature (and the split with "
                          "--split); --item is for layout 1")
        return feature
    if feature or not item:
        raise Refused("this project is not laid out in splits: name the item with --item (--feature is for layout 2)")
    return item
