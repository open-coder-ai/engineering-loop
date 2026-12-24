"""The end of a lean run, written from its facts: the end block, the pull request's text and the last words."""
import json
import os
import re

import lean_end_claims
from lean_end_facts import (HERE, cut, fill, guard_errors, ids, no_pull_request, old_state, safe, scrub, timed_out,
                            words)

POINT, NAMES, ROWS = 120, 3, 3  # a point's words, names listed in a row, reader rows spelled out


def listed(names, limit=NAMES):
    """Return the first names and how many more there are."""
    held = [safe(name, 100) for name in names[:limit]]
    return ", ".join(held) + (f" and {len(names) - limit} more" if len(names) > limit else "")


def headline(facts):
    """Return the first line: the worst news first, then what is done."""
    points, old = facts.get("points") or [], facts.get("old_tests") or {}
    worst = [fill("secret_first")] if facts.get("secrets") else []
    if old.get("broken"):
        worst.append(fill("broke_first", n=len(old["broken"])))
    elif old_state(facts) == "fail":
        worst.append(fill("fail_first"))
    elif old_state(facts) == "not-run":
        seconds = timed_out(facts)
        worst.append(fill("norun_first") if seconds is None else fill("slow_first", s=seconds))
    if (facts.get("lint") or {}).get("state") == "fail":
        worst.append(fill("lint_first"))
    if guard_errors(facts):
        worst.append(fill("guard_first"))
    missed, unshown, total = ids(facts, "not-done"), ids(facts, "not-shown"), len(points)
    done = total - len(missed) - len(unshown)
    if not total:
        counted = []
    elif done == total:
        counted = [fill("one") if total == 1 else fill("all", n=total)]
    elif not done and not missed:
        counted = [fill("none_one") if total == 1 else fill("none", n=total)]
    else:
        counted = [fill("some", done=done, n=total)]
        counted += [fill("not_done", ids=", ".join(missed))] if missed else []
        counted += [fill("not_shown", ids=", ".join(unshown))] if unshown else []
    return " ".join(f"{part}." for part in ["; ".join(worst), "; ".join(counted)] if part) or fill("no_facts")


def point_lines(facts):
    """Return one line a point, in the person's own words."""
    out = []
    for point in facts.get("points") or []:
        why = safe(point.get("why") or "", 200) or fill("no_test" if point["state"] == "not-shown" else "no_reason")
        out.append(fill("point_" + point["state"], id=point["id"], text=safe(point["text"], POINT), why=why,
                        tests=listed(point.get("tests") or [])))
    return out


def old_lines(facts):
    """Return what happened to the tests that were there before."""
    old, state = facts.get("old_tests") or {}, old_state(facts)
    why = safe(old.get("why") or "", 200)
    if old.get("broken"):
        out = [fill("old_broke", names=listed(old["broken"]))]
    elif state == "pass":
        out = [fill("old_pass")]
    else:
        out = [fill("old_fail" if state == "fail" else "old_norun", why=why)]
    if old.get("red_before"):
        out.append(fill("red_before", names=listed(old["red_before"])))
    for row in old.get("changed") or []:
        name, passes = (row, None) if isinstance(row, str) else (
            row.get("file") or row.get("name"), row.get("old_passes"))
        key = {True: "changed_pass", False: "changed_fail"}.get(passes, "changed")
        out.append(fill(key, name=safe(name, 100)))
    return out


def change_lines(facts):
    """Return what else the facts hold that the person must know."""
    out = []
    if secrets := facts.get("secrets"):
        files = list(dict.fromkeys(row["file"] for row in secrets if isinstance(row, dict) and row.get("file")))
        out.append(fill("secret", names=listed(files) if files else fill("secret_somewhere")))
    out += [fill("guard", says=says) for says in guard_errors(facts)[:ROWS]]
    lint = facts.get("lint") or {}
    if lint.get("state") == "fail" or lint.get("state") == "not-run" and lint.get("why"):
        out.append(fill("lint" if lint["state"] == "fail" else "lint_norun", why=safe(lint.get("why") or "", 200)))
    if unsaid := (facts.get("files") or {}).get("unsaid"):
        out.append(fill("unsaid", names=listed(unsaid)))
    if facts.get("packages"):
        out.append(fill("packages", names=listed(facts["packages"])))
    if (seconds := timed_out(facts)) is not None:
        out.append(fill("slow", s=seconds))
    return out


def limits():
    """Return lean.json, or {} when there is none to read."""
    try:
        with open(os.path.join(HERE, "lean.json"), encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


def builder_name(choice, conf):
    """Return who built, without a model's name."""
    models = conf.get("models") or {}
    small, middle = (models.get(tier) or conf.get(f"{tier}_model") for tier in ("small", "middle"))
    model = choice.get("model")
    if model and (small or middle):
        key = "small_model" if model == small else "middle_model" if model == middle else "chosen_model"
    else:
        key = "small_model" if choice.get("small") else "middle_model"
    return fill(key)


def builder_lines(facts, choice):
    """Return who built it, and what says a task called small was not."""
    if not choice:
        return []
    conf = limits()
    out = [fill("built", who=builder_name(choice, conf))]
    if choice.get("small"):
        what = [fill("signal_" + name) for name in facts.get("signals") or [] if "signal_" + name in words()]
        changed, most = len((facts.get("files") or {}).get("changed") or []), conf.get("max_files")
        if most and changed > most:
            what.append(fill("signal_files", n=changed))
        out += [fill("small_wrong", what=" and ".join(what))] if what else []
    return out


def reader_lines(reader):
    """Return whether anybody but the author read the change, and what they found."""
    if reader is None:
        return [fill("unread")]
    if isinstance(reader, str) or isinstance(reader, dict) and reader.get("state") != "read":
        return [fill("not_read")]
    rows = reader if isinstance(reader, list) else reader.get("rows") or []
    live = [row for row in rows if row.get("level") == "BLOCK" and not row.get("accepted")]
    if live:
        said = [safe(f"{row.get('file')}:{row.get('line')} {row.get('says')}", 140) for row in live[:ROWS]]
        said += [f"and {len(live) - ROWS} more"] if len(live) > ROWS else []
        return [fill("read_open", rows="; ".join(said))]
    return [fill("read_notes", n=len(rows)) if rows else fill("read_clean")]


def block(facts, choice, reader):
    """Return the end block between its two marker lines; the same facts give the same text on every machine."""
    mark = re.sub(r"[^0-9A-Za-z]", "", str(facts.get("tree") or ""))
    also = [*old_lines(facts), *change_lines(facts), *builder_lines(facts, choice), *reader_lines(reader)]
    return "\n".join([fill("open", id=mark), headline(facts), "", fill("heading"), *point_lines(facts), "",
                      fill("also"), *also, fill("close", id=mark)])


def own_lines(facts):
    """Return the lines the program writes itself from these facts, as printed and without the bold marks."""
    lines = [headline(facts), *point_lines(facts), *old_lines(facts), *change_lines(facts)]
    return [*lines, *(line.replace("**", "") for line in lines)]


def refused(text, facts):
    """Return why a text says more than the facts do, one line each; [] when it does not. English only."""
    return lean_end_claims.refused(text, facts, own_lines(facts))


def held(ctx, name, default=None):
    """Return a value of the run's record."""
    import lean_record  # here: the record loads the gate's own modules
    return lean_record.get(ctx.spec, name, default)


def points_file(ctx):
    """Return the request and the assumptions of points.md, each '' when there is none."""
    try:
        with open(os.path.join(ctx.run, "points.md"), encoding="utf-8", errors="replace") as handle:
            text = handle.read()
    except OSError:
        return "", ""
    request = re.search(r"(?ms)^Request:\s*(.*?)(?=^P\d+:|\Z)", text)
    assumed = re.search(r"(?ms)^Assumed:\s*(.*)", text)
    return (request[1].strip() if request else ""), (assumed[1].strip() if assumed else "")


def own_paths(ctx, text):
    """Return the text without this run's folders, then without any other path of this computer."""
    for path, name in sorted(((ctx.run, ".run"), (ctx.spec, "[specs]"), (ctx.repo, ".")), key=lambda x: -len(x[0])):
        for spelled in (path, path.replace("\\", "/")):
            text = text.replace(spelled, name) if len(spelled) > 1 else text
    return scrub(text)


def title(ctx):
    """Return the pull request's title: the request's first line, fit for a quoted shell word."""
    request = points_file(ctx)[0].splitlines()
    found = re.sub(r"^Issue #\d+\S*\s*", "", request[0] if request else "")
    found = " ".join(re.sub(r"[^\w .,:/()+-]", " ", own_paths(ctx, found)).split())
    if not found or lean_end_claims.refused(found, held(ctx, "facts") or {}):
        found = ctx.feature
    return cut(found, 68)


def body(ctx):
    """Return the pull request's text around the end block."""
    facts = held(ctx, "facts")
    if not facts:
        return fill("no_facts") + "\n"
    request, assumed = points_file(ctx)
    out = [block(facts, held(ctx, "choice"), held(ctx, "reader")), ""]
    if assumed and assumed.lower().rstrip(".") != "none":
        kept = [safe(own_paths(ctx, line), 300) for line in assumed.splitlines() if line.strip()]
        kept = [line for line in kept if not refused(line, facts)]
        out += [fill("assumed"), *kept, ""] if kept else []
    out.append(fill("person_merges"))
    if issue := re.match(r"Issue #(\d+)", request):
        out.append(fill("closes", n=issue[1]))
    return "\n".join(out) + "\n"


def where(ctx, facts, ci):
    """Return where the work lies and what the checks said."""
    import lean_end_git
    if no_pull_request(facts):
        dirty = fill("uncommitted") if lean_end_git.uncommitted(ctx, facts) else ""
        return [fill("no_pr_bad", branch=ctx.branch, uncommitted=dirty)]
    if not lean_end_git.remote(ctx):
        return [fill("no_remote", branch=ctx.branch)]
    pull = held(ctx, "pr") or {}
    named = pull.get("url") or (f"#{pull['number']}" if pull.get("number") else "")
    out = [fill("pr", url=named) if named else fill("no_pr", branch=ctx.branch)]
    return out + ([fill("ci_" + ci)] if named and "ci_" + str(ci) in words() else [])


def last_words(ctx, ci):
    """Return what the lead says to the person, whole. ci is passed, failed, unknown or not-run."""
    facts = held(ctx, "facts")
    if not facts:
        return fill("no_facts")
    told = block(facts, held(ctx, "choice"), held(ctx, "reader")).splitlines()[1:-1]
    return "\n".join([line.replace("**", "") for line in told] + ["", *where(ctx, facts, ci)])
