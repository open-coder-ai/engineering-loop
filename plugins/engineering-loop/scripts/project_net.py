"""Tell a brief network failure from a permanent one, and stop a step that fails the brief way three times running."""
import json
import os
import re

from project_run_base import NotNow, Refused, Stopped, now

RETRIES = 3  # N: consecutive brief failures of the same step, after which the step is a stop and not a retry
# a permanent cause wins over a network word in the same output: a person has to fix it, so it is never retried
PERMANENT = re.compile(
    r"authentication failed|could not read (?:username|password)|terminal prompts disabled|permission denied|publickey|"
    r"access denied|invalid credentials|bad credentials|host key verification failed|repository\b.{0,80}\bnot found|"
    r"does not exist|does not appear to be a git repository|not a git repository|"
    r"(?:returned error|http(?: status)?|error):? ?40[0-9]\b|(?:protocol|transport)\b.{0,40}\bnot allowed|"
    r"unsupported protocol|unable to find remote helper", re.IGNORECASE | re.DOTALL)
BRIEF = re.compile(
    r"could not resolve host|temporary failure in name resolution|name or service not known|timed out|timeout|"
    r"connection (?:refused|reset)|connection was reset|couldn't connect|failed to connect|network is unreachable|"
    r"no route to host|(?:returned error|http(?: status)?|error):? ?5[0-9][0-9]\b|early eof|"
    r"remote end hung up unexpectedly|rpc failed|unexpected disconnect|"
    r"(?:returned error|http(?: status)?|error):? ?429\b|"
    r"\bresponse 5[0-9][0-9]\b|gnutls_handshake\(\) failed|ssl_error_syscall|\berrno 104\b", re.IGNORECASE)


class Outage(NotNow):
    """A brief network failure of one step: refused for now, so the project is not marked stopped."""

    def __init__(self, message, kind, cause):
        """Keep the step's kind (`fetch` or `clone`) and the cause, the git output's first line."""
        super().__init__(message)
        self.kind, self.cause = kind, cause


def brief(output):
    """Return True when git's output shows a network-shaped failure and no permanent cause."""
    return not PERMANENT.search(output or "") and bool(BRIEF.search(output or ""))


def failure(kind, what, output):
    """Return the error for a failed fetch or clone: Outage for a network-shaped cause, Refused for any other."""
    output = (output or "").strip()
    if not brief(output):
        return Refused(f"{what}: {output}")
    cause = " ".join(output.split("\n", 1)[0].split())[:200]
    return Outage(f"{what}: {output}; a brief outage ends by itself: no person is needed, run the same step again",
                  kind, cause)


def counter(ctx):
    """Return the path of the file that counts a step's brief failures: next to the sessions, not in the specs repo."""
    return os.path.join(ctx["sessions_dir"], "outage.json") if ctx.get("sessions_dir") else None


def read(path):
    """Return the counted record, or an empty one when there is none or it cannot be read."""
    try:
        with open(path, encoding="utf-8") as handle:
            found = json.load(handle)
        return found if isinstance(found, dict) else {}
    except (OSError, ValueError):
        return {}


def counted(ctx, error):
    """Count one brief failure; raise the stop when this is the RETRIES-th running of the same step, else the error."""
    path = counter(ctx)
    if not path or not isinstance(error, Outage):
        raise error
    seen = read(path)
    seen = seen if seen.get("kind") == error.kind else {"kind": error.kind, "count": 0, "since": now()}
    seen["count"] = int(seen.get("count") or 0) + 1
    seen["cause"] = error.cause
    if seen["count"] >= RETRIES:
        reason = f"{error.kind} failed {seen['count']} times running, first at {seen['since']}: {error.cause}"
        done(ctx, error.kind)
        raise Stopped(reason, f"{error.cause} (first failed at {seen['since']}) must stop: check the network and the "
                              "origin, then the lead runs project_step.py resume")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(seen, handle)
    raise error


def done(ctx, kind):
    """Forget the count of a step of this kind: it worked, or it was made a stop."""
    path = counter(ctx)
    if path and read(path).get("kind") == kind:
        try:
            os.remove(path)
        except OSError:
            pass


def fetched(ctx, code, output, has_origin):
    """Judge a fetch of origin: a brief failure is told again (a stop on the third), a good one clears the count."""
    if code == 0:
        done(ctx, "fetch")
    elif has_origin():
        counted(ctx, failure("fetch", "cannot fetch origin, so the project branch tip may be stale", output))
