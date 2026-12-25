"""The pull request lookup and shell script rules of the specs-repo rules of the loop gate's judge."""
import gate_fed
import gate_script_words
import gate_trust_positional
import loop_paths
import os
import re
import shlex
from gate_base import (
    EXPANSION, GITWORD, PR_LINK, SCRIPT_DEPTH, UNREADABLE,
)
from gate_shell import split_heredocs
from gate_once import once
from gate_gitrepo import (
    judges, read_script,
)
from gate_judge_specs_names import SLUG


class JudgeSpecsShell:
    """The pull request lookup and shell script rules of the specs-repo rules of the loop gate's judge."""

    # added to what cannot be read of a file the line loads into its own shell: the line cannot be rewritten to read it
    WAY_OUT = (" It is in a file this line loads: load it in your own shell before you start the agent, or call the "
               "tool by its full path.")

    @staticmethod
    def lookup(folder, reference, repo):
        """Return what gh may be asked about a pull request, or None when the command's own text may not be sent.

        Only a bare number, or a URL of the folder's own origin (its host, owner and name), is asked about, and -R may
        name only OWNER/NAME: the hook runs before any permission decision, so other text never reaches gh.
        """
        if repo is not None and not SLUG.fullmatch(repo):
            return None
        if reference is None or re.fullmatch(r"[0-9]+", reference):
            return reference or ""
        link = PR_LINK.match(reference)
        root = loop_paths.production_root(folder)
        if link and root and "/".join(link.groups()[:3]).lower() == loop_paths.project_key(root):
            return reference
        return None

    def fed(self, folder, source, depth, hops):
        """Return the findings for the texts the line gives a shell; git and gh in one have their own refusal."""
        found = []
        for said in gate_fed.texts(source):
            judged = self.run(said, folder, depth + 1, hops)
            found += gate_trust_positional.plugin_only(judged) if GITWORD.search(said) else judged
        return found

    def stdin_shell(self, folder, text, source, depth=0, hops=0):
        """Return the findings for a shell fed from stdin: a file named as its input is read, else git or gh refuses.

        Where the loop judges, a shell fed anything else than one file it reads (< f, or cat f straight into it) or a
        heredoc is refused: another program's output, a here-string, a file the same command writes.
        """
        line = next((line for line in source.splitlines() if text.strip() and text.strip() in line), source)
        named = re.findall(r"(?<![<\d(])<\s*([^\s;|&<>()]+)", line) or re.findall(
            r"\bcat\s+([^\s;|&<>()]+)\s*\|\s*(?:\S*/)?(?:ba|da|z|k)?sh\b", line)
        single = len(named) == 1 and not EXPANSION.search(named[0])
        # what the shell is given is a command text like any other, and is judged as one
        key = ("fed", source, folder, depth)  # judged once, however many shells the line holds
        fed = [] if single or depth >= SCRIPT_DEPTH else list(once(key, lambda: self.fed(folder, source, depth, hops)))
        if judges(folder) and not re.search(r"(?<!<)<<-?(?!<)", line) and (
                not single or self.written(os.path.basename(named[0]), source, always=True)):
            return fed + [f"{UNREADABLE} (a shell reads its commands from a pipe, a here-string or a file it writes)."]
        if single:
            path = os.path.join(folder, os.path.expanduser(named[0]))
            if os.path.isfile(path):
                return self.script(("shell", named[0]), text, folder, depth, hops, source)
        if GITWORD.search(line) or GITWORD.search("\n".join(split_heredocs(source)[1])):
            fed += self.unreadable(folder, "a shell reads its commands from a pipe or a heredoc")
        return list(dict.fromkeys(fed))

    @staticmethod
    def literal_written(name, source):
        """Return the text a command writes to a file with one printf or echo of literal words only, else None."""
        target = re.escape(name)
        writers = re.findall(rf"(?:>>?|\btee\b|\b(?:cp|mv|ln|dd|install|rsync)\b)[^;&|\n]*{target}", source)
        found = re.findall(rf"(?:^|[;&|(\n]\s*)(printf|echo)((?:\s+(?:'[^']*'|\"[^\"$`\\]*\"|[\w./:@%+,=-]+))+)"
                           rf"\s*>\s*['\"]?(?:\S*/)?{target}['\"]?(?=[\s;&|)]|$)", source)
        if len(writers) != 1 or len(found) != 1:
            return None
        program, words = found[0][0], shlex.split(found[0][1])
        if program == "echo":
            return None if words[:1] and words[0].startswith("-") else " ".join(words)
        if not words or "%" in words[0] or len(words) > 1:
            return None
        return words[0].replace("\\n", "\n").replace("\\t", "\t")

    @staticmethod
    def written(name, source, always=False):
        """Say whether a command text writes a file of that name (and, unless always, says git or gh): not read yet."""
        target = re.escape(name)
        writes = rf"(?:>>?|\btee\b(?:\s+-\w+)*|\b(?:cp|mv)\b\s+\S+|\bln\b(?:\s+-\w+)*\s+\S+)\s*['\"]?\S*{target}"
        return bool((always or GITWORD.search(source)) and re.search(writes, source))

    def script(self, script, text, folder, depth, hops, source, args=None):
        """Return the findings for a shell script a command runs: judge its text, or refuse what cannot be read."""
        kind, word = script
        if kind == "stdin":
            return self.stdin_shell(folder, text, source, depth, hops)
        if EXPANSION.search(word):
            named = GITWORD.search(source if depth == 0 else word)
            return self.unreadable(folder, f"{word} is a script named by a variable") if named else []
        path = os.path.join(folder, os.path.expanduser(word))
        name = os.path.basename(path)
        if not name:
            return []
        state, body, mentions = read_script(path, kind)
        if state == "none":
            return []
        if self.written(name, source, always=judges(folder)):
            literal = self.literal_written(name, source)
            refusal = [f"{UNREADABLE} ({name} is written and run by one command)."] if judges(folder) else []
            if literal is None or depth >= SCRIPT_DEPTH:
                return refusal
            named = refusal if GITWORD.search(source) else []
            return list(dict.fromkeys(named + self.run(literal, folder, depth + 1, hops)))
        mentions = mentions or bool(GITWORD.search(name))
        if state == "missing" or (state == "unread" and not mentions):
            return []
        if state == "unread":
            return self.unreadable(folder, f"{name} is too big, outside its folder or not readable, and names git")
        if depth >= SCRIPT_DEPTH:
            deep = f"{name} is nested more than {SCRIPT_DEPTH} scripts deep"
            return self.unreadable(folder, deep) if mentions else []
        lines = [line for line in body.splitlines() if not line.lstrip().startswith("#")]
        readings = gate_script_words.readings("\n".join(lines), args)
        found = list(dict.fromkeys(item for reading in readings for item in self.run(reading, folder, depth + 1, hops)))
        if depth or text.split()[:1] not in (["source"], ["."]):
            return found
        return [item + self.WAY_OUT if item.startswith(UNREADABLE) else item for item in found]
