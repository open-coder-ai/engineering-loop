"""The agent-run and token budget of collect_run_summary, and its lock."""
import argparse
import contextlib
import os
import re
import sys
import time

import loop_paths
from collect_run_summary_log import load, log_path
from collect_run_summary_record import open_runs
from loop_md import stop

LOCK_WAIT = 60  # seconds a by-hand begin waits for the budget lock
HOOK_LOCK_WAIT = 5  # the agent pre-hook waits less: the hook config kills it at 10 s, with nothing recorded
LOCK_BUSY = 3  # the exit code of a begin that gave up waiting for the lock (a refusal that start recorded nothing)


def limit_value(text, what, path):
    """Return a budget number, None for 'none', or stop when the value is neither."""
    word = text.strip().lower()
    if word == "none":
        return None
    digits = word.replace(",", "").replace("_", "")
    if not (digits.isascii() and digits.isdigit()):
        stop(f"{path}: 'Budget per run' {what} is '{text.strip()}': write a whole number or none")
    return int(digits)


def settings_file(spec_dir):
    """Return the settings file of a spec folder: beside it (layout 1: the project's; a project split's own). A feature
    in a single split has none beside it, since a single split takes no settings of its own: it uses the project's."""
    split = os.path.dirname(os.path.abspath(spec_dir))
    beside = os.path.join(split, "engineering-loop.md")
    try:
        single = os.path.isfile(os.path.join(split, loop_paths.SPLIT_FILE)) and loop_paths.split_kind(split) == "single"
    except loop_paths.NotSet:
        single = False
    return os.path.join(os.path.dirname(split), "engineering-loop.md") if single else beside


def limits(spec_dir, settings):
    """Return (agent runs allowed, tokens allowed) from the project's settings file; None where it sets no limit."""
    path = settings or settings_file(spec_dir)
    line = re.search(r"Budget per run:(.*)", read_or_empty(path))
    if not line:
        stop(f"{path} is missing or has no 'Budget per run:' line, so the run has no limit to check: "
             "add `Budget per run: N agent runs · none tokens` to the settings file (a person's change)")
    found = re.search(r"\[?([^\[\]·]+?)\]?\s*agent runs\s*·\s*\[?([^\[\]·]+?)\]?\s*tokens", line.group(1))
    if not found:
        stop(f"{path}: 'Budget per run' must read: [N] agent runs · [N] tokens, with a whole number or none")
    return limit_value(found.group(1), "agent runs", path), limit_value(found.group(2), "tokens", path)


def hard_stop(spec_dir, settings):
    """Say whether the person chose to stop on unknown usage: `hard stop` after the tokens on the budget line."""
    line = re.search(r"Budget per run:(.*)", read_or_empty(settings or settings_file(spec_dir)))
    return bool(line and re.search(r"tokens\s*·\s*\[?\s*hard stop\s*\]?\s*$", line.group(1).strip(), re.IGNORECASE))


def read_or_empty(path):
    """Return a file's text, or nothing when it is absent."""
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return ""


def lowest(flag, limit):
    """Return the settings file's limit, lowered (never raised) by a command-line limit."""
    if flag is None:
        return limit
    return flag if limit is None else min(flag, limit)


def commit_id(text):
    """Argparse type: a commit id in hex, 7 to 64 characters, lowercased."""
    if not re.fullmatch(r"[0-9a-fA-F]{7,64}", text):
        raise argparse.ArgumentTypeError(f"{text!r} is not a commit id (7 to 64 hex characters)")
    return text.lower()


def whole(text):
    """Argparse type: a whole number, zero or more."""
    if not (text.isascii() and text.isdigit()):
        raise argparse.ArgumentTypeError(f"{text!r} is not a whole number of zero or more")
    return int(text)


def budget_state(spec_dir, runs, tokens, settings):
    """Return (what is over its limit, the usage line) for the run so far."""
    events = load(spec_dir) if os.path.exists(log_path(spec_dir)) else []
    done = [event for event in events if event["kind"] == "agent"]
    in_flight = sum(len(runs) for runs in open_runs(events).values())
    used_runs = len(done) + in_flight  # every return is a run that ran, and each open start is one running now
    used_tokens = sum(run.get("tokens", 0) for run in done)
    unmeasured = sum(1 for run in done if "tokens" not in run)
    max_runs, max_tokens = limits(spec_dir, settings)
    max_runs = lowest(runs, max_runs)
    max_tokens = lowest(tokens, max_tokens)
    over = []
    if max_runs is not None and used_runs >= max_runs:
        over.append(f"{used_runs} agent runs, limit {max_runs}")
    if max_tokens is not None and used_tokens >= max_tokens:
        over.append(f"{used_tokens:,} tokens, limit {max_tokens:,}")
    hard = max_tokens is not None and unmeasured and hard_stop(spec_dir, settings)
    if hard:  # only a person's own word makes unknown usage a stop: otherwise it is said below and the run goes on
        over.append(f"token budget cannot be checked: {unmeasured} run(s) reported no usage: "
                    "this host reported no usage: remove `hard stop` from the settings file's Budget per run line "
                    "(a person's change), or record each agent's tokens")
    token_limit = f"{max_tokens:,}" if max_tokens else "no limit"
    shown = f"{used_runs} of {max_runs or 'no limit'} agent runs; {used_tokens:,} of {token_limit} tokens"
    if used_runs > len(done):
        shown += f" ({used_runs - len(done)} agent run(s) in flight, their tokens not yet known)"
    if unmeasured:
        shown += f" ({unmeasured} agent run(s) reported no token count: their tokens are unknown" + (
            ", and the token limit is checked on the others only)" if max_tokens is not None else ")")
    return over, shown


def budget(args):
    """Say whether one more agent may start: exit 1 when the agent runs used reach the limit, or the tokens do."""
    over, shown = budget_state(args.spec_dir, args.runs, args.tokens, args.settings)
    if over:
        print(f"budget: REACHED ({'; '.join(over)})")
        print(f"- {shown}")
        return 1
    print(f"budget: pass ({shown})")
    return 0


@contextlib.contextmanager
def budget_lock(spec_dir, name="budget.lock", wait=None):
    """Hold a lock of the run, so two parallel callers cannot both take the last slot or lose each other's write.
    Wait at most `wait` seconds (LOCK_WAIT when none): a caller with a time limit of its own gives a shorter one, and a
    wait that ends exits LOCK_BUSY with the reason, so the caller can refuse where the run sees it."""
    path = os.path.join(os.path.dirname(log_path(spec_dir)), name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    last = None
    for _ in range(max(1, int((LOCK_WAIT if wait is None else wait) / 0.05))):
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            break
        except OSError as error:
            if not loop_paths.lock_busy(error):
                raise
            last = error
            with contextlib.suppress(OSError):
                if time.time() - os.path.getmtime(path) > 120:
                    os.remove(path)
            time.sleep(0.05)
    else:
        print("error: begin: " + loop_paths.lock_message(
            path, last, f"another begin holds {path}; remove it if no run is starting an agent"), file=sys.stderr)
        sys.exit(LOCK_BUSY)
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            os.remove(path)
