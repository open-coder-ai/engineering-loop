"""Whose agent an Agent call ran: the loop's seals take a return only from this plugin's own agent."""
import os
import re

PLUGIN = "engineering-loop"
HOMES = (".claude", ".cursor", ".github", ".codex")  # each may hold an agents folder
MOVED = {".codex": "CODEX_HOME"}  # where the user's own one is, when a variable says so
MOST = 2000  # agent files looked at in one folder


def ours(kind, agent, folder):
    """Say whether subagent_type `kind` can only mean the plugin's `agent`, for a session in `folder`. With a prefix
    it is the plugin's; without one, no agent file of that name is in the repository or the user's folder; a call that
    names no type says nothing and stands."""
    if not kind:
        return True
    prefix, _, name = str(kind).rpartition(":")
    if name != agent:
        return False
    return prefix == PLUGIN if prefix else not defined(agent, folder)


def places(folder):
    """Yield the folder, each folder above it up to its repository's top, and the user's home."""
    here = os.path.abspath(folder or ".")
    while True:
        yield here
        above = os.path.dirname(here)
        if os.path.exists(os.path.join(here, ".git")) or above == here:
            break
        here = above
    yield os.path.expanduser("~")


def homes(folder, names=HOMES):
    """Yield each app folder of these names that a session in `folder` reads, there or not."""
    for place in places(folder):
        yield from (os.path.join(place, name) for name in names)
    yield from (os.environ[MOVED[name]] for name in names if os.environ.get(MOVED.get(name, "")))


def defined(agent, folder):
    """Say whether an agent file of this name, by file name or by its `name:` line, is where an app reads them."""
    wanted = re.compile(rf"(?m)^name[ \t]*[:=][ \t]*[\"']?{re.escape(agent)}[\"']?[ \t]*\r?$")
    for home in homes(folder):
        seen = 0
        for top, _, names in os.walk(os.path.join(home, "agents")):
            for name in names:
                seen += 1
                if name.split(".")[0] == agent or seen > MOST:
                    return True
                try:
                    with open(os.path.join(top, name), encoding="utf-8", errors="replace") as handle:
                        if wanted.search(handle.read(4096)):
                            return True
                except OSError:
                    return True  # a file that cannot be read may be it
    return False
