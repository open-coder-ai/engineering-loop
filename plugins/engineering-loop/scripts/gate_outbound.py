"""Programs other than gh that send out for good or switch a session's own controls: publish, upload, claude."""
import re

from gate_base import EXPANSION
from gate_ghleaks import allowed, sent, values
from gate_shell import subcommand

PUBLISH = ("publish: refused, because a published package cannot be taken back; a person publishes it, or writes "
           "`publish package` under `Allowed without asking` in the loop's settings.")
SWITCH = ("claude controls: claude {words} is refused, because it changes which plugins, hooks or servers guard a "
          "session; a person changes them.")

# program: the words that publish, and the options before them that take a value
PUBLISHERS = {"npm": (("publish",),), "pnpm": (("publish",),), "yarn": (("publish",), ("npm", "publish")),
              "bun": (("publish",),), "twine": (("upload",),), "poetry": (("publish",),), "uv": (("publish",),),
              "cargo": (("publish",),), "gem": (("push",),), "flit": (("publish",),), "hatch": (("publish",),),
              "dotnet": (("nuget", "push"),)}
VALUE_FLAGS = ("--registry", "--prefix", "--workspace", "-w", "--filter", "-C", "--dir", "--cwd", "--repository",
               "--directory", "--project", "--manifest-path", "--config", "--color")
CLAUDE_VALUES = ("--model", "--permission-mode", "--settings", "--setting-sources", "--add-dir", "--mcp-config",
                 "--plugin-dir", "--output-format", "--effort")
CLAUDE_CHANGES = {
    "plugin": ("install", "i", "uninstall", "remove", "rm", "enable", "disable", "update"),
    "marketplace": ("add", "remove", "rm", "update"),
    "mcp": ("add", "add-json", "add-from-claude-desktop", "remove", "reset-project-choices"),
    "config": ("set", "add", "remove", "reset"),
}
LOOPBACK = re.compile(r"^(?:https?://)?(?:localhost|127\.0\.0\.1|\[::1\]|0\.0\.0\.0)(?::\d+)?(?:[/?]|$)", re.I)
ADDRESS = re.compile(r"^(?:https?://|ftp://)|^[\w-]+(?:\.[\w-]+)+(?::\d+)?(?:/|$)|^(?:localhost|\[::1\])", re.I)
REMOTE = re.compile(r"^(?:[\w.-]+@)?[\w.-]{2,}::?|^(?:rsync|scp|sftp)://")
COPY_VALUES = ("-i", "-F", "-P", "-o", "-J", "-l", "-c", "-S", "-e", "--rsh", "--exclude", "--include")
FED = re.compile(r"(?<!<)<(?![<(])\s*([^\s<>|;&()]+)|([^;&|\n]+)\|(?!\|)")  # a < file, or what is piped on
READ_IN = re.compile(r"(?:\$\(|`)\s*(?:cat\s+|<\s*)([^)`]+)")  # $(cat file) as an argument


def words(args, flags, count):
    """Return the first count words that are not options or an option's value."""
    found, rest = [], list(args)
    while rest and len(found) < count:
        at, word = subcommand(rest, flags)
        if word is None:
            break
        if not word.startswith("+"):  # cargo +toolchain
            found.append(word)
        rest = rest[at + 1:]
    return found


def publishes(program, args):
    """Say whether this is a publish, one that is not a dry run."""
    if "--dry-run" in args or "--help" in args or "-h" in args:
        return False
    said = words(args, VALUE_FLAGS, 2)
    return any(tuple(said[:len(form)]) == form for form in PUBLISHERS.get(program, ()))


def switches(args):
    """Return the claude words that change plugins, marketplaces, MCP servers or settings, else ''."""
    if "--help" in args or "-h" in args:
        return ""
    said = words(args, CLAUDE_VALUES, 4)
    group = {"plugins": "plugin"}.get(said[0], said[0]) if said else ""
    if group == "plugin" and said[1:2] == ["marketplace"]:
        group, said = "marketplace", said[1:]
    if group not in CLAUDE_CHANGES or len(said) < 2:
        return ""
    changes = said[1] in CLAUDE_CHANGES[group] or EXPANSION.search(said[1])
    return f"{group} {said[1]}" if changes else ""


def curl_files(args):
    """Return the files curl's arguments send, "-" for its standard input."""
    found = []
    for index, token in enumerate(args):
        long, joined, value = token.partition("=") if token.startswith("--") else (token, "", "")
        short = None if token.startswith("--") else re.match(r"^-[A-Za-z]*?([dFT])(.*)$", token)
        if short:
            long, value, joined = "-" + short.group(1), short.group(2), short.group(2)
        if not joined:
            value = args[index + 1] if index + 1 < len(args) else ""
        if long in ("-T", "--upload-file"):
            found.append(value)
        elif long in ("-d", "--data", "--data-ascii", "--data-binary", "--json") and value.startswith("@"):
            found.append(value[1:])
        elif long == "--data-urlencode" and "@" in value and "=" not in value.partition("@")[0]:
            found.append(value.partition("@")[2])
        elif long in ("-F", "--form"):
            held = value.partition("=")[2]
            if held[:1] in ("@", "<"):
                found.append(held[1:].partition(";")[0])
    return found


def uploaded(program, args, source):
    """Return the names of the files a command sends to an address away from this machine."""
    if program in ("scp", "rsync"):
        plain = [token for at, token in enumerate(args)
                 if not token.startswith("-") and (not at or args[at - 1] not in COPY_VALUES)]
        return [name for name in plain[:-1] if not REMOTE.match(name)] if plain and REMOTE.match(plain[-1]) else []
    addresses = [token for token in args if ADDRESS.match(token) and not token.startswith("-")]
    addresses += values(args, "--url")
    if addresses and all(LOOPBACK.match(address) for address in addresses):
        return []
    if program == "curl":
        found = curl_files(args)
    elif program == "wget":
        found = values(args, "--post-file") + values(args, "--body-file")
    else:  # httpie
        found = [token.partition("@")[2] for token in args if "@" in token and "://" not in token]
    if any(name in ("-", ".", "@-") for name in found):  # standard input: what the line feeds it
        found += [word for match in FED.finditer(source) for word in (match.group(1) or match.group(2)).split()]
    found += [word for token in args for match in READ_IN.finditer(token) for word in match.group(1).split()]
    return [name.strip("\"'") for name in found]


def refusal(program, args, folder, source):
    """Return the refusal for a program that publishes, uploads a secret-named file or changes claude's controls."""
    if program in ("python", "python3", "py") or re.fullmatch(r"python3?\.\d+", program):
        if args[:1] != ["-m"] or len(args) < 2:
            return []
        program, args = args[1], args[2:]
    if program in PUBLISHERS:
        unread = program == "npm" and args[:1] and EXPANSION.search(args[0])
        return [PUBLISH] if (publishes(program, args) or unread) and "publish package" not in allowed(folder) else []
    if program == "claude":
        found = switches(args)
        return [SWITCH.format(words=found)] if found else []
    if program in ("curl", "wget", "scp", "rsync", "http", "https", "xh"):
        return sent(uploaded(program, args, source))
    return []
