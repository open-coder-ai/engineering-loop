"""Gate: does a command write to a target it names, and is that one of the person's settings files, their folder, or
the sealed store? For the settings the forms that write are listed: a person reads those files all day, and a program
that only names one passes, though an unknown program could write it. Nobody reads the store by hand, so there a
program not known to only read the file it names is taken to write it."""
import bisect
import fnmatch
import os
import re
import shlex

import gate_folders
import gate_person_settings as settings
import gate_records
import gate_trust
import loop_paths
from gate_once import once

ELSEWHERE = ("rm", "find")  # gate_person_settings.folder_refusal and the written paths judge these
TRANSFERS = ("cp", "ln", "install", "rsync", "mv", "scp")  # they write where they put, and only read a source
SCP_VALUES = "PiFSoclJD"
OUTPUTS = {"sort": ("-o", "--output"), "tree": ("-o",), "base64": ("-o", "--output"), "openssl": ("-out",),
           "curl": ("-o", "--output"), "wget": ("-O", "--output-document", "-o", "--output-file"),
           "find": ("-fprint", "-fprint0", "-fprintf", "-fls"), "time": ("-o", "--output")}
TAKES = ("rm", "unlink", "rmdir", "mv", "shred", "truncate", "tee", "sponge", "touch")  # each operand is changed
EDITS_IN_PLACE = ("sed", "gsed", "perl")  # with -i
SECOND_OUTPUT = ("uniq", "xxd")  # the second plain word is the file written
SENDS = ("-T", "--upload-file")  # the value is read and sent
UNPACKERS = ("tar", "bsdtar", "unzip", "7z", "7za", "cpio")
INTO = {"unzip": ("-d",), "tar": ("-C", "--directory", "--one-top-level"), "bsdtar": ("-C", "--directory"),
        "7z": ("-o",),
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


def flags(word, letters):
    """Say whether a word is a cluster of one-letter options that holds one of these letters; one pass over it."""
    return word[:1] == "-" and word[1:].isalpha() and any(letter in word for letter in letters)


def plain(args):
    """Return the words that are no option."""
    return [word for word in args if not word.startswith("-")]


def archive_target(program, args):
    """Return words an archiver writes when it only makes an archive, else None (it may unpack, or is no archiver)."""
    if program in ("tar", "bsdtar"):
        named = [word for at, word in enumerate(args) if word.startswith("-") or at == 0]
        if "--create" in args or any(word.lstrip("-").isalpha() and "c" in word for word in named):
            return values(args, ("-f", "--file")) + args[1:2] * bool(args and re.fullmatch(r"[A-Za-z]*f", args[0]))
    if program == "zip":
        return plain(args)[:1]
    return None


def written_words(program, args):
    """Return the words of a command that may name a file it writes."""
    made = archive_target(program, args)
    if made is not None:
        return made
    sent = set(values(args, SENDS))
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
    """Return the folder a download lands a settings file in, else ''. A URL that ends in no name lands none; -J takes
    the server's name, which may be any."""
    into = values(args, INTO[program])
    served = program == "curl" and any(flags(word, "J") or word == "--remote-header-name" for word in args)
    here = program == "wget" and not values(args, ("-O", "--output-document")) or program == "curl" and (
        served or "--remote-name" in args or "--remote-name-all" in args
        or any(flags(word, "O") for word in args))
    if not into and not here:
        return ""
    names = [os.path.basename(word.split("?")[0]) for word in args if "://" in word]
    if names and not served and not any(name in settings.CONFIG_FILES for name in names):
        return ""
    return next((word for word in into or ["."] if holds(word, folder)), "")


def spares(program, args):
    """Say whether an unpacking names members and none of them can be a settings file at the top of the folder."""
    if any(word.startswith(("--strip", "--transform", "--wildcards")) for word in args):
        return False
    given = set(values(args, ("-f", "--file", "-d", *INTO[program])))
    words = [word for word in plain(args) if word not in given]
    if program in ("tar", "bsdtar") and args and not args[0].startswith("-"):
        words = words[2 if "f" in args[0] else 1:]  # the mode word, then the archive
    elif program == "unzip":
        words = words[1:]  # the archive
    elif program not in ("tar", "bsdtar"):
        return False
    members = [word.removeprefix("./").rstrip("/") for word in words]
    return bool(members) and not any(
        member in ("", ".") or "/" not in member and any(fnmatch.fnmatchcase(name, member)
                                                          for name in settings.CONFIG_FILES) for member in members)


def unpacked(program, args, folder):
    """Return the folder of the settings files an archive is unpacked into, else ''."""
    mode = args[0].lstrip("-") if args else ""
    extracts = {"unzip": not any(flags(word, "lptvz") for word in args),
                "7z": mode in ("x", "e"), "7za": mode in ("x", "e"),
                "cpio": any(flags(word, "i") or word == "--extract" for word in args)}.get(
        program, "--extract" in args or "--get" in args or any(
            word.lstrip("-").isalpha() and "x" in word for at, word in enumerate(args)
            if at == 0 or word.startswith("-")))
    if not extracts or "--to-stdout" in args or program in ("tar", "bsdtar") and any(
            flags(word, "O") for word in args):
        return ""
    if spares(program, args):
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
    if args[at:at + 1] != ["clean"] or "--dry-run" in rest or any(flags(word, "n") for word in rest):
        return ""
    starts = plain(rest) or ["."]
    reached = [place(start, folder) for start in starts]
    return next((path for at in reached for path in held().values() if settings.below(at, path)), "")


def fed(args, folder, source):
    """Return found_on's answer for args, the program xargs or parallel runs, else ''. Only a program that removes or
    writes what it is handed counts."""
    if args[:1] and os.path.basename(args[0]) == "busybox":
        args = args[1:]
    name = os.path.basename(args[0]) if args else ""
    edits = name in EDITS_IN_PLACE and any(re.match(r"-[A-Za-z]*i|--in-place", word) for word in args)
    if name not in TAKES and not edits:
        return ""
    return once(("found by find", source, folder), lambda: found_on(source, folder))


def piped_finds(source):
    """Return the words of each different find of the line whose output is piped on."""
    lex = shlex.shlex(source, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    try:
        words = list(lex)
    except ValueError:
        return []
    ends = [at for at, word in enumerate(words) if re.fullmatch(r"[|&;]+", word)] + [len(words)]
    found = {}
    for at, word in enumerate(words):
        if os.path.basename(word) == "find":
            end = ends[bisect.bisect_left(ends, at + 1)]
            if words[end:end + 1] == ["|"]:
                found[tuple(words[at + 1:end])] = None
    return list(found)


def found_on(source, folder):
    """Return (the settings file or the store that a find of the line may hand over, is it the store),
            else ('', False)."""
    home = os.path.realpath(loop_paths.home())
    for found in once(("piped finds", source), lambda: piped_finds(source)):
        starts = [place(start, folder) for start in settings.starts(list(found))]
        stored = next((at for at in starts if at == home or gate_records.in_store(at, home)), "")
        if stored:
            return stored, True
        for path in held().values():
            if any(settings.swept([*found, "-exec", "rm", "{}", ";"], start, path) for start in starts):
                return path, False
    return "", False


def stored_at(program, args, folder):
    """Return the word by which a command writes the sealed store, else ''. A program not known to only read it is
    taken to write it, and a reader writes where its output option says. A copy, a move, a removal and code are judged
    by the paths they write, git by the loop home's own rule."""
    words = values(args, OUTPUTS.get(program, ())) + (plain(args)[1:] if program in SECOND_OUTPUT else [])
    if program == "scp":
        words += [scp_words(args)[1]]
    elif not (program in ("git", "cd", "pushd") or program in TRANSFERS or gate_trust.language(program)
              or gate_trust.reads_only(program, args)):
        words += written_words(program, args)
    if not words:
        return ""
    home = loop_paths.home()
    return next((word for word in words if ":" not in word and any(
        gate_records.in_store(os.path.realpath(path), home) for path in gate_folders.named(word, folder))), "")


def other_forms(program, args):
    """Return the words that further writing forms write."""
    if program in ("gunzip", "unxz", "bunzip2", "unzstd") and not any(flags(word, "cl") for word in args):
        return [word.rsplit(".", 1)[0] for word in plain(args) if word.endswith((".gz", ".xz", ".bz2", ".zst"))]
    if program == "docker" and args[:1] == ["cp"]:
        return [word for word in plain(args)[1:][-1:] if ":" not in word]
    if program == "script":
        return plain(args)[-1:]
    if program == "curl":
        return [os.path.join(into, name) for into in values(args, INTO["curl"]) for name in values(args,
                OUTPUTS["curl"])]
    if gate_trust.language(program) == "python" and "json.tool" in args:
        return plain(args[args.index("json.tool") + 1:])[1:]
    return []


def writes_at(program, args, folder):
    """Return the settings file, or their folder, that a command writes in one of the listed forms, else ''."""
    if program == "git":
        return cleaned(args, folder) if "clean" in args else ""
    if program == "scp":
        return scp_lands(args, folder)
    words = values(args, OUTPUTS.get(program, ()))
    words += plain(args) if program in ("sponge", "shred") else []
    skipped = set(values(args, ("-f", "-s", "-w"))) if program == "uniq" else set()
    words += [word for word in plain(args) if word not in skipped][1:2] if program in SECOND_OUTPUT else []
    words += other_forms(program, args)
    if found := next((found for word in words if (found := named_file(word, folder))), ""):
        return found
    if program in ("wget", "curl") and (found := fetched(program, args, folder)):
        return place(found, folder)
    if program in UNPACKERS and archive_target(program, args) is None and (found := unpacked(program, args, folder)):
        return place(found, folder)
    return ""


def applet_writes(program, args, folder):
    """Return the settings file that a busybox applet writes by its operands, else ''."""
    if program == "dd":
        words = [word[3:] for word in args if word.startswith("of=")]
    elif program in TAKES or program == "sed" and any(word.startswith(("-i", "--in-place")) for word in args):
        words = plain(args)
    else:
        return ""
    return next((found for word in words if (found := named_file(word, folder))), "")


def refusal(program, args, folder, start):
    """Return the refusal for a command that writes a settings file or the sealed store, from a repository the loop
    judges."""
    applet = ""
    if program == "busybox" and args:
        program, args = os.path.basename(args[0]), args[1:]
        if program in ELSEWHERE + TRANSFERS:
            gone = settings.folder_refusal(program, args, folder, start) if program != "scp" else []
            last = named_file(args[-1], folder) if args else ""
            return gone or (settings.said(last, program, folder, start) if last else [])
        applet = applet_writes(program, args, folder)
    stored = stored_at(program, args, folder)
    if stored:
        return settings.said(stored, program, folder, start, text=gate_records.STORE_REFUSAL)
    name = applet or writes_at(program, args, folder)
    return settings.said(name, program, folder, start) if name else []


def carried(args, folder, start, source):
    """Return the refusal for a program run on the names a find of the line finds, where a settings file or the sealed
    store is among them."""
    name, stored = fed(args, folder, source) or ("", False)
    text = gate_records.STORE_REFUSAL if stored else settings.REFUSAL
    return settings.said(name, os.path.basename(args[0]), folder, start, text=text) if name else []
