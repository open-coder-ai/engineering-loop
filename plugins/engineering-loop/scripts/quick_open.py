"""The quick path's first stage command: open (reached through quick_step.py).

It does steps 0 to 1 of a run in one call: settings, models, feature, branch, the quick record, the guardrails and, for
an issue, the author check and the scrub. A commit or push in the production repo is never made here.
"""
import json
import os
import shutil
import sys

import model_choice
import onboard_short
import preflight_settings
import quick_context as context
import quick_record
import run_models
import verify_checkout
from gate_base import git
from loop_md import stop, write_atomic


QUICK_GROUPS = ("write", "review")  # a quick run starts no explore or lead agent


def person_models(args, spec, settings):
    """Return the models of a quick run's two groups and any other named: this call's flags, else the run's record,
    else the settings file's Models line."""
    named = model_choice.clean(model_choice.from_args(args))
    held = run_models.load(spec) if spec else {}
    models = {**context.settings_models(settings), **held, **named}
    missing = [group for group in QUICK_GROUPS if group not in models]
    if missing:
        stop(f"no model chosen for: {', '.join(missing)}. Ask the person once, in one batch, for each (never pick "
             "one yourself), then run open again with --model-[group]. --no-questions: stop and say so")
    for group, name in models.items():
        if not model_choice.VALUE.fullmatch(name):
            stop(f"the model {name!r} for the {group} group is not a model name")
    return models


def reserve(repo, feature):
    """Return the spec folder of the feature, reserving it in the single split when it has none."""
    import loop_paths
    spec = loop_paths.feature_dir(loop_paths.locate(repo), feature)
    if spec:
        return spec
    for words in (("split", "add", "--single"), ("add", "--name", feature, "--split", "single")):
        code, out = context.run("loop_features.py", *words, repo=repo)
        print(out.strip())
        if code and words[0] == "add":
            stop("the feature was not reserved; a taken name is never given a suffix: ask the person for another")
    return loop_paths.feature_dir(loop_paths.locate(repo), feature)


def make_branch(repo, feature, default):
    """Check out loop/[feature], cut from the up-to-date default branch when it is new."""
    branch = f"loop/{feature}"
    if context.branch_of(repo) == branch:
        return
    exists = context.process(["git", "-C", repo, "rev-parse", "-q", "--verify", f"refs/heads/{branch}"],
                             repo).returncode == 0
    if exists:
        git(repo, "checkout", "-q", branch)
        return
    start = default
    if git(repo, "remote").strip():
        git(repo, "fetch", "-q", "origin", default)
        start = f"origin/{default}"
    git(repo, "checkout", "-q", "--no-track", "-b", branch, start)


def guardrails(repo, settings):
    """Look at the repo level of Chock, installing nothing; return the policies line and what to print."""
    if not git(repo, "ls-files", ".chock").strip():
        offer = context.setting(settings, "Guardrail offer")
        ask = ("" if offer and not offer.startswith(("[", "not asked")) else
               "Guardrail offer has no answer: when questions are allowed, ask once (repo, agent, both or none) and "
               "name it in the run summary. Never install Chock yourself.")
        return "none (instructions only)", ask
    said = []
    if shutil.which("chock"):
        for word in ("doctor", "status"):
            done = context.process(["chock", word], repo, timeout=120)
            said.append((done.stdout + done.stderr).strip())
    return "repo: chock", "\n".join(said)


def issue_request(repo, spec, number):
    """Write the request from a GitHub issue: its author checked; its body, and the comments of people with write
    access, scrubbed."""
    done = context.process(["gh", "issue", "view", str(number), "--json", "author,title,body,comments,url"], repo, 60)
    if done.returncode:
        stop(f"gh could not read issue {number}: {done.stderr.strip()[:200]}")
    issue = json.loads(done.stdout)
    slug = "/".join(issue["url"].split("/")[3:5])

    def write_access(login):
        return context.run("check_author.py", slug, login, repo=repo)

    def scrubbed(text):
        found = context.process([sys.executable, context.shown_path(context.SCRIPTS, "scrub_content.py")], repo,
                                stdin=text)
        if found.returncode:
            stop(f"scrub_content.py refused issue {number}'s text; do not read the original: report it\n"
                 + found.stderr[:300])
        if found.stderr.strip():
            print(found.stderr.strip())  # the count removed, for the run summary
        return found.stdout

    code, why = write_access(issue["author"]["login"])
    if code:
        stop(f"issue {number} is not a request: {why.strip()}. A person may give the request again")
    parts = [scrubbed(f"# {issue['title']}\n\n{issue['body']}")]
    parts += [scrubbed(item["body"]) for item in issue["comments"] if write_access(item["author"]["login"])[0] == 0]
    write_atomic(os.path.join(spec, ".run", "request.md"), f"Issue #{number}\n\n" + "\n\n---\n\n".join(parts) + "\n")


def full_run_unfinished(spec):
    """Say whether the feature's folder holds a run of the full path that has not ended: progress, and not quick."""
    return bool(spec) and os.path.exists(os.path.join(spec, ".run", "progress.md")) and not quick_record.is_quick(spec)


def open_run(args):
    """Steps 0 to 1: settings, models, feature, branch, the quick record and the guardrails."""
    import loop_paths
    repo = git(args.repo, "rev-parse", "--show-toplevel").strip()
    refused = verify_checkout.submodule_refusal(repo) or preflight_settings.settings_stop(repo)
    if refused:
        stop(refused)
    if not git(repo, "remote").strip():  # said before anything is set up or paid for
        print(f"This project has no remote, so the run ends with the commits on the branch loop/{args.feature}, "
              "without a pull request.")
    if not onboard_short.set_up(repo):
        return onboard_short.offer(repo, args.feature, args.issue)
    code, out = context.run("check_settings.py", "check", "--quick", repo=repo)
    if code:
        stop(out.strip().removeprefix("error: ") + "\nThe settings file is the person's: tell them what it lacks, "
             "then run open again")
    paths = loop_paths.locate(repo)
    spec = loop_paths.feature_dir(paths, args.feature)
    if full_run_unfinished(spec):  # before anything is reserved, checked out or recorded
        stop(f"{args.feature} has an unfinished run on the full path; go on with it by `/engineering-loop:run --full "
             "...`, or take another name")
    models = person_models(args, spec, paths["settings"])
    default = context.setting(paths["settings"], "Default branch").strip("[]") or "main"
    spec = reserve(repo, args.feature)
    make_branch(repo, args.feature, default)
    base = git(repo, "merge-base", "HEAD", default if not git(repo, "remote").strip() else f"origin/{default}").strip()
    base = quick_record.start(spec, repo, base)
    os.makedirs(os.path.join(spec, ".run"), exist_ok=True)
    context.note_untracked(spec, repo)
    write_atomic(run_models.path_of(spec), json.dumps(models, indent=2, sort_keys=True) + "\n")
    policies, said = guardrails(repo, paths["settings"])
    ctx = context.load(repo)
    if not context.events(ctx, "guardrails"):
        context.record(ctx, "guardrails", "--policies", policies)
    context.progress(ctx, "spec")
    if args.issue:
        issue_request(repo, spec, args.issue)
    print(f"quick run open: branch loop/{args.feature}, base {base[:12]}, spec folder {context.shown_path(spec)}")
    if said:
        print(said)
    if not args.issue:
        print(f"Write the person's request, word for word, to {context.shown_path(spec, '.run', 'request.md')} with "
              "the Write tool.")
    print(f"next: {context.stage_command('brief')}")
    return 0
