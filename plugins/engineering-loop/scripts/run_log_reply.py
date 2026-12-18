"""Save a findings agent's reply from the hook, so the orchestrator writes and records nothing for it."""
import os
from types import SimpleNamespace


def reply_text(call):
    """Return the agent's reply text from an Agent tool response (text blocks, or a plain string), or None."""
    reply = call.get("tool_response")
    if isinstance(reply, str):
        return reply or None
    if not isinstance(reply, dict):
        return None
    content = reply.get("content")
    parts = [block["text"] for block in content if isinstance(block, dict) and isinstance(block.get("text"), str)
             ] if isinstance(content, list) else []
    text = "\n".join(parts) if parts else reply.get("result")
    return text if isinstance(text, str) and text.strip() else None


def reply_path(spec_dir, findings_file):
    """Return the file in `[spec]/.run` that holds the reply of a findings file (`reply-` and its name)."""
    return os.path.join(spec_dir, ".run", "reply-" + os.path.basename(findings_file))


def save(args, text, quiet):
    """Save text as the agent's findings file, as `save-findings` does. Return (saved, the lines it printed). The reply
    stays in `.run` as its reply file, whatever happens, so a refusal can be read and the agent sent it back."""
    import collect_run_summary_agent as agent
    from loop_md import write_atomic
    path = reply_path(args.spec_dir, args.findings_file)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if not os.path.exists(path):
        write_atomic(path, text)
    command = SimpleNamespace(spec_dir=args.spec_dir, file=args.findings_file, source=path)
    code, lines = quiet(agent.save_findings, command)
    return code == 0, lines
