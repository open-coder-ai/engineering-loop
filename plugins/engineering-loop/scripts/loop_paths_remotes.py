"""Name the addresses a git argv or a remote setting points at, and write the alternates entry git reads."""
import os
import re
from loop_paths_gitargs import REMOTE_VALUES

# `url.<base>.insteadOf` and `pushInsteadOf` rewrite a remote's address to <base>: the key's own <base> is the address
REWRITES = re.compile(r"^url\.(.+)\.(?:insteadof|pushinsteadof)$", re.IGNORECASE)

# the two settings of a config.worktree that the private copy takes
SPARSE_FLAGS = re.compile(r"^core\.(?:sparsecheckout|sparsecheckoutcone)$", re.IGNORECASE)


def address_named(key, value):
    """Return the address a remote setting names: the value, or for `url.<base>.insteadOf` the <base> it rewrites to."""
    rewrite = REWRITES.match(key)
    return rewrite.group(1) if rewrite else value


def option_addresses(argv, at):
    """Return the addresses a git argv names with an option instead of a positional word: `--repo` (or an unambiguous
    abbreviation of at least `--rep`) of a push, with its value joined or separate, and a remote setting given on the
    command line (`-c` and `--config` before or after the verb, `--config=`). `at` is the verb's index."""
    found, words, skip = [], [str(word) for word in argv], False
    for index, word in enumerate(words):
        if skip:
            skip = False
            found.append(word)
            continue
        name, joined, value = word.partition("=")
        if index > at and name.startswith("--rep") and "--repo".startswith(name):
            if joined:
                found.append(value)
            skip = not joined
        elif word in ("-c", "--config") and index + 1 < len(words):
            key, _, setting = words[index + 1].partition("=")
            if REMOTE_VALUES.match(key):
                found.append(address_named(key, setting))
        elif name == "--config" and joined:
            key, _, setting = value.partition("=")
            if REMOTE_VALUES.match(key):
                found.append(address_named(key, setting))
    return found


CONFIG_VARIABLES = ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_COUNT",
                    "GIT_CONFIG_PARAMETERS")


def reader_env(environ):
    """Return the environment to read a repo's remote settings with: every variable but the GIT_* ones, less the ones
    that choose which config files git reads or hold settings (a global file or a `GIT_CONFIG_KEY_n` pair names a
    remote the real git run sees too)."""
    return {name: value for name, value in environ.items() if not name.upper().startswith("GIT_")
            or name.upper() in CONFIG_VARIABLES or name.upper().startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))}


def config_env_remote(argv):
    """Say whether a git argv sets a remote setting with `--config-env` (`--config-env=<key>=<variable>` or the two
    words): the address is in an environment variable this reader does not look up, so no local path is trusted."""
    words = [str(word) for word in argv]
    for index, word in enumerate(words):
        value = word[len("--config-env="):] if word.startswith("--config-env=") else (
            words[index + 1] if word == "--config-env" and index + 1 < len(words) else None)
        if value is not None and REMOTE_VALUES.match(value.partition("=")[0]):
            return True
    return False


def alternates_value(path):
    """Return a path as one entry of GIT_ALTERNATE_OBJECT_DIRECTORIES. The list splits at the path separator (`:`, or
    `;` on Windows), so an entry that holds one, or starts with a double quote, is written the way git reads it: in
    double quotes, with a backslash before a backslash or a quote."""
    if os.pathsep not in path and not path.startswith('"'):
        return path
    return '"' + path.replace("\\", "\\\\").replace('"', '\\"') + '"'


def sparse_flags(pairs):
    """Return the (key, value) pairs of a config.worktree's parsed settings that the private copy takes: the two
    sparse-checkout flags and nothing else."""
    return [(key, value) for key, value in pairs or [] if SPARSE_FLAGS.match(key)]
