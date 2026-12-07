"""Try each named action and print a JSON object: the action's name, then "done" or the error it met.

Run inside and outside the verify box by tests/test_verify_box.py; it is copied into the checkout first.
"""
import json
import os
import socket
import sys


def connect(port):
    """Open a TCP connection to 127.0.0.1 at port, then close it."""
    with socket.create_connection(("127.0.0.1", int(port)), timeout=5):
        pass


def read(path):
    """Read a file; a folder is listed instead."""
    if os.path.isdir(path):
        os.listdir(path)
        return
    with open(path, encoding="utf-8") as handle:
        handle.read()


def write(path):
    """Create a file."""
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("x")


def own_server(_):
    """Start a server on 127.0.0.1 and connect to it: the ordinary test server."""
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        with socket.create_connection(server.getsockname(), timeout=5):
            pass


def udp(port):
    """Send a datagram to 127.0.0.1 at port and wait for the answer."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(3)
        sock.sendto(b"ping", ("127.0.0.1", int(port)))
        sock.recvfrom(16)


ACTIONS = {"connect": connect, "read": read, "write": write, "own_server": own_server, "udp": udp}


def main():
    """Run each action:argument pair given on the command line."""
    results = {}
    for item in sys.argv[1:]:
        name, _, argument = item.partition(":")
        try:
            ACTIONS[name](argument)
            results[item] = "done"
        except OSError as error:
            results[item] = f"{type(error).__name__}: {error.strerror or error}"
    print(json.dumps(results))


if __name__ == "__main__":
    main()
