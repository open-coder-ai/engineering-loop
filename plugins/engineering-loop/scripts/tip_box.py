"""Record a green tip with the verify-box state of the suite run that made it green (W2-04b).

suite_box.py keeps the state of the suite's box in ctx["suite_box"]: the box's own line when it is on, "not available
(<reason>)", or "would not start". project_step.py writes status["tip_green"] through green(), which writes
status["tip_box"] with it, so the run record shows whether the suite ran outside the box. A run with no box state (a
suite that did not run in this process) writes none, and drops one left by an earlier green tip: it described
another suite run. Readers that do not know the key ignore it.
"""


def green(ctx, status, commit, suite):
    """Set status["tip_green"] to [commit, suite] and status["tip_box"] to this run's suite_box line, if it has one."""
    status["tip_green"] = [commit, suite]
    if ctx.get("suite_box"):
        status["tip_box"] = ctx["suite_box"]
    else:
        status.pop("tip_box", None)
