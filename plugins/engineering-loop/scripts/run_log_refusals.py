"""The refusals and the quiet runner of the run-log hook: no model chosen, an unreadable or oversize run log."""
import contextlib
import interpreter
import io
import os


def repair_step(spec_dir):
    """Return the command that repairs a run log that cannot be read."""
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "collect_run_summary.py")
    return interpreter.script_command(script, "repair", interpreter.path_word(spec_dir))


def short(agent):
    """Return the name a person reads: planner-agent is planner."""
    return agent.removesuffix("-agent")


def quiet(function, args):
    """Run a begin or end command with its output kept; return (exit code, its printed lines)."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            code = function(args)
        except SystemExit as stopped:
            code = stopped.code if isinstance(stopped.code, int) and stopped.code else 2
    return code, [line for line in out.getvalue().splitlines() if line.strip()]


def model_group(name):
    """Return the model group (explore, write or review) a shipped agent belongs to, or None for any other name."""
    import collect_run_summary_log as log
    return next((group for group, names in log.MODEL_GROUPS.items() if name in names), None)


def model_refusal(args):
    """Return why the call is refused for want of a model, or '' when it names one (the person's answer for the
    agent's group: never `inherit`, never an omitted parameter), when the agent belongs to no group, or when the
    program itself ordered this call without one (a client whose sessions keep their own model)."""
    import model_choice
    group = model_group(args.agent)
    named = str(args.model).strip().lower() not in model_choice.UNANSWERED
    if group is None or named or getattr(args, "own_model", False):
        return ""
    return (f"no model chosen for the {group} group: the person must name one (the settings file's Models line, "
            f"or --model-{group}); start {short(args.agent)} again with its model parameter set")


def log_refusal(args):
    """Return why the call is refused because the run log cannot be read, or ''. A log that `load` refuses blocks
    every later record, so the budget cannot be counted: nothing starts until `repair` or a person's edit."""
    import collect_run_summary_log as log
    def read(_):
        """Read the log; the result is the exit code."""
        log.load_or_empty(args.spec_dir)
        return 0

    code, lines = quiet(read, args)
    if code == 0:
        return ""
    import loop_md
    path = log.log_path(args.spec_dir)
    if os.path.isfile(path) and os.path.getsize(path) > loop_md.MAX_BYTES:  # `repair` cannot shrink a whole log
        return (f"the run log is {os.path.getsize(path)} bytes, over the {loop_md.MAX_BYTES} a reader takes; no agent "
                f"starts until a person keeps it (keep_run_log.py) and moves {path} aside")
    return f"{'; '.join(lines) or 'the run log cannot be read'}; run {repair_step(args.spec_dir)}"
