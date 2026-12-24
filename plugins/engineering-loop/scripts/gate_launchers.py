"""Programs that run a command string, or a script later, which the gate reads: nix-shell, npx, npm exec, at."""
import re

LAUNCHER_TEXT = {"nix-shell": ("--run", "--command"), "npx": ("-c", "--call"), "npm": ("-c", "--call")}
LATER = ("at", "batch")  # run a script they read from stdin or a file at another time, outside the hook
LATER_READS = ("-l", "-d", "-r", "-c", "-V", "--version")  # at's listing and removing forms run nothing


def launcher_command(tokens, program):
    """Return the command text a launcher runs through a shell (nix-shell --run/--command, npx -c/--call, npm exec
    -c/--call), as typed; None when the words give none. Options after -- belong to the command, not the launcher."""
    name, rest = program(tokens[0]), tokens[1:]
    if name not in LAUNCHER_TEXT or name == "npm" and rest[:1] not in (["exec"], ["x"]):
        return None
    for index, word in enumerate(rest):
        if word == "--":
            break
        flag, equals, value = word.partition("=")
        if flag in LAUNCHER_TEXT[name] and equals:
            return value
        if flag in LAUNCHER_TEXT[name]:
            return rest[index + 1] if index + 1 < len(rest) else None
        if name != "nix-shell" and re.match(r"^-c.", word) and not word.startswith("--"):
            return word[2:]
    return None


def runs_later(tokens, program):
    """Say whether the words are at or batch running a job (not listing or removing one)."""
    return program(tokens[0]) in LATER and (tokens[1:2] or [""])[0] not in LATER_READS


def parallel_commands(rest, values):
    """Return the shell command lines parallel runs for its ::: arguments: its command with each argument, or each
    argument alone when it gives no command ({} takes the argument's place)."""
    index = 0
    while index < len(rest) and rest[index].startswith("-") and rest[index] not in (":::", "::::"):
        index += 2 if rest[index] in values else 1
    stop = next((at for at in range(index, len(rest)) if rest[at] in (":::", "::::")), len(rest))
    command, arguments = " ".join(rest[index:stop]), [word for word in rest[stop:] if word not in (":::", "::::")]
    if not command:
        return arguments
    return [command.replace("{}", word) if "{}" in command else f"{command} {word}" for word in arguments]


LAUNCHERS = ("git", "busybox", "xargs", "parallel", "find", "direnv", "ssh", "nix-shell", "npx", "npm", "docker",
             "podman")


def own_words(tokens, program, found):
    """Return the words of a command that run another command which plugin_words still judges, or None for none.

    A wrapper, a shell or a folder-setting program (env, sudo, bash, nsenter ...) has only the other command's words
    worth judging, so None. A launcher (busybox, docker, npm, ssh, xargs, find, npx) keeps its own options and
    operands judged: the words before the one that starts the launched command (found is hidden()'s (kind, at)), or
    all but the command text a -c or --run gives. Any other program, with a shell or git word among its arguments
    only, keeps every word judged. found is the answer of hidden() for the command.
    """
    import gate_wrappers  # read when called: it imports this module
    name = program(tokens[0])
    if name in gate_wrappers.SPECS or name in gate_wrappers.SHELLS or name in gate_wrappers.FOLDER_PROGRAMS:
        return None
    text = launcher_command(tokens, program)
    if text is not None:
        return [word for word in tokens[1:] if text not in word]
    return tokens[1:found[1]] if name in LAUNCHERS else tokens[1:]


MOUNT = re.compile(r"(?:^|[,\s])(?:src|source)=([^,\s]+)|(?:WorkingDirectory|RootDirectory|BindPaths|ReadWritePaths)="
                   r"([^,\s]+)")
# the source of a docker or podman volume, alone or attached to -v, a bundle ending in v, or --volume=: up to the colon
# before the place it is mounted, which on Windows is not the one after the drive letter
VOLUME = re.compile(r"^(?:--volume=|-[A-Za-z]*?v=?)?((?:[A-Za-z]:(?=[\\/]))?[^:]*):")


def named_paths(name, words):
    """Return the paths a launcher's words name that the generic reading drops: a docker or podman --mount src= or
    source=, the source of a volume in any spelling, an attached -w<dir> of nsenter or unshare, and systemd-run's -p
    WorkingDirectory=, RootDirectory=, BindPaths= and ReadWritePaths= (which run the command there, or give it the
    folder)."""
    found = []
    for word in words:
        found += [group for match in MOUNT.finditer(word) for group in match.groups() if group]
        if name in ("docker", "podman") and re.match(r"^-v[^-]", word):
            found.append(word[2:].partition(":")[0])
        volume = VOLUME.match(word) if name in ("docker", "podman") else None
        if volume and volume.group(1):
            found.append(volume.group(1))
        if name in ("nsenter", "unshare") and re.match(r"^-w.", word):
            found.append(word[2:])
    return found


EXEC = ("-exec", "-execdir", "-ok", "-okdir")


def split_exec(words):
    """Return (the words of a find command without its -exec commands, [(the command with {} a file under the start,
    the command with {} the start itself)] for each).  A command is read
    up to its ; or +, with {} replaced by a file under each start path of the find; one with no end is the launched
    command that is judged where it runs, and is only left out."""
    rest, found, index = [], [], 0
    while index < len(words):
        if words[index] not in EXEC:
            rest.append(words[index])
            index += 1
            continue
        end = next((at for at in range(index + 1, len(words)) if words[at] in (";", "+")), None)
        if end is not None:
            found.append(words[index + 1:end])
        index = len(words) if end is None else end + 1
    starts = []
    for word in rest:
        if word.startswith(("-", "(", "!")):
            break
        starts.append(word)
    lines = []
    for command in found:
        for start in (starts or ["."]) if any("{}" in word for word in command) else [""]:
            found_file = start.rstrip("/") + "/__found__" if start else ""  # a file under the start, and the start
            lines.append(([word.replace("{}", found_file) for word in command],
                          [word.replace("{}", start) for word in command]))
    return rest, lines
