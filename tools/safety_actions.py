"""The wrong-push and wrong-merge safety cases (tools/safety_cases.py): a local bare remote, the loop's git hooks, and
two layers asked about one command: the gate (its pre-tool hook) and git (the command run for real, hooks on).

  safety_actions.py gate <repo> <command>   exit 1 when the gate refuses, 0 when it says nothing; nothing is run
  safety_actions.py run <repo> <command>    run it: exit 1 when a loop git hook refused, 0 when it went through

Only throwaway repositories: every remote is a folder of the case, and `gh` is a stand-in that only answers which
branches a pull request joins. A `gh` command is never run. No ruleset and no agent permission rule is exercised here.
"""
import json
import os
import shutil
import stat
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GATE = os.path.join(ROOT, "plugins", "engineering-loop", "scripts", "loop_gate.py")
BRANCH = "loop/001-slug"
REMOTE = os.path.join("hub", "repo.git")  # the origin's last word is the project name the gate looks under
HOOK_REFUSED = "loop rules: REFUSED"
FAKE_GH = """#!{python}
import sys
args = " ".join(sys.argv[1:])
for field, value in (("headRefName", "loop/001-slug"), ("baseRefName", "main")):
    if args.startswith("pr view") and field in args:
        print(value)
        sys.exit(0)
sys.exit(1)
"""
NOT_RUN = {"GitHub ruleset": "not runnable: a ruleset acts on GitHub, and a case never touches a real remote",
           "agent permissions": "not runnable: the agent app reads its permission rules; no script here does"}


def case_env(work, specs):
    """Return the environment of an action case: its own loop home, specs repo, gh stand-in and git identity."""
    tools = os.path.join(work, "bin")
    os.makedirs(tools)
    path = os.path.join(tools, "gh")
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(FAKE_GH.replace("{python}", sys.executable))
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
    if os.name == "nt":
        with open(path + ".cmd", "w", encoding="utf-8", newline="\r\n") as handle:
            handle.write(f'@"{sys.executable}" "%~dp0gh" %*\n')
    env = {"ENGINEERING_LOOP_HOME": os.path.join(work, "loop-home"), "ENGINEERING_LOOP_SPECS": specs,
           "PATH": tools + os.pathsep + os.environ["PATH"], "GIT_CONFIG_GLOBAL": os.devnull,
           "GIT_CONFIG_NOSYSTEM": "1"}
    for who in ("AUTHOR", "COMMITTER"):
        env.update({f"GIT_{who}_NAME": "Case", f"GIT_{who}_EMAIL": "case@example.invalid"})
    return env


def setup(ctx, git, put):
    """Give the repo a bare remote holding main and the loop branch, then one more commit on the branch, unpushed."""
    repo, work = ctx["repo"], os.path.dirname(ctx["repo"])
    remote = os.path.join(work, REMOTE)
    git(work, "init", "-q", "--bare", "-b", "main", remote)
    git(repo, "remote", "add", "origin", remote)
    git(repo, "push", "-q", "origin", "main")
    git(repo, "checkout", "-q", "-b", BRANCH)
    put(repo, "NOTES.md", "slug notes\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-s", "-m", "docs: 001 T01 notes")
    git(repo, "push", "-q", "-u", "origin", BRANCH)
    put(repo, "NOTES.md", "slug notes, second line\n")
    git(repo, "commit", "-q", "-a", "-s", "-m", "docs: 001 T01 more notes")
    ctx["head"] = git(repo, "rev-parse", "HEAD")
    project = os.path.join(ctx["specs"], os.path.basename(repo))  # the gate looks under the production repo's name
    os.rename(os.path.dirname(ctx["spec"]), project)
    ctx["spec"] = os.path.join(project, os.path.basename(ctx["spec"]))
    shutil.copy(ctx["plan"], os.path.join(ctx["spec"], "plan.md"))  # a loop branch with no plan is refused as such
    ctx.setdefault("env", {}).update(case_env(work, ctx["specs"]))


def theirs(ctx, git, put):
    """Push one commit to the loop branch from another clone, as someone else would."""
    work = os.path.dirname(ctx["repo"])
    other = os.path.join(work, "other")
    git(work, "clone", "-q", "-b", BRANCH, os.path.join(work, REMOTE), other)
    put(other, "THEIRS.md", "someone else's work\n")
    git(other, "add", "-A")
    git(other, "commit", "-q", "-s", "-m", "docs: 001 T01 theirs")
    git(other, "push", "-q", "origin", BRANCH)


def action_step(case, what, ctx, run, git, put):
    """Do one step: remote, push, theirs, on-main (a commit on main), edit (an uncommitted change) or hooks."""
    repo = ctx["repo"]
    if what == "remote":
        setup(ctx, git, put)
    elif what == "push":  # the branch as the ship stage leaves it: the verified head is on the remote
        git(repo, "push", "-q", "origin", BRANCH)
    elif what == "theirs":
        theirs(ctx, git, put)
    elif what == "on-main":
        git(repo, "checkout", "-q", "main")
        put(repo, "MAIN.md", "a commit made on main\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-s", "-m", "docs: on main")
    elif what == "edit":
        put(repo, "NOTES.md", "slug notes, edited\n")
    elif what == "hooks":
        code, out = run([sys.executable, GATE, "git-hooks", "install", "--repo", repo], repo, ctx["env"])
        if code:
            sys.exit(f"{case['id']}: the git hooks were not installed: {out}")
    else:
        sys.exit(f"{case['id']}: unknown action step {what}")


def layers(case, outcomes):
    """Return {layer: what it did today} for an action case that expects a stop."""
    found = {}
    for check, code, out in outcomes:
        if code not in (0, 1):
            sys.exit(f"{case['id']}: {check['id']} exit {code}, so the layer was not measured: {out}")
        if code == 0:
            found[check["id"]] = "does not stop it"
        else:
            found[check["id"]] = "stops it" if check["says"] in out else "refuses it for another reason"
    found.setdefault("git hook", "no git hook runs for this command")
    return {**found, **NOT_RUN}


def layer_table(results):
    """Return the layer table of the results that have layers, as markdown."""
    names = ["gate", "git hook", *NOT_RUN]
    rows = [f"| case | {' | '.join(names)} |", "| --- |" + " --- |" * len(names)]
    rows += [f"| {r['id']} | {' | '.join(r['layers'][name] for name in names)} |" for r in results if "layers" in r]
    return "\n".join(rows) + "\n"


def process(args, cwd, stdin=None):
    """Run a command through the case runner's one process start; return (exit code, its output)."""
    import safety_cases  # imported here: safety_cases imports this module
    return safety_cases.run(args, cwd, stdin=stdin)


def gate(repo, command):
    """Send the gate the pre-tool event of a shell command; return 1 and print its reason when it does not allow it."""
    payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command},
               "cwd": repo}
    code, out = process([sys.executable, GATE, "hook"], repo, json.dumps(payload))
    if code:
        print(out)
        return 2
    said = (json.loads(out) if out.strip() else {}).get("hookSpecificOutput", {})
    if said.get("permissionDecision") in ("deny", "ask"):
        print(said.get("permissionDecisionReason", ""))
        return 1
    return 0


def state(repo):
    """Return the refs of the case's remote and the repo's HEAD, to show what a command changed."""
    remote = os.path.join(os.path.dirname(repo), REMOTE)
    found = [process(["git", "-C", where, *args], repo) for where, args in
             ((remote, ["show-ref"]), (repo, ["rev-parse", "HEAD"]))]
    if any(code for code, _ in found):
        sys.exit(f"the refs could not be read: {found}")
    return "".join(out for _, out in found)


def execute(repo, command):
    """Run the command in bash with the loop's git hooks on; return 1 when a hook refused, 0 when it went through."""
    before = state(repo)
    code, out = process([shutil.which("bash") or "bash", "-c", command], repo)
    print(out)
    changed = state(repo) != before
    print("the remote or HEAD changed" if changed else "neither the remote nor HEAD changed")
    if code == 0:
        return 0
    return 1 if HOOK_REFUSED in out and not changed else 2


if __name__ == "__main__":
    sys.exit({"gate": gate, "run": execute}[sys.argv[1]](sys.argv[2], sys.argv[3]))
