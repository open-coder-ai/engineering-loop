"""A session's own output files (session-NNNN.out and .err): kept within a size, and removed when the split ships."""
import contextlib
import glob
import os

CAP = 64 * 1024 * 1024  # a session's output past this many bytes is cut to its last KEEP bytes while it runs
KEEP = 1024 * 1024
CUT = ".cut"  # beside a cut .out: its first part is gone, so it is not read for what the session used


def cap_output(stem):
    """Cut each of the session's output files that passed CAP to its last KEEP bytes, from a line start; return the
    files cut. The session writes them in append mode, so what it writes during the cut is added after the kept tail.
    A cut .out leaves stem + CUT behind (count_session then counts from the transcripts instead)."""
    cut = []
    for path in (stem + ".out", stem + ".err"):
        with contextlib.suppress(OSError):
            if os.path.getsize(path) <= CAP:
                continue
            with open(path, "r+b") as handle:
                handle.seek(-KEEP, os.SEEK_END)
                tail = handle.read().partition(b"\n")[2]
                handle.seek(0)
                handle.write(tail)
                handle.truncate(len(tail))
            if path.endswith(".out"):
                with open(stem + CUT, "w", encoding="utf-8") as mark:
                    mark.write("the start of this output was cut: it passed the size limit\n")
            cut.append(path)
    return cut


def was_cut(path):
    """Say whether a session's .out had its start cut."""
    return path.endswith(".out") and os.path.exists(path[:-len(".out")] + CUT)


def drop_transcripts(ctx):
    """Remove the sessions' output files of a split that shipped (they are kept until then); return how many."""
    folder, count = ctx.get("sessions_dir") or "", 0
    for pattern in ("session-*.out", "session-*.err", "session-*" + CUT):
        for path in glob.glob(os.path.join(glob.escape(folder), pattern)):
            with contextlib.suppress(OSError):
                os.remove(path)
                count += 1
    return count
