"""What the driver does with an item whose session the stall watchdog ended: one retry, then a named failure."""

RETRIES = 1  # a stalled item is retried once by itself; the retry is a session counted in its attempts


def after_stall(entry, item, minutes):
    """Print the line naming a stall and return None to retry the item, or the reason to fail it.

    The first stall retries when the item still has an attempt left (the second session counts as its attempt 2).
    A stall of the retry, or a first stall with no attempt left, fails the item and names the stall.
    """
    stalls = entry["stalls"] = entry.get("stalls", 0) + 1
    advice = "raise `Stall after:` in preflight.md if this project's commands or replies run longer"
    if stalls <= RETRIES and entry["attempts"] < 2:
        print(f"{item}: stalled, no progress for {minutes} minutes; the session was ended and the item is retried "
              f"once (attempt {entry['attempts'] + 1} of 2)")
        return None
    again = "again, " if stalls > 1 else ""
    print(f"{item}: stalled {again}no progress for {minutes} minutes; the item fails")
    return (f"stalled: no progress for {minutes} minutes" + (f" in each of {stalls} sessions" if stalls > 1 else "")
            + f"; {advice}")
