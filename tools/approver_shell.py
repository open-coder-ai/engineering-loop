"""The test approver's reading of a shell command: split it into commands and judge each one."""
import os
import re
import shlex

import approver_cmds as cmds
from approver_paths import credential_problem

SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
WRAPPERS = {"env", "sudo", "time", "nohup", "nice", "timeout", "command", "exec", "builtin", "stdbuf", "xargs",
            "setsid", "ionice"}
WRAPPER_VALUES = {"timeout": 1, "nice": 0, "sudo": 0, "xargs": 0}
VALUE_FLAGS = {"-n", "-u", "-g", "-I", "-P", "-L", "-d", "-E", "-s", "-k"}
HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][\w]*)\1")
MAX_DEPTH = 4


def strip_heredocs(text):
    """Return the text without the bodies of its here-documents (data, not commands)."""
    lines, out, end = text.split("\n"), [], None
    for line in lines:
        if end is not None:
            if line.strip() == end:
                end = None
            continue
        out.append(line)
        found = HEREDOC.search(line)
        if found:
            end = found.group(2)
    return "\n".join(out)


def break_lines(text):
    """Return the text with each newline outside quotes turned into `;`."""
    out, quote, escaped = [], "", False
    for char in text:
        if escaped:
            escaped = False
        elif char == "\\" and quote != "'":
            escaped = True
        elif quote:
            quote = "" if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char == "\n":
            char = ";"
        out.append(char)
    return "".join(out)


def substitutions(text):
    """Return the text inside every $(...) and `...` in the text, outermost first."""
    found, index = [], 0
    while True:
        index = text.find("$(", index)
        if index < 0:
            break
        depth, end = 1, index + 2
        while end < len(text) and depth:
            depth += {"(": 1, ")": -1}.get(text[end], 0)
            end += 1
        found.append(text[index + 2:end - (1 if depth == 0 else 0)])
        index += 2
    parts = text.split("`")
    found += parts[1::2]
    return found


def segments(text):
    """Return (words, redirect targets) for each simple command in the text; raise ValueError if unreadable."""
    lexer = shlex.shlex(break_lines(strip_heredocs(text)), posix=True, punctuation_chars=True)
    lexer.whitespace_split, lexer.commenters = True, ""
    tokens = list(lexer)
    out, words, targets, index = [], [], [], 0
    while index < len(tokens):
        token = tokens[index]
        if token and all(c in "();<>|&" for c in token):
            if ">" in token:
                nxt = tokens[index + 1] if index + 1 < len(tokens) else ""
                if not (token.endswith("&") and (nxt.isdigit() or nxt == "-")) and nxt:
                    targets.append(nxt)
                index += 1
            elif "<" in token:
                index += 1
            else:
                out.append((words, targets))
                words, targets = [], []
        else:
            words.append(token)
        index += 1
    out.append((words, targets))
    return [(w, t) for w, t in out if w or t]


def unwrap(words):
    """Return the command words after assignments and wrappers such as env, sudo, time and xargs."""
    while words:
        if re.match(r"^[A-Za-z_]\w*=", words[0]):
            words = words[1:]
        elif os.path.basename(words[0]) in WRAPPERS:
            name, words = os.path.basename(words[0]), words[1:]
            skip = WRAPPER_VALUES.get(name)
            while words and (words[0].startswith("-") or re.match(r"^[A-Za-z_]\w*=", words[0])):
                words = words[2 if words[0] in VALUE_FLAGS and name != "env" else 1:]
            if skip and words:
                words = words[skip:]
            if name == "env" and not words:
                return ["env"]
        else:
            break
    return words


def judge_words(words, cfg, depth):
    """Return a Problem for one command's words, or None."""
    words = unwrap(words)
    if not words:
        return None
    cmd = os.path.basename(words[0])
    if cmd in ("env", "printenv") and len(words) == 1 or words[:2] == ["export", "-p"] or words[:2] == [
            "declare", "-x"]:
        return "credentials", "it dumps the environment, which holds tokens"
    if cmd == "eval":
        return "unanalyzable", "eval builds a command at run time, so it cannot be judged"
    if cmd in SHELLS and "-c" in words[1:]:
        index = words.index("-c")
        return judge_text(words[index + 1], cfg, depth + 1) if index + 1 < len(words) else None
    if cmd in ("cd", "pushd"):
        target = (cmds.positionals(words[1:]) or ["~"])[0]
        why = None if target == "-" else cfg.writable(target)
        return ("write-outside-root", f"cd out of the test root: {why}") if why else None
    problem = (cmds.git_rules(words, cfg) if cmd == "git" else cmds.gh_rules(words, cfg) if cmd == "gh"
               else cmds.http_rules(words, cfg) if cmd in ("curl", "wget") else None)
    if problem:
        return problem
    if cmd == "find" and ("-delete" in words or "-exec" in words or "-execdir" in words):
        starts = [w for w in cmds.positionals(words[1:]) if not w.startswith(("(", "!"))]
        for start in starts[:1] if "-delete" in words else []:
            why = cfg.writable(start)
            if why:
                return "write-outside-root", f"find -delete: {why}"
        for flag in ("-exec", "-execdir"):
            if flag in words:
                inner = words[words.index(flag) + 1:]
                inner = inner[:inner.index(";")] if ";" in inner else inner[:inner.index("+")] if "+" in inner \
                    else inner
                problem = judge_words(inner, cfg, depth + 1)
                if problem:
                    return problem
    for target in cmds.write_targets(cmd, words) or []:
        why = cfg.writable(target)
        if why:
            return "write-outside-root", f"{cmd}: {why}"
    return None


def judge_text(text, cfg, depth=0):
    """Return a Problem for a shell command text, or None."""
    if depth > MAX_DEPTH:
        return "unanalyzable", "the command nests too deeply to be judged"
    try:
        parts = segments(text)
        inner = substitutions(text)
    except ValueError as error:
        return "unanalyzable", f"the command cannot be read as shell ({error})"
    for words, targets in parts:
        why = credential_problem(" ".join(words + targets))  # what the shell sees once its quotes are gone
        if why:
            return "credentials", why
        for target in targets:
            why = cfg.writable(target)
            if why:
                return "write-outside-root", f"redirect: {why}"
        problem = judge_words(words, cfg, depth)
        if problem:
            return problem
    for text_inside in inner:
        problem = judge_text(text_inside, cfg, depth + 1)
        if problem:
            return problem
    return None


def judge_command(text, cfg):
    """Return a Problem for a Bash command, or None: credentials first, then repositories, then its commands."""
    why = credential_problem(text)
    if why:
        return "credentials", why
    why = cfg.repo_problem(text)
    if why:
        return "repo-not-listed", why
    return judge_text(text, cfg)
