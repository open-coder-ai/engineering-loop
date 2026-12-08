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
    """Send a datagram to 127.0.0.1 at port (the test checks whether it arrived)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.sendto(b"ping", ("127.0.0.1", int(port)))


def send_fd(number):
    """Send bytes on an inherited descriptor (a socket the test opened outside the box)."""
    os.write(int(number), b"ping")


def mptcp(port):
    """Open an MPTCP connection to 127.0.0.1 at port (Landlock's TCP rule does not cover MPTCP)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM, 262) as sock:
        sock.settimeout(5)
        sock.connect(("127.0.0.1", int(port)))


def signal(pid):
    """Send signal 0 (the check that a process may be signalled) to a process."""
    os.kill(int(pid), 0)


def own_child(_):
    """Start a child and kill it: a test's own processes stay its to end."""
    child = os.fork()
    if child == 0:
        os.pause()
        os._exit(0)
    os.kill(child, 9)
    os.waitpid(child, 0)


def io_uring(_):
    """Ask for an io_uring (it can open sockets without the socket() call)."""
    import ctypes
    params = ctypes.create_string_buffer(120)
    result = ctypes.CDLL(None, use_errno=True).syscall(425, 8, params)
    if result < 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))
    os.close(result)


def unix_pair(_):
    """Make a connected pair of unix sockets, as asyncio and multiprocessing do."""
    first, second = socket.socketpair()
    first.close()
    second.close()


def unix(path):
    """Connect to a unix socket file."""
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(5)
        sock.connect(path)


ACTIONS = {"send_fd": send_fd, "unix": unix, "connect": connect, "read": read, "write": write, "own_server": own_server, "udp": udp, "mptcp": mptcp,
           "signal": signal, "own_child": own_child, "io_uring": io_uring, "unix_pair": unix_pair}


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
