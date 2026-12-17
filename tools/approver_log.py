"""The test approver's log: one JSON line per request, with secret-looking values redacted."""
import datetime
import json
import re

REDACTED = "[REDACTED]"
MAX_TEXT = 4000
SECRET_KEY = re.compile(r"(token|secret|passw|api[_-]?key|authorization|credential|private[_-]?key)", re.I)
SECRET_TEXT = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(-----END [A-Z ]*PRIVATE KEY-----|$)", re.S),
    re.compile(r"\b(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]{16,}"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{30,}"),
    re.compile(r"\bnpm_[A-Za-z0-9]{30,}"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}"),
    re.compile(r"(?i)\bauthorization\b[\"']?\s*[=:]\s*[\"']?(?:token|bearer|basic)?\s*[^\s\"']+"),
    re.compile(r"(?i)\b(?:token|bearer|basic)\s+[0-9a-f]{40}\b"),
    re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"(?i)\b[\w-]*(token|secret|passw\w*|api[_-]?key|credential)[\w-]*\s*[=:]\s*[\"']?[^\s\"']{4,}"),
    re.compile(r"(?<=://)[^/\s:@]+:[^/\s@]+(?=@)"),
]


def redact_text(text):
    """Return the text with every secret-looking span replaced and a long text cut."""
    for pattern in SECRET_TEXT:
        text = pattern.sub(REDACTED, text)
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT] + "...[cut]"


def redact(value, key=""):
    """Return a copy of a JSON value, with a secret-named key's value and secret-looking text redacted."""
    if isinstance(value, dict):
        return {str(k): redact(v, str(k)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v, key) for v in value]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return REDACTED if key and SECRET_KEY.search(key) else redact_text(str(value))


def record(tool, tool_input, tool_use_id, decision, rule, reason, now=None):
    """Return the log record of one request."""
    when = now or datetime.datetime.now(datetime.timezone.utc)
    return {"time": when.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z", "tool": redact_text(str(tool)),
            "tool_use_id": redact_text(str(tool_use_id or "")), "input": redact(tool_input), "decision": decision,
            "rule": rule, "reason": redact_text(reason)}


def append(path, entry):
    """Append one record as a line, flushed at once, so a killed server loses none."""
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, sort_keys=False, ensure_ascii=True) + "\n")
        handle.flush()
