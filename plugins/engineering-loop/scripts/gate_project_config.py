"""Read the -c settings before a git subcommand for the project branch rule: only a key that can change which ref a
command writes is refused or applied; every other key passes.

MOVING is the table of such keys, from a pass over every section of git-config(1) (git 2.43, `git help --config`):
remote.* (refspecs, mirror, URLs, the default push remote), branch.<name>.* (a branch's upstream and remote; not
branch.sort or branch.autoSetupMerge, which name no branch), init.templateDir (git init copies ref files), url.*
(insteadOf rewrites the repository), include.* and includeIf.* (more settings from a file), alias.* (another
command), push.default, rebase.updateRefs, rebase.instructionFormat (a %n in it adds a line to the rebase's todo
list, and an `update-ref` line there moves any branch) and core.hooksPath (hooks run inside every ref-writing
command). The ones in APPLIED the rule takes into the State instead. An editor may rewrite a rebase's todo list, so
core.editor and sequence.editor other than `true` or `:` are refused where a rebase may read one (editor_of). A key
that only names a program git runs (core.sshCommand, credential.helper, a merge driver) is loop_gate's own -c rule.
"""
import re

from gate_project_names import Unread
from gate_project_state import bare_of

MOVING = re.compile(r"^(?:remote|url|include|includeif|alias)\..+\Z|^branch\..+\..+\Z|^(?:push\.default|rebase\."
                    r"(?:updaterefs|instructionformat)|core\.hookspath|init\.templatedir)\Z", re.I | re.S)
APPLIED = re.compile(r"^(?:push\.default|remote\..+\.(?:push|mirror|fetch)|branch\..+\.merge|rebase\.updaterefs)\Z",
                     re.I | re.S)
EDITORS = re.compile(r"^(?:core\.editor|sequence\.editor)\Z", re.I)
IDLE_EDITORS = ("true", ":")
# A key as git reads one: section, an optional subsection of any text, and a variable name; git stops on any other.
KEY = re.compile(r"^[a-z0-9-]+\.(?:.*\.)?[a-z][a-z0-9-]*\Z", re.I | re.S)
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
TRUE, FALSE = ("true", "yes", "on", "1"), ("false", "no", "off", "0")
USES = {"push": ("push",), "fetch": ("fetch",), "pull": ("fetch", "rebase"), "rebase": ("rebase",),
        "remote update": ("fetch",), "remote prune": ("fetch",), "remote rename": ("fetch",)}


def settings(options):
    """Yield (name, value) of each -c setting before a git subcommand; raise Unread for --config-env (its value is
    in the environment) and for a name git would not read as a key."""
    for at, token in enumerate(options):
        if token == "--config-env" or token.startswith("--config-env="):
            raise Unread("git --config-env, a setting from the environment")
        if at and options[at - 1] == "-c":
            continue  # the value of the -c before it
        value = options[at + 1] if token == "-c" and at + 1 < len(options) else token[2:] if token.startswith(
            "-c") and len(token) > 2 else None
        if value is None:
            continue
        name, _, given = value.partition("=")
        if not KEY.match(name) or CONTROL.search(name):
            raise Unread(f"git -c {name}, a setting name the gate cannot read")
        yield name, given


def overrides(options):
    """Return [(key, value)] of the -c settings the rule applies to the State, every value of a repeated key; raise
    Unread for any other setting that can change which ref a command writes."""
    found = []
    for name, given in settings(options):
        if APPLIED.match(name):
            found.append((name.lower(), given))
        elif MOVING.match(name):
            raise Unread(f"git -c {name}, a setting that may change where a ref goes")
    return found


def editor_of(options):
    """Return the first -c editor setting that is not an idle one (`true`, `:`), else None."""
    return next((f"{name}={given}" for name, given in settings(options)
                 if EDITORS.match(name) and given not in IDLE_EDITORS), None)


def boolean(value):
    """Return a git boolean setting's value, or raise Unread."""
    if value.lower() in TRUE or value == "":
        return True
    if value.lower() in FALSE:
        return False
    raise Unread(f"the setting value {value}")


def applied(state, found, key):
    """Return the State with the -c settings of the command applied: push and fetch settings, rebase.updateRefs.

    A setting the command does not use (a push setting on a fetch) is refused: the gate reads only what applies.
    """
    uses = USES.get(key, ())
    for name, _ in found:
        kind = "rebase" if name == "rebase.updaterefs" else "fetch" if name.endswith(".fetch") else "push"
        if kind not in uses:
            raise Unread(f"git -c {name} {key}, a setting git {key} does not use")
    last = dict(found)
    pushes = tuple(value for name, value in found if name.endswith(".push"))
    mirrors = [value for name, value in found if name.endswith(".mirror")]
    merges = tuple((name[len("branch."):-len(".merge")], value) for name, value in found if name.endswith(".merge"))
    if pushes or mirrors or merges or "push.default" in last:
        if state.pushconf is None or state.current is None:
            raise Unread("git -c with a push setting, beside push settings the gate has not read")
        specs, mirror, default, merge = state.pushconf
        merge = last.get(f"branch.{state.current.lower()}.merge", merge)
        conf = (specs + pushes, mirror or any(boolean(value) for value in mirrors), last.get("push.default", default),
                merge)
        state = state._replace(pushconf=conf, bare=bare_of(conf, state.current),
                               merges=None if state.merges is None else merges + tuple(state.merges))
    fetched = tuple(value for name, value in found if name.endswith(".fetch"))
    if fetched:
        if state.fetched is None:
            raise Unread("git -c remote.<name>.fetch, beside fetch settings the gate has not read")
        state = state._replace(fetched=state.fetched + fetched)
    if "rebase.updaterefs" in last:
        state = state._replace(update_refs=boolean(last["rebase.updaterefs"]))
    return state
