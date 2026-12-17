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


LAUNCHERS = ("git", "busybox", "xargs", "parallel", "find", "direnv", "ssh", "nix-shell", "npx", "npm", "docker",
             "podman")


def launches(tokens, program):
    """Say whether the command is itself a program that runs another command (a wrapper, a shell, git, a launcher): its
    own words are then the other command's, judged where that one is. Any other program keeps its own words judged,
    whatever shell word or git word a later argument is."""
    name = program(tokens[0])
    import gate_wrappers  # read when called: it imports this module
    return name in gate_wrappers.SPECS or name in gate_wrappers.SHELLS or name in gate_wrappers.FOLDER_PROGRAMS \
        or name in LAUNCHERS or launcher_command(tokens, program) is not None
