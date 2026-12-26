"""Every process any script starts is routed through loop_paths.run_in/harden or listed here with a reason.

The scan (tests/routing_scan.py) follows the syntax tree: aliased imports, names bound to subprocess.run, a program in
a constant or built list, shutil.which, os.exec*, os.spawn*, os.posix_spawn*, os.system, os.popen, pty.spawn and
asyncio.create_subprocess_*. It does not look at the argv: a start is routed only when its first argument is a name
bound from loop_paths.harden(...) in the same function; every other start must be listed, whatever it runs.
"""
import ast
import os
import unittest

import helpers  # noqa: F401  (sets the suite's own HOME and git config)
import routing_scan

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "plugins", "engineering-loop", "scripts")
TOOLS = os.path.join(ROOT, "tools")

# (file, function) -> why that start can never run git or a program in a specs repo with a repo-controlled config.
# A new start goes through loop_paths.run_in/harden, or is added here with a reason a reviewer can check.
ALLOWED = {
    ("loop_paths.py", "<module>"): "binds RAW_RUN to the process runner; each call of it is listed below by function",
    ("loop_paths.py", "parsed_config"): "git config --file <path> --list reads one file with a cleaned environment; "
                                         "it is how the specs config is checked before any command runs there",
    ("loop_paths.py", "abort"): "git merge/rebase/cherry-pick/revert --abort in a snapshot's private git folder, with "
                                "the snapshot's own environment, hooks off and fsmonitor off: it undoes a stopped command",
    ("loop_paths.py", "undo_unmerged"): "git reset --merge in a snapshot's private git folder, with the snapshot's own "
                                        "environment, hooks off and fsmonitor off: it undoes a conflict that left no state file",
    ("loop_paths_restore.py", "git_out"): "git reset --keep, ls-files, ls-tree and checkout-index in a snapshot's private git "
                                           "folder, with the snapshot's own environment, hooks off and fsmonitor off: they "
                                           "put the work tree and the staged files back where they were after a refusal",
    ("loop_paths.py", "merged_config"): "git config --file <private copy> applies the settings a command wrote, already "
                                        "checked against the allow-list, to a copy of the real config: it runs nothing",
    ("loop_paths.py", "account_args"): "git config --global --list lists the account's files in a cleaned environment "
                                       "(hooks, fsmonitor and the specs repo's own config checked first); it runs nothing",
    ("loop_paths.py", "remote_settings"): "git config --local --get-regexp only reads remote settings from the repo's own "
                                          "config in a cleaned environment; it runs nothing and writes nothing",
    ("gate_confread.py", "ask"): "git rev-parse and git config --list read the repo's settings with every GIT_* variable "
                                 "dropped and no system or global file; neither runs a hook or an fsmonitor",
    ("loop_run_ended.py", "<module>"): "keeps the runner as imported, to tell when the gate has put its own in place",
    ("loop_run_ended.py", "ended"): "starts what its caller passed, as the caller's runner would (RUN_PROCESS, RAW_RUN, "
                                    "run_ended: each of those calls is routed or listed where it is made)",
    ("loop_run_ended.py", "run_ended"): "subprocess.run (or the runner in its place) with a timeout that holds on Windows; its callers are "
                                       "listed",
    ("gate_base.py", "<module>"): "binds RUN_PROCESS to the process runner; the hook swaps it for run_in_time",
    ("gate_base.py", "run_in_time"): "the gate's bounded runner: it calls loop_paths.harden on every argv list before "
                                     "RUN_PROCESS (EveryListedStartHolds checks that it does)",
    ("gate_base.py", "__enter__"): "saves subprocess.run so run_in_time can stand in for it for one hook call",
    ("gate_gitconfig.py", "builtins"): "git --list-cmds=builtins names no repository and reads none",
    ("gate_judge_gh.py", "head_of"): "gh pr view in the hook: a loop script's own call, inside run_in_time (so hardened "
                                 "when the folder is in a specs repo) and bounded by the hook's deadline",
    ("gate_judge_gh.py", "base_of"): "same as head_of: gh pr view run through the hook's bounded, hardened runner",
    ("project_guard_run.py", "commits_of"): "runs in the throwaway checkout project_guard.py makes of the production "
                                            "repo, with the scan's own environment; never a specs repo",
    ("project_guard_run.py", "git"): "same checkout, same environment (the scan's fixed identity)",
    ("project_guard_run.py", "call"): "starts guard_scan.py (python) on that same throwaway checkout of the production "
                                      "repo; guard_scan's own git is routed (guard_checks/gitchange.py, blobs.py)",
    ("interpreter.py", "runs"): "starts a candidate python (python3, python, py -3) with a fixed -c version check; no git",
    ("onboard_doctor.py", "machine"): "git --version asks whether git is installed at all; it runs in no folder",
    ("onboard_fix.py", "fix"): "the default runner of the package manager and `sudo -n` (fixed names, argv, no shell, "
                               "only at the person's Allow); no git, no folder of a repo",
    ("loop_unasked.py", "ask"): "git config --list, rev-parse and cat-file with fsmonitor and hooks off, the plain "
                                  "reads the hook's filter check makes (loop_paths imports this module)",
    ("onboard_remote.py", "gh"):"gh api asks GitHub who is signed in and makes the specs repository; it runs in no folder",
    ("onboard_remote.py", "readable"): "the same hardened git the driver runs in a specs repo (specs_env, only the passed "
                                       "credential helpers, no hooks, no account config), for a folder that is not a "
                                       "specs repo yet; a specs repo or a verify checkout goes through run_in",
    ("onboard_remote.py", "gh_helper_missing"): "git config --global --get-regexp lists the credential helper names; "
                                                "nothing runs, it reads no repository and no folder",
    ("check_author.py", "main"): "gh api asks GitHub about a login on a repo name; it runs in no folder",
    ("check_task.py", "run"): "starts one of this plugin's own python scripts with its argv; no git, no folder of a repo",
    ("run_cost.py", "has"): "git cat-file -e <commit> asks whether one commit exists in the repository the person "
                            "names; it reads one object, runs no hook or fsmonitor and writes nothing",
    ("build_packaging.py", "git"): "a tool for this repository's own packaging; no specs repo is named",
    ("capture_onboard.py", "bare"): "git init --bare makes an empty throwaway remote for a video's demo capture; it "
                                    "reads no repository and runs in no specs repo",
    ("capture_onboard.py", "gate_refusal"): "git init in an empty throwaway folder, then this plugin's own loop_gate.py "
                                            "hook on one event, to show its refusal in a video; no specs repo",
    ("capture_onboard.py", "onboard"): "starts this plugin's own onboard.py (python) in a throwaway project folder with a "
                                       "private home and a stand-in gh; the script routes its own git",
    ("gate_project_options.py", "help_text"): "git <command> --help-all names no repository",
    ("gate_project_options.py", "main"): "git --version names no repository",
    ("preflight_launch.py", "run_launch_child"): "starts one fixed python -c probe child (no git) with the session's environment",
    ("preflight_rules.py", "gh_json"): "gh api <path> with an explicit path and no folder: no repository is read, so no git",
    ("process_start.py", "ps_start"): "ps -o lstart= -p <pid> names a process, no repository",
    ("process_ancestry.py", "ps_output"): "ps -o ppid=,comm=,args= -p <pid> names a process's parent and program, no repository",
    ("import_spec_publish.py", "judge"): "starts this plugin's own check_backlog.py (python) on a private copy of the "
                                         "staged files in a temporary folder; no git, no repository folder",
    ("dry_run_exec.py", "run_script"): "starts one of this plugin's own python scripts (no git itself) with the sandbox's "
                                       "loop home, as the dry run's report and lead do",
    ("dry_run_exec.py", "drive"): "starts this plugin's project_run.py (no git itself) with the sandbox's loop home",
    ("dry_run.py", "script"): "starts one of this plugin's own python scripts (no git itself) in a dry run's sandbox",
    ("dry_run.py", "cli_run"): "starts python on a case's own step in the sandbox's production folder",
    ("dry_run.py", "installed_version"): "claude --version names no repository and reads none; it only prints a number",
    ("dry_run.py", "checks"): "the case's own test command in the sandbox's production folder",
    ("dry_run_agent.py", "run_lead"): "the dry run's lead agent in the sandbox's production folder; the sandbox's "
                                      "specs repo is reached only through the loop's scripts, which route their git",
    ("project_run.py", "<module>"): "re-executes the interpreter on this script's own argv (python -B); no git",
    ("project_run_job.py", "taskkill"): "taskkill of a process group the driver started; names no repository",
    ("project_run.py", "run_command_text"): "runs the project's own configured command (test, lint, build) in the "
                                            "feature's checkout or the production repo, as the person set it; "
                                            "never in a specs repo",
    ("project_run_job.py", "start_in_job"): "runs the project's own test suite in the feature's checkout (a clone of the "
                                     "production repo); never in a specs repo",
    ("project_run.py", "run_session"): "starts the agent in the production repo's feature checkout; the specs repo is "
                                       "reached only through the loop's scripts, which route their git",
    ("project_step.py", "<module>"): "re-executes the interpreter on this script's own argv (python -B); no git",
    ("test_shards.py", "launch"): "a development tool that starts this repository's own test workers",
    ("test_alone.py", "warm"): "a development tool: git init in an empty temporary folder and the gate once on it",
    ("check_backlog.py", "opened"): "getattr(os, 'O_...', 0) reads an open flag constant; it starts no process",
    ("check_backlog.py", "walk_pinned"): "getattr(os, 'O_...', 0) reads an open flag constant; it starts no process",
    ("check_backlog_links.py", "<module>"): "getattr(os, 'O_NOFOLLOW', 0) reads an open flag constant; it starts no process",
    ("check_backlog_links.py", "descended"): "getattr(os, 'O_...', 0) reads an open flag constant; it starts no process",
    ("loop_md.py", "bytes_there"):"getattr(os, 'O_...', 0) reads an open flag constant; it starts no process",
    ("run_trace_read.py", "open_regular"): "getattr(os, 'O_...', 0) reads an open flag constant; it starts no process",
    ("command_log.py", "open_log"): "getattr(os, 'O_...', 0) reads an open flag constant; it starts no process",
    ("select_checks_read.py", "read_capped"): "getattr(os, 'O_...', 0) reads an open flag constant; it starts no process",
    ("check_skill_frontmatter.py", "read_bounded"): "getattr(os, 'O_...', 0) reads an open flag constant; it starts no process",
    ("skill_eval.py", "read_bounded"): "getattr(os, 'O_...', 0) reads an open flag constant; it starts no process",
    ("skill_eval.py", "read_transcript"): "getattr(os, 'O_...', 0) reads an open flag constant; it starts no process",
    ("project_rules_git.py", "git"): "the hardened prefix and env of loop_md_gitenv: ref, tree, blob and config reads "
                                     "only, none runs a program the repository names",
    ("loop_md_gitenv.py", "read_env"): "config read through the hardened prefix and env: git rev-parse reads where the repo is, no program runs",
    ("loop_md_gitenv.py", "filters_off"): "config read through the hardened prefix and env: git config --list names the programs to switch off",
    ("select_checks_diff.py", "bounded_git"): "argv and env hardened by diff_text (loop_paths.harden) before this Popen reads the diff",
    ("run_in_checkout.py", "run_group"): "runs a command the person gave in a feature's work checkout with a cleaned environment; the work checkout is no specs repo",
    ("verify_box.py", "main"): "execs the command the person gave inside the verify box, in the feature's work checkout; the box confines it, no specs repo",
    ("skill_eval.py", "git"): "skill_eval's git in a fixture folder it built or a repository a session wrote, with SAFE_GIT; no specs repo",
    ("skill_eval.py", "run_bounded"): "starts the skill-eval step in a fixture folder with a deadline; no specs repo",
    ("onboard_detect.py", "ended"): "runs the repo's own test or lint command once in the project folder, as the person would; it is not git and touches no specs repo",
    ("safety_cases.py", "run"): "runs a check script or git in a temporary fixture repo the runner built under a deadline; no specs repo",
    ("lean_check_stop.py", "command_of"): "ps reads one process's command line by its number; no repository",
    ("lean_check_stop.py", "parents"): "ps lists every process with its parent; no repository",
    ("lean_check_stop.py", "end"): "Windows taskkill ends the run's own check and its children by number",
    ("lean_check.py", "spawn"): "starts this plugin's own lean_check.py with this Python, argv only; it runs no git itself",
    ("lean_tests.py", "process"): "runs the settings file's test or lint command in a clean copy of the project under a "
                                  "time limit, and on Windows taskkill to end its tree; no specs repo",
}


def scanned_files():
    """Return every Python script of the plugin (at any depth) and of tools/."""
    return routing_scan.files(ROOT, SCRIPTS, TOOLS)


def loose():
    """Return ['file:line in function (what)'] for every start that is neither routed nor listed."""
    found = []
    for path in scanned_files():
        base = os.path.basename(path)
        for function, line, routed, what in routing_scan.starts(path):
            if not routed and (base, function) not in ALLOWED:
                found.append(f"{os.path.relpath(path, ROOT)}:{line} in {function} ({what})")
    return found


PLANTED = {
    "constant argv": "import subprocess\n\n\ndef f():\n    subprocess.run(['echo', 'x'])\n",
    "shutil.which": "import shutil, subprocess\n\n\ndef f():\n    subprocess.run([shutil.which('git'), 'log'])\n",
    "os.execvp": "import os\n\n\ndef f():\n    os.execvp('git', ['git', 'log'])\n",
    "starred list": "import subprocess\n\n\ndef f(base):\n    subprocess.check_output([*base, 'log'])\n",
    "asyncio": "import asyncio\n\n\nasync def f():\n    await asyncio.create_subprocess_exec('git', 'log')\n",
    "asyncio shell": "import asyncio\n\n\nasync def f():\n    await asyncio.create_subprocess_shell('git log')\n",
    "pty": "import pty\n\n\ndef f():\n    pty.spawn(['git', 'log'])\n",
    "aliased module": "import subprocess as sp\n\n\ndef f():\n    sp.Popen(['git', 'log'])\n",
    "aliased function": "from subprocess import run as go\n\n\ndef f():\n    go(['git', 'log'])\n",
    "name bound to run": "import subprocess\nRUNNER = subprocess.run\n\n\ndef f():\n    RUNNER(['git', 'log'])\n",
    "os.system": "import os\n\n\ndef f():\n    os.system('git log')\n",
    "os.popen": "import os\n\n\ndef f():\n    os.popen('git log')\n",
    "os.spawnv": "import os\n\n\ndef f():\n    os.spawnv(os.P_WAIT, '/usr/bin/git', ['git'])\n",
    "os.posix_spawn": "import os\n\n\ndef f():\n    os.posix_spawn('/usr/bin/git', ['git'], {})\n",
    "aliased os": "import os as _o\n\n\ndef f():\n    _o.execv('/usr/bin/git', ['git'])\n",
    "from os import": "from os import execvp as go\n\n\ndef f():\n    go('git', ['git'])\n",
    "dynamic import": "def f():\n    mod = __import__('subprocess')\n    mod.run(['git'])\n",
    "getattr": "import subprocess\n\n\ndef f():\n    getattr(subprocess, 'run')(['git'])\n",
    "star import": "from subprocess import *\n\n\ndef f():\n    run(['git'])\n",
    "status": "import subprocess\n\n\ndef status(repo):\n    return subprocess.run(['git', '-C', repo, 'status'])\n",
    "reassigned argv": "import subprocess\n\n\ndef clone(repo, argv):\n    argv = ['git', 'log']\n"
                       "    return subprocess.Popen(argv)\n",
    "event loop": "def f(loop):\n    loop.subprocess_exec(None, 'git')\n",
}
ROUTED = ("import subprocess\nimport loop_paths\n\n\ndef f(repo):\n"
          "    argv, env = loop_paths.harden(['git', '-C', repo, 'status'])\n    subprocess.run(argv, env=env)\n")


class EveryStartIsRouted(unittest.TestCase):
    """No script starts a process outside loop_paths.run_in/harden unless the list above says why it is safe."""

    def test_every_process_start_is_routed_or_listed(self):
        self.assertEqual(loose(), [], "a process is started outside loop_paths.run_in/harden; route it or list it "
                                      "with a reason")

    def test_every_listed_entry_still_starts_a_process(self):
        present = {(os.path.basename(path), function) for path in scanned_files()
                   for function, _, routed, _ in routing_scan.starts(path) if not routed}
        self.assertEqual(sorted(set(ALLOWED) - present), [], "a listed entry no longer starts a process: remove it")

    def test_every_listed_entry_has_a_reason(self):
        self.assertEqual([key for key, reason in ALLOWED.items() if len(reason) < 20], [])

    def test_the_scan_sees_every_planted_start(self):
        for name, source in PLANTED.items():
            with self.subTest(planted=name):
                seen = routing_scan.starts(source=source)
                self.assertTrue(seen, f"the scan missed: {name}")
                self.assertFalse(all(routed for _, _, routed, _ in seen), f"{name} counted as routed")

    def test_a_start_with_an_argv_from_harden_is_routed(self):
        self.assertEqual([routed for _, _, routed, _ in routing_scan.starts(source=ROUTED)], [True])

    def test_the_scan_sees_the_starts_in_this_repository_it_was_built_for(self):
        known = {(os.path.basename(path), function) for path in scanned_files()
                 for function, _, _, _ in routing_scan.starts(path)}
        for key in (("loop_paths.py", "run_git_in"), ("project_run.py", "run_command_text"), ("loop_git.py", "git"),
                    ("gitchange.py", "ask"), ("blobs.py", "start"), ("gate_base.py", "run_in_time")):
            self.assertIn(key, known)

    def test_the_guard_scan_git_is_routed_not_listed(self):
        for key in (("gitchange.py", "run_git"), ("gitchange.py", "ask"), ("blobs.py", "start")):
            self.assertNotIn(key, ALLOWED, "guard_scan's git can be pointed at a specs repo: it must be hardened")

    @staticmethod
    def asks_for_a_snapshot(call):
        """A harden call that passes `snapshot=` a literal True or a non-empty string: anything computed (bool(0), a
        name) cannot be shown to ask for one."""
        values = [keyword.value for keyword in call.keywords if keyword.arg == "snapshot"]
        return bool(values) and all(isinstance(value, ast.Constant) and bool(value.value) for value in values)

    def test_a_harden_call_with_snapshot_false_does_not_count(self):
        tree = ast.parse("harden(argv, None, env, snapshot=False)\nharden(argv, None, env, snapshot=True)\n"
                         "harden(argv, None, env, snapshot='lenient')\nharden(argv, None, env)\n"
                         "harden(argv, None, env, snapshot=bool(0))\nharden(argv, None, env, snapshot=flag)")
        calls = [node.value for node in tree.body]
        self.assertEqual([self.asks_for_a_snapshot(call) for call in calls], [False, True, True, False, False, False])

    def test_every_direct_git_call_site_asks_harden_for_a_snapshot(self):
        """P5c round 5: git reads a repository's own config at every command unless it runs on loop_paths' snapshot, so a
        call site that hardens an argv without `snapshot=` is raceable by a concurrent writer: it fails here."""
        sites = (("loop_git.py", "git"), ("preflight_base.py", "run"), ("gate_base.py", "run_in_time"),
                 (os.path.join("guard_checks", "gitchange.py"), "run_git"), (os.path.join("guard_checks", "blobs.py"), "start"),
                 ("loop_paths.py", "run_git_in"))
        for name, function in sites:
            with self.subTest(site=f"{name}:{function}"):
                with open(os.path.join(SCRIPTS, name), encoding="utf-8") as handle:
                    tree = ast.parse(handle.read())
                node = next(item for item in ast.walk(tree) if isinstance(item, ast.FunctionDef) and item.name == function)
                calls = [call for call in ast.walk(node) if isinstance(call, ast.Call)
                         and getattr(call.func, "attr", getattr(call.func, "id", "")) == "harden"]
                self.assertTrue(calls and all(self.asks_for_a_snapshot(call) for call in calls))

    def test_the_gates_bounded_runner_hardens_every_argv_before_it_starts_a_process(self):
        with open(os.path.join(SCRIPTS, "gate_base.py"), encoding="utf-8") as handle:
            tree = ast.parse(handle.read())
        function = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "run_in_time")
        harden = [node.lineno for node in ast.walk(function) if isinstance(node, ast.Call)
                  and getattr(node.func, "attr", "") == "harden"]
        start = [node.lineno for node in ast.walk(function) if isinstance(node, ast.Call)
                 and getattr(node.func, "id", "") == "RUN_PROCESS"]
        self.assertTrue(harden and start and min(harden) < min(start))


if __name__ == "__main__":
    unittest.main()
