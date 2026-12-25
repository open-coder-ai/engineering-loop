"""The end of a lean run, written from its facts: the end block, the pull request's text and the last words."""
import re

import lean_end_claims
import lean_end_title
import lean_kinds as kinds
import lean_limits
from lean_end_read import own_paths, points_file
from lean_end_who import builder_lines, joined, reader_lines
from lean_end_facts import (changed_tests, cut, fill, guard_errors, ids, kind_lines, lint_red, lint_unrun, new_red,
                            no_pull_request, old_state, safe, timed_out, words)

POINT, NAMES, ROWS = 120, 3, 3  # a point's words, names listed in a row, reader rows spelled out
BROKEN = 10  # broken old tests named


def listed(names, limit=NAMES):
    """Return the first names and how many more there are."""
    held = [safe(name, 100) for name in names[:limit]]
    return ", ".join(held) + (f" and {len(names) - limit} more" if len(names) > limit else "")


def headline(facts):
    """Return the first line: the worst news first, then what is done."""
    points, old = facts.get("points") or [], facts.get("old_tests") or {}
    worst = [fill("secret_first")] if facts.get("secrets") else []
    if changed := facts.get("source_anyway"):
        worst.insert(0, fill("source_anyway", names=listed(changed)))
    if old.get("broken"):
        count = len(old["broken"])
        worst.append(fill("broke_one") if count == 1 else fill("broke_many", n=count))
    elif old_state(facts) == "fail":
        worst.append(fill("fail_first"))
    elif old_state(facts) == "not-run":
        seconds = timed_out(facts)
        worst.append(fill("norun_first") if seconds is None else fill("slow_first", s=seconds))
    if lint_red(facts):
        worst.append(fill("lint_first"))
    elif lint_unrun(facts):
        worst.append(fill("lint_norun_first"))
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
        note = f" ({safe(point['why'], 200)})" if point["state"] == "shown" and point.get("why") else ""
        out.append(fill("point_" + point["state"], id=point["id"], text=safe(point["text"], POINT), why=why,
                        tests=listed(point.get("tests") or []), note=note))
    return out


def changed_lines(facts):
    """Return the lines right after the first: points a new wish changed, old tests changed to fit, and new files
    left out of the change."""
    rows = changed_tests(facts)
    said = [fill("removed_row" if row.get("how") == "removed" else "changed_row", test=safe(row.get("test"), 100),
                 point=row.get("point")) for row in rows]
    name = "changed_one" if len(rows) == 1 else "changed_many"
    out = [fill("point_" + row["how"] + "_during", id=row["id"], before=safe(row["before"], POINT))
           for row in facts.get("rewished") or []]
    out += [fill(name, n=len(rows), tests=", ".join(said))] if rows else []
    out += [fill("rewritten", names=listed(again))] if (again := facts.get("rewritten")) else []
    if left := facts.get("left_out"):
        out.append(fill("left_one" if len(left) == 1 else "left_many", names=listed(left)))
    return out


def passed(rows):
    """Return that the old tests pass, leaving out those the change removed or rewrote."""
    removed = sum(row.get("how") == "removed" for row in rows)
    said = [f"{n} {'was' if n == 1 else 'were'} {how}" for n, how in ((removed, "removed"),
            (len(rows) - removed, "changed")) if n]
    return fill("old_pass_but", what=" and ".join(said)) if rows else fill("old_pass")


def slow_line(slow):
    """Return the one sentence for a suite that did not end within its limit: what is not known, and what did run."""
    kinds_of = (("slow_whole", "whole"), ("slow_old", "old"), ("slow_new", "new"))
    did = [fill(name, names=listed(slow[key])) for name, key in kinds_of if slow.get(key)]
    return fill("slow_suite", s=slow["seconds"], did=" and ".join(did) or words()["slow_none"])


def old_lines(facts):
    """Return what happened to the tests that were there before."""
    old, state = facts.get("old_tests") or {}, old_state(facts)
    why = safe(old.get("why") or "", 200)
    slow = old.get("slow")
    if old.get("broken"):
        cut_off = slow_line(slow) if slow else fill("old_cut", why=why) if why else ""
        out = [fill("old_broke", names=listed(old["broken"], BROKEN))] + ([cut_off] if cut_off else [])
    elif slow:
        out = [slow_line(slow)]
    elif state == "pass":
        out = [passed(changed_tests(facts))]
    else:
        out = [fill("old_fail" if state == "fail" else "old_norun", why=why)]
    if old.get("red_before"):
        said = "red_in_copy" if old.get("missing") else "red_before"
        out.append(fill(said, names=listed(old["red_before"]), n=old.get("missing")))
    if old.get("settings"):
        out.append(fill("settings", names=listed(old["settings"])))
    return out


def change_lines(facts):
    """Return what else the facts hold that the person must know."""
    out = []
    if background := facts.get("background"):
        more = f" and {len(background) - NAMES} more" if len(background) > NAMES else ""
        out.append(fill("background", sentences=", ".join(f'"{safe(one, POINT)}"' for one in background[:NAMES]),
                        more=more))
    for name in ("lifted", "unheld"):
        out += [fill(name, sentence=safe(one, POINT)) for one in (facts.get(name) or [])[:ROWS]]
    if secrets := facts.get("secrets"):
        places = [":".join(str(line).split(":")[:2]) for line in secrets]  # file and line, never the rest
        out.append(fill("secret", names=listed(places)))
    if red := new_red(facts):
        asked = any(kinds.ASKS_TEST.search(point["text"]) for point in facts.get("points") or [])
        out.append(fill("new_red", names=listed(red)) + (fill("found_bug") if asked else ""))
    out += [fill("guard", says=says) for says in guard_errors(facts)[:ROWS]]
    lint = facts.get("lint") or {}
    if lint.get("state") == "fail" or lint.get("state") == "not-run" and lint.get("why"):
        out.append(fill("lint" if lint["state"] == "fail" else "lint_norun", why=safe(lint.get("why") or "", 200)))
    if theirs := facts.get("from_before"):
        out += [fill("from_before", name=listed([name])) for name in theirs[:ROWS]]
    if left := facts.get("left_as_is"):
        out.append(fill("unnamed_one" if len(left) == 1 else "unnamed_many", n=len(left), names=listed(left)))
    if modules := facts.get("modules"):
        out.append(fill("modules", names=listed(modules)))
    if unsaid := (facts.get("files") or {}).get("unsaid"):
        out.append(fill("unsaid", names=listed(unsaid)))
    packages = facts.get("packages") or []
    if new := [name for name in packages if not name.startswith("not checked: ")]:
        out.append(fill("packages", names=listed(new)))
    if unread := [name.removeprefix("not checked: ") for name in packages if name.startswith("not checked: ")]:
        out.append(fill("unchecked", names=listed(unread)))
    if (seconds := timed_out(facts)) is not None:
        out.append(fill("slow", s=seconds))
    return out + kind_lines(facts, NAMES)


def block(facts, choice, reader):
    """Return the end block between its two marker lines; the same facts give the same text on every machine."""
    mark = re.sub(r"[^0-9A-Za-z]", "", str(facts.get("tree") or ""))
    also = [*old_lines(facts), *change_lines(facts), *builder_lines(facts, choice), *reader_lines(reader)]
    first = [fill("open", id=mark), headline(facts), *changed_lines(facts), ""]
    return "\n".join([*first, fill("heading"), *point_lines(facts), "", fill("also"), *also, fill("close", id=mark)])


def own_lines(facts):
    """Return the lines the program writes itself from these facts, as printed and without the bold marks."""
    lines = [headline(facts), *changed_lines(facts), *point_lines(facts), *old_lines(facts)]
    lines += change_lines(facts)
    return [*lines, *(line.replace("**", "") for line in lines)]


def refused(text, facts):
    """Return why a text says more than the facts do, one line each; [] when it does not. English only.

    The program's end block, found once between its markers and headed as these facts head it, is not judged.
    """
    head = re.escape(headline(facts))
    ends = re.compile(rf"(?ms)^<!-- checked result (\w*) -->\r?\n{head}\r?\n.*?^<!-- end of checked result \1 -->")
    if len(ends.findall(text)) == 1:
        text = ends.sub("", text)
    return lean_end_claims.refused(text, facts, own_lines(facts))


def held(ctx, name, default=None):
    """Return a value of the run's record."""
    import lean_record  # here: the record loads the gate's own modules
    return lean_record.get(ctx.spec, name, default)


def title(ctx):
    """Return the title of the commit and of the pull request, with its type when the settings ask for one."""
    points, wishes = held(ctx, "points", {}), held(ctx, "wishes", [])
    wished = []
    if wishes:
        wished = lean_end_title.newest(own_paths(ctx, points.get("request") or ""), points.get("points") or [], wishes)
    return lean_end_title.title(ctx, own_paths(ctx, points_file(ctx)[0]), points.get("background") or [],
                                held(ctx, "facts") or {}, refused, wished)


def body(ctx):
    """Return the pull request's text around the end block."""
    facts = held(ctx, "facts")
    if not facts:
        return fill("no_facts") + "\n"
    assumed = points_file(ctx)[1]
    out = [block(facts, held(ctx, "choice"), held(ctx, "reader")), ""]
    if assumed and assumed.lower().rstrip(".") != "none":
        kept = [safe(own_paths(ctx, line), 300) for line in assumed.splitlines() if line.strip()]
        kept = [line for line in kept if not refused(line, facts)]
        out += [fill("assumed"), *kept, ""] if kept else []
    out.append(fill("person_merges"))
    if issue := ctx.flags.get("issue"):
        out.append(fill("closes", n=int(issue)))
    return "\n".join(out) + "\n"


def where(ctx, facts, ci):
    """Return where the work lies and what the checks said."""
    import lean_end_git
    if no_pull_request(facts):
        dirty = fill("uncommitted") if lean_end_git.uncommitted(ctx, facts) else ""
        opened = held(ctx, "pr", {})
        if number := opened.get("number"):
            return [fill("no_pr_open", url=opened.get("url") or f"#{number}", branch=ctx.branch, uncommitted=dirty)]
        return [fill("no_pr_bad", branch=ctx.branch, uncommitted=dirty)]
    limited = lean_limits.where(ctx, facts, title(ctx))
    if limited and (lean_limits.stop(ctx.spec) == "no commit" or lean_end_git.remote(ctx)):
        return [limited]
    if not lean_end_git.remote(ctx):
        return [fill("no_remote", branch=ctx.branch)]
    pull = held(ctx, "pr") or {}
    if not pull.get("number") and (live := lean_end_git.barred(ctx.spec, facts, held(ctx, "reader"))):
        return [fill("no_pr_reader", rows=joined(live), branch=ctx.branch)]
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
