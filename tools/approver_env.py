"""The test approver's checks on environment variables and shell builtins that dump or move things."""
import os
import re

PATH_VARS = {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_COMMON_DIR", "GIT_CONFIG",
             "GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE_DIR",
             "HOME", "XDG_CONFIG_HOME", "GIT_TEMPLATE_DIR", "GIT_EXEC_PATH", "TMPDIR", "CDPATH", "GH_CONFIG_DIR"}
HOOK_VARS = re.compile(r"^(?:GIT_CONFIG_COUNT|GIT_CONFIG_KEY_\w+|GIT_CONFIG_VALUE_\w+|GIT_CONFIG_PARAMETERS|GIT_SSH\w*|"
                       r"GIT_ASKPASS|GIT_PAGER|GIT_EDITOR|GIT_PROXY_COMMAND|SSH_ASKPASS|BASH_ENV|ENV|LD_PRELOAD|"
                       r"GH_REPO|GH_HOST|"
                       r"GH_TOKEN|GITHUB_TOKEN|GH_ENTERPRISE_TOKEN|GH_PATH|GH_EDITOR|GH_PAGER|GH_BROWSER)=")
LISTERS = {"set", "export", "declare", "typeset", "readonly", "compgen"}


CONFIG_VAR = re.compile(r"^(?:GIT_CONFIG\w*|GIT_DIR|GIT_COMMON_DIR|HOME|XDG_CONFIG_HOME|GH_CONFIG_DIR|CDPATH)$")
SETTERS = {"read", "printf", "declare", "typeset", "export", "local", "readonly", "eval", "set", "unset", "let"}


def lists_variables(cmd, args):
    """Return True when a shell builtin would list variables (set, export, declare -p ...) rather than set one."""
    names = [w for w in args if not w.startswith(("-", "+"))]
    if cmd == "compgen":
        return any(w in ("-e", "-v") for w in args) or "variable" in args or "export" in args
    if cmd == "set":
        return not args
    return not names or any(w in ("-p", "-x") for w in args)


def assignment_problem(words, cfg):
    """Return a Problem for a NAME=value word that moves git's folders, or home, outside the test root."""
    for word in words:
        if HOOK_VARS.match(word):
            return "unanalyzable", f"{word.split('=')[0]} changes what a later command runs, so it cannot be judged"
        name, equal, value = word.partition("=")
        if equal and name in PATH_VARS:
            why = cfg.writable(value, git=False) if value else None
            if why:
                return "write-outside-root", f"{name}: {why}"
    command = next((w for w in words if not re.match(r"^[A-Za-z_]\w*=", w)), "")
    for word in words:  # any way to set what points git, gh or curl at other config: NAME=value, read NAME, printf -v
        name = word.partition("=")[0]
        if CONFIG_VAR.match(name) and ("=" in word or os.path.basename(command) in SETTERS):
            return "unanalyzable", f"{name} points git, gh or curl at other config, so what they read cannot be judged"
    if words and os.path.basename(words[0]) == "env":
        for index, word in enumerate(words):
            if word in ("-C", "--chdir") and index + 1 < len(words):
                why = cfg.writable(words[index + 1], git=False)
                if why:
                    return "write-outside-root", f"env {word}: {why}"
            if word in ("-S", "--split-string"):
                return "unanalyzable", "env -S builds a command at run time"
    return None
