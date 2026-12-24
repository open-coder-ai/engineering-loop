"""Judge one Bash command as the hook does, in this fresh process, and write every process the gate starts to a file."""
import io
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "plugins", "engineering-loop", "scripts"))
import loop_gate  # noqa: E402
import loop_paths  # noqa: E402


def main(out, repo, command):
    """Count the starts of one hook call: the payload for `command` in `repo`; the argv of each start goes to `out`."""
    started, real = [], subprocess.Popen.__init__

    def init(process, args, *rest, **options):
        started.append([str(word) for word in args])
        real(process, args, *rest, **options)
    subprocess.Popen.__init__ = init
    payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": repo, "tool_input": {"command": command}}
    sys.stdin = io.TextIOWrapper(io.BytesIO(json.dumps(payload).encode()), encoding="utf-8")
    loop_paths.SANDBOX_LINKS = True
    code = loop_gate.main(["hook"])
    with open(out, "w", encoding="utf-8") as handle:
        json.dump(started, handle)
    return code


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
