"""Where a dry run keeps its files: the sandbox's own loop home, and in the person's own loop home the record that
proves start made a sandbox and the pointer to the last one."""
import contextlib
import json
import os
import tempfile

import check_backlog
import loop_paths
import person_step
from gate_base_files import replace_waiting
from dry_run_agent import MARKER

RUNNING = "running"  # last_report of a run that started and has not reported
SANDBOXES = loop_paths.DRY_RUN_RECORD
LAST = "dry-run.json"  # the pointer to the last sandbox started, in the person's own loop home
HOME_FOLDER = "loop-home"  # in the sandbox: its own loop home (checkouts, grants, records, hook logs)


class Stop(Exception):
    """The dry run could not be set up, reported or cleaned."""


def sandbox_home(sandbox):
    """Return the sandbox's own loop home: the folder every session in the sandbox gets as ENGINEERING_LOOP_HOME."""
    return os.path.join(sandbox, HOME_FOLDER)


PERSON_HOME = []  # the person's own loop home, as they have it, held while a command runs inside a sandbox's home


@contextlib.contextmanager
def inside_home(sandbox):
    """Run with the sandbox's own loop home as ENGINEERING_LOOP_HOME (the variable every session in it gets), so the
    work state a dry run reads and writes there (checkouts, grants, hook logs, state) is the sandbox's, not the
    person's. The person's own home is still named by person_home(): the proof that start made a sandbox is there."""
    held = os.environ.get(loop_paths.ENV_HOME)
    outermost = not PERSON_HOME
    if outermost:
        PERSON_HOME.append(loop_paths.home())
    os.environ[loop_paths.ENV_HOME] = sandbox_home(sandbox)
    try:
        yield
    finally:
        if held is None:
            os.environ.pop(loop_paths.ENV_HOME, None)
        else:
            os.environ[loop_paths.ENV_HOME] = held
        if outermost:
            PERSON_HOME.clear()


def person_home():
    """Return the person's own loop home (ENGINEERING_LOOP_HOME as they have it, else ~/.engineering-loop): where start
    keeps the record that proves it made a sandbox, and the pointer to the last one. Never a folder in a sandbox."""
    return PERSON_HOME[0] if PERSON_HOME else loop_paths.home()


def last_path():
    """Return the file that names the last sandbox started: in the person's own loop home, beside the record."""
    return os.path.join(person_home(), LAST)


def read_last():
    """Return the last sandbox the pointer names, None when there is none; stop when it is a link or unreadable."""
    path = last_path()
    try:
        flags = os.O_RDONLY | (os.O_NOFOLLOW if os.name != "nt" else 0)  # a link at the pointer is refused
        with os.fdopen(os.open(path, flags), encoding="utf-8") as handle:
            found = json.load(handle).get("last")
    except FileNotFoundError:
        return None
    except (OSError, ValueError, AttributeError) as error:  # a link (ELOOP) or a corrupt file
        raise Stop(f"{path} is a link or unreadable ({error.__class__.__name__}); name the sandbox") from error
    if os.path.islink(path) or not isinstance(found, str):
        raise Stop(f"{path} is a link or unreadable; name the sandbox instead")
    return found


def remember(sandbox):
    """Record the last sandbox started (or forget it): a temp file in the person's home, then a rename over the
    pointer, so a link left at the pointer's path is replaced and never followed."""
    path = last_path()
    if sandbox is None:
        if os.path.lexists(path):
            os.remove(path)
        return
    os.makedirs(person_home(), exist_ok=True)
    handle, temp = tempfile.mkstemp(prefix=LAST + ".", dir=person_home())
    with os.fdopen(handle, "w", encoding="utf-8") as out:
        json.dump({"last": sandbox}, out)
        out.write("\n")
    replace_waiting(temp, path)


def read_record(folder):
    """Return {real path: entry} of the sandboxes start made, from the record in a loop home; {} only when the file is
    absent, else stop."""
    path = os.path.join(folder, SANDBOXES)
    if os.path.islink(path):
        raise Stop(f"{path} is a link; refusing to read or replace it")
    try:
        with open(path, encoding="utf-8") as handle:
            found = json.load(handle)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise Stop(f"{path} is unreadable ({error.__class__.__name__}); refusing to replace it") from error
    if not isinstance(found, dict):
        raise Stop(f"{path} is not a table of sandboxes; refusing to replace it")
    return found


def sandbox_record():
    """Return the record of the loop home the command runs in: a sandbox's own inside it (the copy the gate reads for
    its sessions), the person's outside it. clean and the report trust only person_record()."""
    return read_record(loop_paths.home())


def inside_a_sandbox(folder):
    """Say whether a folder is in a dry-run sandbox: it or a folder above it holds the sandbox marker."""
    real = os.path.realpath(folder)
    while not os.path.exists(os.path.join(real, MARKER)):
        if os.path.dirname(real) == real:
            return False
        real = os.path.dirname(real)
    return True


def person_record():
    """Return the record in the person's own loop home: written by start, outside every sandbox, the only proof clean
    takes that this machine's dry_run.py made a sandbox."""
    return read_record(person_home())


def write_record(folder, sandbox, entry):
    """Add an entry (or remove it, None) for a sandbox in the record of a loop home folder."""
    with loop_paths.exclusive(folder, "the dry-run sandbox record"):
        found = read_record(folder)
        if entry is None:
            found.pop(sandbox, None)
        else:
            found[sandbox] = entry
        loop_paths.replace_record(os.path.join(folder, SANDBOXES), json.dumps(found, indent=1) + "\n")


def record_sandbox(sandbox, token, lead="driver", project=None):
    """Add (token) or remove (None) a sandbox in the person's own record, outside the sandbox; start also puts a copy
    in the sandbox's own home, which the gate reads for its sessions and which clean does not trust.

    The record also holds who leads it, as the person passed it to start: a session in the sandbox can rewrite the
    sandbox's marker file, so the report reads the lead from here. A started run is "running" until a report
    overwrites it, so a run cut off or never reported is kept like a failed one."""
    entry = None if token is None else {"token": token, "parent": os.path.dirname(sandbox), "lead": lead,
                                        "project": project, "last_report": RUNNING}
    write_record(person_home(), sandbox, entry)
    if token is not None:
        write_record(loop_paths.home(), sandbox, entry)
        loop_paths.allow_local_remote(os.path.join(sandbox, "origin.git"))  # the one local remote git may use


def in_home(sandbox, function, *args):
    """Return function(*args) run inside the sandbox's own loop home."""
    with inside_home(sandbox):
        return function(*args)


def refuse_failed(sandbox, failed_too, untouched=False):
    """Stop when the sandbox's last report failed or never came, unless --failed-too: such a run is evidence. A run that
    never reported in a sandbox nothing was done in (untouched: it differs in nothing from what start built, which the
    person's own record holds) has none. A failed report always keeps its sandbox."""
    last = person_record().get(sandbox, {}).get("last_report")
    if last in ("fail", RUNNING) and not failed_too and not (last == RUNNING and untouched):
        what = "a failed dry run" if last == "fail" else "a dry run that never reported (cut off, or not finished)"
        raise Stop(f"{sandbox} has {what}, which is evidence: left alone; a person removes it with "
                   "clean --failed-too")


def remember_gone(sandbox):
    """Forget the last-started pointer when it names the sandbox that was just removed; a pointer that is a link or
    corrupt is left as it is and never stops the clean."""
    try:
        ours = read_last() is not None and os.path.realpath(read_last()) == sandbox
    except Stop:
        return
    if ours:
        remember(None)


def step_refused(args):
    """Return the refusal line when an agent's shell runs `clean --failed-too` with no grant from the permission
    prompt (a person's step), else None."""
    signal = check_backlog.agent_signal() if args.failed_too else None
    why = person_step.use_grant("dry_run.py", getattr(args, "argv", [])) if signal else None
    return person_step.refusal("clean --failed-too", signal, why) if why else None

