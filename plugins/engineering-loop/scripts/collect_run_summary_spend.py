"""Spend taken from an item session's result, for the run summary when the Agent results carried no usage."""
import gate_has_project
import json
import re

from loop_md import read_text, stop

on_usage = gate_has_project.Part("project_run_usage")
__getattr__ = gate_has_project.reexports(__name__)

LINE = "- Spend (session result):"
MODEL_KEYS = ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheCreationInputTokens")
USAGE_KEYS = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")


def result_spend(path):
    """Return (tokens or None, USD or None) from one session result file (modelUsage, else usage; total_cost_usd)."""
    try:
        text = read_text(path)
    except (OSError, SystemExit):
        stop(f"--session-result {path}: the file cannot be read")
    item = on_usage.result_of_output(text)
    if item is None:
        stop(f"--session-result {path}: not a JSON result of a session")
    models = item.get("modelUsage")
    tokens = None
    if isinstance(models, dict) and models:
        tokens = sum(value[key] for value in models.values() if isinstance(value, dict) for key in MODEL_KEYS
                     if type(value.get(key)) is int and value[key] >= 0)
    elif isinstance(item.get("usage"), dict):
        usage = item["usage"]
        tokens = sum(usage[key] for key in USAGE_KEYS if type(usage.get(key)) is int and usage[key] >= 0)
    return tokens, on_usage.cost_of(json.dumps(item))


def spend_line(paths):
    """Return the Spend line of the given session results, or None when no result is given."""
    if not paths:
        return None
    found = [result_spend(path) for path in paths]
    tokens = [one[0] for one in found if one[0] is not None]
    costs = [one[1] for one in found if one[1] is not None]
    if not tokens and not costs:
        return f"{LINE} unmeasured (the session result carries neither modelUsage nor total_cost_usd)"
    parts = ([f"{sum(tokens):,} tokens"] if tokens else []) + ([f"${sum(costs):.2f}"] if costs else [])
    return f"{LINE} {' · '.join(parts)} ({len(found)} session result(s))"


STAGE_ROW = re.compile(r"^(\| (?:spec|plan|build|verify|ship) \|.*\| )unmeasured( \|)$")


def fill_stage_spend(text, measured):
    """Return the text with each stage row's Spend cell that says `unmeasured` pointing at the session spend line,
    when that line holds a measure (a stage's own share is still unmeasured: the result is the whole session's)."""
    if not measured:
        return text
    return "\n".join(STAGE_ROW.sub(r"\1in the session total (Spend line)\2", line) for line in text.split("\n"))
