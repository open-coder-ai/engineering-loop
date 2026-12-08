"""Wrap guard scan results as a SARIF 2.1.0 log and check it: a hand-written structural check, best-effort.

The official schema is not vendored (its repository grants no explicit redistribution licence), so the log is NOT
validated against it. `validate` is our own strict check of exactly the fields `wrap` emits: any key or value it does
not know is refused. `uri` is checked only as a relative reference: no scheme, space, control character, `?` or `#`.
"""
import gzip
import json
import os
import re
import urllib.parse

SCHEMA = "https://docs.oasis-open.org/sarif/sarif/v2.1.0/errata01/os/schemas/sarif-schema-2.1.0.json"
VERSION = "2.1.0"
TOOL = "engineering-loop guard_scan"
LEVELS = ("error", "warning", "note")
MODES = ("report", "enforce")
MAX_RUNS = 20  # GitHub code scanning limits, as recorded in the org-plan standards research
MAX_RESULTS = 25000
MAX_GZIP = 10 * 1000 * 1000  # 10 MB taken as 10,000,000 bytes, the stricter reading
CWE = re.compile(r"CWE-[0-9]+")
TAG = re.compile(r"external/cwe/cwe-[0-9]+")


class CannotExport(Exception):
    """The log is not one this module vouches for, or it is over a GitHub limit; nothing is printed on stdout."""


def plugin_version():
    """Return the plugin's version from .claude-plugin/plugin.json, or raise CannotExport when it cannot be read."""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                        ".claude-plugin", "plugin.json")
    try:
        with open(path, encoding="utf-8") as handle:
            return _text(json.load(handle)["version"], "plugin.json version")
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise CannotExport(f"the plugin version cannot be read: {error}") from error


def uri_of(path):
    """Return a repo-relative path as a relative URI reference: percent-encoded, forward slashes kept."""
    return urllib.parse.quote(path.replace("\\", "/"), safe="/", errors="surrogateescape")


def wrap(rows, version, failure=None):
    """Return the log for rows of (pack, report.result row); failure (text) marks the run as not executed."""
    rules, results = {}, []
    for pack, row in rows:
        cwe = row.get("cwe")
        rule = rules.setdefault(row["ruleId"], {"id": row["ruleId"]})
        if cwe:
            rule["properties"] = {"tags": ["security", "external/cwe/" + cwe.lower()]}
        place = row["locations"][0]["physicalLocation"]
        results.append({"ruleId": row["ruleId"], "level": row["level"], "message": {"text": row["message"]["text"]},
                        "locations": [{"physicalLocation": {
                            "artifactLocation": {"uri": uri_of(place["artifactLocation"]["uri"])},
                            "region": {"startLine": place["region"]["startLine"]}}}],
                        "properties": {"pack": row["pack"], "mode": pack["mode"], **({"cwe": cwe} if cwe else {})}})
    invocation = {"executionSuccessful": failure is None}
    if failure is not None:
        invocation["toolExecutionNotifications"] = [{"level": "error", "message": {"text": failure}}]
    return {"$schema": SCHEMA, "version": VERSION, "runs": [{
        "tool": {"driver": {"name": TOOL, "version": version, "rules": list(rules.values())}},
        "invocations": [invocation], "results": results}]}


def _object(value, where, required, optional=()):
    """Return value when it is an object with every required key and no key outside required and optional."""
    if not isinstance(value, dict):
        raise CannotExport(f"{where} is not an object")
    for key in required:
        if key not in value:
            raise CannotExport(f"{where} lacks {key}")
    extra = sorted(set(value) - set(required) - set(optional))
    if extra:
        raise CannotExport(f"{where} has the unknown key {extra[0]}")
    return value


def _text(value, where):
    """Return value when it is a non-empty string."""
    if not isinstance(value, str) or not value:
        raise CannotExport(f"{where} is not a non-empty string")
    return value


def _list(value, where):
    """Return value when it is a list."""
    if not isinstance(value, list):
        raise CannotExport(f"{where} is not an array")
    return value


def _check_uri(uri, where):
    """Refuse a uri that is not a plain relative reference."""
    _text(uri, where)
    parts = urllib.parse.urlsplit(uri)
    if (parts.scheme or parts.netloc or parts.query or parts.fragment or not uri.isascii()
            or re.search(r"[\s\x00-\x1f\x7f\\?#]", uri) or re.search(r"%(?![0-9A-Fa-f]{2})", uri)):
        raise CannotExport(f"{where} is not a relative URI reference: {uri!r}")


def _check_rule(rule, where):
    """Check one rule: an id, and for a CWE check the tags."""
    _text(_object(rule, where, ("id",), ("properties",))["id"], where + ".id")
    if "properties" in rule:
        tags = _list(_object(rule["properties"], where + ".properties", ("tags",))["tags"], where + ".tags")
        if len(tags) != 2 or tags[0] != "security" or not TAG.fullmatch(str(tags[1])):
            raise CannotExport(f"{where}.properties.tags is not [security, external/cwe/cwe-N]")


def _check_result(result, where, rule_ids):
    """Check one result: rule, level, message, one location from line 1, and our property bag."""
    _object(result, where, ("ruleId", "level", "message", "locations", "properties"))
    if result["ruleId"] not in rule_ids:
        raise CannotExport(f"{where}.ruleId is not one of the run's rules")
    if result["level"] not in LEVELS:
        raise CannotExport(f"{where}.level {result['level']!r} is not one of {', '.join(LEVELS)}")
    if not isinstance(_object(result["message"], where + ".message", ("text",))["text"], str):
        raise CannotExport(f"{where}.message.text is not a string")
    places = _list(result["locations"], where + ".locations")
    if len(places) != 1:
        raise CannotExport(f"{where}.locations does not hold exactly one location")
    physical = _object(_object(places[0], where + ".locations[0]", ("physicalLocation",))["physicalLocation"],
                       where + ".physicalLocation", ("artifactLocation", "region"))
    _check_uri(_object(physical["artifactLocation"], where + ".artifactLocation", ("uri",))["uri"], where + ".uri")
    line = _object(physical["region"], where + ".region", ("startLine",))["startLine"]
    if type(line) is not int or line < 1:
        raise CannotExport(f"{where}.region.startLine {line!r} is not an integer from 1")
    props = _object(result["properties"], where + ".properties", ("pack", "mode"), ("cwe",))
    _text(props["pack"], where + ".properties.pack")
    if props["mode"] not in MODES:
        raise CannotExport(f"{where}.properties.mode {props['mode']!r} is not report or enforce")
    if "cwe" in props and not CWE.fullmatch(str(props["cwe"])):
        raise CannotExport(f"{where}.properties.cwe is not CWE-N")


def _check_invocation(invocations, where):
    """Check the one invocation: executionSuccessful, and error notifications with a message."""
    if len(_list(invocations, where)) != 1:
        raise CannotExport(f"{where} does not hold exactly one invocation")
    one = _object(invocations[0], where + "[0]", ("executionSuccessful",), ("toolExecutionNotifications",))
    if type(one["executionSuccessful"]) is not bool:
        raise CannotExport(f"{where}[0].executionSuccessful is not a boolean")
    for note in _list(one.get("toolExecutionNotifications", []), where + "[0].toolExecutionNotifications"):
        _object(note, where + ".notification", ("level", "message"))
        if note["level"] != "error":
            raise CannotExport(f"{where}.notification.level is not error")
        _text(_object(note["message"], where + ".notification.message", ("text",))["text"], where + ".notification")


def validate(log):
    """Raise CannotExport unless log is exactly the shape wrap emits (best-effort, not the official schema)."""
    _object(log, "log", ("$schema", "version", "runs"))
    if log["$schema"] != SCHEMA:
        raise CannotExport("log.$schema is not the SARIF 2.1.0 schema URI")
    if log["version"] != VERSION:
        raise CannotExport(f"log.version {log['version']!r} is not {VERSION}")
    for number, run in enumerate(_list(log["runs"], "log.runs")):
        where = f"runs[{number}]"
        _object(run, where, ("tool", "invocations", "results"))
        driver = _object(_object(run["tool"], where + ".tool", ("driver",))["driver"], where + ".driver",
                         ("name", "version", "rules"))
        if driver["name"] != TOOL:
            raise CannotExport(f"{where}.driver.name is not {TOOL!r}")
        _text(driver["version"], where + ".driver.version")
        rules = _list(driver["rules"], where + ".driver.rules")
        for index, rule in enumerate(rules):
            _check_rule(rule, f"{where}.rules[{index}]")
        ids = [rule["id"] for rule in rules]
        if len(set(ids)) != len(ids):
            raise CannotExport(f"{where}.driver.rules repeats an id")
        _check_invocation(run["invocations"], where + ".invocations")
        for index, result in enumerate(_list(run["results"], where + ".results")):
            _check_result(result, f"{where}.results[{index}]", ids)


def dump(log):
    """Return the log as JSON text."""
    return json.dumps(log, indent=2)


def limits(log):
    """Raise CannotExport when the log is over a GitHub limit: runs, results per run, or gzip size."""
    if len(log["runs"]) > MAX_RUNS:
        raise CannotExport(f"{len(log['runs'])} runs is over the limit of {MAX_RUNS} runs per file")
    for run in log["runs"]:
        if len(run["results"]) > MAX_RESULTS:
            raise CannotExport(f"{len(run['results'])} results is over the limit of {MAX_RESULTS} per run")
    size = len(gzip.compress(dump(log).encode("utf-8")))
    if size > MAX_GZIP:
        raise CannotExport(f"{size} bytes gzip-compressed is over the limit of {MAX_GZIP} bytes per file")


def render(log):
    """Return the log's text after validate and limits; raise CannotExport if either refuses."""
    validate(log)
    limits(log)
    return dump(log)
