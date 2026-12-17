"""How the guard scan reads a merge commit: the scans to run for each commit, and what a merge git cannot make shows."""


class Resolution(str):
    """The label of one of a merge's scans against a parent, for a merge git cannot make itself (see both)."""


def jobs_of(commits, base, head, merged=lambda parents: None):
    """Return the scans to run as (arguments, label): each commit, then the range as a whole.

    A merge commit is scanned against git's own merge of its parents (merged), so only what its resolution adds is
    its own, not what the other side brought in. When git cannot make that merge, the merge is scanned once against
    each parent (a Resolution label), and `both` keeps only what every one of those scans shows: a line that is in
    one parent's own code is in the diff against the other parent only. A root commit has no parent to diff from: it
    is scanned whole with --commit.
    """
    each = []
    for sha, parents in commits:
        if not parents:
            each.append((["--commit", sha], sha[:12]))
        elif len(parents) == 1:
            each.append((["--base", f"{sha}^", "--head", sha], sha[:12]))
        else:
            auto = merged(parents)
            if auto:
                each.append((["--base", auto, "--head", sha], sha[:12]))
            else:
                each += [(["--base", parent, "--head", sha], Resolution(sha[:12])) for parent in parents]
    return each + [(["--base", base, "--head", head], None)]


def key_of(item):
    """Return what makes two scan results the same finding."""
    spot = item["locations"][0]["physicalLocation"]
    return (item["ruleId"], item["level"], spot["artifactLocation"]["uri"], spot["region"]["startLine"],
            item["message"]["text"], item["partialFingerprints"]["primaryLocationLineHash"])


def both(calls):
    """Return calls with each merge's scans against its parents (Resolution labels) made into one that keeps only
    the findings every one of them shows."""
    out, held = [], {}
    for label, found in calls:
        if not isinstance(label, Resolution):
            out.append((label, found))
        elif label in held:
            held[label][1].append(found)
        else:
            held[label] = (len(out), [found])
            out.append((label, found))
    for label, (at, founds) in held.items():
        shown = set.intersection(*({key_of(item) for item in found["results"]} for found in founds))
        out[at] = (str(label), {**founds[0], "results": [item for item in founds[0]["results"]
                                                         if key_of(item) in shown]})
    return out
