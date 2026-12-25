"""A stand-in agent approves a change of locked tests, through the real `ask` and the real Agent hook."""
import json
import sys

from helpers import SCRIPTS, run_script

sys.path.insert(0, SCRIPTS)
import agent_seal_ask  # noqa: E402

AGENTS = {name.replace("-", ""): name for name in agent_seal_ask.AGENTS}


def approve_for(case, spec, repo, args, env=None):
    """Where the lock arguments name an agent, have that agent approve what differs from the locks, as a run does."""
    args = list(args)
    if "--approved-by" not in args:
        return
    by = args[args.index("--approved-by") + 1].split(":")[-1].lower()
    agent = AGENTS.get("".join(letter for letter in by if letter.isalpha()))
    try:
        names = sorted(agent_seal_ask.locked(spec))
    except SystemExit:
        return  # a lock the case broke on purpose: `lock` says so itself
    if agent and names:
        approve_change(case, spec, repo, names, agent, env, folder="--folder" in args, nothing_is_fine=True)


def approve_change(case, spec, repo, files, agent="reviewer-agent", env=None, reply="APPROVE\nThe change is right.\n",
                   folder=False, nothing_is_fine=False):
    """Ask for the change of these files and let the stand-in agent return the reply to exactly that call."""
    words = ["ask", spec, "--task", "T01", "--repo", repo, "--agent", agent] + ["--folder"] * folder
    code, out, err = run_script("agent_seal_ask.py", *words, *files, env=env)
    if nothing_is_fine and code == 1:
        return
    case.assertEqual(code, 0, out + err)
    prompt = "\n".join(out.strip().splitlines()[-2:])
    call = {"tool_name": "Agent", "tool_input": {"prompt": prompt, "model": "sonnet"}, "cwd": repo,
            "hook_event_name": "PostToolUse",
            "tool_response": {"content": [{"type": "text", "text": reply}], "totalDurationMs": 1000}}
    code, out, err = run_script("run_log_hook.py", "post", env=env, cwd=repo, stdin=json.dumps(call))
    case.assertEqual(code, 0, out + err)
    case.assertIn("sealed", out)


def agent_call(case, spec, repo, agent, reply="", stage="verify", work=None, words="", kind=True, env=None):
    """Stand in for one Agent call with a RUN-LOG line: the hook before it, the agent's work, the hook after it.
    kind=True runs the plugin's own agent of the role; a text is the subagent_type the call names, None names none."""
    spec_word = f'"{spec}"' if " " in spec else spec
    prompt = f"RUN-LOG: spec={spec_word} stage={stage} agent={agent} {words}\nDo what your instructions say."
    tool = {"prompt": prompt, "model": "sonnet"}
    if kind:
        tool["subagent_type"] = f"engineering-loop:{agent}" if kind is True else kind
    call = {"tool_name": "Agent", "tool_input": tool, "cwd": repo}
    said = ""
    for event in ("pre", "post"):
        if event == "post":
            if work:
                work()
            call["tool_response"] = {"content": [{"type": "text", "text": reply}], "totalDurationMs": 1000}
        code, out, err = run_script("run_log_hook.py", event, env=env, cwd=repo, stdin=json.dumps(call))
        case.assertEqual(code, 0, out + err)
        said += out
    return said
