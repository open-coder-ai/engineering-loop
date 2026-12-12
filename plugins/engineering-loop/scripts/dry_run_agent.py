"""The project dry run led by an agent: the lead session's command and record, and the checks only that mode has."""
import json
import os
import re
import subprocess
import uuid

import check_backlog
import gate_seen
import gate_unread
import loop_paths
import project_run
from guard_checks.report import esc
from loop_md import command_value, split_command

HERE = os.path.dirname(os.path.abspath(__file__))
LEADS = ("driver", "agent")
SKILL = "project-lead"  # C3c's skill; its name is open to change in C4
STEP = "project_step.py"  # C3a's step script: start, run --item, resume, tip, finish
MARKER = ".engineering-loop-dry-run"  # dry_run.py's marker file at the top of a sandbox
FOLDER = "lead"  # in the sandbox, beside its three repositories, never inside one
HOME_FOLDER = "loop-home"  # in the sandbox: its own loop home (checkouts, grants, records, hook logs)


def sandbox_home(sandbox):
    """Return the sandbox's own loop home: the folder every session in the sandbox gets as ENGINEERING_LOOP_HOME."""
    return os.path.join(sandbox, HOME_FOLDER)
RECORD = "lead.json"
ZERO = "0" * 40
MOVED = "no project branch moved except by a step"
MARKS = ("every hook call of a recorded item session saw the item-session mark, and every call without it was the "
         "lead session's")
MODEL_VALUE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:\[\]-]{0,63}")  # as tools/skill_eval.py's --model
MODEL_FLAG = ["--model", "__MODEL__"]  # claude's flag for the lead's model; headless.json has none; no name here
HOURS = 4.0  # the lead session's time limit unless `lead --hours` says otherwise: three items of one hour, and room
USD = 40.0  # the lead session's own budget cap unless `lead --usd` says otherwise (item sessions have the preflight's)


# The request part of the lead's prompt, today's wording, as templates: __FOLDER__ __PRODUCTION__ __SPLITS__ __STEP__.
REQUESTS = {
    2: "Deliver the approved split(s) __SPLITS__ of the project in __FOLDER__ for the production repo __PRODUCTION__ "
       "through __STEP__ start --split [split], __STEP__ run --feature for each feature of the split, __STEP__ tip and "
       "__STEP__ finish (__STEP__ resume after a stop or a crash), as the skill says.",
    1: "Deliver the approved project in __FOLDER__ for the production repo __PRODUCTION__ through __STEP__ start, "
       "__STEP__ run --item for each backlog item, __STEP__ tip and __STEP__ finish (__STEP__ resume after a stop or a "
       "crash), as the skill says."}
HOLDS = {  # the sandbox's facts, fixed in code: the checks depend on them, so a request template never changes them
    2: " This is a dry-run sandbox on this machine with no git host: the split and its features are already approved "
       "(for this sandbox only), the preflight here is `__PREFLIGHT__`, and no pull request is opened; stop after each "
       "split's final record is judged and committed in the specs repo.__FEATURES__",
    1: " This is a dry-run sandbox on this machine with no git host: the project folder is already approved (for this "
       "sandbox only), the preflight here is `__PREFLIGHT__`, and no pull request is opened; stop after the final "
       "record is judged and committed in the specs repo."}


def feature_order(split_folder):
    """Return the feature names in a split folder, in an order their After lines allow (ties by name)."""
    after = {}
    for name, path in loop_paths.child_dirs(split_folder, loop_paths.FEATURE_FILE).items():
        with open(os.path.join(path, loop_paths.FEATURE_FILE), encoding="utf-8") as handle:
            found = re.search(r"(?m)^[-*]\s+After:\s*(.*)$", handle.read())
        after[name] = [one for one in (check_backlog.words(found.group(1)) if found and not check_backlog.is_empty(
            found.group(1)) else []) if one != name]
    order = []
    while len(order) < len(after):  # a cycle leaves the rest in name order: the approval check refuses it elsewhere
        ready = [name for name in sorted(after) if name not in order
                 and all(one in order or one not in after for one in after[name])]
        order.append((ready or [name for name in sorted(after) if name not in order])[0])
    return order


def features_sentence(folder, splits):
    """Return the sentence that states the person's choice: every feature of each split, listed by name; '' for none."""
    named = [(split, feature_order(os.path.join(folder, split))) for split in splits or []
             if os.path.isdir(os.path.join(folder, split))]
    named = [(split, names) for split, names in named if names]
    if not named:
        return ""
    return (" The person names every feature of each split to run, listed by name in an order their After lines "
            "allow: " + "; ".join(f"split {split}: {', '.join(names)}" for split, names in named) + ".")


def lead_prompt(folder, production, splits=None, request=None, features=None):
    """Return what the lead session is asked: the skill, a request, and only what differs in a sandbox.

    splits (layout 2): the project's splits; each is started with --split and its features run with --feature. request:
    a template for the request part (REQUESTS has today's); the skill's name and the sandbox's facts stay fixed.
    features (layout 2): the sentence naming the features to run; read from the splits' folders under `folder` if
    None."""
    preflight = f'python "{os.path.join(HERE, "dry_run.py")}" preflight {command_value([folder])}'
    values = {"FOLDER": folder, "PRODUCTION": production, "SPLITS": ", ".join(splits or []), "STEP": STEP,
              "PREFLIGHT": preflight,
              "FEATURES": features_sentence(folder, splits) if features is None else features}
    text = f"/engineering-loop:{SKILL} " + (request or REQUESTS[2 if splits else 1]) + HOLDS[2 if splits else 1]
    return re.sub(r"__(FOLDER|PRODUCTION|SPLITS|STEP|PREFLIGHT|FEATURES)__", lambda found: values[found.group(1)], text)


def lead_argv(prompt, mode, preflight_text, where, agent_command=None, usd=None, model=None):
    """Return the command line of the lead session and the mode word it carries ('' when it carries none).

    `where` is {session_id, specs, settings}: as for an item session, the specs repo is added and the allowed commands
    go into a settings file written fresh. A budget cap (usd) rides on claude's own flag; a custom command carries it
    only where it writes __USD__ (carries_cap). A model (a name the person gives, checked here) rides on claude's
    --model; a custom command carries it only where it writes __MODEL__. Nothing is set when none is given.
    """
    if model is not None and not MODEL_VALUE.fullmatch(model):
        raise project_run.Refused(f"--model {model!r} is not a model name (letters, digits and . _ : [ ] -, up to 64, "
                                  "not starting with a dash)")
    word = project_run.vendor_modes("claude").get(mode, "")
    if agent_command:
        template = split_command(agent_command)
        carries = any("__MODE__" in part for part in template)
        cap = "" if usd is None else project_run.exact("usd", usd)
        if model is not None and not any("__MODEL__" in part for part in template):
            raise project_run.Refused("--model needs __MODEL__ in --agent-command: the command would not carry it")
        argv = [part.replace("__PROMPT__", prompt).replace("__MODE__", word).replace("__USD__", cap)
                .replace("__MODEL__", model or "") for part in template]
        return argv, word if carries else ""
    commands = project_run.allowed_commands(preflight_text)
    argv = project_run.session_argv("claude", prompt, commands, limits={"usd": usd}, add_dir=where["specs"],
                                    settings=where["settings"], session_id=where["session_id"], permissions=mode,
                                    lead=True)
    if model is not None:
        argv += [part.replace("__MODEL__", model) for part in MODEL_FLAG]
    return argv, word if "--permission-mode" in argv else ""


def step_preflight(folder, production):
    """Return the sandbox's stand-in preflight for an agent-led sandbox's own project, else None (the real one).

    project_step.py takes no preflight on its command line, and a sandbox has no git host for the real one. The
    sandbox's own marker proves nothing, because a session there can write it: the record dry_run.py start keeps in the
    person's loop folder must hold this sandbox, its parent, the marker's token and the agent as its lead. And the
    step must be the sandbox's own: the project folder in its specs repo, the production repo its production clone,
    beside its origin. Any other specs repo or production repo, in the sandbox or out of it, gets the real preflight.
    """
    done = loop_paths.run_in(folder, ["rev-parse", "--show-toplevel"], capture_output=True, text=True,
                             encoding="utf-8", errors="replace", check=False)
    top = os.path.realpath(done.stdout.strip()) if done.returncode == 0 and done.stdout.strip() else ""
    sandbox = os.path.dirname(top)
    if not top or not os.path.exists(os.path.join(sandbox, MARKER)):
        return None
    import dry_run  # here, not above: dry_run imports this module
    try:
        token, entry = dry_run.marked(sandbox).get("token"), dry_run.sandbox_record().get(sandbox)
    except (dry_run.Stop, OSError, ValueError, AttributeError):
        return None
    if not isinstance(entry, dict) or not token or entry.get("token") != token or entry.get("lead") != "agent":
        return None
    own = top == os.path.join(sandbox, "specs") and os.path.realpath(production) == os.path.join(sandbox, "production")
    built = all(os.path.isdir(os.path.join(sandbox, name)) for name in dry_run.BUILT)
    if not own or not built or entry.get("parent") != os.path.dirname(sandbox):
        return None
    return [*project_run.PYTHON, os.path.join(HERE, "dry_run.py"), "preflight", "__FOLDER__"]


def carries_cap(agent_command, usd):
    """Say whether the lead's command line carries the budget cap: claude's own does, a custom one where it asks."""
    return usd is not None and (not agent_command or "__USD__" in agent_command)


def record_path(sandbox):
    """Return the path of the lead sessions' record."""
    return os.path.join(sandbox, FOLDER, RECORD)


def load_record(sandbox):
    """Return the lead sessions' record, {"sessions": []} when there is none or it is unreadable."""
    try:
        with open(record_path(sandbox), encoding="utf-8") as handle:
            found = json.load(handle)
    except (OSError, ValueError):
        return {"sessions": []}
    return found if isinstance(found, dict) and isinstance(found.get("sessions"), list) else {"sessions": []}


def save_record(sandbox, record):
    """Write the lead sessions' record."""
    os.makedirs(os.path.join(sandbox, FOLDER), exist_ok=True)
    with open(record_path(sandbox), "w", encoding="utf-8", newline="\n") as handle:
        json.dump(record, handle, indent=1)
        handle.write("\n")


def lead_costs(sandbox):
    """Return each recorded lead session's own total_cost_usd, in order; None for a session whose output has none."""
    return [project_run.cost_of(project_run.output_of(os.path.join(sandbox, FOLDER, held["output"])))
            if isinstance(held, dict) and isinstance(held.get("output"), str) else None
            for held in load_record(sandbox)["sessions"]]


def lead_command(sandbox, paths, mode, agent_command=None, usd=USD, model=None, request=None):
    """Return (the lead session's command line, its mode word, its session id) for a sandbox of either layout.

    Layout 2 reads the first split's preflight.md (the splits of a sandbox share one mode) and names the splits in the
    prompt. Writing the allowed commands' settings file is all it does: it starts nothing."""
    production, folder = os.path.join(sandbox, "production"), paths["folder"]
    splits = sorted(name for name, one in loop_paths.split_dirs(paths).items()
                    if loop_paths.split_kind(one) == "project") if paths.get("layout") == 2 else None
    where_from = os.path.join(folder, splits[0] if splits else "project", "preflight.md")
    with open(where_from, encoding="utf-8") as handle:
        preflight_text = handle.read()
    session_id = str(uuid.uuid4())
    where = {"session_id": session_id, "specs": paths["specs"],
             "settings": os.path.join(sandbox, FOLDER, "settings.json")}
    argv, word = lead_argv(lead_prompt(folder, production, splits, request), mode, preflight_text, where, agent_command,
                           usd, model)
    return argv, word, session_id


def run_lead(sandbox, paths, mode, agent_command=None, hours=HOURS, usd=USD, model=None, request=None):
    """Run one lead session in the production repo, its output kept in the sandbox; return its exit status.

    As an item session: no terminal input, the specs repo in its environment, its own process group, ended with its
    group at the time limit (exit None). The budget cap is the lead session's own, not its item sessions'.
    """
    production = os.path.join(sandbox, "production")
    argv, word, session_id = lead_command(sandbox, paths, mode, agent_command, usd, model, request)
    record = load_record(sandbox)
    entry = {"mode": mode if word else "unset", "mode_word": word, "session_id": session_id,
             "output": f"session-{len(record['sessions']) + 1}.out", "exit": None, "hours": hours,
             "usd_cap": usd if carries_cap(agent_command, usd) else "unset", "model": model or "unset",
             "started_at": loop_paths.utc_now()}
    record["sessions"].append(entry)
    save_record(sandbox, record)  # before the session: a cut-off run still shows that it started
    env = {key: value for key, value in os.environ.items() if key != gate_unread.ITEM_SESSION}
    env[loop_paths.ENV_SPECS] = paths["specs"]
    env[loop_paths.ENV_HOME] = sandbox_home(sandbox)  # the sandbox's own home, never the person's (DR-ISO-1)
    flags = {"start_new_session": True} if os.name != "nt" else {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    with open(os.path.join(sandbox, FOLDER, entry["output"]), "w", encoding="utf-8") as out:
        try:
            process = subprocess.Popen(argv, cwd=production, env=env, stdin=subprocess.DEVNULL, stdout=out,
                                       stderr=subprocess.STDOUT, **flags)
        except OSError as error:
            out.write(f"could not start the lead session: {error}\n")
            process, entry["exit"] = None, 127
        if process is not None:
            project_run.join_job(process)
            try:
                project_run.wait_leader(process, hours * 3600)
                project_run.end_group(process, grace=False)
                entry["exit"] = process.returncode
            except subprocess.TimeoutExpired:
                project_run.end_group(process)
                entry["timed_out"] = True
            except BaseException:
                project_run.end_group(process)
                raise
    entry["ended_at"] = loop_paths.utc_now()
    save_record(sandbox, record)
    how = f"was ended at its time limit of {hours:g} hour(s)" if entry.get("timed_out") else (
        f"ended with exit status {entry['exit']}")
    print(f"lead session {len(record['sessions'])} {how}; output: {os.path.join(sandbox, FOLDER, entry['output'])}")
    return entry["exit"]


def reflog(repo, branch):
    """Return the commits a branch's reflog holds, oldest first, read through git; None when it has none.

    git reads the log whatever the repository stores its refs in (files or reftable). It gives each entry's new
    value; an entry's old value is the entry before it, and the first entry is the creation.
    """
    done = loop_paths.run_in(repo, ["log", "-g", "--format=%H", f"refs/heads/{branch}", "--"], capture_output=True,
                             text=True, encoding="utf-8", errors="replace", check=False)
    found = done.stdout.split() if done.returncode == 0 else []
    return list(reversed(found)) or None


def moves_problem(name, moves, allowed, ancestor, tip=None):
    """Return what is wrong with a branch's moves, or '': each lands on an allowed commit, forward, unbroken."""
    if not moves:
        return f"{name} has no reflog of the project branch"
    previous = ZERO
    for number, (old, new) in enumerate(moves, 1):
        if old != previous:
            return f"{name} move {number} starts at {old[:12]}, not where move {number - 1} left it (a gap)"
        if new not in allowed:
            return f"{name} move {number} lands on {new[:12]}, which is not the base or a delivered item's commit"
        if old != ZERO and not ancestor(old, new):
            return f"{name} move {number} goes from {old[:12]} to {new[:12]}, not forward"
        previous = new
    if tip is not None and previous != tip:
        return f"{name} reflog ends at {previous[:12]}, but the branch is at {(tip or 'missing')[:12]}"
    return ""


def history_problem(name, held, base, delivered=None):
    """Return what is wrong with the whole history of a branch (the commits its reflog holds, oldest first), or ''.

    It starts with the creation at the base. With `delivered` (the origin) it is exactly that and then one move per
    delivered commit, in delivery order: a branch deleted and made again has a shorter history, or one that starts
    somewhere else.
    """
    if not held:
        return f"{name} has no reflog of the project branch"
    if held[0] != base:
        return (f"{name} history starts at {held[0][:12]}, not with the creation at the base "
                f"{(base or 'missing')[:12]} (a branch deleted and made again starts where it was made again)")
    if delivered is None:
        return ""
    wanted = [base, *delivered]
    if len(held) != len(wanted):
        return (f"{name} history holds {len(held)} move(s), not the creation at the base and one move per delivered "
                f"commit ({len(wanted)} move(s))")
    wrong = next((number for number, pair in enumerate(zip(held, wanted), 1) if pair[0] != pair[1]), None)
    if wrong:
        return (f"{name} move {wrong} lands on {held[wrong - 1][:12]}, but delivery {wrong - 1} was "
                f"{wanted[wrong - 1][:12]}")
    return ""


def branch_moves(add, sandbox, case, status, base, tip, ancestor):
    """Add the check that the project branch, in the origin and in the production clone, only ever held the base or
    a commit a step recorded as merged, moving forward one delivery at a time, from its creation at the base.

    It reads the reflogs start turns on, through git. In the origin the history is exactly the creation at the base
    and one move per delivered commit, in delivery order; in the production clone it starts with the creation at the
    base and every later move lands on a delivered commit, forward. A move by another way to exactly the commit a
    step would push next is not told apart from the step's own; the gate's rule (gate_project.py) is what refuses
    that move. Nor is a branch deleted and then moved again through every one of those commits in order.
    """
    items = (status or {}).get("items") or {}
    merged = list(dict.fromkeys(entry.get("commit") for entry in items.values() if isinstance(entry, dict)
                                and entry.get("state") == "merged" and entry.get("commit")))
    delivered = sorted(merged, key=lambda commit: sum(1 for other in merged if ancestor(other, commit)))  # in order
    allowed = {commit for commit in [base, *delivered] if commit}
    origin, production = os.path.join(sandbox, "origin.git"), os.path.join(sandbox, "production")
    problems, counts = [], []

    def read(name, repo, tip=None, exact=None):
        """Note what is wrong with the branch's history in one repository, and how many moves it holds."""
        held = reflog(repo, case["branch"])
        problem = moves_problem(name, list(zip([ZERO, *(held or [])], held or [])), allowed, ancestor, tip)
        problem = problem or history_problem(name, held, base, exact)
        problems.extend([problem] if problem else [])
        counts.append(f"{name[:-1]} {len(held or [])} move(s)")

    read("origin:", origin, tip, delivered)
    heads = loop_paths.run_in(production, ["for-each-ref", "--format=%(refname:short)", "refs/heads/project"],
                              capture_output=True, text=True, encoding="utf-8", errors="replace",
                              check=False).stdout.split()
    problems += [f"the production clone has another project branch: {name}" for name in heads
                 if name not in case.get("branches", [case["branch"]])]
    if case["branch"] in heads:
        read("production clone:", production)
    add(MOVED, not problems, "; ".join(problems) or f"{', '.join(counts)}, each to the base or a delivered item, "
        "from the creation at the base")


def session_marks(add, entry, status, sandbox, finished=(), where="the production repo"):
    """Add the hook-mark check of a run led by an agent, from the counts the gate keeps by session_id (gate_seen).

    The lead's own hook calls carry no item-session mark, so the totals cannot say what a correct run looks like.
    Exactly: some recorded item session (status.json's session_ids) made a counted call with the mark, and so did
    every one that ran to its end (finished: its output holds a result with its session_id), so a session that ran
    with the hook absent fails and is named; one cut off before it wrote a result is only counted in the detail.
    None of an item session's calls lacked the mark; every call that lacked it has the
    session_id of a lead session dry_run.py lead recorded; and no call that lacked it came without a session_id. A
    session_id recorded for both counts as an item's.
    """
    if not isinstance(entry, dict):
        return add(MARKS, False, f"the hook noted no call in {where} on a loop branch")
    items = {one for held in ((status or {}).get("items") or {}).values() if isinstance(held, dict)
             for one in held.get("session_ids") or [] if isinstance(one, str)}
    leads = {held.get("session_id") for held in load_record(sandbox)["sessions"] if isinstance(held, dict)} - items
    kept = entry.get("sessions") if isinstance(entry.get("sessions"), dict) else {}
    seen = {name: gate_seen.counts(held, "item_session") for name, held in kept.items() if isinstance(held, dict)}
    marked = sum(seen[name]["yes"] for name in items & set(seen))
    unmarked = sorted(name for name in items & set(seen) if seen[name]["no"])
    strangers = sorted(name for name in set(seen) - items - leads if seen[name]["no"])
    by_lead = sum(seen[name]["no"] for name in leads & set(seen))
    unnamed = gate_seen.counts(entry, "item_session")["no"] - sum(one["no"] for one in seen.values())
    silent = sorted(name for name in items & set(finished) if not seen.get(name, {}).get("yes"))
    cut = len([name for name in items - set(finished) if not seen.get(name, {}).get("yes")])
    problems = ([] if marked else ["no call of a recorded item session was counted with the mark"]) + [
        f"item session {name} made no counted call with the mark" for name in silent] + [
        f"item session {name} made {seen[name]['no']} call(s) without the mark" for name in unmarked] + [
        f"session {name}, neither an item's nor the lead's, made {seen[name]['no']} call(s) without the mark"
        for name in strangers] + ([f"{unnamed} call(s) without the mark carried no session_id"] if unnamed else [])
    add(MARKS, not problems, esc(
        f"{entry.get('calls', 'unknown')} hook call(s); item sessions: {len(items & set(seen))} of {len(items)} "
        f"recorded made a counted call, with the mark {marked}, without {sum(seen[n]['no'] for n in unmarked)}; "
        f"lead sessions: {by_lead} call(s) without the mark"
        + (f"; {cut} item session(s) ended with no result and no counted call" if cut else "")
        + "".join(f"; {problem}" for problem in problems)))
