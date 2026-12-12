"""The report-only probes of preflight: who owns the loop home, what a session's launch can write, and the verdict."""
import errno
import json
import os
import subprocess
import sys

import loop_paths
import project_run
import suite_clone
import verify_box
from preflight_base import HERE, plain, raw
from preflight_probe import probe_writable, run_is_live


NO_UID = "unmeasured (no uid on this platform)"
DETECTION = "detection, not enforcement: this reports the identity preflight runs as, not an item session's"
LAUNCH_SECONDS = 20  # the one probe child started through the session launch path
LAUNCH_DETECTION = ("detection, not enforcement: one small probe child, not an agent session, started with the "
                    "session's environment, folder and uid")
# The probe child's whole program (a fixed string: never an agent or a model). It makes one uniquely named file with
# O_EXCL in each folder it is given (name, folder pairs), removes it, and prints the results and its environment names.
LAUNCH_CODE = """import errno, json, os, sys, uuid
out = {}
for name, folder in zip(sys.argv[1::2], sys.argv[2::2]):
    path = os.path.join(folder, ".preflight-probe-%d-%s" % (os.getpid(), uuid.uuid4().hex))
    try:
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    except OSError as error:
        out[name] = "not writable (%s)" % errno.errorcode.get(error.errno, "OSError")
        continue
    try:
        os.unlink(path)
        out[name] = "writable"
    except OSError as error:
        out[name] = "writable (probe file %s not removed: %s)" % (path, errno.errorcode.get(error.errno, "OSError"))
print(json.dumps({"results": out, "env": sorted(os.environ)}))
"""


def uid_line():
    """Return the loop home's owner uid and mode against this process's effective uid; never a verdict."""
    home = loop_paths.home()
    if not hasattr(os, "geteuid") or os.name == "nt":
        return f"state loop home owner: {NO_UID}"
    try:
        info = os.stat(home)
    except OSError as error:
        return f"state loop home owner: unmeasured (loop home not read: {errno.errorcode.get(error.errno, 'OSError')})"
    same = "the same uid as preflight" if info.st_uid == os.geteuid() else "another uid than preflight"
    return (f"state loop home owner: {same} (owner uid {info.st_uid}, euid {os.geteuid()}), "
            f"mode {info.st_mode & 0o7777:04o}")


def run_launch_child(ctx, folders):
    """Start the probe child as an item session is started (its environment, folder, group and uid); return
    (results by name, environment names) or (None, why). Never a verdict; the child is ended at LAUNCH_SECONDS."""
    try:
        found = project_run.read_preflight(ctx["pre"])
        named = plain(raw(ctx["pre"], "Agent tool")).split(" ")[0].lower()
        agent = ctx["agent"] or (named if named in (project_run.read_json(project_run.HEADLESS) or {}) else "claude")
        session = {"agent": agent, "agent_command": ctx["agent_command"], "cfg": {"session_env": found["session_env"]},
                   "specs": os.path.dirname(ctx["folder"]), "commands": project_run.allowed_commands(ctx["pre"]),
                   "work": ctx.get("work"), "production": ctx["root"], "layout": ctx.get("layout")}
        env = project_run.launch_environment(session, None)
        cwd = project_run.session_folder(session)
    except (project_run.Refused, KeyError, OSError) as error:
        return None, f"the session's launch could not be built: {error}"
    argv = [sys.executable, "-c", LAUNCH_CODE] + [word for pair in folders for word in pair]
    flags = {"start_new_session": True} if os.name != "nt" else {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    try:
        process = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", env=env,
                                   **flags)
    except OSError as error:
        return None, f"the probe child could not be started: {error.strerror or type(error).__name__}"
    project_run.join_job(process)
    try:
        out, _ = project_run.communicate(process, LAUNCH_SECONDS)
        project_run.end_group(process, grace=False)
    except subprocess.TimeoutExpired:
        project_run.end_group(process)
        return None, f"the probe child did not finish in {LAUNCH_SECONDS} s and was ended"
    except BaseException:
        project_run.end_group(process)
        raise
    finally:
        for pipe in (process.stdout, process.stderr):
            pipe.close()
    try:
        data = json.loads(out)
        if process.returncode != 0 or not isinstance(data["results"], dict):
            raise ValueError
        return {key: str(value) for key, value in data["results"].items()}, [str(name) for name in data["env"]]
    except (ValueError, KeyError, TypeError):
        return None, f"the probe child exited {process.returncode} without a result"


def launch_lines(ctx):
    """Return the report-only lines on what a session's launch can write in the loop home and the plugin directory,
    measured by one probe child. The plugin directory is not written while a run is live. Nothing without a
    preflight context; never changes the exit code."""
    if not all(key in ctx for key in ("pre", "root", "folder", "agent", "agent_command")):
        return []
    probes = [("loop home", loop_paths.home()), ("plugin directory", os.path.dirname(HERE))]
    results = {}
    ask = []
    for name, folder in probes:
        if not os.path.isdir(folder):
            results[name] = "unmeasured (folder does not exist)"
        elif name == "plugin directory" and run_is_live():
            results[name] = "unmeasured (a run is live: a probe file would change the plugin pin)"
        else:
            ask.append((name, folder))
    names = None
    if ask:
        found, names = run_launch_child(ctx, ask)
        for name, _ in ask:
            if found is None:
                results[name] = f"unmeasured ({names})"
            else:
                result = found.get(name, "unmeasured (the probe child did not report it)")
                if name == "plugin directory" and result.startswith("writable (probe file"):
                    result += "; the plugin pin will no longer match until it is deleted"
                results[name] = result
    lines = [f"state probe from session launch {name}: {results[name]}" for name, _ in probes]
    lines.append("state probe from session launch environment (names only): "
                 + (", ".join(names) if isinstance(names, list) else "unmeasured (no child ran)"))
    measured = [result for result in results.values() if not result.startswith("unmeasured")]
    writable = [result for result in measured if result.startswith("writable")]
    lines.append(f"state probe from session launch summary: {len(writable)} of {len(probes)} writable, "
                 f"{len(probes) - len(measured)} unmeasured; {LAUNCH_DETECTION}")
    return lines


def separation_lines(ctx):
    """Return the report-only lines on whether the loop's own state is separated from this identity: the loop home's
    owner, create-and-delete probes in the loop home, the specs folder and the plugin directory, context facts as
    names or flags (never values) and one summary line. Never changes the exit code."""
    probes = [("loop home", loop_paths.home()), ("specs folder", ctx.get("folder")),
              ("plugin directory", os.path.dirname(HERE))]
    results = [probe_writable(folder, name == "plugin directory") if folder else "unmeasured (not known)"
               for name, folder in probes]
    lines = [uid_line()] + [f"state probe {name}: {result}" for (name, _), result in zip(probes, results)]
    landlock, why = verify_box.available()
    names = suite_clone.dropped()
    lines.append("state context: CLAUDE_CODE_REMOTE " + ("set" if "CLAUDE_CODE_REMOTE" in os.environ else "not set")
                 + "; credential names in the environment (suite_clone.dropped): " + (", ".join(names) or "none")
                 + "; Landlock " + ("available" if landlock else f"not available ({why})"))
    if any(result.startswith("writable") for result in results):
        verdict = "not separated"
    elif all(result.startswith("not writable") for result in results):
        verdict = "separated"
    else:
        verdict = "unmeasured"
    return lines + launch_lines(ctx) + [f"separation: {verdict}; {DETECTION}"]
