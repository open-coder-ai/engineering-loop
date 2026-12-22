"""Ship's secret check of the files it copies into the handoff folder, read against what the baseline held."""
import gate_has_project
import guard_scan

on_verify_folder = gate_has_project.Part("verify_folder")


def scrub(pairs, copied, before, where, name, baseline_text):
    """Refuse when the repo's secret checks find a secret-named file added, or a secret-shaped value the change adds
    (as guard_scan reports it: what the baseline text already held is not new).

    A copied file the baseline already held is compared with its baseline text (baseline_text(rel) -> bytes, or None
    when it cannot be read), so only the lines it adds count; an unreadable one is read whole as new, never skipped.
    name is the folder a copy is named under when the spec folder is not in the project.
    """
    from guard_checks import secrets
    from guard_checks.base import ChangedFile
    change = [ChangedFile(rel, old, new, "added" if old is None else "deleted" if new is None else "modified")
              for rel, old, new in pairs]
    for file, data in copied.items():
        rel, new = (f"{where}/" if where else f"{name}/") + file, data.decode("utf-8", "replace")
        old = baseline_text(rel) if where is not None and rel in before else None
        change.append(ChangedFile(rel, None if old is None else old.decode("utf-8", "replace"), new,
                                  "added" if old is None else "modified"))
    found = secrets.secret_file_name(change)
    found += guard_scan.added_findings(secrets.secret_pattern, change, guard_scan.baseline(change))
    if found:
        first = found[0]
        raise on_verify_folder.Cannot(f"cannot hand over: {len(found)} secret finding(s), first {first.check} in "
                                   f"{first.file}" + (f" line {first.line}" if first.line else "")
                                   + "; nothing was written")
