"""Every script that starts git or gh starts it through loop_paths.run_in or loop_paths.harden, or is listed here."""
import ast
import glob
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "plugins", "engineering-loop", "scripts")
ATTRIBUTES = {"run", "call", "check_call", "check_output", "Popen", "system", "popen", "RAW_RUN", "RUN_PROCESS",
              "execv", "execvp", "execve", "execl", "execlp", "spawnl", "spawnv", "spawnvp", "spawnlp"}
BARE = {"Popen", "check_output", "check_call", "RAW_RUN", "RUN_PROCESS", "execv", "execvp", "system", "popen"}
MODULES = {"subprocess", "_subprocess", "os", "loop_paths", "loop_gate"}
PROGRAMS = {"git", "gh", "git.exe", "gh.exe"}

# (file, function) -> why that call can never reach a specs repo. A new call starting git or gh must go through
# loop_paths.run_in/harden, or be added here with a reason a reviewer can check.
ALLOWED = {
    ("loop_gate.py", "builtins"): "git --list-cmds=builtins names no repository and reads none",
    ("loop_paths.py", "config_entries"): "git config --file <path> --list reads one file with a cleaned environment; "
                                         "it is how the specs config is checked before any command runs there",
    ("loop_paths.py", "account_args"): "git config --global --list lists the account's files in a cleaned environment "
                                       "(hooks, fsmonitor and the specs repo's own config checked first); it runs nothing",
    ("loop_paths.py", "run_in"): "the one runner: harden() has already hardened argv",
    ("project_guard_run.py", "commits_of"): "runs in the throwaway checkout project_guard.py makes of the production "
                                            "repo, with the scan's own environment; never a specs repo",
    ("project_guard_run.py", "git"): "same checkout, same environment (the scan's fixed identity)",
    ("check_author.py", "main"): "gh api asks GitHub about a login on a repo name; it runs in no folder",
    ("build_packaging.py", "git"): "a tool for this repository's own packaging; no specs repo is named",
    ("gate_project_options.py", "help_text"): "git <command> --help-all names no repository",
    ("gate_project_options.py", "main"): "git --version names no repository",
}


def starter(function):
    """Say whether a call's function starts a process: subprocess.run, os.system, Popen, RAW_RUN and the like."""
    if isinstance(function, ast.Attribute):
        return function.attr in ATTRIBUTES and isinstance(function.value, ast.Name) and function.value.id in MODULES
    return isinstance(function, ast.Name) and function.id in BARE


def name_of(function):
    """Return the name a call is made by: the attribute or the plain name."""
    if isinstance(function, ast.Attribute):
        return function.attr
    return function.id if isinstance(function, ast.Name) else ""


def literal_program(node):
    """Say whether a node holds a list or string that starts git or gh."""
    for sub in ast.walk(node):
        if isinstance(sub, (ast.List, ast.Tuple)) and sub.elts and isinstance(sub.elts[0], ast.Constant) \
                and isinstance(sub.elts[0].value, str) and os.path.basename(sub.elts[0].value) in PROGRAMS:
            return True
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str) \
                and sub.value.split(" ")[0] in PROGRAMS and " " in sub.value:
            return True
    return False


def hardened_names(function):
    """Return the names a function binds from loop_paths.harden(...)."""
    found = set()
    for node in ast.walk(function):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) and name_of(node.value.func) == "harden":
            for target in node.targets:
                found |= {n.id for n in ast.walk(target) if isinstance(n, ast.Name)}
    return found


def scanned_files():
    """Return every Python script of the plugin and of tools/."""
    files = glob.glob(os.path.join(SCRIPTS, "**", "*.py"), recursive=True) + glob.glob(os.path.join(ROOT, "tools", "*.py"))
    return sorted(files)


def starts(path):
    """Return [(function name, line, routed)] for every call in a file that starts a process and may start git/gh."""
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read())
    found = []

    def visit(node, function):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function = node
        if isinstance(node, ast.Call) and starter(node.func):
            first = node.args[0] if node.args else next((kw.value for kw in node.keywords if kw.arg == "args"), None)
            scope = function if function is not None else tree
            reaches = first is not None and (literal_program(first) or (
                function is not None and not isinstance(first, (ast.List, ast.Tuple, ast.Constant))
                and literal_program(scope)))
            if reaches:
                names = hardened_names(scope)
                routed = isinstance(first, ast.Name) and first.id in names
                found.append((function.name if function is not None else "<module>", node.lineno, routed))
        for child in ast.iter_child_nodes(node):
            visit(child, function)

    visit(tree, None)
    return found


class EveryGitStartIsRouted(unittest.TestCase):
    """No script starts git or gh outside loop_paths.run_in/harden unless the list above says why it is safe."""

    def test_every_call_that_starts_git_or_gh_is_routed_or_listed(self):
        loose = []
        for path in scanned_files():
            base = os.path.basename(path)
            for function, line, routed in starts(path):
                if not routed and (base, function) not in ALLOWED:
                    loose.append(f"{os.path.relpath(path, ROOT)}:{line} in {function}")
        self.assertEqual(loose, [], "git or gh started outside loop_paths.run_in/harden; route it or list it with a reason")

    def test_every_listed_call_still_exists(self):
        present = {(os.path.basename(path), function) for path in scanned_files() for function, _, _ in starts(path)}
        self.assertEqual(sorted(set(ALLOWED) - present), [], "a listed entry no longer starts git: remove it")

    def test_the_scan_sees_a_planted_unrouted_call(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "planted.py")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("import subprocess\n\n\ndef status(repo):\n"
                             "    return subprocess.run(['git', '-C', repo, 'status'], check=False)\n\n\n"
                             "def clone(repo, argv):\n    argv = ['git', 'log']\n    return subprocess.Popen(argv)\n")
            self.assertEqual([(f, r) for f, _, r in starts(path)], [("status", False), ("clone", False)])


if __name__ == "__main__":
    unittest.main()
