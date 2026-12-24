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
from gate_trust_scripts import plugin_script
from gate_gitrepo import known
from gate_rules_lean import NO_FACTS, asked, lean_run, tree_of
from gate_shell_split import simple_commands
from gate_shell_words import drive_path, program_name, words
from loop_md import clean_text

LEAN_SCRIPTS = ("lean_step.py", "lean_ship.py", "lean_record.py")
VALUES = ("--title", "-t", "--body", "-b", "--body-file", "-F", "--base", "-B", "--head", "-H", "--repo", "-R",
          "--label", "-l", "--assignee", "-a", "--reviewer", "-r", "--milestone", "-m", "--project", "-p")
FLAGS = ("--draft", "-d", "--no-maintainer-edit")
BODY_FLAGS = ("--body", "-b", "--body-file", "-F")
USE_LINE = "lean: open the pull request with the printed `gh pr create --body-file` line, run on its own"
API_WRITE = re.compile(r"repos/[^/\s]+/[^/\s]+/(?:pulls(?:/\d+)?|issues/\d+)/?(?:\?\S*)?$")
API_QUERY = re.compile(r"\b(?:create|update)PullRequest\b")
ENV_CODE = re.compile(r"(?<!\w)PYTHON(?:PATH|HOME|STARTUP|USERBASE)=")
MODULES = re.compile(r"\blean_(?:record|step|next|open|points|check|ship|facts|tests|builder|reader|end)\b")
SCRIPT_NAME = re.compile(r"\.(?:py|js|mjs|cjs|ts|pl|rb)$")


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
    """Yield (the words after an interpreter, its piece's text) for each interpreter the command line starts, those
    in a shell's -c text too."""
    for _, text, _ in simple_commands(source):
        found = words(text) if text.strip() else []
        for at, token in enumerate(found):
            if program_name(token) in SHELLS and "-c" in found[at + 1:-1]:
                yield from interpreted(found[found.index("-c", at + 1) + 1])
                break
            if gate_trust.language(program_name(token)):
                yield found[at + 1:], text
                break


def code_of(source):
    """Return the text an interpreter of the line runs as its own code: its words, or the whole line where the code
    comes from a heredoc or a pipe. A script it runs, and what the line's other programs are given, are not it."""
    said = []
    for args, text in interpreted(source):
        script = next((arg for arg in args if not arg.startswith("-")), "")
        if any(arg in ("-m", "-c", "-e") for arg in args):
            said.append(text)
        else:  # a script's own name is not code that is typed here
            said.append(text.replace(script, "") if SCRIPT_NAME.search(script) else source)
    return "\n".join(said)


def plugin_scripts(source, folder):
    """Say whether the line runs a script of this plugin, or one named as a lean step."""
    scripts = os.path.join(gate_trust.PLUGIN_ROOT, "scripts") + os.sep
    for args, _ in interpreted(source):
        for arg in args:
            name = os.path.basename(arg)
            if name.endswith(".py") and (name.startswith("lean_") or plugin_script(arg, source)
                                         or os.path.realpath(os.path.join(folder, arg)).startswith(scripts)):
                return True
    return False


def interpreter_findings(source, folder, guarded):
    """Refuse an interpreter's own code that names the record, and a plugin script run with python's paths changed."""
    if not (MODULES.search(source) or ENV_CODE.search(source)) or not guarded(folder) or own_development(folder):
        return []
    named = MODULES.search(code_of(gate_trust.without_plugin_scripts(source)))
    moved = ENV_CODE.search(source) and plugin_scripts(source, folder)
    return ["lean: the run's record is written by the loop's own steps only; run the line `next` printed"] \
        if named or moved else []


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


def anonymous(line):
    """Return a marker line without its ids, so an older block's marker counts as this one's."""
    return re.sub(r"[0-9a-f]{40,64}", "#", line.strip())


def hidden(before):
    """Say whether the text ahead of the block opens a comment, a code fence or a folded part it does not close."""
    before = re.sub(r"(?s)<!--.*?-->", "", before)
    opened = any(len(re.findall(rf"(?i)<{tag}\b", before)) > len(re.findall(rf"(?i)</{tag}\s*>", before))
                 for tag in ("details", "pre", "code", "template", "script", "style"))
    return "<!--" in before or opened or len(re.findall(r"(?m)^ {0,3}(?:```|~~~)", before)) % 2 == 1


def holds(text, block):
    """Say whether the body holds the end block once, unchanged, at a line's start and in sight."""
    text, block = text.replace("\r\n", "\n"), block.replace("\r\n", "\n").strip()
    if not block or text.count(block) != 1:
        return False
    lines = [anonymous(line) for line in text.split("\n")]
    ends = block.split("\n")[0], block.split("\n")[-1]
    at = text.index(block)
    return all(lines.count(anonymous(end)) == 1 for end in ends) and text[at - 1:at] in ("", "\n") \
        and not hidden(text[:at])


def body_findings(repo, kind, args, folder, source):
    """Refuse a gh pr create or edit of a lean run whose text is not the program's own for this tree."""
    values = [pair for pair in gate_pr_text.given(args)]
    head = next((token.partition("=")[2] or args[at + 1] for at, token in enumerate(args)
                 if token.partition("=")[0] in ("--head", "-H") and (token.partition("=")[2] or args[at + 1:])), None)

    def check():
        run = run_of(repo, head.rpartition(":")[2] if head else None)
        if not run:
            return []
        odd = odd_option(args)
        bodies = [(flag, value) for flag, value in values if flag in BODY_FLAGS]
        if not alone(source) or odd or len(bodies) > 1 or kind == "create" and not bodies:
            return [USE_LINE + (f" ({clean_text(odd)} is not on it)" if odd else "")]
        import lean_end  # here: it is read only where a lean run is judged

        facts = lean_record.get(run, "facts")
        if not facts:
            return [NO_FACTS]
        texts = [value for flag, value in values if flag not in BODY_FLAGS]
        for flag, value in bodies:
            path = os.path.join(folder, drive_path(os.path.expanduser(value)))
            text = value if flag in ("--body", "-b") else None if value == "-" else gate_pr_text.read(path)
            block = lean_end.block(facts, lean_record.get(run, "choice"), lean_record.get(run, "reader"))
            ref = f"refs/heads/{head.rpartition(':')[2]}" if head else "HEAD"
            if text is None or facts["tree"] != tree_of(repo, ref) or not holds(text, block):
                return ["lean: the pull request's text does not hold this tree's end block, once and unchanged; "
                        "write the body with the printed line and leave the block as it is"]
            texts.append(text)
        return [f"lean: the text says more than the facts do: {clean_text(str(why))[:200]}"
                for one in texts for why in lean_end.refused(one, facts)]
    return asked(check)


def text_findings(repo, kind, args, folder, source):
    """Refuse what gh pr create or edit says: its text on any run, and on a lean run all but the program's own."""
    return gate_pr_text.findings(args, folder, source) + body_findings(repo, kind, args, folder, source)


def api_findings(repo, args, blob_text):
    """Refuse a gh api write of a lean run's pull request: it is opened and edited with the printed gh pr line."""
    def check():
        writes = any(API_WRITE.search(api_path(token)) for token in args) or API_QUERY.search(blob_text)
        return [USE_LINE] if writes and run_of(repo) else []
    return asked(check)
