"""The quick path's ship stage: ship, ci, done, and status (reached through quick_step.py).

`ship` records the security trigger, asks for the close review when it says so, runs the gate's pull request check and
writes the pull request body; the lead runs the push and `gh pr create` itself, where the gate reads them.
"""
import os
import re
import tempfile

import agent_seal_review
import gate_pr_text
import quick_close
import quick_context as context
import quick_prompt
import quick_record
from gate_base import git
from loop_md import read_text, section, stop, table_rows, write_atomic

CI_ROUNDS = 3
HOSTED = re.compile(r"(?:(?:https?|ssh)://(?:[^/@]*@)?|[\w.-]+@)(?P<host>[\w-]+(?:\.[\w-]+)+)(?::\d+/|[:/])"
                    r"(?P<rest>[^/~?#][^?#]*)")  # a bare host name, or a path from / or ~, is a machine's own folder
SCP_PATH = re.compile(r"[\w.-]+@[\w.-]+:[/~][^\s'\"`|)]*")
ANY_HOME = re.compile(r"(?:/home/|/Users/|\b[A-Za-z]:[\\/]Users[\\/])[^\s/\\:'\"`|)]+")
POLICY = "merge policy: pr-only (only a person merges into the default branch)"


def pushed(ctx):
    """Say whether origin holds HEAD on the run's branch."""
    done = context.process(["git", "-C", ctx.repo, "rev-parse", "-q", "--verify", f"origin/{ctx.branch}"], ctx.repo)
    return done.returncode == 0 and done.stdout.strip() == context.head(ctx.repo)


def close_review(ctx):
    """Ask for the close security review when the trigger record needs one for HEAD; return True when it is done."""
    record = quick_record.entry(ctx.spec, quick_record.TRIGGER)
    if not record["triggered"]:
        return True
    head, reply = record["head"], quick_prompt.reply_path(ctx, "close")
    sealing = agent_seal_review.hooked(ctx.spec)
    saved = agent_seal_review.closed(ctx.spec, head) if sealing else (
        quick_record.reviewed(ctx.spec, head) or os.path.exists(reply))
    if not saved:
        agent_seal_review.ask_close(ctx)
        return False
    if sealing or os.path.exists(reply):
        agent_seal_review.save_reply(ctx, "close")
    code, out = context.run("close_review.py", "check", ctx.spec, "--head", head, repo=ctx.repo)
    print(out.strip())
    if code:
        context.record(ctx, "fix-round", "--stage", "ship")
        print("Fix each blocking row (at most three rounds): send the builder the close findings file, commit, then "
              f"{context.stage_command('verify')}, push, watch CI, ship again. Or stop and report it to the person.")
        return False
    return True


def part(title, rows):
    """Return a section of the pull request body, or nothing when it has no rows."""
    held = [row for row in rows if row.strip()]
    return [f"## {title}", *held, ""] if held else []


def spec_link(ctx):
    """Return where the spec folder is, for a public text: its path inside the specs repo, with the repo's address only
    when that is a hosted one, without a user or token. Never a path of this computer."""
    inside = os.path.relpath(ctx.spec, ctx.specs).replace(os.sep, "/")
    remote = git(ctx.specs, "remote", "-v").split()
    hosted = HOSTED.match(remote[1]) if len(remote) > 1 else None
    if not hosted:
        return f"{inside}, in the specs folder on this machine, not published"
    return f"{hosted.group('host')}/{hosted.group('rest')} (folder {inside})"


def scrub_paths(ctx, text):
    """Return the text with this computer's paths replaced: an agent's note, a command row or a title may hold one."""
    text = SCP_PATH.sub("[remote]", text)
    home, temp = os.path.expanduser("~"), tempfile.gettempdir()
    named = [(ctx.spec, "[spec folder]"), (ctx.specs, "[specs]"), (ctx.repo, "[repo]"), (home, "~"),
             (temp, "[temp]"), (os.path.realpath(temp), "[temp]")]
    for path, name in sorted(named, key=lambda pair: -len(pair[0])):
        for spelled in (path, path.replace("\\", "/")):
            text = text.replace(spelled, name) if len(spelled) > 1 else text
    return ANY_HOME.sub("~", text)


def pr_body(ctx, issue):
    """Write the pull request body from the spec, plan, verify record and run files; return its path."""
    spec = read_text(os.path.join(ctx.spec, "spec.md"))
    plan = read_text(ctx.plan)
    verify = read_text(os.path.join(ctx.spec, "verify.md"))
    results = [cells for cells in table_rows(section(verify, "Every requirement")) if len(cells) > 6]
    wording = {cells[0]: cells[1] for cells in table_rows(section(spec, "Requirements")) if len(cells) > 1}
    assumed = os.path.join(ctx.spec, ".run", "assumed.md")
    decisions = [line for line in section(plan, "Decisions") if line.strip().startswith("|")]
    decisions = decisions[:2] + sorted(decisions[2:], key=lambda line: "| low |" not in line)
    close = quick_prompt.findings_path(ctx, "close", fresh=False)
    findings = read_text(close).splitlines() if os.path.exists(close) else []
    link = spec_link(ctx)
    body = [
        *part("Goal", section(spec, "Goal")),
        *part("Requirements and results",
              [f"- {cells[0]}: {wording.get(cells[0], '')} : **{cells[5]}**" for cells in results]),
        *part("Decisions", decisions),
        *part("Assumed", section(spec, "Assumed")),
        *part("Assumed while you were away", read_text(assumed).splitlines() if os.path.exists(assumed) else []),
        *part("Not proven by the loop",
              [f"- {cells[0]}: {cells[6]}" for cells in results if cells[5].strip().lower() == "cannot tell"]),
        *part("Tests run", [f"- {' | '.join(cells[:2])}" for cells in
                            table_rows(section(verify, "Commands run (real output)"))]),
        *part("Close security review", findings),
        *part("Findings of the reviews, fixed or not", agent_seal_review.named(ctx.spec)),
        f"Verified commit: {context.head(ctx.repo)}", f"Spec folder: {link}",
        "Quick path run.", f"Closes #{issue}" if issue else "",
    ]
    path = os.path.join(ctx.spec, ".run", "pr-body.md")
    write_atomic(path, scrub_paths(ctx, "\n".join(body).rstrip()) + "\n")
    return path


def summary(ctx, *words):
    """Write run-summary.md from the run log."""
    code, out = context.run("collect_run_summary.py", "write", ctx.spec, "--repo", ctx.repo, *words, repo=ctx.repo)
    print(out.strip())
    if code:
        stop("fix the log, never the summary: record each open start with `end` (or `cancelled`)")


def existing_pr(ctx):
    """Return the number of this repository's open or closed pull request for the branch, or None."""
    done = context.process(["gh", "pr", "list", "--head", ctx.branch, "--state", "all", "--json",
                            "number,isCrossRepository", "--jq", "[.[]|select(.isCrossRepository|not)][0].number"],
                           ctx.repo, 60)
    return done.stdout.strip() if done.returncode == 0 and done.stdout.strip().isdigit() else None


def local(ctx):
    """Say whether the production repo has no remote, so the run can only end with the commits on its branch."""
    return not git(ctx.repo, "remote").strip()


def ship(args):
    """Trigger record, close review, the gate's pull request check, the body; then the lead opens the pull request."""
    ctx = context.load(args.repo)
    if not context.events(ctx, "stage", stage="ship"):
        context.record(ctx, "stage", "--stage", "ship")
    context.progress(ctx, "ship")
    if git(ctx.repo, "remote").strip() and not pushed(ctx):
        print(f"git push -u origin {ctx.branch}\nthen: {context.stage_command('ship')}")
        return 0
    found, areas, head = quick_record.record_trigger(ctx.spec, ctx.repo, ctx.base, "HEAD")
    print(f"trigger: {head[:12]} " + (f"TRIGGERED ({', '.join(areas)})" if found else "not triggered"))
    if not close_review(ctx):
        return 1
    code, out = context.run("loop_gate.py", "check", "pr", "--repo", ctx.repo, repo=ctx.repo)
    print(quick_close.FULL_PATH_ADVICE.sub("", out).strip())
    if code and quick_close.FAILED_ROW in out:
        return quick_close.verify_fail(ctx, "verify: a requirement failed")
    if code:
        stop("fix what the gate refused; `verified:` means run verify again, never edit the record")
    if os.path.exists(quick_close.checkout_file(ctx)):  # the lead's own re-run there is over
        print(context.run("verify_checkout.py", "clean", quick_close.checkout_of(ctx), repo=ctx.repo)[1].strip())
        os.remove(quick_close.checkout_file(ctx))
    summary(ctx, "--ci-state", "unknown")
    context.commit_specs(ctx, "run summary", "run-summary.md")
    if local(ctx):
        print(f"No remote: the run stops with the commits on {ctx.branch}. There is no push, no pull request, and CI "
              "and GitHub's branch rules were not run. To go on, add a remote, push the branch and open the pull "
              "request, or merge the branch yourself.\nThen: " + context.stage_command("done", "--ci", "not-run"))
        return 0
    request = os.path.join(ctx.spec, ".run", "request.md")
    issue = re.match(r"Issue #(\d+)", read_text(request)) if os.path.exists(request) else None
    body = context.path_word(body_path := pr_body(ctx, issue.group(1) if issue else None))
    number, title = existing_pr(ctx), scrub_paths(ctx, context.subject(ctx))
    held = gate_pr_text.findings(["--title", title, "--body-file", body_path], ctx.repo, "")
    if held:
        stop(held[0])
    opening = f"gh pr edit {number}" if number else "gh pr create"
    line, done = f"{opening} --title '{title}' --body-file {body}", context.stage_command("done", "--ci")
    if context.setting(ctx.settings, "CI") in ("", "none") and not os.path.isdir(os.path.join(ctx.repo, ".github")):
        print(f"{line} && {done} not-run")
    else:
        print(f"{line}\nthen, in the background (30 minutes): gh pr checks --watch --interval 60 && {done} passed\n"
              "`no checks reported`: CI has not registered yet; wait a minute, run it once more.\n"
              f"Failed: {context.stage_command('ci', '--run-id', '[id]')}. Else: {done} [unknown|not-run|failed]")
    print("A .github pull request template: its headings go first in that file (Edit), nothing asking for secrets.")
    return 0


def ci(args):
    """A failed CI run: at most three fix rounds, each by an implementer agent."""
    ctx = context.load(args.repo)
    if len(context.events(ctx, "fix-round", stage="ship")) >= CI_ROUNDS:
        print("Three CI rounds are used: stop and report to the person with what fails.")
        return 1
    context.record(ctx, "fix-round", "--stage", "ship")
    quick_prompt.agent(ctx, "fix", args.run_id)
    print("Then run the affected tests yourself; loop_gate.py check commit; commit; "
          f"{context.stage_command('verify')} (checks the new diff, fresh verifier), then what it prints.")
    return 0


def done(args):
    """Hand over: the gate's check once more, the summary, the kept log, and `.run/` removed."""
    ctx = context.load(args.repo)
    alone = local(ctx)
    number = args.pr or (None if alone else existing_pr(ctx))
    if not alone and not number:
        stop("done needs --pr [n]: gh shows no pull request of this branch")
    code, out = context.run("loop_gate.py", "check", "pr", "--repo", ctx.repo, repo=ctx.repo)
    print(out.strip())
    if code:
        stop("the pull request must carry a record for its current commit; fix that first")
    detail = ["--ci-detail", args.ci_detail] if args.ci_detail else []
    result = f"no remote: stopped with the commits on {ctx.branch}" if alone else f"PR open #{number}, {POLICY}"
    summary(ctx, "--result", f"{result}, verified {context.head(ctx.repo)[:12]}", "--ci-state", args.ci, *detail,
            "--left-open", args.left_open or context.open_notes(ctx))
    opened = [] if alone else ["--set-pull-request", str(number), "--set-merge-policy", POLICY]
    context.run("collect_run_summary.py", "progress", ctx.spec, "--repo", ctx.repo, "--render", "--stage", "ship",
                *opened, repo=ctx.repo)
    code, out = context.run("keep_run_log.py", ctx.spec, repo=ctx.repo)
    print(out.strip())
    if code:
        context.commit_specs(ctx, "run summary", "run-summary.md")
        stop("the log was not kept: .run/ stays; tell the person")
    context.commit_specs(ctx, "run summary", "run-summary.md", "run-log.jsonl")
    code, out = context.run("keep_run_log.py", ctx.spec, "--remove-run", repo=ctx.repo)
    print(out.strip())
    where = (f"that the commits are on {ctx.branch} with no pull request and how to go on" if alone else
             "the pull request link, that a person merges it")
    print(f"Done. {context.shown_path(ctx.spec, 'run-summary.md')} holds the counts. Report once, from it: what was "
          f"built, {where}, that the run took the quick path, what was assumed and anything left open. Never merge it.")
    return code


def status(args):
    """Say where the run stands and the next command, for a resumed session."""
    ctx = context.load(args.repo)
    held = {name: os.path.exists(os.path.join(ctx.spec, name)) for name in
            ("spec.md", "plan.md", "tests-lock.json", "verify.md")}
    if not held["spec.md"] or not held["plan.md"] or quick_record.approval_findings(ctx.spec):
        step = "brief"
    elif not held["tests-lock.json"]:
        step = "build"
    elif not held["verify.md"]:
        step = "check-task" if git(ctx.repo, "status", "--porcelain").strip() else "verify"
    else:
        step = "ship"
    print(f"quick run: {ctx.branch}, base {ctx.base[:12]}, head {context.head(ctx.repo)[:12]}, spec folder "
          f"{context.shown_path(ctx.spec)}\nnext: {context.stage_command(step)}")
    return 0
