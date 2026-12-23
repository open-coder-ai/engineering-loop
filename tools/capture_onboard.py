"""Capture real output for the video kit: `onboard.py` doctor, status and the one-command setup, run in a throwaway
folder with a stand-in gh that answers as a demo account, and the gate's refusal of a command.
Usage: python3 tools/capture_onboard.py            prints the onboard captures as JSON
       python3 tools/capture_onboard.py gate CMD   prints the gate's refusal of the command CMD
(tools/make_videos.mjs calls it; tests/test_videos.py compares it)"""
import json
import os
import pathlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "plugins", "engineering-loop", "scripts")
MODELS = ["--model-explore", "m-1", "--model-write", "m-2", "--model-review", "m-3", "--model-lead", "m-4"]
GH = ("import sys\nargs = ' '.join(sys.argv[1:])\nfor prefix, text in %r:\n    if args.startswith(prefix):\n"
      "        if text is None:\n            sys.exit(1)\n        print(text)\n        sys.exit(0)\nsys.exit(1)\n")
VERSION = re.compile(r"\d+(\.\d+)+")


def stand_in_gh(folder, rules):
    """Write a gh that answers by the first rule whose prefix starts its arguments, or exits 1; return nothing."""
    os.makedirs(folder)
    path = os.path.join(folder, "gh")
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(f"#!{sys.executable}\n" + GH % (list(rules),))
    os.chmod(path, 0o700)
    if os.name == "nt":
        with open(path + ".cmd", "w", encoding="utf-8") as handle:
            handle.write(f'@"{sys.executable}" "{path}" %*\r\n')


def remove(path):
    """Remove a throwaway folder; a read-only file (git's objects on Windows) is made writable and tried again."""
    def retry(function, failed, _error):
        os.chmod(failed, stat.S_IWRITE)
        function(failed)
    shutil.rmtree(path, **{"onexc" if sys.version_info >= (3, 12) else "onerror": retry})


def bare(top, name, env):
    """Make an empty bare repository the loop's git may use as a remote, and return its path."""
    path = os.path.join(top, name)
    subprocess.run(["git", "init", "-q", "--bare", path], check=True, env=env)
    code = "import sys; sys.path.insert(0, sys.argv[1]); import loop_paths; loop_paths.allow_local_remote(sys.argv[2])"
    subprocess.run([sys.executable, "-c", code, SCRIPTS, path], check=True, env=env)
    return path


def onboard(project, env, *args):
    """Run onboard.py in the project folder and return its output, stdout then stderr."""
    done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "onboard.py"), *args], cwd=project, env=env,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    return (done.stdout + done.stderr).strip()


def capture():
    """Return {"doctor": text, "status": text, "run": text}: the real output, the folder shown as ~."""
    top = os.path.realpath(tempfile.mkdtemp(prefix="capture-"))
    try:
        home = os.path.join(top, "home")
        project = os.path.join(home, "my-app")
        os.makedirs(project)
        config = os.path.join(home, ".gitconfig")
        env = {**os.environ, "HOME": home, "USERPROFILE": home, "GIT_CONFIG_GLOBAL": config,
               "ENGINEERING_LOOP_HOME": os.path.join(top, "loop-home"), "ENGINEERING_LOOP_MARKETPLACE_URL":
               pathlib.Path(ROOT, "plugins", "engineering-loop", ".claude-plugin", "plugin.json").as_uri()}
        with open(config, "w", encoding="utf-8") as handle:
            handle.write("[user]\n\tname = Demo\n\temail = demo@example.com\n")
        repos = {name: bare(top, f"{name}.git", env) for name in ("my-app-specs", "my-app")}
        stand_in_gh(os.path.join(top, "bin"), [("api user", "demo"), ("api repos/", None)] + [
            (f"api -X POST user/repos -f name={name}", path) for name, path in repos.items()])
        env["PATH"] = os.path.join(top, "bin") + os.pathsep + env["PATH"]
        out = {"doctor": onboard(project, env, "doctor"), "status": onboard(project, env, "status")}
        out["run"] = onboard(project, env, "run", "--git-init", "--remote", "github", "--project-remote", "github",
                             *MODELS)
        return {key: text.replace(home, "~").replace(top, "~") for key, text in out.items()}
    finally:
        remove(top)


def gate_refusal(command):
    """Return the real refusal of the gate hook for one Bash command, run in an empty git folder shown as `project`."""
    sandbox = os.path.realpath(tempfile.mkdtemp(prefix="gate-"))
    try:
        subprocess.run(["git", "init", "-q", "-b", "main", sandbox], check=True)
        event = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": sandbox})
        done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "loop_gate.py"), "hook"], input=event, cwd=sandbox,
                              capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
        reason = json.loads(done.stdout.strip().splitlines()[0])["hookSpecificOutput"]["permissionDecisionReason"]
        return reason.replace(sandbox, "project")
    finally:
        remove(sandbox)


def masked(text):
    """Return text as compared between machines: the platform, interpreter and git lines blanked whole (their words
    and states differ on Windows and macOS), a passing shell line (Windows only) dropped, version numbers blanked, and
    the folder separator made a slash."""
    text = re.sub(r"^(doctor: )\w+(: (?:platform|interpreter|git): ).*$", r"\1*\2X", text, flags=re.M)
    text = re.sub(r"^doctor: pass: shell: .*\n", "", text, flags=re.M)  # a line doctor prints on Windows only
    return VERSION.sub("N", text.replace("\\", "/"))


if __name__ == "__main__":
    if sys.argv[1:2] == ["gate"]:
        sys.stdout.write(gate_refusal(sys.argv[2]))
    else:
        json.dump(capture(), sys.stdout, indent=1)
        print()
