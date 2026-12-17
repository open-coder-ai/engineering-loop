"""The places a tar command writes, read from its words (for gate_trust)."""
import os
import re

HERE = "\0here"
UNKNOWN = "\0unknown"
# GNU tar 1.35's long options, from `tar --usage` and tried against the real binary: WITH_VALUE ones ask for a value
# (--opt=value, or the next word), OPTIONAL_VALUE ones take it only as --opt=value, WITHOUT_VALUE ones never do.
WITH_VALUE = (
    "add-file", "after-date", "blocking-factor", "checkpoint-action", "directory", "exclude", "exclude-from",
    "exclude-ignore", "exclude-ignore-recursive", "exclude-tag", "exclude-tag-all", "exclude-tag-under", "file",
    "files-from", "format", "group", "group-map", "hole-detection", "index-file", "info-script", "label",
    "level", "listed-incremental", "mode", "mtime", "new-volume-script", "newer", "newer-mtime",
    "no-quote-chars", "owner", "owner-map", "pax-option", "quote-chars", "quoting-style", "record-size",
    "rmt-command", "rsh-command", "sort", "sparse-version", "starting-file", "strip-components", "suffix",
    "tape-length", "to-command", "transform", "use-compress-program", "volno-file", "warning", "xattrs-exclude",
    "xattrs-include", "xform"
)
OPTIONAL_VALUE = (
    "atime-preserve", "backup", "checkpoint", "occurrence", "one-top-level", "totals"
)
WITHOUT_VALUE = (
    "absolute-names", "acls", "anchored", "append", "auto-compress", "block-number", "bzip2", "catenate",
    "check-device", "check-links", "clamp-mtime", "compare", "compress", "concatenate", "confirmation",
    "create", "delay-directory-restore", "delete", "dereference", "diff", "exclude-backups", "exclude-caches",
    "exclude-caches-all", "exclude-caches-under", "exclude-vcs", "exclude-vcs-ignores", "extract",
    "force-local", "full-time", "get", "gunzip", "gzip", "hard-dereference", "help", "ignore-case",
    "ignore-command-error", "ignore-failed-read", "ignore-zeros", "incremental", "interactive",
    "keep-directory-symlink", "keep-newer-files", "keep-old-files", "list", "lzip", "lzma", "lzop",
    "multi-volume", "no-acls", "no-anchored", "no-auto-compress", "no-check-device",
    "no-delay-directory-restore", "no-ignore-case", "no-ignore-command-error", "no-null", "no-overwrite-dir",
    "no-recursion", "no-same-owner", "no-same-permissions", "no-seek", "no-selinux", "no-unquote",
    "no-verbatim-files-from", "no-wildcards", "no-wildcards-match-slash", "no-xattrs", "null", "numeric-owner",
    "old-archive", "one-file-system", "overwrite", "overwrite-dir", "portability", "posix", "preserve-order",
    "preserve-permissions", "read-full-records", "recursion", "recursive-unlink", "remove-files", "restrict",
    "same-order", "same-owner", "same-permissions", "seek", "selinux", "show-defaults", "show-omitted-dirs",
    "show-snapshot-field-ranges", "show-stored-names", "show-transformed-names", "skip-old-files", "sparse",
    "test-label", "to-stdout", "touch", "uncompress", "ungzip", "unlink-first", "unquote", "update", "usage",
    "utc", "verbatim-files-from", "verbose", "verify", "version", "wildcards", "wildcards-match-slash",
    "xattrs", "xz", "zstd"
)
RUNS_PROGRAM = ("to-command", "use-compress-program", "info-script", "new-volume-script", "rsh-command", "rmt-command")
SHORT_WITH_VALUE = "bCfFgHIKLNTVX"
SHORT_FLAGS = "acdhijklmnoprstuvwxzABGJMOPRSUWZ01234567?"
LONG_MODE = {"extract": "x", "get": "x", "delete": "r", "to-stdout": "O", "create": "c", "append": "r", "update": "u",
             "concatenate": "A", "catenate": "A", "absolute-names": "P"}
ALL_LONG = frozenset(WITH_VALUE + OPTIONAL_VALUE + WITHOUT_VALUE)


def long_name(name):
    """Return the one long option a (possibly abbreviated) name stands for, or None when it is unknown or ambiguous."""
    found = [name] if name in ALL_LONG else [item for item in ALL_LONG if item.startswith(name)] if name else []
    return found[0] if len(found) == 1 else None


def tar_places(words):
    """Return what a tar command writes: the folders it extracts into, the archive it writes, and what it cannot say.

    -C and --directory count only when it extracts, each one joined onto the one before (a relative -C goes on from
    the last), and --one-top-level=DIR joined onto the last; an extract with no -C goes into the cwd (HERE). -f and
    --file count only when it writes an archive; -g, --listed-incremental, --index-file and --volno-file always
    count, as tar writes a snapshot, a listing or a volume number there. UNKNOWN is returned when the archive's own
    text decides where files go: an extract with -P (absolute names), or with -T or --files-from unless
    --verbatim-files-from is the last word on the matter (a list can hold -C lines), or any option that is not in
    GNU tar's table (so that tar cannot be read: it may take the next word, or write elsewhere). Short options are
    read as bundles with an attached or separate value (-C/dir, -xvCdir, -xfa=b); long ones by their unique prefix
    (--direc=dir, --dir dir). Only an option that asks for a value takes the next word (--anchored, --totals and
    --checkpoint do not); options may come after the archive name; everything after -- is a name; a first word with
    no dash is a bundle. A program tar runs (-I, -F, --to-command, --use-compress-program, --info-script,
    --new-volume-script, --rsh-command, --rmt-command, --checkpoint-action=exec) can write anywhere, so it gives
    UNKNOWN in every mode.
    """
    found = {"C": [], "f": [], "top": [], "w": []}
    letters, base, index = "", "", 0
    sure, listed, verbatim, runs = True, False, False, False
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
            sure = sure and name is not None
            runs = runs or name in RUNS_PROGRAM or name == "checkpoint-action" and "exec" in value
            letters += LONG_MODE.get(name, "")
            kind = {"directory": "C", "file": "f", "one-top-level": "top", "listed-incremental": "w", "index-file": "w",
                    "volno-file": "w"}.get(name)
            listed = listed or name == "files-from"
            verbatim = name == "verbatim-files-from" or verbatim and name != "no-verbatim-files-from"
            if kind and value:
                base = chain(found, kind, base, value)
        elif len(word) > 1 and word.startswith("-") or index == 1 and re.fullmatch(r"[A-Za-z0-9?]+", word):
            dashed, body, at = word.startswith("-"), word.lstrip("-"), 0
            while at < len(body):
                letter, at = body[at], at + 1
                runs = runs or letter in "IF"
                sure = sure and (letter in SHORT_FLAGS or letter in SHORT_WITH_VALUE)
                letters += letter if letter in SHORT_FLAGS + SHORT_WITH_VALUE else ""
                if letter in SHORT_WITH_VALUE:
                    value, at = (body[at:], len(body)) if dashed else ("", at)
                    if not value and index < len(words):
                        value, index = words[index], index + 1
                    listed = listed or letter == "T"
                    if letter in "Cfg" and value:
                        base = chain(found, "w" if letter == "g" else letter, base, value)
    extracts = "x" in letters and "O" not in letters
    other = bool(set(letters) & set("ctdruA"))
    places = (list(found["f"]) if set(letters) & set("cruA") else []) + found["w"]
    if extracts or not sure and not other:
        places += found["C"] + found["top"]
        places += [HERE] if not found["C"] and not found["top"] else []
        if "P" in letters and extracts or listed and not verbatim and extracts or not sure and not other:
            places.append(UNKNOWN)
    return places + ([UNKNOWN] if runs and UNKNOWN not in places else [])


def chain(found, kind, base, value):
    """Record a -C, -f, -g or --one-top-level value in found and return the folder the last -C reached."""
    if kind == "C":
        base = value if value.startswith(("~", "$")) else os.path.join(base, value)
        found["C"].append(base)
    else:
        found[kind].append(os.path.join(base, value) if kind == "top" else value)
    return base
