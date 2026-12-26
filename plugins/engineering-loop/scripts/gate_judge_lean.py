"""The judge's rules for a lean run's commands: the pull request's line and text, and writers of the record."""
import os
import re

import gate_pr_text
import gate_trust
import lean_record
import person_step
from gate_base import BRANCH, SHELLS, head_branch, spec_folder, specs_paths
from gate_ghwords import api_path
from gate_trust_develop import developing
from gate_trust_names import script_names
from gate_trust_scripts import held_names, plugin_script
from gate_gitrepo import known
from gate_lean_text import holds
from gate_rules import check
from gate_rules_lean import NO_FACTS, asked, lean_run, tree_of
from gate_shell_split import simple_commands
from gate_shell_words import drive_path, program_name, words
from loop_md import clean_text

LEAN_SCRIPTS = ("lean_step.py", "lean_ship.py", "lean_record.py", "lean_commands.py", "lean_kept.py")
VALUES = ("--title", "-t", "--body", "-b", "--body-file", "-F", "--base", "-B", "--head", "-H", "--repo", "-R",
          "--label", "-l", "--assignee", "-a", "--reviewer", "-r", "--milestone", "-m", "--project", "-p")
FLAGS = ("--draft", "-d", "--no-maintainer-edit")
BODY_FLAGS = ("--body", "-b", "--body-file", "-F")
USE_LINE = "lean: open the pull request with the printed `gh pr create --body-file` line, run on its own"
API_WRITE = re.compile(r"repos/[^/\s]+/[^/\s]+/(?:pulls(?:/\d+)?|issues/\d+)/?(?:\?\S*)?$")
API_QUERY = re.compile(r"\b(?:create|update)PullRequest\b")
ENV_CODE = re.compile(r"(?<!\w)PYTHON(?:PATH|HOME|STARTUP|USERBASE|INSPECT|WARNINGS)=")
# our own names, with any _word tail: what writes the run's record and the seals in the loop's home
MODULES = re.compile(r"\b(?:lean_(?:record|step|next|open|points|ship|facts|builder|reader|end|commands|kept|drop|runs)"
                     r"|agent_seal|close_witness|run_log_hook)(?:_\w+)?\b")
# names a project may use too (a Lean project's, or its own): ours only beside our path
OURS = re.compile(r"\b(?:lean_(?:check|tests|setup|asked|place)|close_review|person_step|loop_paths(?:_\w+)?)\b")
SCRIPT_NAME = re.compile(r"\.(?:py|js|mjs|cjs|ts|pl|rb)$")
HANDS_ON = ("verify_box.py", "run_in_checkout.py", "run_in_worktree.py")  # ours that run what they are given
CODE_WORD = re.compile(r"(?:^|[\s=(])[\"']?-\w*c")  # `-c`, alone or with its code attached
PLAIN_FLAG = re.compile(r"-[BEIOSsuqv]+$")  # an option of Python's that takes no value and runs nothing itself
RECORDS = ("lean: the run's record is written by the loop's own steps only; run the line `next` printed",
           "loop state: only the loop's own scripts write its records; run the printed line, with no code of your own")


def run_of(repo, branch=None):
    """Return the run folder when the branch (the one checked out, else) of a known repo is a lean run, else None."""
    if not known(repo):
        return None
    found = BRANCH.match(branch or head_branch(repo))
    if not found:
        return None
    folder = spec_folder(specs_paths(repo), found.group(1))
    return folder if lean_run(folder) else None


def own_development(folder):
    """Say whether this is the plugin's own source checkout, off a lean run's branch."""
    return developing(folder) and not run_of(folder)


def lookalike(tokens, folder, guarded):
    """Refuse a lean step run from any file but this plugin's own: a copy or a second checkout writes the record."""
    called = person_step.script_call(tokens, LEAN_SCRIPTS)
    word = person_step.script_word(tokens, LEAN_SCRIPTS)
    if not called or person_step.own_script(word, called[0], folder) or not guarded(folder) or own_development(folder):
        return []
    return [f"lean: {clean_text(word or '-m')} is not this plugin's own {called[0]}; run the line `next` printed"]


def interpreted(source):
    """Yield (the words after an interpreter, its piece's text, whether the line itself starts it) for each interpreter
    the command line starts, those in a shell's -c text too."""
    for _, text, _ in simple_commands(source):
        found = words(text) if text.strip() else []
        for at, token in enumerate(found):
            if program_name(token) in SHELLS and "-c" in found[at + 1:-1]:
                for args, inner, _ in interpreted(found[found.index("-c", at + 1) + 1]):
                    yield args, inner, False  # another shell: it has none of the line's names
                break
            if gate_trust.language(program_name(token)):
                yield found[at + 1:], text, True
                break


def code_of(source):
    """Return the text an interpreter of the line runs as its own code: its words, or the whole line where it comes from
    a heredoc or a pipe; not a script it runs, nor what a script of this plugin or another program is given."""
    said, held = [], script_names(source)
    for args, text, here in interpreted(source):
        script = next((arg for arg in args if not PLAIN_FLAG.match(arg)), "")  # else code, or an option with a value
        own = plugin_script(script, source, held if here else None) if script else None
        if own and os.path.basename(own) in HANDS_ON:
            said.append(gate_trust.without_plugin_scripts(source))
        elif own:
            given = args[args.index(script) + 1:]  # data, unless it starts an interpreter in its turn
            said += [" ".join(given)] if any(True for arg in given for _ in interpreted(arg)) else []
        elif any(arg in ("-m", "-c", "-e") for arg in args):
            said.append(text)
        else:  # a script's own name is not code that is typed here
            said.append(text.replace(script, "")
                        if SCRIPT_NAME.search(script) and not ("$" in script and CODE_WORD.search(source))
                        else gate_trust.without_plugin_scripts(source))
    return "\n".join(said)


def plugin_scripts(source, folder):
    """Say whether the line runs a script of this plugin, or one named as a lean step."""
    scripts, held = os.path.join(gate_trust.PLUGIN_ROOT, "scripts") + os.sep, held_names(source)
    for args, _, _ in interpreted(source):
        for arg in args:
            name = os.path.basename(arg)
            if name.endswith(".py") and (name in LEAN_SCRIPTS or plugin_script(arg, source, held)
                                         or os.path.realpath(os.path.join(folder, arg)).startswith(scripts)):
                return True
    return False


def interpreter_findings(source, folder, guarded):
    """Refuse an interpreter's own code that names the record, and a plugin script run with python's paths changed."""
    if not any(pattern.search(source) for pattern in (MODULES, OURS, ENV_CODE)):
        return []
    if not guarded(folder) or own_development(folder):
        return []
    code = code_of(source)
    named = MODULES.search(code) or gate_trust.PLUGIN_ROOT in code and OURS.search(code)
    moved = ENV_CODE.search(source) and plugin_scripts(source, folder)
    return [RECORDS[0 if run_of(folder) else 1]] if named or moved else []


def alone(source):
    """Say whether a command line runs one gh, after at most cd, with nothing that could write the body first."""
    quote, escaped = None, False
    for at, char in enumerate(source):
        if escaped or char == "\\" and quote != "'":
            escaped = not escaped
        elif quote:
            quote = None if char == quote else quote
            if quote == '"' and (char == "`" or source.startswith("$(", at)):
                return False
        elif char in "'\"":
            quote = char
        elif char == "`" or source.startswith(("$(", "<(", "<<"), at):
            return False
    pieces = [(words(text), targets) for _, text, targets in simple_commands(source) if text.strip()]
    programs = [program_name(found[0]) for found, _ in pieces if found]
    return not any(targets for _, targets in pieces) and programs.count("gh") == 1 and set(programs) <= {"cd", "gh"}


def odd_option(args):
    """Return the first word of gh pr create or edit that the printed line never holds, or None."""
    skip = False
    for token in args:
        if skip:
            skip = False
        elif token in VALUES:
            skip = True
        elif token.startswith("-") and token not in FLAGS and not (token.partition("=")[0] in VALUES):
            return token
    return None


def numbered(repo, number):
    """Return (run folder, branch) of this repository's lean run whose pull request has the number, else None."""
    if not number or not known(repo):
        return None
    root = os.path.realpath(specs_paths(repo)["folder"]) + os.sep
    return next(((run, "loop/" + os.path.basename(run)) for run in lean_record.named(number) if run.startswith(root)),
                None)


def target(repo, number=None, branch=None):
    """Return (run folder, branch) a call is about: the run that names the number, else the branch's (the one checked
    out, when none is named); (None, None) when that is no lean run."""
    found = numbered(repo, number)
    if found:
        return found
    run = run_of(repo, branch)
    return (run, branch or head_branch(repo)) if run else (None, None)


def named_by(args):
    """Return (pull request number, run branch) a gh pr edit names: by number, link or branch; None for what is not."""
    skip = False
    for token in args:
        if skip or token.startswith("-"):
            skip = token in VALUES
            continue
        found = re.search(r"(?:^|/pull/)(\d+)/?$", token)
        branch = token.rpartition(":")[2]
        return (found.group(1), None) if found else (None, branch if BRANCH.match(branch) else None)
    return None, None


def said_findings(repo, run, branch, titles, bodies):
    """Refuse a body without this tree's end block, and a title or body that says more than the facts do."""
    facts = lean_record.get(run, "facts")
    if not facts:
        return [NO_FACTS]
    import lean_end  # here: it is read only where a lean run is judged

    for body in bodies:
        who = lean_end.seen(run, lean_record.get(run, "choice"))
        block = lean_end.block(facts, who, lean_record.get(run, "reader"))
        if body is None or facts["tree"] != tree_of(repo, f"refs/heads/{branch}") or not holds(body, block):
            return ["lean: the pull request's text does not hold this tree's end block, once and unchanged; run "
                    "`lean_step.py next`, which prints the block, and leave it as it is"]
    return [f"lean: the text says more than the facts do: {clean_text(str(why))[:200]}"
            for one in [*titles, *bodies] for why in lean_end.refused(one, facts)]


def body_findings(repo, kind, args, folder, source):
    """Refuse what gh pr create or edit says: its text on any run, and on a lean run all but the program's own."""
    values = list(gate_pr_text.given(args))
    head = next((token.partition("=")[2] or args[at + 1] for at, token in enumerate(args)
                 if token.partition("=")[0] in ("--head", "-H") and (token.partition("=")[2] or args[at + 1:])), None)

    def judged():
        number, named = named_by(args) if kind == "edit" else (None, None)
        run, branch = target(repo, number, named or (head.rpartition(":")[2] if head else None))
        if not run:
            return []
        odd = odd_option(args)
        bodies = [(flag, value) for flag, value in values if flag in BODY_FLAGS]
        if not alone(source) or odd or len(bodies) > 1 or kind == "create" and not bodies:
            return [USE_LINE + (f" ({clean_text(odd)} is not on it)" if odd else "")]
        texts = [value if flag in ("--body", "-b") else None if value == "-"
                 else gate_pr_text.read(os.path.join(folder, drive_path(os.path.expanduser(value))))
                 for flag, value in bodies]
        titles = [value for flag, value in values if flag not in BODY_FLAGS]
        whole = check(repo, "pr", head=f"refs/heads/{branch}", branch=branch, agent=True) if kind == "edit" \
            and bodies else []  # a create is checked by its own verdict
        if not (bodies or lean_record.get(run, "facts")):
            return whole
        return whole + said_findings(repo, run, branch, titles, texts)
    return asked(judged)


def text_findings(repo, kind, args, folder, source):
    """Refuse what gh pr create or edit says: its text on any run, and on a lean run all but the program's own."""
    return gate_pr_text.findings(args, folder, source) + body_findings(repo, kind, args, folder, source)


def api_findings(repo, args, blob_text):
    """Refuse a gh api write of a lean run's pull request: it is opened and edited with the printed gh pr line."""
    def check():
        writes = [found for token in args for found in [API_WRITE.search(api_path(token))] if found]
        if not writes and not API_QUERY.search(blob_text):
            return []
        numbers = [found for one in writes for found in re.findall(r"(?:pulls|issues)/(\d+)", one.group(0))]
        return [USE_LINE] if target(repo, numbers[0] if numbers else None)[0] else []
    return asked(check)
