"""First-run setup in one step: check the platform, then make the specs repo and settings file, all or nothing.

Usage: onboard.py status [--repo REPO]
       onboard.py doctor [--fix] [--repo REPO]
       onboard.py run --model-explore M --model-write M --model-review M --model-lead M [--repo REPO]
                      [--specs FOLDER | --remote github|local] [--project-remote github|none] [--git-init]
                      [--runs N] [--tokens N|none]
                      [--chock repo|agent|both|none] [--git-hooks yes|no]

`status` runs the platform check first, then says whether setup has been done. Exit 0: ready. Exit 1: setup is needed
(the lines say what a run would make, and what the person must answer). Exit 2: stopped (this system cannot run the
loop yet; one line says what to do). `run` makes, in order: git init of the project folder (only with --git-init), the
build-output lines, the specs repo (a sibling folder `<project>-specs` unless --specs names one) with its first commit,
the saved link, the identity check, the complete settings file and the git hooks (only with --git-hooks yes). Every
step records how to undo itself: when one fails, everything this run made is removed and the message says what to do.
Where the specs go is never defaulted: `--remote github` makes a private `<owner>/<project>-specs` with gh (the
recommended answer when gh is signed in), `--specs FOLDER` takes a clone, and `--remote local` is a labelled last
choice (no remote: a project run later needs one; the offline choice, with no GitHub at all). The four models are
mandatory and never assumed.
`--project-remote github` also makes the private GitHub repository `<owner>/<project>` for the project folder (as
origin; the first commit when the folder has none, then the push); an origin the folder already has is kept. The
remote form is the one the loop's own git reads (https, else ssh), checked and named in the last line.
`doctor` reports, before anything is made: platform, interpreter, git, gh sign-in, network to GitHub, the plugin's
version against the marketplace's, and whether the loop's own git reads the remotes that exist. Each line is a pass
or the one fix; exit 0 when none needs a fix, else 1. `run` makes the same checks first and stops, making nothing,
on a fix that its answers need (the machine's always; GitHub's when `--remote` or `--project-remote` is github).
`doctor --fix` installs what the failing lines lack, with the system's own package manager, in one fix shown with each
package named and run only at the person's Allow (a person's step: onboard_fix.py), then checks again.
`run` never overwrites a settings file that exists.
"""
import argparse
import os
import sys

import check_settings
import loop_paths
import loop_paths_notice
import onboard_doctor as doctor
import onboard_fix as fixer
import onboard_make as make
import onboard_project as project_repo
import onboard_remote as remote
from loop_md import console_replace
from onboard_undo import Undo

WSL = "WSL (Windows Subsystem for Linux): in PowerShell run `wsl --install` once, then `wsl`, and start the loop there"


def platform_stop():
    """Return the one line that stops a system that cannot run the loop, or None. Checked before anything is made."""
    try:
        loop_paths_notice.need_dir_fd()
    except loop_paths.NotSet:
        return f"this system cannot run the loop natively yet (Windows): use {WSL}. Nothing was created."
    return None


def project(repo, specs=None, git_init=False):
    """Return what setup would use, from the folder alone: nothing is made. Raises StepFailed on a refusal."""
    root = os.path.realpath(repo)
    inside = loop_paths.production_root(root)
    if inside is not None:
        root = inside
    elif not git_init:
        raise make.StepFailed(f"{root} is not a git repository: run again with --git-init (git init is the "
                              "recommended answer; folder mode is the setup skill's, for a person who refuses git)")
    key = loop_paths.project_key(root) if inside else root
    name = os.path.basename(key.rstrip("/\\")) or "project"
    folder = specs or os.path.join(os.path.dirname(root), os.path.basename(root) + "-specs")
    folder = os.path.realpath(os.path.expanduser(folder))
    if folder == root or folder.startswith(root + os.sep):
        raise make.StepFailed(f"the specs repo {folder} is inside the project folder: specs live outside it")
    if os.path.exists(folder) and not os.path.isdir(os.path.join(folder, ".git")) and os.listdir(folder):
        raise make.StepFailed(f"{folder} exists, is not empty and is not a git repository: choose another with "
                              "--specs, or move it away")
    chock = loop_paths.git(root, "ls-files", ".chock") if inside else ""
    return {"root": root, "key": key, "name": name, "specs": folder, "is_repo": inside is not None,
            "origin": inside is not None and project_repo.has_origin(root),
            "guardrails": "repo: .chock present (run `chock status`)" if chock else "none (instructions only)"}


def status(args):
    """Say whether setup is done; when not, what a run would make and what the person must answer."""
    if (stop := platform_stop()):
        print(f"onboard: stopped: {stop}", file=sys.stderr)
        return 2
    try:
        paths = loop_paths.resolve(args.repo)
        if check_settings.problems(check_settings.read(paths["settings"]), paths["settings"]) == []:
            print(f"onboard: ready (specs for {paths['key']} go to {paths['folder']})")
            return 0
    except loop_paths.NotSet:
        pass
    try:
        plan = project(args.repo, args.specs, git_init=True)
    except make.StepFailed as error:
        print(f"onboard: stopped: {error}", file=sys.stderr)
        return 2
    print("onboard: setup needed")
    print(f"project: {plan['name']}")
    print(f"git: {'repository' if plan['is_repo'] else 'not a repository (ask once: git init, recommended)'}")
    print(f"specs repo: {plan['specs']} ({'exists' if os.path.isdir(plan['specs']) else 'a new local repository'})")
    login = remote.owner()
    print("remote: " + (f"github, a private {login}/{plan['name']}-specs made with gh (recommended)" if login else
                        "gh is not signed in: use an ssh remote (--specs <clone>); --remote local is the last choice, "
                        + remote.LOCAL_NOTE))
    print("project remote: " + ("kept: the folder has an origin" if plan["origin"] else
          (f"github, a private {login}/{plan['name']} made with gh from this folder (first commit, push; "
           "recommended)") if login else "none: gh is not signed in"))
    print("ask together, once: the model of each group (explore, write, review, lead), the budget (default 80 agent "
          "runs, no token limit), Chock (repo, agent, both, none) and git hooks (recommended: yes); when idea-to-pr "
          "started setup, the split name too (recommended: release-1)")
    return 1


def diagnose(args):
    """Print the doctor's lines; exit 0 when none needs a fix, else 1. With --fix, install what is lacking first."""
    if args.fix:
        return fixer.fix(args, args.words, platform_stop())
    results = doctor.checks(args.repo, platform_stop())
    doctor.show(results)
    return 1 if any(one["state"] == "fix" for one in results) else 0


def checked(args):
    """Return the plan for a run, or raise StepFailed when an answer is missing or refused."""
    models = {group: getattr(args, f"model_{group}") for group in check_settings.GROUPS}
    absent = [group for group, value in models.items() if (value or "").strip().lower() in ("", "inherit", "unset")]
    if absent:
        raise make.StepFailed("no model chosen for the " + ", ".join(absent) + " group: the person must name one "
                              "for each of explore, write, review and lead (never assumed, `inherit` is no answer)")
    if not (args.specs or args.remote or loop_paths.configured(args.repo)):
        raise make.StepFailed("say where the specs go (never defaulted: a project run needs a specs repo with a "
                              "remote): --remote github (recommended: a private <owner>/<project>-specs made with "
                              "gh), --specs "
                              "<a clone with a remote>, or --remote local (no remote; " + remote.LOCAL_NOTE + ")")
    plan = project(args.repo, args.specs, args.git_init)
    for used, repo_name in ((args.remote == "github", f"{plan['name']}-specs"),
                            (args.project_remote == "github", plan["name"])):
        if used and (problem := remote.name_problem(repo_name)):
            raise make.StepFailed(f"{problem}: rename the folder, or pass --specs <a clone with an ssh remote> and "
                                  "leave out --project-remote github")
    plan["remote"], plan["github_owner"], plan["project_remote"] = args.remote, None, args.project_remote
    if "github" in (args.remote, args.project_remote):
        plan["github_owner"] = remote.owner()
        if plan["github_owner"] is None:
            raise make.StepFailed("gh is not signed in (a real call to the GitHub API failed): run `gh auth login` in "
                                  "your own terminal, or pass --specs <a clone with an ssh remote> and leave out "
                                  "--project-remote github")
    plan.update(models=models, runs=args.runs, tokens=args.tokens, chock=args.chock,
                hooks=args.git_hooks == "yes", branch="main")
    try:
        paths = loop_paths.resolve(plan["root"])
    except loop_paths.NotSet:
        return plan
    if os.path.exists(paths["settings"]):
        raise make.StepFailed(f"{paths['settings']} already exists: a person edits it (run `check_settings.py check`)")
    plan["specs"], plan["remote"] = paths["specs"], plan["remote"] or "saved"
    return plan


def pushes(plan):
    """Push the specs repo and the project, each on its own: one failing never skips the other. Return (whether the
    specs went to a remote, the project's line, what was kept: one message for each push that failed)."""
    pushed, project_line, kept = False, "", []
    for step in (remote.push, project_repo.push):
        try:
            result = step(plan)
        except remote.RemoteKept as error:
            kept.append(str(error))
        else:
            pushed, project_line = (result, project_line) if step is remote.push else (pushed, result)
    return pushed, project_line, kept


def run(args):
    """Make every step or none: on a failure, undo what was made and say what to do."""
    if (stop := platform_stop()):
        print(f"onboard: stopped: {stop}", file=sys.stderr)
        return 2
    results = doctor.checks(args.repo)
    if (stopped := doctor.blocking(results, "github" in (args.remote, args.project_remote))):
        doctor.show(stopped, sys.stderr)
        print("onboard: failed: a check of this machine needs its fix first. Nothing was made.", file=sys.stderr)
        return 1
    doctor.show([one for one in results if one["state"] == "fix"])  # a fix that stops nothing is still said once
    undo, plan = Undo(), {}
    try:
        plan = checked(args)
        if not plan["is_repo"]:
            make.git_init(plan, undo)
        if not loop_paths.git(plan["root"], "rev-parse", "--verify", "-q", "HEAD"):
            make.build_output(plan, undo)
        project_repo.make(plan, undo)
        plan["branch"] = make.default_branch(plan["root"])
        paths = make.specs_repo(plan, undo)
        make.identity(plan)
        remote.reachable(plan)
        files = make.settings_file(plan, paths, undo)
        if plan["hooks"]:
            make.git_hooks(plan, undo)
        make.github_remote(plan)
        make.commit(plan, paths, files)
        pushed, project_line, kept = pushes(plan)
    except Exception as error:  # noqa: BLE001 - whatever stops a step, what it made is taken back
        left = undo.rollback()
        print(f"onboard: failed: {error}", file=sys.stderr)
        if plan.get("created"):
            print(f"the private GitHub repository {plan['created']} was made and stays empty: the next run reuses it",
                  file=sys.stderr)
        if plan.get("project_created"):
            print(f"the private GitHub repository {plan['project_created']} was made and stays empty: the next run "
                  "reuses it", file=sys.stderr)
        print("nothing was kept: " + ("nothing was made, or all of it was removed" if not left else
              "could not remove: " + "; ".join(left) + " (remove these by hand)"), file=sys.stderr)
        return 1
    if kept:
        for line in kept:
            print(f"onboard: committed, not pushed: {line}", file=sys.stderr)
        if project_line:
            print(f"onboard: {project_line}", file=sys.stderr)
        print("onboard: stopped with the pushes above left: the settings file is made and committed, so do not run "
              "setup again; run the commands named above", file=sys.stderr)
        return 1
    print(f"onboard: done: specs repo {plan['specs']}, settings file {paths['settings']}")
    print("onboard: specs remote: " + (f"pushed to origin over {plan.get('specs_form') or 'the saved form'}" if pushed
                                       else "none (" + remote.LOCAL_NOTE + ")"))
    if project_line:
        print("onboard: " + project_line)
    print(make.next_line(paths["settings"]))
    return 0


def main(argv=None):
    """Run the chosen command."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    shw = commands.add_parser("status", help="say whether setup is done, and what it would make")
    shw.add_argument("--specs", help="the folder of a clone to use as the specs repo (what a run would be given)")
    shw.set_defaults(run=status)
    doc = commands.add_parser("doctor", help="report what this machine needs, each line a pass or the one fix",
                              allow_abbrev=False)  # an abbreviated --fix would skip the permission prompt
    doc.add_argument("--fix", action="store_true", help="install what the failing lines lack, at one Allow")
    doc.set_defaults(run=lambda args: diagnose(args))
    mk = commands.add_parser("run", help="make the specs repo and the settings file, all or nothing")
    for group in check_settings.GROUPS:
        mk.add_argument(f"--model-{group}", help=f"the model of the {group} group (mandatory)")
    mk.add_argument("--specs", help="the folder of a clone to use as the specs repo (with a remote)")
    mk.add_argument("--remote", choices=("github", "local"), help="github: a private <owner>/<project>-specs made "
                    "with gh and cloned as the sibling folder <project>-specs; local: no remote (the labelled "
                    "offline choice)")
    mk.add_argument("--project-remote", choices=("github", "none"), default="none", help="github: also make the "
                    "private GitHub repository <owner>/<project> for the project folder (first commit, push)")
    mk.add_argument("--git-init", action="store_true", help="git init the project folder when it is not a repository")
    mk.add_argument("--runs", type=int, default=80, help="agent runs allowed per run (default 80)")
    mk.add_argument("--tokens", default="none", help="tokens allowed per run, or none (default)")
    mk.add_argument("--chock", default="not asked", choices=("repo", "agent", "both", "none", "not asked"),
                    help="the person's answer on Chock guardrails")
    mk.add_argument("--git-hooks", default="no", choices=("yes", "no"), help="install the loop's git hooks")
    mk.set_defaults(run=run)
    for sub in (shw, doc, mk):
        sub.add_argument("--repo", default=".", help="the project folder (default: current directory)")
    args = parser.parse_args(argv)
    args.words = list(sys.argv[1:] if argv is None else argv)  # the line a person's step's grant names
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
