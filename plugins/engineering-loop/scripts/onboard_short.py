"""The short setup (`onboard.py run --short`): the one command a lean run offers, the test command it finds and runs."""
import glob
import json
import os
import re
import shutil

import loop_paths
import onboard_detect
import onboard_doctor
import onboard_make
from onboard_rules import facts, script_line

# setup's own run leaves no __pycache__ in the person's project, and runs the tests as a run does (no watching)
CLEAN_RUN = {"PYTHONDONTWRITEBYTECODE": "1", "CI": "1"}
NO_TESTS = "none"  # the person's answer for a project that has no tests yet
PLACE = "[command]"  # where the person's command goes in the offered line
WATCH = re.compile(r"(?<![\w-])--(watchAll|watch)(?![\w=-])(?!\s+false)")
NO_IDENTITY = ('git does not know your name and email yet. Run: git config --global user.name "Your Name" and '
               'git config --global user.email "you@example.com"')
SIGN_IN = "Before the pull request: sign in with `gh auth login`."


def no_identity(root, specs):
    """Say whether git cannot name an author or committer for the project or for the specs repository."""
    other = specs if os.path.isdir(os.path.join(specs, ".git")) else os.path.dirname(specs)
    while not os.path.isdir(other) and os.path.dirname(other) != other:  # git cannot be asked in a missing folder
        other = os.path.dirname(other)
    other = other if os.path.isdir(other) else root  # a drive that is gone: the project's own answer
    return any(loop_paths.run_git(folder, "var", f"GIT_{role}_IDENT")[0] != 0
               for folder in (root, other) for role in ("AUTHOR", "COMMITTER"))


def need_identity(plan, quick):
    """Stop a short setup before anything runs or is made when git cannot name the person."""
    if quick and no_identity(plan["root"], plan["specs"]):
        raise onboard_make.StepFailed(NO_IDENTITY)


def say_fixes(results, quick):
    """Print each doctor fix that stops nothing, once; return those a short setup leaves for its last line."""
    fixes = [one for one in results if one["state"] == "fix"]
    later = [one for one in fixes if quick and one["scope"] == onboard_doctor.GITHUB]
    onboard_doctor.show([one for one in fixes if one not in later])
    return later


def say_end(plan, later, no_models, settings):
    """Print what follows a short setup: what GitHub will need and, for a lean run's, the commands it will run."""
    if later:
        print(SIGN_IN)
    lint = (plan.get("detected") or {}).get("commands", {}).get("lint") or {}
    if no_models and lint.get("state") == "failed":
        slow = str(lint.get("said", "")).startswith("did not finish")
        how = "did not finish in setup's try" if slow else "fails today"
        print(f"The lint command `{lint['command']}` {how}; it is kept.\nDO: tell the person once.")
    if no_models:
        import lean_said
        lean_said.card_seen(plan["root"])
    if no_models:  # the person sees the commands here, so the first run says nothing
        import lean_commands  # here: its imports lead back to this module
        with open(settings, encoding="utf-8") as handle:
            text = handle.read()
        commands = lean_commands.now(settings, text)
        lean_commands.remember(plan["root"], settings, text)
        print(f"{lean_commands.TITLE}\n{lean_commands.listing(commands)}\nDO: show the person these lines, once.")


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
            command = rule["command"].replace("{py}", python_word())
            if rule["group"] == "node":
                command += unwatched(root, command)
            found.append({"command": command, "source": source})
    return found


def unwatched(root, command):
    """Return the words that make a package.json test script that watches the files run once and end, else ""."""
    try:
        script = str(json.loads(onboard_detect.text_of(root, "package.json"))["scripts"]["test"])
    except (ValueError, KeyError, TypeError):
        return ""
    found = WATCH.search(script)
    if not found or "jest" not in script:
        return ""
    return f"{' --' if command.startswith('npm ') else ''} --{found.group(1)}=false"


def detected(plan, args):
    """Run the found test command (the first, or the one --test-command picks) and the lint command once, say how each
    ended, and return what the settings file is written from. Raises ValueError when there is no test command to save.

    Only a command found in the project's own files is run. The gate does not read a command inside another command's
    argument, so one the caller typed is saved unrun and first runs where the gate reads it."""
    root = plan["root"]
    found = candidates(root)
    chosen = args.test_command or (found[0]["command"] if found else None)
    if chosen == PLACE:
        raise ValueError(f"`{PLACE}` marks where the person's command goes and is no command: run this command again "
                         f"with their words there, or with {NO_TESTS} when the project has no tests yet")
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
        if label == "unit" and chosen == NO_TESTS:
            one.update(state="unrun", said="the project has no tests yet: nothing is run")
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
        said = commands["unit"]["said"]
        if said.startswith("did not finish"):  # slow is not failing: a run's own limit decides
            print(f"onboard: `{chosen}` is saved as it is, not run to its end here; a run gives each command 900 s, "
                  "or the settings line `Command time limit`.")
        elif not args.save_failing:
            raise ValueError(f"the test command `{chosen}` {commands['unit']['said']}. Show the person that; then run "
                             "this command again with --test-command '<one that works>' (saved, not run by "
                             "setup), or, when the project's tests fail today and they want this one saved, with "
                             "--save-failing")
        commands["unit"]["state"] = "saved"
    import onboard_suites  # here: it reads this module's rules
    commands["unit"]["more"] = onboard_suites.tried(root, chosen, onboard_detect.run_once, seconds, CLEAN_RUN)
    branch, origin = onboard_detect.git_facts(root, plan["branch"])
    result = {"commands": commands, "branch": branch, "origin": origin, "ci": onboard_detect.ci_names(root)}
    print("\n".join("onboard: " + line for line in onboard_detect.report(result)))
    return result


def setup_command(root, hooks=True, ask=True):
    """Return the one setup command, with its defaults filled in; no model is asked and none written."""
    words = ["run", "--short", "--no-models", "--runs", "80", "--tokens",
             str(onboard_detect.table()["first_run_tokens"]), "--git-hooks", "yes" if hooks else "no"]
    if ask and not candidates(root):
        words += ["--test-command", "'[command]'"]
    return script_line("onboard.py", *words)


def set_up(repo):
    """Return False when the project has no specs repo or no settings file; else True."""
    try:
        return os.path.isfile(loop_paths.locate(repo)["settings"])
    except loop_paths.NoSpecs:
        return False
    except loop_paths.NotSet:
        return True  # something else is wrong: the settings check says what
