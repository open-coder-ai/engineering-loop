"""Which client a lean run is in, and the words that start a helper there."""
import json
import os

from loop_md import read_text

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
PLUGIN = "engineering-loop"
# what the areas of a `Touches:` line mean to a person
TOUCHES = {"public": "it changes what others build on", "data": "it touches stored data",
           "security": "it touches security", "package": "it changes packages"}


def table(name="lean.json"):
    """Return a JSON file beside this module."""
    return json.loads(read_text(os.path.join(SCRIPTS, name)))


def nearest():
    """Return the agent program closest above this process, or "" when none can be told."""
    import process_ancestry as above
    try:
        kind, name = above.walk(above.reader(), os.getppid())
    except above.Unreadable:
        return ""
    return name if kind == "agent" else ""


def client(env=None, closest=nearest):
    """Return the client the run is in, by the variable it gives its commands; `other` when none is seen. An agent
    started from another one's shell has both variables: then the nearer program counts, else the table's first."""
    env = os.environ if env is None else env
    seen = [name for name, key in table()["client_env"].items() if env.get(key)]
    near = closest() if len(seen) > 1 else ""
    return near if near in seen else (seen or ["other"])[0]


def start(agent, model, env=None):
    """Return the words that start the plugin's `agent`: by its name, or as the table says for a client whose
    plugins bring no named helpers."""
    said = table()["helpers"].get(client(env)) or f"{PLUGIN}:{agent}__MODEL__, in the foreground"
    return said.replace("__MODEL__", f", model {model}" if model else "")
