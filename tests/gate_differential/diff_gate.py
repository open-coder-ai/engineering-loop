"""Gate differential harness: the gate's verdict on a command's text, through its pre-tool hook JSON input."""
import json
import os
import subprocess
import sys


def verdict(scripts, fixture, command):
    """Return (refused, reason) for a Bash command sent to loop_gate.py hook from the fixture's production repo."""
    payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command},
               "cwd": fixture["prod"]}
    env = {**os.environ, **fixture["env"]}
    result = subprocess.run([sys.executable, os.path.join(scripts, "loop_gate.py"), "hook"], input=json.dumps(payload),
                            capture_output=True, text=True, env=env, timeout=120, check=False)
    if result.returncode != 0:
        return True, f"hook exit {result.returncode}: {result.stderr[-300:]}"
    if not result.stdout.strip():
        return False, ""
    out = json.loads(result.stdout)
    return out.get("permissionDecision") == "deny", out.get("permissionDecisionReason", "")

