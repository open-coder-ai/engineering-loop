"""The base of preflight: its folder, its text readers and the one bounded way it runs a command."""
import os
import subprocess

import interpreter
import loop_paths
import project_run


HERE = os.path.dirname(os.path.abspath(__file__))
NO_LIMIT = 10 ** 8  # seconds: a call with no timeout still goes through the same bounded wait


class CouldNot(Exception):
    """The check could not run at all: exit 2."""


def raw(text, label):
    """Return a preflight.md line's value without its comment, or None when the line is missing."""
    return project_run.field(text, label)


def plain(value):
    """Return a value without the brackets and backticks of a template placeholder."""
    return (value or "").strip("[]` ").strip()


def unnamed(value):
    """Say whether a list line names nothing: empty, none, or a template placeholder."""
    return plain(value).lower() in ("", "none", "n/a", "-") or plain(value).lower().startswith(("name,", "names only"))


def read(path):
    """Return a file's text, or None when it cannot be read."""
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return None


def run(argv, cwd, timeout=120, env=None, shell=False):
    """Run a command with no input in its own process group; return (exit code, output), or (None, the reason). A
    `timeout` of None is no limit."""
    wait = NO_LIMIT if timeout is None else timeout
    flags = {"start_new_session": True} if os.name != "nt" else {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    made = set(loop_paths.SNAPSHOTS)
    if not shell:
        try:  # git and programs run in a specs repo: loop_paths' rules; git runs on a snapshot of the repo's git folder
            with loop_paths.within_deadline(timeout):  # the lock wait counts against this call's own limit
                argv, env = loop_paths.harden(argv, cwd, env, snapshot="lenient")
        except loop_paths.NotSet as error:
            return None, str(error)
        except subprocess.TimeoutExpired:
            return None, f"it did not finish in {timeout} seconds"
    end, finished = loop_paths.ender(made), []
    try:
        try:
            started = None if shell else interpreter.started(argv) or interpreter.agent_image(argv, cwd)
            process = subprocess.Popen(argv, executable=started, cwd=cwd, stdin=subprocess.DEVNULL,
                                       stdout=subprocess.PIPE,
                                       stderr=subprocess.STDOUT, text=True,
                                       encoding="utf-8", errors="replace", env=env, shell=shell,
                                       **flags)
        except FileNotFoundError:
            return None, f"{argv if shell else argv[0]} is not installed"
        except OSError as error:
            return None, error.strerror or "it could not start"
        try:
            out, _ = project_run.communicate(process, wait)
        except subprocess.TimeoutExpired:
            project_run.end_group(process)
            try:
                process.communicate(timeout=project_run.GRACE)
            except subprocess.TimeoutExpired:
                pass
            return None, f"it did not finish in {timeout} seconds"
        project_run.end_group(process, grace=False)
        finished.append(True)
        return process.returncode, out
    finally:
        try:
            end(bool(finished))
        except loop_paths.NotSet:
            pass  # a read-only question: what the snapshot would have synced is dropped


def no_gh(ctx):
    """Say whether the default `gh` is absent from PATH; a `--gh` the person named that fails is not this."""
    return ctx["gh"] == ["gh"] and interpreter.present("gh") is None


def no_origin(repo):
    """Say what is missing when origin is: 'no remote' for a repo with none, else 'no origin remote'."""
    return "no remote" if not (loop_paths.git(repo, "remote") or "").split() else "no origin remote"


def approve_hint():
    """Return what a person runs to approve a project folder again."""
    script = os.path.join(HERE, "check_backlog.py")
    return interpreter.script_command(script, "approve <project folder> --by <name>")
