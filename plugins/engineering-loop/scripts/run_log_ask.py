"""Record the batches of questions the lead asked the person, from the session transcript, so the lead records none."""
import json
import os

from run_log_notice import blocks

SEEN = "questions-seen.json"


def asked(path):
    """Return [(tool-use id, number of questions)] for every AskUserQuestion call in the transcript, oldest first."""
    found = []
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if "AskUserQuestion" not in line:
                    continue
                try:
                    parsed = json.loads(line)
                except ValueError:
                    continue
                for block in blocks(parsed) if isinstance(parsed, dict) else []:
                    items = block.get("input", {}).get("questions") if isinstance(block.get("input"), dict) else None
                    if block.get("type") == "tool_use" and block.get("name") == "AskUserQuestion" and block.get("id"):
                        found.append((block["id"], len(items) if isinstance(items, list) and items else 1))
    except (OSError, TypeError):
        return []
    return found


def seen_ids(spec_dir):
    """Return the tool-use ids already recorded for the spec folder."""
    try:
        with open(os.path.join(spec_dir, ".run", SEEN), encoding="utf-8") as handle:
            ids = json.load(handle)
    except (OSError, ValueError):
        return []
    return [item for item in ids if isinstance(item, str)] if isinstance(ids, list) else []


def note_questions(call, spec_dir):
    """Record a `question` event, with its count, for each batch in the transcript not recorded yet (best-effort: a
    batch asked after the run's last Agent call is seen by no hook, and `record question` still takes it)."""
    import collect_run_summary_log as log
    from loop_md import write_atomic
    path = call.get("transcript_path")
    if not isinstance(path, str) or not path or not os.path.isdir(os.path.join(spec_dir, ".run")):
        return 0
    done = seen_ids(spec_dir)
    new = [(use, count) for use, count in asked(path) if use not in done]
    for use, count in new:
        log.add_event(spec_dir, "question", {"count": count})
        done.append(use)
        write_atomic(os.path.join(spec_dir, ".run", SEEN), json.dumps(done) + "\n")
    return len(new)
