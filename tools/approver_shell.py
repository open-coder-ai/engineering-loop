"""The test approver's reading of a shell command: split it into commands and judge each one."""
import os
import re

import approver_cmds as cmds
import approver_git
from approver_lex import segments, substitutions, unquoted_braces
import approver_writes
from approver_env import LISTERS, assignment_problem, lists_variables
from approver_cmds import UNKNOWN as UNKNOWN_WORD
from approver_paths import SECRET_NAME, credential_problem, glob_credential

SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
WRAPPERS = {"env", "sudo", "time", "nohup", "nice", "timeout", "command", "exec", "builtin", "stdbuf", "xargs",
            "setsid", "ionice"}
WRAPPER_VALUES = {"timeout": 1, "nice": 0, "sudo": 0, "xargs": 0}
VALUE_FLAGS = {"-n", "-u", "-g", "-I", "-P", "-L", "-d", "-E", "-s", "-k"}
MAX_DEPTH = 4
NETWORK_WORD = re.compile(r"(?:^|[\s/;&|'\"=(`])(?:git|gh|curl|wget)(?:$|[\s;&|'\")`])")
DATA_COMMANDS = {"echo", "printf", "cat", "ls", "grep", "egrep", "fgrep", "rg", "head", "tail", "wc", "diff", "which",
                 "type", "test", "[", "true", "false", "sleep", "date", "pwd", "basename", "dirname", "stat", "file",
                 "uniq", "cut", "tr", "realpath", "readlink", "whoami", "id", "hostname", "uname", "man", "less"}
JUDGED = ({"git", "gh", "curl", "wget", "cd", "pushd", "find", "mktemp", "ln", "cp", "install"}
          | approver_writes.ALL_PATHS | DATA_COMMANDS)
ENV_VALUES = {"-C", "-u", "--chdir", "--unset"}
OUTSIDE_OK = (DATA_COMMANDS | SHELLS | {"git", "find", "cd", "pushd", "popd", "sort", "du", "df", "tree", "od", "xxd",
                                        "strings", "md5sum", "sha1sum", "sha256sum", "nl", "tac", "rev", "comm",
                                        "paste", "script", "su", ":"})
COMMAND_FLAG = re.compile(r"^-[A-Za-z]*c$|^--command$")
REMOTE_TOOLS = {"ssh", "scp", "sftp", "nc", "ncat", "netcat", "telnet"}
KEYWORDS = {"do", "then", "else", "elif", "if", "while", "until", "!", "{", "}", "coproc"}


def unwrap(words):
    """Return the command words after assignments, shell keywords and wrappers such as env, sudo, time and xargs."""
    while words:
        if words[0] in KEYWORDS:
            words = words[1:]
        elif words[0] == "function":
            words = words[2:]  # `function f {` : the body is judged as the commands it holds
        elif re.match(r"^[A-Za-z_]\w*=", words[0]):
            words = words[1:]
        elif os.path.basename(words[0]) in WRAPPERS:
            name, words = os.path.basename(words[0]), words[1:]
            skip = WRAPPER_VALUES.get(name)
            while words and (words[0].startswith("-") or re.match(r"^[A-Za-z_]\w*=", words[0])):
                values = ENV_VALUES if name == "env" else VALUE_FLAGS
                words = words[2 if words[0] in values else 1:]
            if skip and words:
                words = words[skip:]
            if name == "env" and not words:
                return ["env"]
        else:
            break
    return words


def judge_words(words, cfg, depth):
    """Return a Problem for one command's words, or None."""
    names = [os.path.basename(w) for w in words]
    if ("xargs" in names[:5] or "parallel" in names[:5]) and (
            re.search(r"\b(?:git|gh|curl|wget)\b", " ".join(words)) or any(n in SHELLS for n in names[1:])):
        return "unanalyzable", "xargs or parallel feeds git, gh, curl or wget words from input that cannot be read"
    words = unwrap(words)
    if not words:
        return None
    cmd = os.path.basename(words[0])
    if cmd.startswith("git-") and len(cmd) > 4:  # /usr/lib/git-core/git-push is `git push`
        words, cmd = ["git", cmd[4:]] + words[1:], "git"
    if UNKNOWN_WORD.search(words[0]):
        return "unanalyzable", "the command's name is only known at run time ($ or a backtick)"
    if cmd == "alias":
        return "unanalyzable", "an alias changes what a later word runs, so it cannot be judged"
    if cmd not in JUDGED and cmd not in SHELLS and cmd != "script" and any(
            NETWORK_WORD.search(w) for w in words[1:]):
        return "unanalyzable", f"git, gh, curl or wget runs behind {cmd}, a command this approver does not judge"
    if cmd == "ps" and any(re.match(r"^[a-zA-Z]*e[a-zA-Z]*$", w) or w == "--environment" for w in words[1:]):
        return "credentials", "ps with e shows every process's environment, which holds tokens"
    if cmd == "printenv" and not [w for w in words[1:] if not w.startswith("-")]:
        return "credentials", "printenv with no name prints the whole environment, which holds tokens"
    if cmd in ("env", "printenv") and len(words) == 1 or cmd in LISTERS and lists_variables(cmd, words[1:]):
        return "credentials", "it dumps the environment or the shell's variables, which hold tokens"
    if cmd == "printenv" and any(SECRET_NAME.search(w) for w in words[1:]):
        return "credentials", "it prints a token variable"
    if cmd in REMOTE_TOOLS:
        return "unanalyzable", f"{cmd} reaches other machines, which this approver does not judge"
    if cmd == "rsync" and any(":" in w and not w.startswith("-") for w in words[1:]):
        return "unanalyzable", "rsync to or from another machine is not judged"
    if cmd == "eval":
        return "unanalyzable", "eval builds a command at run time, so it cannot be judged"
    if cmd in SHELLS | {"script", "su"}:
        for index, word in enumerate(words[1:], 1):
            if COMMAND_FLAG.match(word):
                return judge_text(words[index + 1], cfg, depth + 1) if index + 1 < len(words) else None
        script = cmds.positionals(words[1:], {"-o", "+o", "-O", "+O", "--rcfile", "--init-file"})
        if cmd in SHELLS and (not script or script[0] == "-" or "-s" in words[1:]):
            return "unanalyzable", f"{cmd} is fed its commands on stdin (a pipe, heredoc or here-string), not judged"
    if any(re.search(r"/dev/stdin|/dev/fd/|/proc/self/fd/", w) for w in words[1:]) and cmd in ("source", ".", "bash",
                                                                                           "sh", "zsh"):
        return "unanalyzable", "a script read from stdin or a file descriptor is not judged"
    linking = cmd == "cp" and (cmds.short_flags(words[1:]) & {"s", "l"} or any(
        w in ("--symbolic-link", "--link") for w in words[1:]))
    if cmd == "ln" or linking:
        for target in cmds.positionals(words[1:], {"-t", "--target-directory", "-S", "--suffix"})[:-1]:
            why = cfg.writable(target)
            if why:
                return "write-outside-root", f"ln: a link to {target!r} would let later writes go outside ({why})"
    if cmd in ("cd", "pushd"):  # reading anywhere is fine; every write is judged by the folder it resolves to
        target = (cmds.positionals(words[1:]) or ["~"])[0]
        if "$" in target or "`" in target or target == "-" or re.match(r"^~[^/]", target):
            cfg.base = None  # where it goes cannot be read: relative writes after it are refused
        elif cfg.in_git(target):
            return "write-outside-root", "a shell inside .git/ would write git's config with a plain file name"
        elif cfg.track_cd and (os.path.isdir(cfg.resolve(target))
                               # Windows: Git Bash has folders such as /etc that are at no such path for Python
                               or (os.name == "nt" and target.startswith("/"))):
            cfg.base = cfg.resolve(target)
        return None
    if (cfg.base is None or not cfg.inside(cfg.base)) and cmd not in OUTSIDE_OK:
        return "write-outside-root", f"{cmd} would run in a folder outside the test root, where it could write"
    problem = (approver_git.git_rules(words, cfg) if cmd == "git" else cmds.gh_rules(words, cfg) if cmd == "gh"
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
    for target in approver_writes.write_targets(cmd, words) or []:
        why = cfg.writable(target)
        if why:
            return "write-outside-root", f"{cmd}: {why}"
    return None


CD_WORD = re.compile(r"(?:^|[\s;&|(){`])(?:cd|pushd|popd)(?:\s|$|;)")
COMPLEX = re.compile(r"[()|{}`]|\$\(|&(?!&)|\b(?:for|while|until|select|case|function|trap|popd)\b")


def cd_base_when_complex(text, cfg):
    """Return where relative paths are taken from in a command with a cd in a subshell, pipe or loop: the test root
    when every cd goes to a plain folder inside it (no folder inside it can make that wrong), else None (unknown)."""
    try:
        parts = segments(text)
    except ValueError:
        return None
    for words, _ in parts:
        words = unwrap(words)
        if words and os.path.basename(words[0]) in ("popd", "pushd", "cd"):
            target = (cmds.positionals(words[1:]) or ["~"])[0] if os.path.basename(words[0]) != "popd" else "-"
            saved, cfg.base = cfg.base, cfg.root
            try:
                unreadable = "$" in target or "`" in target or target == "-" or re.match(r"^~", target)
                if unreadable or not cfg.inside(cfg.resolve(target)):
                    return None
            finally:
                cfg.base = saved
    return cfg.root


def judge_text(text, cfg, depth=0):
    """Return a Problem for a shell command text, or None.

    Relative paths are taken from the folder the session started in, which is never deeper than the real shell's.
    A `cd` moves it only in a plain list (`;`, `&&`, newlines); with a cd in anything else (a subshell, pipe, loop)
    they are taken from the test root, which no folder inside it can make wrong.
    """
    saved = cfg.base, cfg.track_cd
    plain = not COMPLEX.search(text.replace("&&", ";"))
    if CD_WORD.search(text) and not plain:
        cfg.base = cd_base_when_complex(text, cfg)
    cfg.track_cd = plain
    try:
        return judge_text_body(text, cfg, depth)
    finally:
        if depth > 0:
            cfg.base, cfg.track_cd = saved


def judge_text_body(text, cfg, depth):
    """Return a Problem for a shell command text (see judge_text), or None."""
    if depth > MAX_DEPTH:
        return "unanalyzable", "the command nests too deeply to be judged"
    try:
        parts = segments(text)
        inner = substitutions(text)
    except ValueError as error:
        return "unanalyzable", f"the command cannot be read as shell ({error})"
    if NETWORK_WORD.search(text) and unquoted_braces(text):
        return "unanalyzable", "a brace expansion in a command that also runs git, gh, curl or wget cannot be judged"
    for words, targets in parts:
        why = cfg.repo_problem(" ".join(words + targets))  # the address as the shell joins it, quotes gone
        if why:
            return "repo-not-listed", why
        why = credential_problem(" ".join(words + targets))  # what the shell sees once its quotes are gone
        if why:
            return "credentials", why
        why = next((glob_credential(w) for w in words + targets if glob_credential(w)), None)
        if why:
            return "credentials", why
        problem = assignment_problem(words, cfg)
        if problem:
            return problem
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
    cfg.base = cfg.workdir
    why = credential_problem(text)
    if why:
        return "credentials", why
    if "<(" in text or ">(" in text:
        return "unanalyzable", "a process substitution runs a command whose words are not judged"
    why = cfg.repo_problem(text)
    if why:
        return "repo-not-listed", why
    return cmds.api_rules(text) or judge_text(text, cfg)
