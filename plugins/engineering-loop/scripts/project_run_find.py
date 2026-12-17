"""Find the transcript files of a Claude Code session without following a link."""
import contextlib
import os


def real_jsonl(folder, deep=True):
    """Return the .jsonl files in folder (and under it when deep). A linked folder, and so a loop, is never entered, so
    nothing outside the folder is listed and a loop cannot hang. A link or a FIFO named *.jsonl is listed: the readers
    refuse it with a message of its own."""
    found = []
    for here, names, files in os.walk(folder) if not os.path.islink(folder) else ():
        names[:] = [name for name in names if deep and not os.path.islink(os.path.join(here, name))]
        found += [os.path.join(here, name) for name in files if name.endswith(".jsonl")]  # readers refuse a link
    return found


def candidates(folder):
    """Return the transcripts a project folder holds, its own and its sub-agents'; [] when it cannot be read."""
    try:
        return real_jsonl(folder, deep=False) + [
            path for sub in os.scandir(folder) if sub.is_dir(follow_symlinks=False)
            for path in real_jsonl(os.path.join(sub.path, "subagents"), deep=False)]
    except OSError:
        return []


def transcripts_in(root, session_id, since, first_session):
    """Return the transcript files of a session under the projects folder root: by its id in the path, then any other
    by the sessionId in its rows (first_session(path) reads it); `since` (a time) skips older ones.

    Claude Code keeps <projects>/<cwd with separators as '-'>/<sessionId>.jsonl and, for each sub-agent,
    <projects>/<same>/<sessionId>/subagents/agent-<id>.jsonl. The cwd encoding differs between systems. A link is
    never followed (a folder of the session that points elsewhere, or at itself, names nothing).
    """
    found = set()
    try:
        folders = [entry.path for entry in os.scandir(root) if entry.is_dir(follow_symlinks=False)]
    except OSError:
        return []
    for folder in folders:  # a folder that cannot be read is skipped, not the end of the scan
        with contextlib.suppress(OSError):
            found.update(real_jsonl(os.path.join(folder, session_id)))
            if os.path.lexists(own := os.path.join(folder, session_id + ".jsonl")):
                found.add(own)
    for folder in folders if since is not None else ():
        for path in candidates(folder):
            with contextlib.suppress(OSError):
                if path not in found and os.path.getmtime(path) >= since and first_session(path) == session_id:
                    found.add(path)
    return sorted(found)
