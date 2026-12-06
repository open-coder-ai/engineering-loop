"""Read git blobs through one `cat-file --batch-check` and one `--batch` process: size first, then the bytes."""
import re
import subprocess

import loop_paths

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
                                   env=full)
        process.end = loop_paths.ender(made)  # read only: the private folder is dropped when the process is closed
        return process

    def ask(self, process, sha):
        """Send one object name to a process and return its header line (the name, the type, the size) as words."""
        process.stdin.write(sha.encode("ascii") + b"\n")
        process.stdin.flush()
        return process.stdout.readline().split()

    def get(self, sha, limit):
        """Return (bytes, None), or (None, 'too-large') over the byte limit, or (None, 'unreadable')."""
        if not SHA.match(sha):
            return None, "unreadable"
        try:
            head = self.ask(self.size, sha)
            if len(head) != 3 or head[1] != b"blob" or not head[2].isdigit():
                return None, "unreadable"
            if int(head[2]) > limit:
                return None, "too-large"
            self.read.append(sha)
            head = self.ask(self.body, sha)
            if len(head) != 3 or head[1] != b"blob" or head[2] != head[2].strip() or not head[2].isdigit():
                return None, "unreadable"
            blob = self.body.stdout.read(int(head[2]) + 1)
        except (OSError, ValueError):
            return None, "unreadable"
        return (blob[:-1], None) if len(blob) == int(head[2]) + 1 else (None, "unreadable")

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
