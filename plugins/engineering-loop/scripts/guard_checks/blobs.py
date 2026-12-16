"""Read git blobs through one `cat-file --batch-check` and one `--batch` process: size first, then the bytes."""
import os
import re
import select
import signal
import subprocess
import threading
import time

import loop_paths

DEADLINE = 20  # seconds one object may take to come back from git (a pipe where the object should be)
SELECT_PIPES = os.name != "nt"  # select() waits on a pipe only where there are file descriptors for it (not Windows)
SHA = re.compile(r"^[0-9a-f]{40}$|^[0-9a-f]{64}$")


class Blobs:
    """Two long-lived hardened git processes; a blob over the limit is asked about (size) but never read."""

    def __init__(self, prefix, repo, env):
        """Start the size process and the read process with the caller's hardened argv prefix and environment."""
        self.read = []  # the objects asked of the read process: a blob over the limit is never in it
        self.size, self.body = (self.start(prefix, repo, env, flag) for flag in ("--batch-check", "--batch"))

    @staticmethod
    def start(prefix, repo, env, flag):
        """Start one cat-file process; in a specs repo it is hardened (loop_paths.harden: the config checked, git
        pinned to the repo itself) like every other git there, and a refused config stops the scan."""
        made = set(loop_paths.SNAPSHOTS)
        argv, full = loop_paths.harden([*prefix, "-C", repo, "cat-file", flag], None, env, snapshot="lenient")
        process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   env=full, bufsize=0, start_new_session=os.name != "nt")
        process.end = loop_paths.ender(made)  # read only: the private folder is dropped when the process is closed
        return process

    @staticmethod
    def take(process, deadline, count=None):
        """Read from a process until a newline (count None) or count bytes, never past the deadline (a monotonic time);
        raise TimeoutError when git does not answer in time."""
        found = b""
        while count is None and b"\n" not in found or count is not None and len(found) < count:
            left = deadline - time.monotonic()
            size = 65536 if count is None else count - len(found)
            if left <= 0:
                raise TimeoutError("git did not answer in time")
            if SELECT_PIPES:
                if not select.select([process.stdout], [], [], left)[0]:
                    raise TimeoutError("git did not answer in time")
                more = os.read(process.stdout.fileno(), size)
            else:
                more = Blobs.read_within(process, size, left)
            if not more:
                break
            found += more
            if count is None and b"\n" in found:
                break
        return found

    @staticmethod
    def read_within(process, size, left):
        """Read up to size bytes in a helper thread and wait at most left seconds (where select() cannot wait on a
        pipe); raise TimeoutError when none came, and the caller ends the process, which ends the thread."""
        got = []
        thread = threading.Thread(target=lambda: got.append(os.read(process.stdout.fileno(), size)), daemon=True)
        thread.start()
        thread.join(left)
        if thread.is_alive() or not got:
            raise TimeoutError("git did not answer in time")
        return got[0]

    def ask(self, process, sha, deadline):
        """Send one object name to a process and return its header line (the name, the type, the size) as words."""
        process.stdin.write(sha.encode("ascii") + b"\n")
        line = self.take(process, deadline)
        head, _, rest = line.partition(b"\n")
        process.pending = rest  # bytes of the body that came with the header
        return head.split()

    def get(self, sha, limit):
        """Return (bytes, None), or (None, 'too-large') over the byte limit, or (None, 'unreadable')."""
        if not SHA.match(sha):
            return None, "unreadable"
        deadline = time.monotonic() + DEADLINE
        try:
            head = self.ask(self.size, sha, deadline)
            if len(head) != 3 or head[1] != b"blob" or not head[2].isdigit():
                return None, "unreadable"
            if int(head[2]) > limit:
                return None, "too-large"
            self.read.append(sha)
            head = self.ask(self.body, sha, deadline)
            if len(head) != 3 or head[1] != b"blob" or head[2] != head[2].strip() or not head[2].isdigit():
                return None, "unreadable"
            want = int(head[2]) + 1
            blob = self.body.pending + self.take(self.body, deadline, max(want - len(self.body.pending), 0))
        except TimeoutError:
            self.kill()
            return None, "unreadable"
        except (OSError, ValueError):
            return None, "unreadable"
        return (blob[:-1], None) if len(blob) == want else (None, "unreadable")

    def kill(self):
        """End both processes and the groups they run in at once (git did not answer in time)."""
        for process in (self.size, self.body):
            try:
                os.killpg(process.pid, signal.SIGKILL) if os.name != "nt" else process.kill()
            except OSError:
                pass

    def close(self):
        """End both processes."""
        for process in (self.size, self.body):
            for stream in (process.stdin, process.stdout):
                try:
                    stream.close()
                except OSError:
                    pass
            process.wait()
            process.end(False)
