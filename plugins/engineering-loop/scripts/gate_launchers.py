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
