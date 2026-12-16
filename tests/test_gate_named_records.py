"""Tests that the hook refuses each way the re-review of C4a switched the project branch rule off: a new link by
loop_paths.py set, a brace word, a bare cd to the home folder, git run in the loop's home, and a record named in a
word the gate does not follow (a loop, a function, `set --`, `while read`). Each command is first sent through
loop_gate.py hook in a loop-branch, an item and a lead session, and then run for real, to show what it removes."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from unittest import mock

import helpers
from helpers import BASH, SCRIPTS, run_script, write
from test_gate_project_active import NEXT, Started

sys.path.insert(0, SCRIPTS)
import gate_records  # noqa: E402
import gate_unread  # noqa: E402
import loop_gate  # noqa: E402

NAMED = "protected record:"


def bashed(path):
    """Return a path as a bash command line must spell it: forward slashes. Bash reads an unquoted backslash as an
    escape, so `C:\\Users\\x` reaches a program (and the gate, which reads the line as bash does) as `C:Usersx`."""
    return path.replace("\\", "/")


PATHS = bashed(os.path.join(SCRIPTS, "loop_paths.py"))


class Round3(Started):
    """A project with its record, a stop file, a session marker and the hook's counts (as HomeFiles in
    test_gate_project_active builds them), with the hook asked in each kind of session and the command then run by
    bash.

    bash_paths: a class whose commands carry the fixture's paths sets it, and gets them spelled with forward slashes,
    as a bash line must (an unquoted C:\\Users\\x is C:Usersx to bash and to the gate)."""

    bash_paths = False

    def setUp(self):
        super().setUp()
        self.start()
        self.run_dir = os.path.dirname(self.record)
        self.sessions = self.record[:-11] + "-sessions"
        self.stop = self.record[:-11] + ".stop"
        write(self.sessions, "W001.session.json", "{}\n")
        write(self.run_dir, os.path.basename(self.stop), "\n")
        for name in ("dry-run-sandboxes.json", "hook-seen.json"):
            write(self.home, name, "{}\n")
        self.other = tempfile.TemporaryDirectory()
        self.addCleanup(self.other.cleanup)
        write(self.other.name, "notes.json", "{}\n")
        self.approval, self.status = (os.path.join(self.inner, name) for name in ("approval.json", "status.json"))
        if self.bash_paths:
            for name in ("home", "record", "run_dir", "sessions", "stop", "approval", "status", "inner", "specs",
                         "folder", "repo", "origin"):  # every path a command names, in the form a bash line spells it
                setattr(self, name, bashed(getattr(self, name)))
            self.other.name = bashed(self.other.name)

    def environment(self, env=None):
        """Return the whole environment of a hook call or a real run: the fixture's, or the one given, and neither
        loop variable from the machine the tests run on."""
        base = {name: value for name, value in os.environ.items() if not name.startswith("ENGINEERING_LOOP_")}
        return {**base, **(self.env if env is None else env)}

    def answer(self, command, env=None, cwd=None):
        """Send one Bash call to loop_gate.py hook; return its refusal text, or "" when the hook is silent."""
        payload = {"session_id": "s", "cwd": cwd or self.repo, "hook_event_name": "PreToolUse", "tool_name": "Bash",
                   "tool_input": {"command": command}}
        done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "loop_gate.py"), "hook"], capture_output=True,
                              text=True, input=json.dumps(payload), env=self.environment(env), check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)["hookSpecificOutput"]["permissionDecisionReason"] if done.stdout.strip() else ""

    def denied(self, command, mark="", env=None):
        """Check that the hook refuses a command on the loop branch, in an item session and in a lead session."""
        env = self.env if env is None else env
        sessions = (("loop branch", env), ("item session", {**env, gate_unread.ITEM_SESSION: "1"}), ("lead", env))
        for kind, given in sessions:
            if kind == "lead":
                self.git("checkout", "-q", "main")
            found = self.answer(command, given)
            self.assertIn("refused", found, (kind, command))
            self.assertIn(mark, found, (kind, command))

    def silent(self, command, env=None, cwd=None):
        self.assertEqual(self.answer(command, env, cwd), "", command)

    def real(self, command, env=None, cwd=None):
        """Run the command as the Bash tool would have, had the hook passed it."""
        done = subprocess.run([BASH, "-c", command], cwd=cwd or self.repo, capture_output=True, text=True,
                              env=self.environment(env), check=False)
        self.assertEqual(done.returncode, 0, (command, done.stderr))

    def rule_is_off(self, env=None):
        """Check that the project branch rule no longer answers: what the real command would have bought."""
        loop_gate.known.cache_clear()
        with mock.patch.dict(os.environ, self.environment(env), clear=True):
            for command in NEXT:
                found = [item for item in loop_gate.Judge().run(command, self.repo) if "project_step.py run" in item]
                self.assertEqual(found, [], command)


class Link(Round3):
    """1. loop_paths.py set, while the repo has a project."""

    bash_paths = True

    def test_the_same_specs_repo_under_another_name(self):
        command = f"python3 {PATHS} set --specs {self.specs} --name other"
        self.denied(command, "loop_paths.py set")
        self.denied(f"{PATHS} set --name=other --specs={self.specs} --repo .", "loop_paths.py set")
        self.real(command)
        self.rule_is_off()

    def test_another_specs_repo_where_the_session_names_none(self):
        env = {"ENGINEERING_LOOP_HOME": self.home}
        command = f"python3 {PATHS} set --specs {self.other.name}/specs2 --init"
        self.denied(command, "loop_paths.py set", env)
        self.denied(f"cd {self.other.name} && python3 {PATHS} set --specs specs2 --init --repo {self.repo}",
                    "loop_paths.py set", env)
        self.real(command, env)
        self.rule_is_off(env)

    def test_a_repo_with_no_project_is_linked_and_the_link_is_read(self):
        fresh = os.path.join(self.other.name, "fresh")
        os.mkdir(fresh)
        self.git("init", "-q", repo=fresh)
        for command in (f"python3 {PATHS} set --specs {self.other.name}/specs3 --init", f"python3 {PATHS} show"):
            self.silent(command, cwd=fresh)
        for command in (f"python3 {PATHS} show", f"python3 {PATHS} identity", f"python3 {PATHS} --help",
                        "python3 other.py set --specs /x"):
            self.silent(command)
        helpers.rmtree(self.inner)
        os.unlink(self.record)
        self.silent(f"python3 {PATHS} set --specs {self.specs} --name other")


class Braces(Round3):
    """2. A brace word, expanded as bash expands it before the paths are judged."""

    bash_paths = True

    def test_the_record_by_a_brace_word(self):
        command = f"rm {self.record[:-1]}{{n,}}"
        self.denied(command)
        self.real(command.replace("rm ", "rm -f "))
        self.assertFalse(os.path.lexists(self.record))

    def test_the_folders_of_the_records_by_a_brace_word(self):
        above, name = os.path.split(self.home.rstrip(os.sep))
        commands = (f"rm -rf {self.home}/project-ru{{n,}}", f"rm -rf {above}/{{{name},zz}}",
                    f"mv {self.home}/project-ru{{n,x}}", f"unlink {self.home}/hook-see{{n,}}.json")
        for command in commands:
            self.denied(command)
        self.real(commands[0])
        self.assertFalse(os.path.lexists(self.run_dir))

    def test_the_ref_files_by_a_brace_word(self):
        for command in ("rm -rf .git/ref{s,}", "rm .git/refs/heads/project/alph{a,}", "rm -rf .git/{refs,x}"):
            self.denied(command, "where git keeps its refs")
        self.real("rm -f .git/refs/heads/project/alph{a,}")
        self.assertFalse(os.path.lexists(os.path.join(self.repo, ".git", "refs", "heads", "project", "alpha")))

    def test_a_brace_word_that_names_none_of_them_passes(self):
        for command in (f"rm -rf {self.other.name}/{{notes.json,zz}}", "rm -f x{1,2}.tmp", "rm -f build/{a,b}.o",
                        f"ls {self.home}/project-ru{{n,}}"):
            self.silent(command)


class BareCd(Round3):
    """3. The default loop home, a folder in the person's home folder, reached by a bare cd."""

    def setUp(self):
        super().setUp()
        mine = tempfile.TemporaryDirectory()
        self.addCleanup(mine.cleanup)
        self.mine = os.path.realpath(mine.name)
        self.default = os.path.join(self.mine, ".engineering-loop")
        shutil.copytree(self.home, self.default)
        self.homed = {"HOME": self.mine, "ENGINEERING_LOOP_SPECS": self.specs}
        write(self.mine, ".gitconfig", "[user]\n\tname = T\n\temail = t@example.com\n")

    def test_a_bare_cd_then_a_removal_of_the_folder(self):
        commands = ("cd && rm -rf .engineering-loop", "cd; rm -rf .engineering-loop", "cd ~ && rm -rf .engineering-loop",
                    "cd $HOME && rm -rf .engineering-loop", "cd && rm -rf .engineering-loop/project-run",
                    "cd && mv .engineering-loop elsewhere", "cd && cd .engineering-loop && rm -rf project-run")
        for command in commands:
            self.denied(command, "driver record", self.homed)
        self.real(commands[0], self.homed)
        self.assertFalse(os.path.lexists(self.default))

    def test_a_bare_cd_then_another_folder_or_a_read_passes(self):
        os.mkdir(os.path.join(self.mine, "scratch"))
        for command in ("cd && rm -rf scratch", "cd && ls .engineering-loop", "cd && ls -la", "cd; pwd",
                        "cd && cat .engineering-loop/repos.json"):
            self.silent(command, self.homed)


class GitInHome(Round3):
    """4. A git command run in the loop's home, or on a path in it."""

    bash_paths = True

    def test_git_init_then_clean_in_the_home(self):
        home = self.home
        commands = (f"git init -q {home} && git -C {home} clean -fdxq", f"git -C {home} clean -fdxq",
                    f"cd {home} && git init -q . && git clean -fdxq", f"git init -q {home}",
                    f"git --git-dir={home}/.git --work-tree={home} clean -fdx", f"git init {home}/project-run",
                    f"git -C {home}/project-run status", f"git clone {self.origin} {home}/project-run/x")
        for command in commands:
            self.denied(command, "in the loop's home")
        self.real(commands[0])
        self.assertFalse(os.path.lexists(self.record))
        self.assertFalse(os.path.lexists(os.path.join(home, "hook-seen.json")))

    def test_git_elsewhere_passes(self):
        for command in (f"git init -q {self.other.name}/new", f"git -C {self.repo} status", "git clean -n",
                        f"git -C {self.other.name} init -q", "git status", "git log -1 --format=%H"):
            self.silent(command)
            self.assertFalse([item for item in self.refusals(command) if "in the loop's home" in item], command)


class Unread(Round3):
    """5. A record named in a word the gate does not follow, in a command that holds a remover or a writer."""

    bash_paths = True

    def test_a_for_loop_over_the_files_that_say_a_repo_has_a_project(self):
        command = f"for f in {self.approval} {self.status} {self.record}; do rm $f; done"
        self.denied(command, NAMED)
        self.real(command)
        self.rule_is_off()

    def test_a_function_and_the_positional_parameters(self):
        function = f'f(){{ rm "$@"; }}; f {self.record}'
        positional = f'set -- {self.approval}; rm "$1"'
        for command in (function, positional, f'f(){{ unlink "$1"; }}; f {self.stop}',
                        f"for f in {self.sessions}/W001.session.json; do mv $f /dev/null; done",
                        f"for f in {self.home}/hook-seen.json; do shred -u $f; done",
                        f"for d in {self.run_dir}; do rm -rf $d; done", f"for d in {self.home}; do rm -rf $d; done",
                        f"for f in {self.record[:-1]}{{n,}}; do rm -f $f; done",
                        f'for f in {self.status}; do echo x > "$f"; done', f"f={self.status}; cp x.json $f",
                        f"for f in {self.inner}/approval.json; do truncate -s 0 $f; done"):
            self.denied(command, NAMED)
        self.real(function)
        self.assertFalse(os.path.lexists(self.record))
        self.real(positional)
        self.assertFalse(os.path.lexists(self.approval))

    def test_while_read_over_a_listing(self):
        command = f'ls {self.run_dir}/*.state.json | while read f; do rm "$f"; done'
        self.denied(command, NAMED)
        self.denied(f'ls {self.run_dir}/* | while read f; do rm "$f"; done', NAMED)
        self.denied(f'ls {self.home}/hook-seen.json | while read f; do : > "$f"; done', NAMED)
        self.real(command)
        self.assertFalse(os.path.lexists(self.record))

    def test_a_ref_file_written_in_a_loop(self):
        self.git("commit", "-q", "--allow-empty", "-m", "ahead")
        command = "for f in .git/refs/heads/project/alpha; do git rev-parse HEAD > $f; done"
        self.denied(command, NAMED)
        self.denied("for f in .git/packed-refs; do rm $f; done", NAMED)
        self.denied("for d in .git/refs; do rm -rf $d; done", NAMED)
        self.git("checkout", "-q", "loop/001-export")
        before = self.git("rev-parse", "project/alpha")
        self.real(command)
        self.assertNotEqual(self.git("rev-parse", "project/alpha"), before)
        self.assertEqual(self.git("rev-parse", "project/alpha"), self.git("rev-parse", "HEAD"))

    def test_a_command_that_only_reads_them_passes(self):
        for command in (f"cat {self.record}", f"ls -la {self.run_dir}", f"stat {self.approval} {self.status}",
                        "git log -1 project/alpha", f"grep -c x {self.status}", f"cat {self.home}/hook-seen.json",
                        f"for f in {self.approval} {self.status}; do cat $f; done", f"ls {self.run_dir}/*.state.json",
                        f"wc -c {self.stop}",
                        f"python3 {PATHS} show", f"cat {self.record} | python3 -m json.tool",
                        "cat .git/refs/heads/project/alpha", "ls .git/refs/heads", "cat .git/packed-refs .git/HEAD",
                        f"head -c 100 {self.sessions}/W001.session.json", f"cat {self.status} > summary.txt"):
            self.silent(command)

    def test_a_remover_beside_other_files_passes(self):
        for command in (f"for f in {self.other.name}/notes.json; do rm $f; done", "ls .git; rm -f tmp.txt",
                        f'ls {self.other.name}/*.json | while read f; do rm "$f"; done', "git status; rm -f build.log",
                        'f(){ rm "$@"; }; f a.tmp b.tmp', f"cp {self.other.name}/notes.json status-copy.json",
                        "for f in *.md; do cp $f /dev/null; done", 'out=o.txt; echo x > "$out"', "npm install"):
            self.silent(command)

    def test_a_copy_out_is_still_read_as_a_copy(self):
        command = f"cp {self.status} {self.other.name}/copy.json"
        self.assertEqual([item for item in self.refusals(command) if NAMED in item], [])
        self.assertTrue([item for item in self.refusals(f"{command}; for f in {self.status}; do rm $f; done")
                         if NAMED in item])

    def test_the_words_of_a_command_line(self):
        words, built = gate_records.pieces('for f in "a b" c\\ d \'e;f\'; do rm $f; done > "$out" 2>&1 | tail')
        self.assertEqual(words[:6], ["for", "f", "in", "a b", "c d", "e;f"])
        self.assertTrue(built)
        self.assertFalse(gate_records.pieces("echo x > out.txt 2>&1")[1])
        self.assertEqual(gate_records.spread(["of=a{1,2}", "$x/status.json"]), ["of=a1", "a1", "of=a2", "a2"])
        self.assertEqual(gate_records.left(["a", "b", "a"], ["a"]), ["b", "a"])
        self.assertIsNone(gate_records.changes(["cat", "x", "while", "true"], False))
        self.assertIn("while read", gate_records.changes(["ls", "while", "read", "f"], False))


if __name__ == "__main__":
    import unittest
    unittest.main()
