"""Quick-path setup: the message and command `open` prints, the test command and the allow rules; also run --quick."""
import glob
import os
import re
import shutil

import loop_paths
import model_choice
import onboard_detect
import onboard_doctor
import onboard_make
from onboard_rules import (allow_rules, facts, rules_block, script_line,  # noqa: F401  (allow_rules: read here)
                           settings_commands)

MODEL_SLOT = "[model]"  # the lead fills it with its own session's model, after the person's yes
CLEAN_RUN = {"PYTHONDONTWRITEBYTECODE": "1"}  # setup's own run leaves no __pycache__ in the person's project
NO_IDENTITY = ('git does not know your name and email yet. Run: git config --global user.name "Your Name" and '
               'git config --global user.email "you@example.com"')
SIGN_IN = "Before the pull request: sign in with `gh auth login`."
ASK_LESS = ("In auto mode, where Claude Code now usually starts, you are asked for the brief's approval and real "
            'questions, not for each step, and the push and the pull request run without a question. Say "show me the '
            'rules" to be asked there too, or less often in Manual mode.')
OTHER_AGENT = "To be asked less, use your tool's own permission settings: the rules I can print are for Claude Code."


def ask_less(env=None):
    """Return the words on being asked less: the rules are offered where the shell is marked as Claude Code's."""
    return ASK_LESS if (os.environ if env is None else env).get("CLAUDECODE") == "1" else OTHER_AGENT


def models_given(args, models, groups):
    """Return (the groups this setup needs, the models to write, those of the needed groups nobody named). --quick
    needs write, review and lead, explores with the writing model unless one is named, and implies --first-run."""
    needed = ("write", "review", "lead") if args.quick else groups
    if args.quick:
        args.first_run = True
        models = {**models, "explore": models["explore"] or models["write"]}
    absent = [group for group in needed if (models[group] or "").strip().lower() in ("", "inherit", "unset")]
    if args.quick:
        absent += [group for group in groups
                   if group not in absent and not model_choice.VALUE.fullmatch(models[group] or "")]
    return needed, models, absent


def no_identity(root, specs):
    """Say whether git cannot name an author or committer for the project or for the specs repository."""
    other = specs if os.path.isdir(os.path.join(specs, ".git")) else os.path.dirname(specs)
    return any(loop_paths.run_git(folder, "var", f"GIT_{role}_IDENT")[0] != 0
               for folder in (root, other) for role in ("AUTHOR", "COMMITTER"))


def need_identity(plan, quick):
    """Stop a quick setup before anything runs or is made when git cannot name the person."""
    if quick and no_identity(plan["root"], plan["specs"]):
        raise onboard_make.StepFailed(NO_IDENTITY)


def say_fixes(results, quick):
    """Print each doctor fix that stops nothing, once; return those a quick setup leaves for its last line."""
    fixes = [one for one in results if one["state"] == "fix"]
    later = [one for one in fixes if quick and one["scope"] == onboard_doctor.GITHUB]
    onboard_doctor.show([one for one in fixes if one not in later])
    return later


def done_lines(later):
    """Return what follows a quick setup: how to be asked less, then what GitHub will need."""
    return "\n".join([ask_less()] + ([SIGN_IN] if later else []))


def python_word():
    """Return the word that starts Python in a project's own command."""
    return "python3" if shutil.which("python3") else "python"


def matches(root, rule):
    """Return the file that makes a test rule hold in a project, else None."""
    if "with" in rule and not os.path.exists(os.path.join(root, rule["with"])):
        return None
    if "recipe" in rule:
        text = onboard_detect.text_of(root, "justfile") or onboard_detect.text_of(root, "Justfile")
        return "justfile" if re.search(rf"^@?{re.escape(rule['recipe'])}\b[^:=\n]*:(?!=)", text, re.M) else None
    if "glob" in rule:
        found = sorted(glob.glob(os.path.join(glob.escape(root), rule["glob"])))
        return os.path.relpath(found[0], root).replace("\\", "/") if found else None
    return onboard_detect.holds(root, rule)


def candidates(root):
    """Return [{command, source}] of every test command the project's own files offer, one per group of rules."""
    found, seen = [], set()
    for rule in facts()["tests"]:
        source = None if rule["group"] in seen else matches(root, rule)
        if source:
            seen.add(rule["group"])
            found.append({"command": rule["command"].replace("{py}", python_word()), "source": source})
    return found


def detected(plan, args):
    """Run the found test command (the first, or the one --test-command picks) and the lint command once, say how each
    ended, and return what the settings file is written from. Raises ValueError when there is no test command to save.

    Only a command found in the project's own files is run. The gate does not read a command inside another command's
    argument, so one the caller typed is saved unrun and first runs where the gate reads it."""
    root = plan["root"]
    found = candidates(root)
    chosen = args.test_command or (found[0]["command"] if found else None)
    if not chosen:
        raise ValueError("no test command was found: ask the person which command runs the tests, then run this "
                         "command again with --test-command '<command>'")
    source = next((one["source"] for one in found if one["command"] == chosen), None)
    others = onboard_detect.commands(root)
    commands = {"unit": {"command": chosen, "source": source or "the person's answer"}}
    commands.update({label: others[label] for label in ("install", "lint") if label in others})
    seconds = onboard_detect.table()["run_timeout_seconds"]
    for label, one in commands.items():
        tail = []
        if label == "install":
            one.update(state="unrun", said="not run here: it changes this machine")
            continue
        if label == "unit" and source is None:
            one.update(state="unrun", said="not run by setup: run it yourself once and show the person the result")
            print(f"onboard: `{one['command']}` {one['said']}")
            continue
        passed, said = onboard_detect.run_once(one["command"], root, seconds, tail, CLEAN_RUN)
        one.update(state="passed" if passed else "failed", said=said)
        print(f"onboard: ran `{one['command']}` once: {said}")
        print("".join(f"    {line}\n" for line in tail), end="")
    if commands["unit"]["state"] == "failed":
        if not args.save_failing:
            raise ValueError(f"the test command `{chosen}` {commands['unit']['said']}. Show the person that; then run "
                             "this command again with --test-command '<one that works>' (saved, not run by "
                             "setup), or, when the project's tests fail today and they want this one saved, with "
                             "--save-failing")
        commands["unit"]["state"] = "saved"
    branch, origin = onboard_detect.git_facts(root, plan["branch"])
    result = {"commands": commands, "branch": branch, "origin": origin, "ci": onboard_detect.ci_names(root)}
    print("\n".join("onboard: " + line for line in onboard_detect.report(result)))
    return result


def specs_line(folder, known):
    """Return the one sentence that says where the specs go and what that folder is."""
    new = f"a new local git repository beside the project, {folder}; nothing is published."
    return "Specs, plans and records go to " + (f"the specs repository you already use for this project, {folder}."
                                                if known else new)


def other_writer():
    """Return the words that name another model to write: the mid model's name where the agent in use has one in the
    facts (its client marks its shell with the variable listed there), else no name."""
    name = next((name for mark, name in facts()["cheaper_writer"].items() if os.environ.get(mark) == "1"), None)
    words = f'"yes, but {name} writes"' if name else '"yes, but NAME writes", NAME being that model'
    return f"To let a cheaper model write, answer: {words}."


def message(root, feature, folder, known):
    """Return the one message to the person: four questions, each with a default a "yes" takes."""
    found = candidates(root)
    lint = onboard_detect.commands(root).get("lint")
    also = f" Lint: `{lint['command']}`, run once too." if lint else ""
    if not found:
        tests = f"3. Tests: I found no test command. What command runs them?{also}"
    elif len(found) == 1:
        tests = (f"3. Tests: `{found[0]['command']}` (from {found[0]['source']}). I run it once, show the result and "
                 f"save it.{also}")
    else:
        named = " or ".join(f"`{one['command']}` (from {one['source']})" for one in found)
        tests = f"3. Tests: {named}. \"yes\" takes the first: I run it once, show the result and save it.{also}"
    cap = onboard_detect.table()["first_run_tokens"]
    name = [f"First: {NO_IDENTITY}."] if no_identity(root, folder) else []
    return "\n".join([*name,
        "Before the first task I need one answer. \"yes\" takes every default.",
        f"1. Models: {MODEL_SLOT} (the model of this session) writes the spec, tests and code, and {MODEL_SLOT} "
        f"(the same) reviews and verifies them. On the full path the writing model also explores and this session's "
        f"model leads. {other_writer()}",
        f"2. Budget for each run: up to 80 agent runs and {cap // 1_000_000} million tokens (a safety limit).",
        tests,
        "4. May I install the loop's git hooks (commit, merge and push checks) in this clone?",
        f"The task's short name will be `{feature}`. {specs_line(folder, known)}",
        "",
        ask_less(),
    ])


def setup_command(root):
    """Return the one setup command of the quick path, with the defaults of the message filled in."""
    words = ["run", "--quick"]
    for group in ("write", "review", "lead"):
        words += [f"--model-{group}", f"'{MODEL_SLOT}'"]
    words += ["--runs", "80", "--tokens", str(onboard_detect.table()["first_run_tokens"]), "--git-hooks", "yes"]
    if not candidates(root):
        words += ["--test-command", "'[command]'"]
    return script_line("onboard.py", *words)


def offer(repo, feature, issue=None):
    """Say that the project has no setup, and print the message to send and the command to run; return the code."""
    import onboard
    stopped = onboard.platform_stop()
    if stopped:
        print(stopped)
        return 2
    known = bool(loop_paths.configured(repo))
    try:
        specs = loop_paths.locate(repo)["specs"] if known else None
        plan = onboard.project(repo, specs)
    except (onboard_make.StepFailed, loop_paths.NotSet) as error:
        print(f"setup cannot start: {error}")
        return 1
    print("This project is not set up for the loop yet, so nothing was started.")
    print(f"Send the person this one message, each {MODEL_SLOT} replaced by the name of your session's model:\n")
    print(message(plan["root"], feature, plan["specs"], known))
    print("\nAfter their answer, run this one line, changing only what the answer changed; it then opens the run:")
    named = [feature, *(["--issue", str(issue)] if issue else [])]
    opens = script_line(facts()["stages"], "open", *named)
    print(f"{setup_command(plan['root'])} && {opens}")
    print("For another answer: --runs, --tokens, --git-hooks no, or --test-command '<the command>'.")
    return 1


def rules(args):
    """Print the allow rules a person may add, before or after setup (`quick_step.py rules`); write nothing."""
    if ask_less() == OTHER_AGENT:
        print(OTHER_AGENT)
        return 0
    import onboard
    root = loop_paths.git(args.repo, "rev-parse", "--show-toplevel") or args.repo
    if set_up(root):
        paths = loop_paths.locate(root)
        specs, project = paths["specs"], paths["project"]
        tests = settings_commands(paths["settings"], ("Unit tests", "Lint / format / type check"))
    else:
        try:
            plan = onboard.project(root, loop_paths.locate(root)["specs"] if loop_paths.configured(root) else None)
        except (onboard_make.StepFailed, loop_paths.NotSet) as error:
            print(f"the rules cannot be named yet: {error}")
            return 1
        lint = onboard_detect.commands(root).get("lint")
        specs, project = plan["specs"], plan["name"]
        tests = [one["command"] for one in candidates(root)[:1] + ([lint] if lint else [])]
    print("\n".join(rules_block(tests, specs, project)))
    return 0


def set_up(repo):
    """Return False when the project has no specs repo or no settings file; else True."""
    try:
        return os.path.isfile(loop_paths.locate(repo)["settings"])
    except loop_paths.NoSpecs:
        return False
    except loop_paths.NotSet:
        return True  # something else is wrong: the settings check says what
