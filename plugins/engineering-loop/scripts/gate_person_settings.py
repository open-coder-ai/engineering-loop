"""The person's own agent settings, which can switch hooks and plugins off: no agent writes them."""
import os

FILES = (".claude/settings.json", ".claude/settings.local.json", ".claude.json")
REFUSAL = ("{name} is not changed by an agent ({how}): the person's own agent settings can switch hooks and plugins "
           "off; a person changes them.")


def refusal(path, folded, how, here, known):
    """Return the refusal for a write to one of them from a repository the loop judges, else []."""
    mine = {folded(os.path.realpath(os.path.expanduser("~/" + name))) for name in FILES}
    if folded(path) in mine and any(known(root) for root in here):
        return [REFUSAL.format(name=path, how=how)]
    return []
