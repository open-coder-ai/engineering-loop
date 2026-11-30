"""Gate differential harness: run a command through real bash in a Linux namespace with no network.

Inside it every git binary, sudo, watch and script is a stand-in (diff_standin), the production and specs repos are
read-only, and no real git can run. Needs root and unshare(1). Returns the calls the stand-ins recorded.
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
LOG = "/opt/a1/log"  # the stand-ins write here; each command binds its own log file onto it
STANDINS = ("git", "sudo", "watch", "script", "time", "gh")  # gh records its argv, as git does
SETUP = r'''set -e
mount --bind "$A1_BIN/git" /usr/bin/git
mount --bind "$A1_CORE" /usr/lib/git-core
for t in sudo watch script; do if [ -e "/usr/bin/$t" ]; then mount --bind "$A1_BIN/$t" "/usr/bin/$t"; fi; done
mount --bind "$A1_LOG" /opt/a1/log
for d in "$A1_PROD" "$A1_SPECS"; do mount --bind "$d" "$d"; mount -o remount,bind,ro "$d"; done
cd "$A1_PROD"
exec bash -c "$A1_CMD"
'''


def launcher(path, name, work):
    """Write a stand-in launcher for a program name."""
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(f'#!/bin/sh\nA1_WORK="{work}" exec {sys.executable} -I {HERE}/diff_standin.py {name} "$@"\n')
    os.chmod(path, 0o755)


def prepare(work):
    """Create bin/ (first on PATH) and git-core/ (bound over /usr/lib/git-core); return (builtins, externals)."""
    folders = {name: os.path.join(work, name) for name in ("bin", "git-core")}
    for folder in folders.values():
        os.makedirs(folder, exist_ok=True)
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    if not os.path.exists(LOG):
        open(LOG, "w", encoding="utf-8").close()
    for name in STANDINS:
        launcher(os.path.join(folders["bin"], name), name, work)
    core = sorted(name for name in os.listdir("/usr/lib/git-core") if name.startswith("git"))
    for name in core:
        launcher(os.path.join(folders["git-core"], name), name, work)
    builtins = set(subprocess.run(["/usr/bin/git", "--list-cmds=builtins"], capture_output=True, text=True,
                                  check=True).stdout.split())
    externals = {name[4:] for name in core if name.startswith("git-")} - builtins
    with open(os.path.join(work, "builtins.txt"), "w", encoding="utf-8") as handle:
        handle.write("\n".join(sorted(builtins)))
    return builtins, externals


def run(command, fx, work, timeout=15):
    """Run the command in bash inside the namespace; return (records, exit code or 'timeout', stderr tail)."""
    bin_dir = os.path.join(work, "bin")
    with tempfile.NamedTemporaryFile("w", delete=False, dir=work, suffix=".log") as log:
        path = log.name
    env = {"PATH": bin_dir + ":/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
           "HOME": os.path.join(fx["root"], "home"), "LANG": "C.UTF-8", "A1_BIN": bin_dir,
           "A1_CORE": os.path.join(work, "git-core"), "A1_LOG": path, "A1_PROD": fx["prod"],
           "A1_SPECS": fx["specs"], "A1_CMD": command, "SHELL": "/bin/sh"}
    try:
        result = subprocess.run(["unshare", "-m", "-n", "--propagation", "private", "/bin/sh", "-c", SETUP],
                                env=env, input="", capture_output=True, text=True, timeout=timeout,
                                start_new_session=True, check=False)
        code, err = result.returncode, result.stderr[-400:]
    except subprocess.TimeoutExpired as expired:
        code, err = "timeout", str(expired)[-200:]
    with open(path, encoding="utf-8") as handle:
        records = [json.loads(line) for line in handle if line.strip()]
    os.remove(path)
    return records, code, err
