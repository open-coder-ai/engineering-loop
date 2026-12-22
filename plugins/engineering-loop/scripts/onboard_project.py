"""Onboarding makes the project's own GitHub repository, as the person did by hand: a private `<owner>/<project>`
made with gh as origin of the folder, the first commit when the folder has none, and the push."""
import sys

import loop_paths
import onboard_remote as remote
from guard_checks import secret_content
from guard_checks import secret_content
from onboard_make import StepFailed

FIRST = "Initial commit"


def has_origin(root):
    """Say whether the project folder already has an origin remote (it is then kept as it is)."""
    return loop_paths.run_git(root, "remote", "get-url", "origin")[0] == 0


def secrets(root):
    """Raise StepFailed when the first commit would take in a file that looks like a secret (an untracked, not ignored
    name on the gate's own list): the person adds it to .gitignore or moves it away, then runs again."""
    code, listed, error = loop_paths.run_git(root, "ls-files", "-o", "--exclude-standard")
    if code != 0:
        raise StepFailed(f"could not list the project's files: {error}")
    found = secret_content.refused([line for line in listed.splitlines() if line],
                                   lambda name: [secret_content.work_file(root, name)])
    if found:
        raise StepFailed("the first commit would take in " + ", ".join(sorted(found)) + ", which look like secrets "
                         "(keys, credentials, .env files): add them to .gitignore or move them away, then run again")


def make(plan, undo):
    """Create the private project repository, make it origin, and (a folder with no commit) check its files for secrets
    first; undo removes the origin. The GitHub repository is not taken back: a failure later says it stays."""
    if plan["project_remote"] != "github" or has_origin(plan["root"]):
        plan["project_form"] = "kept" if has_origin(plan["root"]) else None
        return
    if not loop_paths.git(plan["root"], "rev-parse", "--verify", "-q", "HEAD"):
        secrets(plan["root"])
    try:
        url = remote.make_github(plan, plan["name"])
    except ValueError as error:
        raise StepFailed(str(error)) from error
    plan["project_created"] = f"{plan['github_owner']}/{plan['name']}"
    url, plan["project_form"] = remote.form(plan["root"], url)
    code, _, error = loop_paths.run_git(plan["root"], "remote", "add", "origin", url)
    if code != 0:
        raise StepFailed(f"could not add the remote {url} in {plan['root']}: {error}")
    undo.add("the project's origin remote", lambda: loop_paths.run_git(plan["root"], "remote", "remove", "origin"))
    plan["key"] = loop_paths.project_key(plan["root"])


def push(plan):
    """Make the first commit (a folder with none) and push the branch to the new origin; the last step. Returns the
    line to print, or "" when the project had its own origin or none was asked for. Raises RemoteKept on a failure."""
    if not plan.get("project_created"):
        return ""
    root = plan["root"]
    if not loop_paths.git(root, "rev-parse", "--verify", "-q", "HEAD"):
        steps = (("stage the project's files", "add", "-A"), ("make the first commit", "commit", "-q",
                                                              "--allow-empty", "-m", FIRST))
        for what, *words in steps:
            code, _, error = loop_paths.run_git(root, *words)
            if code != 0:
                raise remote.RemoteKept(f"could not {what} in {root} ({error[:200]}): the private GitHub repository "
                                        f"{plan['project_created']} was made and stays empty and the specs are "
                                        "committed; "
                                        f"finish with `git -C {root} add -A`, `git -C {root} commit -m \"{FIRST}\"` "
                                        f"and `git -C {root} push -u origin HEAD`")
    code, _, error = loop_paths.run_git(root, "push", "-q", "-u", "origin", "HEAD")
    if code != 0:
        raise remote.RemoteKept(f"the project is committed in {root} but the push to {plan['project_created']} "
                                f"failed ({error[:200]}): " + remote.FIX_PUSH.format(specs=root)
                                + f"; then `git -C {root} push -u origin HEAD`")
    return f"project repo: {plan['project_created']} (private, pushed over {plan['project_form'] or 'https'})"


def pushes(plan):
    """Push the specs repo and the project, each on its own: one failing never skips the other. Return (whether the
    specs went to a remote, the project's line, what was kept: one message for each push that failed)."""
    pushed, project_line, kept = False, "", []
    for step in (remote.push, push):
        try:
            result = step(plan)
        except remote.RemoteKept as error:
            kept.append(str(error))
        else:
            pushed, project_line = (result, project_line) if step is remote.push else (pushed, result)
    return pushed, project_line, kept


def stopped(kept, project_line):
    """Say what is left after a push failed (every repository named, with its command); return the exit code 1."""
    for line in kept:
        print(f"onboard: committed, not pushed: {line}", file=sys.stderr)
    if project_line:
        print(f"onboard: {project_line}", file=sys.stderr)
    print("onboard: stopped with the pushes above left: the settings file is made and committed; run the commands "
          "named above, or run setup again with the same answers and it finishes the pushes", file=sys.stderr)
    return 1
