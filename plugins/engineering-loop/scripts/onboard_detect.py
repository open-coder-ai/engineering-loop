"""First-run detection: the repo's own commands, default branch, remote and CI, each command run once, said plainly."""
import json
import os
import re
import signal
import subprocess

import loop_paths
import loop_run_ended

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "detect_commands.json")
MARK_DEFAULT = "default: written by setup, change it any time"
NOT_RUN = ("install",)  # changes the machine and needs the network: detected and written, never run by setup


def table():
    """Return the facts file (rules, CI markers, defaults, timeout)."""
    with open(DATA, encoding="utf-8") as handle:
        return json.load(handle)


def text_of(root, name):
    """Return a repo file's text, or '' when it is absent or unreadable."""
    try:
        with open(os.path.join(root, name), encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError:
        return ""


def holds(root, rule):
    """Return the file that makes a rule's condition true (or the rule's own marker), else None."""
    if "npm_script" in rule:
        try:
            script = json.loads(text_of(root, "package.json") or "{}").get("scripts", {}).get(rule["npm_script"], "")
        except (ValueError, AttributeError):
            return None
        return "package.json" if script and "no test specified" not in script else None
    if "make_target" in rule:
        text = text_of(root, "Makefile") or text_of(root, "makefile")
        return "Makefile" if re.search(rf"^{re.escape(rule['make_target'])}\s*:", text, re.MULTILINE) else None
    if "contains" in rule:
        return next((name for name in rule["in"] if rule["contains"] in text_of(root, name)), None)
    return rule["file"] if os.path.exists(os.path.join(root, rule["file"])) else None


def ended(command, root, seconds, env):
    """Run a command line; when the time runs out end what it started too (a watcher stays otherwise), and raise."""
    held = loop_run_ended.job()  # Windows: what the shell starts joins it before the shell runs
    with subprocess.Popen(command, shell=True, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                          encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, env=env,
                          creationflags=held.flags, start_new_session=os.name != "nt") as started:
        try:
            held.adopt(started)
            out, err = started.communicate(timeout=seconds)
        finally:
            if started.poll() is None:
                if os.name != "nt":
                    os.killpg(started.pid, signal.SIGKILL)
                started.kill()
            held.end()
            held.close()
    return subprocess.CompletedProcess(command, started.returncode, out, err)


def telling(lines):
    """Return the five lines that say why: Gradle's last lines never do, its reason stands under a heading."""
    at = next((number for number, line in enumerate(lines) if line.startswith("* What went wrong:")), None)
    return lines[-5:] if at is None else lines[at:at + 5]


def build_command(root):
    """Return the command the project's own files name for building, or ""."""
    return next((rule["command"] for rule in table()["build"] if holds(root, rule) and (
        "with" not in rule or os.path.exists(os.path.join(root, rule["with"])))), "")


def run_once(command, root, seconds, tail=None, env=None):
    """Run a command once in the repo; return (passed, one line saying how it ended). tail takes its last lines."""
    try:
        done = ended(command, root, seconds, None if env is None else {**os.environ, **env})
    except subprocess.TimeoutExpired:
        return False, f"did not finish in {seconds} seconds"
    except OSError as error:
        return False, f"could not start: {error}"
    if tail is not None:
        tail += [line[:160] for line in telling((done.stdout + done.stderr).strip().splitlines())]
    if done.returncode == 0:
        return True, "passed"
    last = ((done.stderr or done.stdout).strip().splitlines() or [""])[-1][:120]
    return False, f"failed (exit {done.returncode})" + (f": {last}" if last else "")


def commands(root, runner=run_once, try_commands=False):
    """Return {label: {command, source, state, said}} for install, unit and lint. Nothing is run unless try_commands
    (the person said yes: the commands come from the repo's own files); then unit and lint run once."""
    import onboard_short  # here: it imports this module
    facts, found = table(), {}
    offered = onboard_short.candidates(root)  # the short setup's table: one way to find the test command for both
    if offered:
        found["unit"] = dict(offered[0])
    for rule in facts["rules"]:
        label = rule["label"]
        source = holds(root, rule)
        if label not in found and source:
            found[label] = {"command": rule["command"], "source": source}
    for label, one in found.items():
        if label in NOT_RUN:
            one.update(state="unrun", said="not run here: it changes this machine")
        elif not try_commands:
            one.update(state="unrun", said="not run yet: it runs once after your yes")
        else:
            passed, said = runner(one["command"], root, facts["run_timeout_seconds"])
            one.update(state="passed" if passed else "failed", said=said)
    if "unit" in found:
        import onboard_suites  # here: it reads this module's rules
        found["unit"]["more"] = onboard_suites.tried(root, found["unit"]["command"], runner if try_commands else None,
                                                     facts["run_timeout_seconds"])
    return found


def ci_names(root):
    """Return the names of the repo's CI: GitHub Actions workflow names, else another system's name, else []."""
    folder = os.path.join(root, ".github", "workflows")
    names = []
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if name.endswith((".yml", ".yaml")):
            named = re.search(r"^name:\s*['\"]?([^'\"\n#]+)", text_of(root, f".github/workflows/{name}"), re.MULTILINE)
            names.append(named.group(1).strip() if named else name)
    return names or [one["name"] for one in table()["ci"] if os.path.exists(os.path.join(root, one["file"]))][:1]


def git_facts(root, default_branch):
    """Return (default branch, whether an origin remote exists); the remote's address is never recorded."""
    return default_branch, bool(loop_paths.git(root, "remote", "get-url", "origin"))


def detect(root, default_branch, try_commands=False, runner=run_once):
    """Return everything first-run setup could work out about a repo, with the commands run once."""
    branch, origin = git_facts(root, default_branch)
    return {"commands": commands(root, runner, try_commands), "branch": branch, "origin": origin, "ci": ci_names(root)}


def detect_and_say(root, default_branch, try_commands=False):
    """Return detect()'s result after printing what it found, one line each, for the run's own output."""
    found = detect(root, default_branch, try_commands)
    print("\n".join("onboard: " + one for one in report(found)))
    return found


def report(found):
    """Return the plain lines saying what was detected, what each command did and what could not be."""
    lines = [f"detected: default branch {found['branch']}; remote origin: {'yes' if found['origin'] else 'none'}; "
             f"CI: {', '.join(found['ci']) or 'none found'}"]
    labels = table()["labels"]
    for key, name in labels.items():
        one = found["commands"].get(key)
        lines.append(f"{name}: " + (f"`{one['command']}` (from {one['source']}): {one['said']}" if one else
                                    "no command found in the repo's own files"))
        lines += [f"{name}, a further suite: `{more['command']}` (from {more['source']}): {more['said']}"
                  + ("; it is not saved, and each run's end says it was not run" if more["state"] == "failed" else "")
                  for more in (one or {}).get("more", [])]
    return lines


def unsettled(found):
    """Return [(label, why)] for each test or lint command not found or not working: the ones setup cannot default."""
    labels, out = table()["labels"], []
    for key in ("unit", "lint"):
        one = found["commands"].get(key)
        if one is None:
            out.append((labels[key], "no command found in the repo's own files"))
        elif one["state"] == "failed":
            out.append((labels[key], f"`{one['command']}` {one['said']}"))
    return out


PERMISSIONS = (
    "The loop will ask your tool for these permissions, so you are not surprised by a prompt:\n"
    "- a hook that reads each shell command and each file write before it runs, and refuses unsafe ones (a push or\n"
    "  merge into the default branch, an approval, a force-push); it only reads, it changes nothing;\n"
    "- a hook that records which sub-agent started and finished, in the run's own log;\n"
    "- optional git hooks in this clone (commit, merge, push) that check what is actually committed; they are\n"
    "  installed only if you say yes, and are silent off a loop branch;\n"
    "- running this repo's test and lint commands, and git and read-only gh calls on the specs repo and this repo."
)


def question(found, models_given):
    """Return the one short message to the person: only what could not be detected or defaulted, or '' for none."""
    asked = [] if models_given else ["the model for each of explore, write, review and lead (never assumed; "
                                     "a small, a mid and the strongest model is the usual choice)"]
    asked += [f"a working command for {label} ({why})" for label, why in unsettled(found)]
    waiting = [f"`{each['command']}`" for key in ("unit", "lint") if (one := found["commands"].get(key))
               for each in (one, *one.get("more", [])) if each["state"] == "unrun"]
    if waiting:
        asked.append(f"your yes to run {' and '.join(waiting)} once (they come from this repo's own files)")
    return ("Setup needs only: " + "; ".join(asked) + ".") if asked else ""


def explain(found, models_given):
    """Return the text of `onboard.py detect`: what was found, the permissions, and the one short message."""
    return "\n".join([*report(found), PERMISSIONS,
                      question(found, models_given) or "Setup needs nothing more from you."])
