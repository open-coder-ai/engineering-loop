"""The end of a lean run, written from its facts: the end block, the pull request's text and the last words."""
import os
import re
import shlex

import interpreter

import lean_end_claims
import lean_end_shown
import lean_end_title
import lean_kinds as kinds
import lean_limits
import lean_told
from lean_end_read import own_paths, points_file
from lean_end_who import builder_lines, commits, joined, notes_file, reader_lines, seen
from lean_end_facts import (HERE, changed_tests, cut, fill, guard_first, guard_lines, ids, kind_lines, lacks_lines,
                            lint_red, lint_unrun, listed, new_red, no_pull_request, old_state, package_lines, passed,
                            safe, sentence, slow_line, timed_out, words)

POINT, NAMES, ROWS = 120, 3, 3  # a point's words, names listed in a row, reader rows spelled out
BROKEN = 10  # broken old tests named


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
    elif old.get("unsure"):
        worst.append(fill("unsure_first"))
    elif old_state(facts) == "not-run":
        seconds = timed_out(facts)
        worst.append(fill("norun_first") if seconds is None else fill("slow_first", s=seconds))
    if unasked := facts.get("unasked"):
        worst.append(fill("unasked_first", n=len(unasked)))
    if lint_red(facts):
        worst.append(fill("lint_first"))
    elif lint_unrun(facts):
        worst.append(fill("lint_norun_first"))
    worst += guard_first(facts)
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
    counted[1:1] = lean_end_shown.left_open(facts)
    parts = [lean_end_shown.one_sentence(worst), "; ".join(counted)]
    return " ".join(f"{part}." for part in parts if part) or fill("no_facts")


def point_lines(facts):
    """Return one line a point, in the person's own words."""
    out = []
    for point in facts.get("points") or []:
        why = safe(point.get("why") or "", 200) or fill("no_test" if point["state"] == "not-shown" else "no_reason")
        out.append(fill("point_" + point["state"], id=point["id"], text=lean_end_shown.named(point["text"]), why=why,
                        tests=listed(point.get("tests") or []), note=lean_end_shown.note(facts, point)))
    return out


def changed_lines(facts):
    """Return the lines right after the first: points a new wish changed, old tests changed to fit, and new files
    left out of the change."""
    rows = changed_tests(facts)
    said = [fill("removed_row" if row.get("how") == "removed" else "same_row" if row.get("same") else "changed_row",
                 test=safe(row.get("test"), 100), point=row.get("point")) for row in rows]
    name = "changed_one" if len(rows) == 1 else "changed_many"
    out = [fill("point_" + row["how"] + "_during", id=row["id"], before=safe(row["before"], POINT))
           for row in facts.get("rewished") or []]
    out += [fill(name, n=len(rows), tests=", ".join(said))] if rows else []
    out += [fill("rewritten", names=listed(again))] if (again := facts.get("rewritten")) else []
    if left := facts.get("left_out"):
        out.append(fill("left_one" if len(left) == 1 else "left_many", names=listed(left)))
    return out


def old_lines(facts):
    """Return what happened to the tests that were there before."""
    old, state = facts.get("old_tests") or {}, old_state(facts)
    why = sentence(old.get("why") or "")
    slow = old.get("slow")
    if old.get("broken"):
        cut_off = slow_line(slow) if slow else fill("old_cut", why=why) if why else ""
        out = [fill("old_broke", names=listed(old["broken"], BROKEN))] + ([cut_off] if cut_off else [])
    elif slow:
        out = [slow_line(slow)]
    elif state == "pass":
        out = [passed(changed_tests(facts), old.get("unrun"))]
    elif old.get("unsure"):
        out = [fill("old_unsure", why=why)]
    else:
        out = [fill("old_fail" if state == "fail" else "old_norun", why=why)]
    if unasked := facts.get("unasked"):
        out.append(fill("old_unasked", names=listed([f"{row['test']} ({row['how']})" for row in unasked])))
    if otherwise := facts.get("otherwise"):
        out.append(fill("old_otherwise", names=listed([row["test"] for row in otherwise])))
    if old.get("red_before"):
        said = "red_in_copy" if old.get("missing") else "red_before"
        out.append(fill(said, names=listed(old["red_before"]), n=old.get("missing")))
    if old.get("unrun"):
        out.append(fill("old_unrun", names=listed([f"`{name}`" for name in old["unrun"]])))
    out += lacks_lines(facts, NAMES)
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
    out += guard_lines(facts, ROWS)
    lint = facts.get("lint") or {}
    if lint.get("state") == "fail" or lint.get("state") == "not-run" and lint.get("why"):
        out.append(fill("lint" if lint["state"] == "fail" else "lint_norun", why=sentence(lint.get("why") or "")))
    if theirs := facts.get("from_before"):
        out += [fill("from_before", name=listed([name])) for name in theirs[:ROWS]]
    if left := facts.get("left_as_is"):
        out.append(fill("unnamed_one" if len(left) == 1 else "unnamed_many", n=len(left), names=listed(left)))
    if modules := facts.get("modules"):
        out.append(fill("modules", names=listed(modules)))
    if unsaid := (facts.get("files") or {}).get("unsaid"):
        out.append(fill("unsaid", names=listed(unsaid)))
    out += package_lines(facts, NAMES)
    if (seconds := timed_out(facts)) is not None:
        out.append(fill("slow", s=seconds))
    return out + kind_lines(facts, NAMES)


def block(facts, choice, reader, whole=""):
    """Return the end block between its two marker lines; the same facts give the same text on every machine. `whole`:
    a file on this computer that holds the reader's rows, for the words to the person."""
    mark = re.sub(r"[^0-9A-Za-z]", "", str(facts.get("tree") or ""))
    also = [*lean_end_shown.assumed(facts), *old_lines(facts), *change_lines(facts), *builder_lines(facts, choice),
            *reader_lines(reader, whole)]
    first = [fill("open", id=mark), headline(facts), *changed_lines(facts), ""]
    return "\n".join([*first, fill("heading"), *point_lines(facts), "", fill("also"), *also, fill("close", id=mark)])


def own_lines(facts):
    """Return the lines the program writes itself from these facts, as printed and without the bold marks."""
    lines = [headline(facts), *changed_lines(facts), *point_lines(facts), *old_lines(facts)]
    lines += [*change_lines(facts), *lean_end_shown.assumed(facts)]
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
    out = [block(facts, seen(ctx.spec, held(ctx, "choice")), held(ctx, "reader")), "", fill("person_merges")]
    if issue := ctx.flags.get("issue"):
        out.append(fill("closes", n=int(issue)))
    return "\n".join(out) + "\n"


def stands(ctx, facts):
    """Return, after the branch's name, what git says of it: not all committed, pushed, not pushed, not known."""
    import lean_end_git
    words = fill("uncommitted") if lean_end_git.uncommitted(ctx, facts) else ""
    if not lean_end_git.origin(ctx):
        return words
    try:
        held = lean_end_git.holds(ctx)
    except lean_end_git.CannotAsk:
        held = None
    return words + fill({True: "pushed", False: "not_pushed", None: "push_unknown"}[held])


def opening(ctx):
    """Return the line that opens the pull request by hand, with the checked result as its text."""
    body_file = os.path.join(ctx.run, "pr-body.md").replace("\\", "/")
    return f"gh pr create --head {ctx.branch} --title '{title(ctx)}' --body-file {shlex.quote(body_file)}"


def refused_lines(ctx, facts, pull):
    """Return the end's lines when a printed line did not go through or gh could not be asked; else []."""
    import lean_end_git
    stopped, why = pull.get("refused"), pull.get("gh")
    number = pull.get("number")
    named = pull.get("url") or f"#{number}"
    here = fill("on_branch", branch=ctx.branch, state=stands(ctx, facts))
    if stopped == "push" and not lean_end_git.pushed(ctx):
        return [here, fill("push_refused", branch=ctx.branch)]
    if why and (number or pull.get("published")):
        return [here, fill("gh_unknown", pr=f" {named}" if number else "", why=why)]
    if why:
        return [here, fill("gh_no_pr", why=why, line=opening(ctx))]
    if stopped == "pull":
        return [here, fill("edit_refused", url=named) if number else fill("create_refused", line=opening(ctx))]
    return []


def accepting(ctx, facts):
    """Return how a person accepts the findings still open: their own command, one a finding."""
    import lean_record
    if not hasattr(lean_record, "open_rows"):
        return ""
    ids_ = [ident for ident, _ in lean_record.open_rows(ctx.spec, facts.get("tree"))]
    script = os.path.join(HERE, "lean_record.py").replace("\\", "/")
    line = interpreter.script_command(script, "accept-row", shlex.quote(ctx.spec.replace("\\", "/")), "--row",
                                      ids_[0], "--reason", '"why"') if ids_ else ""
    others = fill("accept_others", ids=", ".join(ids_[1:])) if ids_[1:] else ""
    return fill("accept", line=line, others=others) if line else ""


def where(ctx, facts, ci):
    """Return where the work lies and what the checks said."""
    import lean_end_git
    if no_pull_request(facts):
        dirty = stands(ctx, facts)
        opened = held(ctx, "pr", {})
        if number := opened.get("number"):
            return [fill("no_pr_open", url=opened.get("url") or f"#{number}", branch=ctx.branch, uncommitted=dirty)]
        return [fill("no_pr_bad", branch=ctx.branch, uncommitted=dirty)]
    limited = lean_limits.where(ctx, facts, title(ctx))
    if limited and (lean_limits.stop(ctx.spec) == "no commit" or lean_end_git.remote(ctx)):
        return [limited]
    if not lean_end_git.remote(ctx):
        return [fill("no_remote", branch=ctx.branch, commits=commits(ctx), state=stands(ctx, facts))]
    if not lean_end_git.origin(ctx):
        return [fill("no_origin", branch=ctx.branch, commits=commits(ctx), state=stands(ctx, facts))]
    pull = held(ctx, "pr") or {}
    if not pull.get("number") and (live := lean_end_git.barred(ctx.spec, facts, held(ctx, "reader"))):
        said = fill("no_pr_reader", rows=joined(live), branch=ctx.branch, state=stands(ctx, facts))
        return [said + accepting(ctx, facts)]
    if lines := refused_lines(ctx, facts, pull):
        return lines
    named = pull.get("url") or (f"#{pull['number']}" if pull.get("number") else "")
    out = [fill("pr", url=named) if named else fill("no_pr", branch=ctx.branch)]
    reported = listed(pull.get("reported") or [])
    ci = "passed_but" if ci == "passed" and reported else ci
    if named and ci == "unread":
        return [*out, fill("checks_unread", why=pull.get("unread"))]
    return out + ([fill("ci_" + ci, names=reported)] if named and "ci_" + str(ci) in words() else [])


def last_words(ctx, ci):
    """Return what the lead says to the person, whole. ci is passed, failed, unknown or not-run."""
    facts = held(ctx, "facts")
    if not facts:
        return fill("no_facts")
    reader = held(ctx, "reader")
    told = block(facts, seen(ctx.spec, held(ctx, "choice")), reader, notes_file(ctx, reader)).splitlines()[1:-1]
    told = [line.replace("**", "").replace("engineering-loop.md", lean_told.settings(ctx)) for line in told]
    open_ = lean_told.unsaid(ctx)
    first = [fill("untold"), *(f"- {cut(line, 600)}" for line in open_), ""] if open_ else []
    return "\n".join([*first, *told, "", *where(ctx, facts, ci)])
