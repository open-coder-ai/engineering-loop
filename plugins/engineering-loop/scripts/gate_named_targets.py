"""Gate: one question of any command: does it write to a target it names, and is that one of the person's settings
files or the folder they lie in? A program not known to only read the file it names is taken to write it."""
import bisect
import os
import re
import shlex

import gate_folders
import gate_person_settings as settings
import gate_records
import gate_trust
import loop_paths
from gate_once import once

KEEPS_CONTENT = ("chmod", "chown", "chgrp", "chattr", "setfacl", "cd", "pushd", "export", "declare", "local")
ELSEWHERE = ("rm", "find")  # gate_person_settings.folder_refusal and the written paths judge these
TRANSFERS = ("cp", "ln", "install", "rsync", "mv", "scp")  # they write where they put, and only read a source
SCP_VALUES = "PiFSoclJD"
READER_OUTPUT = {"sort": ("-o", "--output"), "tree": ("-o",), "base64": ("-o", "--output"), "openssl": ("-out",)}
SECOND_OUTPUT = ("uniq", "xxd")  # the second plain word is the file written
SENDS = ("-T", "--upload-file")  # the value is read and sent
UNPACKERS = ("tar", "bsdtar", "unzip", "7z", "7za", "cpio")
INTO = {"unzip": ("-d",), "tar": ("-C", "--directory"), "bsdtar": ("-C", "--directory"), "7z": ("-o",),
        "7za": ("-o",), "cpio": ("-D", "--directory"), "wget": ("-P", "--directory-prefix"), "curl": ("--output-dir",)}


def held():
    """Return each settings file, folded, with its real path."""
    return {gate_trust.folded(os.path.realpath(path)): os.path.realpath(path) for path in settings.files()}


def holders():
    """Return the folders the settings files lie in, folded; the home folder, which holds far more, is none of them."""
    home = gate_trust.folded(os.path.realpath(os.path.expanduser("~")))
    return {folded for folded in (gate_trust.folded(os.path.dirname(path)) for path in held().values())
            if folded != home}


def place(word, folder):
    """Return the real path a word names from a folder."""
    return os.path.realpath(os.path.join(folder, os.path.expanduser(word)))


def named_file(word, folder, files=None):
    """Return the settings file a word names, else ''."""
    files = held() if files is None else files
    return next((files[folded] for folded in (gate_trust.folded(os.path.realpath(path))
                 for path in gate_folders.named(word, folder)) if folded in files), "")


def holds(word, folder):
    """Say whether a word names a folder the settings lie in."""
    return gate_trust.folded(place(word, folder)) in holders()


def forms(word):
    """Return a word and the value written onto it: --out=V, of=V, -oV."""
    found = [word]
    if "=" in word:
        found.append(word.partition("=")[2])
    elif re.match(r"-[A-Za-z].", word):
        found.append(word[2:])
    return found


def values(args, options):
    """Return the values given to any of these options, joined or as the next word."""
    found = []
    for at, word in enumerate(args):
        for option in options:
            if word == option:
                found += args[at + 1:at + 2]
            elif word.startswith(option + "=") or len(option) == 2 and word.startswith(option) and word != option:
                found.append(word[len(option):].lstrip("="))
            elif len(option) == 2 and re.fullmatch(rf"-[A-Za-z]+{option[1]}", word):
                found += args[at + 1:at + 2]
    return found


def plain(args):
    """Return the words that are no option."""
    return [word for word in args if not word.startswith("-")]


def archive_target(program, args):
    """Return words an archiver writes when it only makes an archive, else None (it may unpack, or is no archiver)."""
    if program in ("tar", "bsdtar"):
        flags = [word for at, word in enumerate(args) if word.startswith("-") or at == 0]
        if "--create" in args or any(re.fullmatch(r"-?[A-Za-z]*c[A-Za-z]*", word) for word in flags):
            return values(args, ("-f", "--file")) + args[1:2] * bool(args and re.fullmatch(r"[A-Za-z]*f", args[0]))
    if program == "zip":
        return plain(args)[:1]
    return None


def written_words(program, args):
    """Return the words of a command that may name a file it writes."""
    made = archive_target(program, args)
    if made is not None:
        return made
    sent = values(args, SENDS)
    return [form for word in args if word not in sent for form in forms(word) if form and form[:1] not in "-@"]


def scp_words(args):
    """Return (sources, target) of an scp."""
    words, skip = [], False
    for word in args:
        if not skip and not word.startswith("-"):
            words.append(word)
        skip = not skip and len(word) == 2 and word[0] == "-" and word[1] in SCP_VALUES
    return words[:-1], (words or [""])[-1]


def scp_lands(args, folder):
    """Return the settings file an scp puts something at, else ''."""
    sources, target = scp_words(args)
    if ":" in target:
        return ""
    if named_file(target, folder):
        return named_file(target, folder)
    if holds(target, folder):
        for source in sources:
            name = os.path.basename(source.rpartition(":")[2].rstrip("/"))
            if name in ("", ".") or name in settings.CONFIG_FILES or gate_folders.GLOB.search(name):
                return os.path.join(place(target, folder), name)
    return ""


def fetched(program, args, folder):
    """Return the folder a download lands a settings file in, else ''."""
    into = values(args, INTO[program])
    here = program == "wget" and not values(args, ("-O", "--output-document")) or program == "curl" and (
        "--remote-name" in args or "--remote-name-all" in args
        or any(re.fullmatch(r"-[A-Za-z]*[OJ][A-Za-z]*", word) for word in args))
    if not into and not here:
        return ""
    names = [os.path.basename(word.split("?")[0]) for word in args if "://" in word]
    if names and all(name and name not in settings.CONFIG_FILES for name in names):
        return ""
    return next((word for word in into or ["."] if holds(word, folder)), "")


def unpacked(program, args, folder):
    """Return the folder of the settings files an archive is unpacked into, else ''."""
    mode = args[0].lstrip("-") if args else ""
    extracts = {"unzip": not any(re.fullmatch(r"-[A-Za-z]*[lptvz][A-Za-z]*", word) for word in args),
                "7z": mode in ("x", "e"), "7za": mode in ("x", "e"),
                "cpio": any(re.fullmatch(r"-[A-Za-z]*i[A-Za-z]*|--extract", word) for word in args)}.get(
        program, "--extract" in args or "--get" in args or any(
            re.fullmatch(r"-?[A-Za-z]*x[A-Za-z]*", word) for at, word in enumerate(args)
            if at == 0 or word.startswith("-")))
    if not extracts or "--to-stdout" in args or program in ("tar", "bsdtar") and any(
            re.fullmatch(r"-[A-Za-z]*O[A-Za-z]*", word) for word in args):
        return ""
    return next((word for word in values(args, INTO[program]) or ["."] if holds(word, folder)), "")


def cleaned(args, folder):
    """Return the settings file a git clean may remove, else ''."""
    at = 0
    while at < len(args) and args[at].startswith("-"):
        if args[at] == "-C" and at + 1 < len(args):
            folder = place(args[at + 1], folder)
        at += 2 if args[at] in ("-C", "-c") else 1
    rest = args[at + 1:]
    if args[at:at + 1] != ["clean"] or "--dry-run" in rest or any(
            re.fullmatch(r"-[A-Za-z]*n[A-Za-z]*", word) for word in rest):
        return ""
    starts = plain(rest) or ["."]
    reached = [place(start, folder) for start in starts]
    return next((path for at in reached for path in held().values() if settings.below(at, path)), "")


def fed(args, folder, source):
    """Return the settings file a find on the line hands to args, the program xargs or parallel runs, else ''."""
    name = os.path.basename(args[0]) if args else ""
    if not name or name in KEEPS_CONTENT or gate_trust.reads_only(name, args[1:]):
        return ""
    return once(("found by find", source, folder), lambda: found_on(source, folder))


def found_on(source, folder):
    """Return the settings file that a find of the line, piped on, may hand over, else ''."""
    lex = shlex.shlex(source, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    try:
        words = list(lex)
    except ValueError:
        return ""
    ends = [at for at, word in enumerate(words) if re.fullmatch(r"[|&;]+", word)] + [len(words)]
    for at, word in enumerate(words):
        if os.path.basename(word) != "find":
            continue
        end = ends[bisect.bisect_left(ends, at + 1)]
        if words[end:end + 1] != ["|"]:
            continue
        found = words[at + 1:end]
        for path in held().values():
            for start in settings.starts(found):
                if settings.swept([*found, "-exec", "rm", "{}", ";"], place(start, folder), path):
                    return path
    return ""


def stored_at(program, args, folder):
    """Return the word by which a program not known to only read names the sealed store, else ''. A copy, a move, a
    removal and code are judged by the paths they write, git by the loop home's own rule."""
    if program in ("git", "cd", "pushd") or program in TRANSFERS or gate_trust.language(program) \
            or gate_trust.reads_only(program, args):
        return ""
    home = loop_paths.home()
    return next((word for word in written_words(program, args) if gate_records.in_store(place(word, folder), home)), "")


def writes_at(program, args, folder):
    """Return the settings file, or their folder, that a command writes, else ''."""
    if program == "git":
        if "clean" in args:
            return cleaned(args, folder)
        if any(word in gate_trust.GIT_READS for word in args):
            return ""
    if program in READER_OUTPUT:
        return next((found for word in values(args, READER_OUTPUT[program])
                     if (found := named_file(word, folder))), "")
    if program in SECOND_OUTPUT:
        return next((found for word in plain(args)[1:2] if (found := named_file(word, folder))), "")
    if program == "scp":
        return scp_lands(args, folder)
    if program in KEEPS_CONTENT or program in ELSEWHERE or program in TRANSFERS or gate_trust.language(program) \
            or gate_trust.reads_only(program, args):
        return ""
    if program in ("wget", "curl") and (found := fetched(program, args, folder)):
        return place(found, folder)
    if program in UNPACKERS and archive_target(program, args) is None and (found := unpacked(program, args, folder)):
        return place(found, folder)
    files = held()
    words = written_words(program, args)
    return next((found for word in words if (found := named_file(word, folder, files))), "")


def refusal(program, args, folder, start):
    """Return the refusal for a command that writes a settings file it names, from a repository the loop judges."""
    if program == "busybox" and args:
        program, args = os.path.basename(args[0]), args[1:]
        if program in ELSEWHERE + TRANSFERS:
            gone = settings.folder_refusal(program, args, folder, start) if program != "scp" else []
            last = named_file(args[-1], folder) if args else ""
            return gone or (settings.said(last, program, folder, start) if last else [])
    stored = stored_at(program, args, folder)
    if stored:
        return settings.said(stored, program, folder, start, text=gate_records.STORE_REFUSAL)
    name = writes_at(program, args, folder)
    return settings.said(name, program, folder, start) if name else []


def carried(args, folder, start, source):
    """Return the refusal for a program run on the names a find of the line finds, where a settings file is one."""
    name = fed(args, folder, source)
    return settings.said(name, os.path.basename(args[0]), folder, start) if name else []
