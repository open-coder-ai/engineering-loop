"""What every quick-path stage command needs, worked out from the record: repo, spec folder, base, settings, models.

The stage commands (quick_step.py) take no paths: the branch `loop/[feature]` names the spec folder, and the record
`quick_record.py start` made names the base.
"""
import glob
import os
import re
import shlex
import subprocess
import sys
from types import SimpleNamespace

import approved_commands
import interpreter
import loop_paths
import loop_run_ended
import model_choice
import quick_build
import quick_record
import run_models
from gate_base import git, secret_paths
from loop_md import read_text, stop, untracked, write_atomic

AT_OPEN = "untracked-at-open"  # in .run: the untracked files the repository held when the run opened
SCRIPTS = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(SCRIPTS)


def shown_path(*parts):
    """Return a path as a command or prompt writes it: forward slashes."""
    return os.path.join(*parts).replace("\\", "/")


def process(argv, cwd, timeout=600, stdin=None, env=None):
    """Start a program in a folder, hardened as every start of the loop is; return the finished process."""
    argv, env = loop_paths.harden(argv, cwd, env)
    return loop_run_ended.run_ended(argv, executable=interpreter.started(argv), cwd=cwd, env=env, capture_output=True,
                                    text=True, encoding="utf-8", errors="replace", input=stdin, check=False,
                                    timeout=timeout)


def raw(repo, *args):
    """Return the bytes a git command prints."""
    argv, env = loop_paths.harden(["git", "-C", repo, *args])
    return loop_run_ended.run_ended(argv, executable=interpreter.started(argv), env=env, capture_output=True,
                                    check=True, timeout=120).stdout


def run(script, *args, repo, stdin=None):
    """Run a plugin script in the production repo; return (exit code, what it printed)."""
    done = process([sys.executable, shown_path(SCRIPTS, script), *args], repo, stdin=stdin)
    return done.returncode, done.stdout + done.stderr


NO_ATTRIBUTION = ("The commit hook refuses a line that credits a model or links an agent session: commit with "
                  "the message exactly as printed, nothing added.")


def path_word(*parts):
    """Return a path as one shell word, quoted when it holds a space or anything a shell reads."""
    return shlex.quote(shown_path(*parts))


def command(script, *words):
    """Return a command line for the lead to run, with the interpreter that starts here."""
    return interpreter.script_command(shown_path(SCRIPTS, script), *words)


def stage_command(*words):
    """Return the next stage command."""
    return command("quick_step.py", *words)


def require_commands(ctx):
    """Stop when the commands a stage would run are not the ones the person approved (approved_commands)."""
    current, approved = approved_commands.now(ctx.settings), approved_commands.held(ctx.spec).get("approved", {})
    if current == approved:
        return
    approved_commands.note(ctx.spec, settings=ctx.settings, shown=current)
    quoted = approved_commands.quoted
    changed = [f"- {label}: approved {quoted(approved.get(label, []))}; now {quoted(current.get(label, []))}"
               for label in approved_commands.LABELS if approved.get(label) != current.get(label)]
    approve = command("check_backlog.py", "approve", path_word(ctx.spec), "--by", "[name]")
    stop("REFUSED: the settings file's command lines are not ones the person approved, so none was run.\n"
         + "\n".join(changed) + "\nShow the person both. To take the new ones, run on its own (their Allow is the "
         f"approval):\n{approve}\nElse put the approved lines back in {shown_path(ctx.settings)}.")


def head(repo):
    """Return the full hash of HEAD."""
    return git(repo, "rev-parse", "HEAD").strip()


def setting(path, label):
    """Return the text of a `- label: value` line of the settings file, comments and backticks dropped, or ''."""
    if not os.path.isfile(path):
        return ""
    found = re.search(rf"(?m)^-\s*{re.escape(label)}:\s*(.*)$", read_text(path))
    return found.group(1).split("<!--")[0].strip().strip("`") if found else ""


def settings_models(path):
    """Return the groups the settings file's Models line answers."""
    line = setting(path, "Models")
    named = {group: found.group(1) for group in model_choice.ALL
             if (found := re.search(rf"\b{group}\b\s*[:=]?\s*\[?([^\]\s·,]+)", line))}
    return model_choice.clean(named)


def branch_of(repo):
    """Return the branch the production repo is on."""
    return git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip()


def load(repo=".", feature=None):
    """Return the run's context for the feature (default: the loop branch's); stop when there is none."""
    repo = git(repo, "rev-parse", "--show-toplevel").strip()
    branch = branch_of(repo)
    if feature is None:
        on = loop_paths.FEATURE_BRANCH.match(branch)
        if not on:
            stop(f"not on a loop branch ({branch}); start with: {stage_command('open', '[feature]')}")
        feature = on.group(1)
    paths = loop_paths.locate(repo)
    spec = loop_paths.feature_dir(paths, feature)
    record = quick_record.entry(spec, quick_record.STARTED) if spec else None
    if not record:
        stop(f"no quick run for {feature}; start with: {stage_command('open', feature)}")
    default = setting(paths["settings"], "Default branch").strip("[]") or "main"
    return SimpleNamespace(
        repo=repo, branch=branch, feature=feature, spec=spec, plan=os.path.join(spec, "plan.md"),
        base=quick_build.present_base(repo, record["base"]),
        settings=paths["settings"], specs=paths["specs"], project=paths["project"], default=default,
        models={**settings_models(paths["settings"]), **run_models.load(spec)}, checkout=None)


def pending(ctx):
    """Return the uncommitted files of the work tree that the plan declares: what a printed `git add` names."""
    declared = quick_build.declared_files(read_text(ctx.plan))
    out = git(ctx.repo, "status", "--porcelain", "-z", "--untracked-files=all")
    return [name for name in (entry[3:] for entry in out.split("\0") if entry) if name in declared]


def note_untracked(spec, repo):
    """Keep, once, the names of the untracked files there at open; never a secret-named one."""
    held = os.path.join(spec, ".run", AT_OPEN)
    if not os.path.exists(held):
        write_atomic(held, "\0".join(name for name in untracked(repo) if not secret_paths([name])))


def new_since_open(ctx):
    """Return the untracked files that appeared during the run and the plan does not declare, to be named, never
    refused. What was there at the start stays unnamed, and so does a secret-named file."""
    held = os.path.join(ctx.spec, ".run", AT_OPEN)
    if not os.path.exists(held):
        return []
    known = set(read_text(held).split("\0")) | quick_build.declared_files(read_text(ctx.plan))
    return [name for name in untracked(ctx.repo) if name not in known and not secret_paths([name])]


def words(names):
    """Return file names as shell words."""
    return " ".join(shlex.quote(name) for name in names)


def title(ctx):
    """Return the title of spec.md, with nothing a quoted shell word cannot hold."""
    found = re.search(r"(?m)^# Spec [^:\n]*:\s*(.+)$", read_text(os.path.join(ctx.spec, "spec.md")))
    return re.sub(r"[^\w .,:/()+-]", "", found.group(1) if found else ctx.feature).strip()


def subject(ctx, what=""):
    """Return `[type]: [feature] [what][title]`, the type from the plan's task."""
    found = re.search(r"(?m)^\s*-\s*Type:\s*(\w+)", read_text(ctx.plan))
    return f"{found.group(1) if found else 'feat'}: {ctx.feature} {what}{title(ctx)}"


def open_notes(ctx):
    """Return the non-blocking notes of the saved reviews, for a `done` that names none, or `none`."""
    notes = []
    for found in sorted(glob.glob(os.path.join(glob.escape(ctx.spec), ".run", "handoff", "*", "findings-*.md"))):
        notes += [line.strip().removeprefix("non-blocking:").strip() for line in read_text(found).splitlines()
                  if line.strip().startswith("non-blocking:")]
    notes = list(dict.fromkeys(notes))
    return f"{len(notes)}: " + "; ".join(notes) if notes else "none"


def commit_line(ctx, names, message, then):
    """Return the one line that stages, checks, commits and goes on; the gate's hook reads all of it."""
    return " && ".join(["git add -- " + names, command("loop_gate.py", "check", "commit"),
                        f"git commit -s -m '{message}'", stage_command(then)])


def commit_specs(ctx, word, *names):
    """Commit the named files of the spec folder in the specs repo, directly on its branch, and push when it can."""
    files = [os.path.join(ctx.spec, name) for name in names]
    files = [path for path in files if os.path.exists(path)]
    if not files or not os.path.isdir(os.path.join(ctx.specs, ".git")):
        return
    git(ctx.specs, "add", "--", *files)
    if not git(ctx.specs, "status", "--porcelain", "--", *files).strip():
        return
    message = loop_paths.subject("notes", project=ctx.project, feature=ctx.feature, what=word)
    git(ctx.specs, "commit", "-q", "-s", "-m", message, "--", *files)
    if git(ctx.specs, "remote").strip():
        push = process(["git", "-C", ctx.specs, "push", "-q"], ctx.specs)
        if push.returncode:
            print(f"specs repo: push refused ({push.stderr.strip()[:200]}); pull --no-rebase there and push again")


def progress(ctx, stage):
    """Render progress.md for the stage, as every stage of the loop does."""
    run("collect_run_summary.py", "progress", ctx.spec, "--repo", ctx.repo, "--render", "--stage", stage,
        repo=ctx.repo)


def events(ctx, kind, **match):
    """Return the run log's events of a kind that hold these fields."""
    import collect_run_summary_log as log
    return [event for event in log.load_or_empty(ctx.spec) if event["kind"] == kind
            and all(event.get(key) == value for key, value in match.items())]


def record(ctx, *words):
    """Record one event in the run log; stop when it is refused."""
    code, out = run("collect_run_summary.py", "record", ctx.spec, *words, repo=ctx.repo)
    if code:
        stop(out.strip())
