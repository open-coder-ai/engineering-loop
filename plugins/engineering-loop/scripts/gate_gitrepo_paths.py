"""Find the paths a command writes or removes, and the secret-named files a git add would stage."""
import gate_gitargs
import loop_paths
import os
import re
from gate_base import WRITE_VALUES, git, names, secret_paths
from gate_gitconfig import edits_in_place
from gate_gitrepo_commits import operands, short_flags


MODE_WORD = re.compile(r"[0-7]{3,4}|[ugoa]*[-+=][rwxXst]*(?:,[ugoa]*[-+=][rwxXst]*)*")


def written_paths(program, args):
    """Return the paths a command writes or removes: for cp, ln and install the destination, else every path named."""
    if program == "redirect":
        return list(args)
    if program in ("sed", "perl", "ruby"):
        return [token for token in args if not token.startswith("-")] if edits_in_place(program, args) else []
    if program == "dd":
        return [token[3:] for token in args if token.startswith("of=")]
    if program == "rsync":
        return operands(args)[-1:]
    if program in ("rm", "mv", "chmod"):
        return [token for token in args if token[:1] != "-" and not (program == "chmod" and MODE_WORD.fullmatch(token))]
    if program in ("touch", "mkdir", "mkfifo", "mknod"):
        return [token for token in args if token[:1] != "-"]
    shorts, longs = WRITE_VALUES[program]
    given = operands(args, shorts, longs)
    if program in ("tee", "truncate"):
        return given
    for index, token in enumerate(args):
        if token in ("-t", "--target-directory") and index + 1 < len(args):
            return [args[index + 1]]
        if token.startswith("--target-directory="):
            return [token.split("=", 1)[1]]
        if token.startswith("-t") and not token.startswith("--") and len(token) > 2:
            return [token[2:]]
    if program == "ln" and len(given) == 1:
        return [re.split(r"[/\\]", given[0])[-1]]
    return given[-1:]


def directory_sources(program, args, folder):
    """Return the folders a recursive cp or rsync copies from, so a copy into the git folder can be judged."""
    recursive = short_flags(args) & set("rRa") or {"--recursive", "--archive"} & set(args)
    if program not in ("cp", "rsync") or not recursive:
        return []
    given = operands(args, *WRITE_VALUES["cp"]) if program == "cp" else operands(args)
    flags = ("--target-directory", "--target-directory=", "-t")
    targeted = program == "cp" and any(token.startswith(flags) for token in args)
    sources = given if targeted else given[:-1]
    paths = (os.path.realpath(os.path.join(folder, os.path.expanduser(token))) for token in sources)
    return [path for path in paths if os.path.isdir(path)]


def sweep(args, where):
    """Return the untracked secret-named files a git add would stage: those -A or --all, a folder or a glob picks up."""
    read = gate_gitargs.read("add", args)
    specs = read.operands + read.paths
    everything = gate_gitargs.given("add", args, "all")
    if gate_gitargs.given("add", args, "update") and not everything:
        return []
    listed = []
    if specs:
        listed = names(git(where, "ls-files", "--others", "--exclude-standard", "--full-name", "-z", "--", *specs,
                           check=False))
        listed += [spec for spec in specs if not spec.startswith(":")]
    elif everything:
        listed = names(git(loop_paths.production_root(where) or where, "ls-files", "--others", "--exclude-standard",
                           "-z", check=False))
    import quick_build  # here, not at the top: quick_build's checks import the gate, which imports this module
    unnamed = gate_gitargs.given("add", args, "pathspec-from-file", "interactive")  # any untracked file may go in
    quick_build.ADDING.update(names(git(where, "ls-files", "--others", "--exclude-standard", "--full-name", "-z",
                                        check=False)) if unnamed else listed)
    return secret_paths(listed)
