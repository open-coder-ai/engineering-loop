"""Findings of `check` on what a later preflight reads from the files intake wrote, so it fails at intake, not after."""
import os
import re

OUTSIDE = re.compile(r"`?[A-Za-z0-9][A-Za-z0-9_.+-]*`?(?: (?:>=\s*)?\d+(?:\.\d+)*\+?)?")
SETTINGS = "engineering-loop.md"


def outside_findings(preflight):
    """Return a finding for each Outside programs entry that is not `name` or `name minimum-version`."""
    import preflight_base
    value = preflight_base.raw(preflight, "Outside programs")
    if preflight_base.unnamed(value) or (value or "").strip().startswith("["):  # none, or a placeholder to fill in
        return []
    bad = [entry for entry in (part.strip() for part in preflight_base.plain(value).split(";"))
           if entry and not OUTSIDE.fullmatch(entry)]
    return [f"preflight.md: Outside programs entry `{entry}` is not `name` or `name minimum-version`; write each as "
            "`python 3.11`, separated by semicolons (the preflight reads the first word as the program)"
            for entry in bad[:3]]


def sensitive_findings(folder):
    """Return a finding when the project's settings file lists other sensitive paths than rules.md does."""
    import preflight_files
    import sync_settings
    from loop_md import read_text
    settings = os.path.join(os.path.dirname(os.path.abspath(folder)), SETTINGS)
    rules = os.path.join(folder, "rules.md")
    if not (os.path.isfile(settings) and os.path.isfile(rules)):
        return []
    want = set(preflight_files.rules_sensitive(read_text(rules)))
    have = set(sync_settings.sensitive_paths(None, settings))
    if want == have:
        return []
    return [f"rules.md and the settings file differ on sensitive paths ({', '.join(sorted(want ^ have))}); run "
            f"{sync_settings.command(folder)}"]


def consistency_findings(folder):
    """Return the findings for a split folder: the Outside programs format and the sensitive paths the settings hold."""
    from loop_md import read_text
    path = os.path.join(folder, "preflight.md")
    return (outside_findings(read_text(path)) if os.path.isfile(path) else []) + sensitive_findings(folder)
