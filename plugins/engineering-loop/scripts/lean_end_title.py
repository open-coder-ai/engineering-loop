"""The type a conventional commit subject starts with, when the settings ask for one."""
import os
import re

from lean_facts_tree import is_side
from loop_md import read_text

HAS_TYPE = re.compile(r"(?i)^(?:feat|fix|docs|test|chore|refactor|perf|build|ci|style|revert)(?:\([^)]*\))?: ")
FAULT = re.compile(r"(?i)\b(?:fix(?:es)?|bug|broken|crash(?:es|ing)?|wrong(?:ly)?|fails?|failing|regression"
                   r"|(?:does not|doesn't) work)\b")
DOCS = re.compile(r"(?i)\.(?:md|rst|adoc)$|^docs/|(?:^|/)(?:readme|changelog|contributing)(?:\.[a-z]+)?$")


def asked(settings):
    """Say whether the settings file names conventional commit subjects."""
    text = read_text(settings) if os.path.isfile(settings) else ""
    found = re.search(r"(?m)^-\s*Commit subjects:[ \t]*(.*)$", text)
    return bool(found) and found[1].strip().strip("`[]").lower().startswith("conventional")


def kind(ctx, request, title, facts):
    """Return feat, fix, docs or test, or "" when none is asked for or the title has one."""
    if not asked(ctx.settings) or HAS_TYPE.match(title):
        return ""
    changed = (facts.get("files") or {}).get("changed") or []
    if changed and all(DOCS.search(name) for name in changed):
        return "docs"
    if changed and all(is_side(name) for name in changed):
        return "test"
    return "fix" if FAULT.search(request) else "feat"
