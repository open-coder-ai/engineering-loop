"""Stand-in for the builder: small when nothing is touched and few files are named; the session builds itself."""


def session_model(ctx):
    """Return the session's model: not known."""
    return ""


def choose(points, files, touches, settings, flags, session_model):
    """Return who builds."""
    small = not touches and len(files) <= 5
    model = flags.get("model_write") or ("cheap" if small else "middle")
    return {"small": small, "model": model, "who": "self", "why": ("Small: the small model builds." if small else "The middle model builds.")}


def order(ctx, choice):
    """Return the build order."""
    return ("DO: build it yourself: the tests, then the code. Write " + ctx.run + "/shown.md, a line a point: "
            "`P1: file::test`, `P1: not done: why` or `P1: no test: why`.")


def again(ctx, choice, rows, tries=1):
    """Return the fix order."""
    return f"DO: fix, as {ctx.run}/shown.md says:\n" + "\n".join(f"  {row}" for row in rows)
