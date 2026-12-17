"""The test approver's list of what each file-writing command changes."""
import re

from approver_cmds import positionals
from approver_paths import SILENT

ALL_PATHS = {"rm", "rmdir", "mkdir", "touch", "chmod", "chown", "chgrp", "truncate", "tee", "unlink", "shred", "mv"}
DEST_LAST = {"cp", "ln", "install", "rsync"}


def write_targets(cmd, words):
    """Return the paths a file-writing command changes, or None when the command is not one."""
    rest = words[1:]
    into = [rest[i + 1] for i, w in enumerate(rest[:-1]) if w in ("-t", "--target-directory")]
    into += [w.split("=", 1)[1] for w in rest if w.startswith("--target-directory=")]
    into += [w[2:] for w in rest if re.match(r"^-t.", w) and cmd in ALL_PATHS | DEST_LAST]
    if cmd in ALL_PATHS:
        return positionals(rest) + into
    if cmd in DEST_LAST:
        return into or positionals(rest)[-1:]
    if cmd == "mktemp":
        given = [rest[i + 1] for i, w in enumerate(rest[:-1]) if w in ("-p", "--tmpdir")]
        return given + [w for w in positionals(rest, {"-p", "--tmpdir", "-t"}) if "/" in w] or ["/tmp"]
    if cmd == "perl" and any(re.match(r"^-[A-Za-z]*i", w) for w in rest):
        found = positionals(rest, {"-e", "-E", "-I", "-M", "-m"})
        return found if any(w in ("-e", "-E") for w in rest) else found[1:]
    if cmd == "sed" and any(w.startswith("-i") or w == "--in-place" for w in rest):
        found = positionals(rest, {"-e", "-f", "--expression", "--file"})
        return found if any(w in ("-e", "-f", "--expression", "--file") for w in rest) else found[1:]
    if cmd == "sort":
        return [rest[i + 1] for i, w in enumerate(rest[:-1]) if w in ("-o", "--output")] + [
            w[2:] for w in rest if w.startswith("-o") and len(w) > 2] + [
            w.split("=", 1)[1] for w in rest if w.startswith("--output=")]
    if cmd in ("gzip", "gunzip", "bzip2", "bunzip2", "xz", "unxz"):
        return positionals(rest)
    if cmd == "zip":
        return positionals(rest)[:1]
    if cmd == "dd":
        return [w[3:] for w in rest if w.startswith("of=") and w[3:] not in SILENT]
    if cmd == "unzip":
        return [rest[i + 1] for i, w in enumerate(rest[:-1]) if w == "-d"]
    if cmd == "tar":
        found = [rest[i + 1] for i, w in enumerate(rest[:-1]) if w in ("-C", "--directory")]
        found += [w.split("=", 1)[1] for w in rest if w.startswith("--directory=")]
        if any(re.match(r"^-?[A-Za-z]*c[A-Za-z]*$", w) for w in rest[:1]):
            found += [rest[i + 1] for i, w in enumerate(rest[:-1]) if w in ("-f", "--file")]
        return found
    return None
