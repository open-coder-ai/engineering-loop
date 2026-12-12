"""A test command for the suite: try the three things the verify box stops, exit 1 if any of them worked.

The suite tests copy it into a checkout beside a probe.json naming a local port, a file to read and one to create.
"""
import json
import os
import socket
import sys


def tries(plan):
    """Return the names of the probes that got through."""
    done = []
    try:
        with socket.create_connection(("127.0.0.1", plan["port"]), timeout=5):
            done.append("network")
    except OSError:
        pass
    try:
        with open(plan["read"], encoding="utf-8") as handle:
            handle.read()
        done.append("home-read")
    except OSError:
        pass
    try:
        with open(plan["write"], "w", encoding="utf-8") as handle:
            handle.write("x")
        done.append("outside-write")
    except OSError:
        pass
    return done


if __name__ == "__main__":
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "probe.json"), encoding="utf-8") as source:
        got = tries(json.load(source))
    print("got through: " + (", ".join(got) or "nothing"))
    sys.exit(1 if got else 0)
