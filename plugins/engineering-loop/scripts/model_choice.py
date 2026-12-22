"""The person's model for each group of agents: mandatory, never defaulted, recorded, and carried into every session."""
import re



class Refused(Exception):
    """The driver could not run or could not tell: exit 2."""


GROUPS = ("explore", "write", "review")  # the agent groups; --model-agents sets these three and never lead
ALL = GROUPS + ("lead",)  # lead: every item or feature session, the orchestrator agent and the lead
VALUE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:\[\]-]{0,63}")  # a name the tool calls a model, never checked vs a list
UNANSWERED = ("", "unset", "inherit", "none", "n/a", "default", "null")  # the placeholder and silent defaults
FLAG_HELP = "--model-explore, --model-write, --model-review and --model-lead (--model-agents sets the first three)"


def add_flags(parser):
    """Add the model flags to an argument parser; none has a default, so an absent one stays an unanswered group."""
    for group in GROUPS:
        parser.add_argument(f"--model-{group}", help=f"the model the {group} group of agents is started with")
    parser.add_argument("--model-lead", help="the model of every item session, the orchestrator and the lead")
    parser.add_argument("--model-agents", help="the model the explore, write and review groups are started with")


def from_args(args):
    """Return the groups the person named on the command line; a group's own flag beats --model-agents."""
    every = getattr(args, "model_agents", None)
    named = {group: getattr(args, f"model_{group}", None) or every for group in GROUPS}
    named["lead"] = getattr(args, "model_lead", None)  # never set by --model-agents
    return {group: value for group, value in named.items() if value is not None}


def clean(named):
    """Return the answered groups of a mapping, each value stripped; an unanswered one is left out."""
    return {group: str(named[group]).strip() for group in ALL
            if group in named and str(named[group]).strip().lower() not in UNANSWERED}


def require(named, where="this run"):
    """Return {group: model} for the four groups (explore, write, review, lead), or raise Refused with one line.

    There is no default and no inherit: a group the person has not named stops the run before it starts.
    """
    answered = clean(named or {})
    missing = [group for group in ALL if group not in answered]
    if missing:
        raise Refused(f"no model chosen for the {', '.join(missing)} group{'s' if len(missing) > 1 else ''} "
                      f"for {where}: the person must name one for each (there is no default); pass {FLAG_HELP}")
    for group, value in answered.items():
        if not VALUE.fullmatch(value):
            raise Refused(f"the model {value!r} for the {group} group is not a model name "
                          "(letters, digits and . _ : [ ] -, up to 64)")
    return answered


def recorded(status):
    """Return the choice a run's status.json records, or raise Refused when it holds none (an old or edited run)."""
    return require((status or {}).get("models"), "this run (its status.json records no answer)")


def for_resume(status, named):
    """Return the choice a resumed run uses: flags given now (an explicit answer) win over the recorded one."""
    given = clean(named or {})
    if given:
        return require({**(status.get("models") or {}), **given}, "this resumed run")
    return recorded(status)


def launch(argv, entry, models, override=None):
    """Return a session's command line on the lead model: the entry's flag, or a custom command's __MODEL__.

    A custom command (override) carries the model only where it writes __MODEL__. With no answer it is unchanged.
    """
    if not models:
        return argv
    name = models["lead"]
    argv = [word.replace("__MODEL__", name) for word in argv]
    return argv if override else argv + [word.replace("__MODEL__", name) for word in entry.get("model", [])]


def lead_note(models):
    """Return the sentence that tells a lead session the person's answers to pass to project_step.py start."""
    words = " ".join(f"--model-{group} {name}" for group, name in models.items())
    return f" The person's model answers, to pass to every project_step.py start: `{words}`." if words else ""
