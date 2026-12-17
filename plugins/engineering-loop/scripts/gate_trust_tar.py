"""The places a tar command writes, read from its words (for gate_trust)."""
import re

HERE = "\0here"
WITH_VALUE = ("directory", "file", "files-from", "exclude", "exclude-from", "transform", "xform", "to-command",
              "use-compress-program", "format", "label", "newer", "newer-mtime", "blocking-factor", "volno-file",
              "info-script", "new-volume-script", "tape-length", "index-file", "listed-incremental", "level",
              "strip-components", "owner", "group", "mode", "mtime", "suffix", "pax-option", "rsh-command",
              "after-date", "exclude-tag", "exclude-tag-all", "exclude-tag-under", "exclude-ignore",
              "exclude-vcs-ignores", "add-file", "occurrence", "hole-detection", "sparse-version", "warning",
              "transform", "totals", "checkpoint", "checkpoint-action", "ignore-command-error", "clamp-mtime",
              "backup", "atime-preserve", "rmt-command", "quoting-style", "volume-header", "starting-file",
              "group-map", "owner-map", "one-top-level", "wildcards", "anchored", "ignore-case", "no-anchored")
WITHOUT_VALUE = ("extract", "get", "create", "append", "update", "concatenate", "catenate", "delete", "list", "diff",
                 "compare", "to-stdout", "verbose", "keep-old-files", "overwrite", "overwrite-dir", "recursive-unlink",
                 "keep-newer-files", "skip-old-files", "keep-directory-symlink", "unlink-first", "preserve",
                 "preserve-permissions", "same-permissions", "preserve-order", "same-order", "no-same-owner",
                 "same-owner", "numeric-owner", "gzip", "gunzip", "ungzip", "bzip2", "xz", "lzip", "lzma", "lzop",
                 "zstd", "compress", "uncompress", "auto-compress", "dereference", "hard-dereference",
                 "one-file-system",
                 "absolute-names", "remove-files", "sparse", "ignore-zeros", "ignore-failed-read", "confirmation",
                 "interactive", "verify", "touch", "multi-volume", "no-recursion", "recursion", "null", "no-null",
                 "show-defaults", "show-omitted-dirs", "show-transformed-names", "show-stored-names", "test-label",
                 "full-time", "utc", "acls", "no-acls", "selinux", "no-selinux", "xattrs", "no-xattrs", "restrict",
                 "delay-directory-restore", "no-delay-directory-restore", "no-overwrite-dir", "no-same-permissions",
                 "keep-directory-symlink", "check-device", "no-check-device", "exclude-backups", "exclude-caches",
                 "exclude-caches-all", "exclude-caches-under", "exclude-vcs", "help", "usage", "version", "blocking",
                 "read-full-records", "incremental", "seek", "no-seek", "no-auto-compress", "pax", "posix", "totals")
LONG_MODE = {"extract": "x", "get": "x", "delete": "r", "to-stdout": "O"}
SHORT_WITH_VALUE = "fCbLNTXIHVFKgMBsRZ"


def long_name(name):
    """Return the one long option a (possibly abbreviated) name stands for, or None when it is unknown or ambiguous."""
    if name in WITH_VALUE or name in WITHOUT_VALUE:
        return name
    found = {item for item in (*WITH_VALUE, *WITHOUT_VALUE) if item.startswith(name)} if name else set()
    if len(found) > 1 and {"extract", "get"} >= found:
        return "extract"
    return found.pop() if len(found) == 1 else None


def tar_places(words):
    """Return what a tar command writes: the folder it extracts into (-C, --directory, only when it extracts; HERE
    when it extracts with no -C, so into the cwd) and the archive it creates or changes (-f, --file, only when it
    writes one). Short options are read as bundles with an attached or separate value (-C/dir, -xvCdir), long ones
    by their unique prefix (--direc=dir, --dir dir); bundles are read in order."""
    found, index, letters = [], 0, ""
    while index < len(words):
        word = words[index]
        index += 1
        if word == "--":
            break
        if word.startswith("--"):
            name, equals, value = word[2:].partition("=")
            name = long_name(name)
            if name in WITH_VALUE and not equals and index < len(words):
                value, index = words[index], index + 1
            if name in ("directory", "file"):
                found.append(("C" if name == "directory" else "f", value))
            elif name in LONG_MODE or name in ("create", "append", "update", "concatenate", "catenate"):
                letters += LONG_MODE.get(name, "c")
        elif re.fullmatch(r"-?[A-Za-z][^=]*", word) and (word.startswith("-") or index == 1):
            body, at = word.lstrip("-"), 0
            while at < len(body):
                letter, at = body[at], at + 1
                letters += letter
                if letter in SHORT_WITH_VALUE:
                    value = body[at:] if word.startswith("-") else ""
                    at = len(body) if word.startswith("-") else at
                    if not value and index < len(words):
                        value, index = words[index], index + 1
                    found.append((letter, value))
    extracts = "x" in letters and "O" not in letters
    writes = bool(set(letters) & set("cruA"))
    places = [value for kind, value in found if kind == "C" and extracts or kind == "f" and writes]
    return places or ([HERE] if extracts and not any(kind == "C" for kind, _ in found) else [])
