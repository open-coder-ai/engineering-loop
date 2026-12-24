"""The run's own files as the end of a lean run reads them: the request, the assumptions, no path of this computer."""
import os
import re

from lean_end_facts import scrub


def read_run(ctx, name):
    """Return a file of the run folder, or ''."""
    try:
        with open(os.path.join(ctx.run, name), encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError:
        return ""


def points_file(ctx):
    """Return the request and the assumptions of points.md, each '' when there is none. An issue's run holds the
    request in request.md: its title stands for the request."""
    text = read_run(ctx, "points.md")
    request = re.search(r"(?ms)^Request:\s*(.*?)(?=^P\d+:|\Z)", text)
    assumed = re.search(r"(?ms)^Assumed:\s*(.*)", text)
    said = request[1].strip() if request else ""
    if not said and (title := re.search(r"(?m)^# (.+)$", read_run(ctx, "request.md"))):
        said = title[1].strip()
    return said, (assumed[1].strip() if assumed else "")


def own_paths(ctx, text):
    """Return the text without this run's folders, then without any other path of this computer."""
    for path, name in sorted(((ctx.run, ".run"), (ctx.spec, "[specs]"), (ctx.repo, ".")), key=lambda x: -len(x[0])):
        for spelled in (path, path.replace("\\", "/")):
            text = text.replace(spelled, name) if len(spelled) > 1 else text
    return scrub(text)
