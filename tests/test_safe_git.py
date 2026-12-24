"""The plugin's own entry points start no program that a project brought with it: a git or gh lying in the project, a
program named by the project's own git settings or hooks, a fetch git makes by itself in a partial clone. Each case
builds throwaway folders with a marker that only writes one file beside them, runs one entry point the way the plugin
is started, and lists the markers that appeared."""
import http.server
import json
import os
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest

from helpers import SCRIPTS, write

REAL_GIT = shutil.which("git")
SYSTEM_PATH = os.pathsep.join(dict.fromkeys(
    [os.path.dirname(sys.executable), os.path.dirname(REAL_GIT or "/usr/bin/git"), "/usr/local/bin", "/usr/bin", "/bin"]))
IDENTITY = {"GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.invalid", "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.invalid"}
MODELS = ("--model-explore", "sonnet", "--model-write", "sonnet", "--model-review", "sonnet", "--model-lead", "sonnet")
HOOKS = ("post-index-change", "reference-transaction", "post-checkout", "pre-push", "pre-auto-gc")
# Windows starts a bare name from the current folder before PATH, and its shutil.which looks there first too.
WINDOWS_LOOKUP = """import os, shutil, subprocess
_popen, _which = subprocess.Popen.__init__, shutil.which


def _here(name):
    if isinstance(name, str) and os.path.basename(name) == name and os.path.isfile(name):
        return os.path.join(os.getcwd(), name)
    return None


def _start(self, args, *rest, **options):
    found = None if isinstance(args, str) or options.get("shell") else _here(args[0])
    _popen(self, [found, *args[1:]] if found else args, *rest, **options)


subprocess.Popen.__init__ = _start
shutil.which = lambda name, *rest, **options: _here(name) or _which(name, *rest, **options)
"""


class World:
    """A project, a person's home and a loop home of their own, with a gh that only fails first on PATH."""

    def __init__(self, case, on_loop_branch=False):
        folder = tempfile.TemporaryDirectory()
        case.addCleanup(folder.cleanup)
        self.root = os.path.realpath(folder.name)
        self.repo = os.path.join(self.root, "project")
        self.marks = os.path.join(self.root, "marks")
        os.makedirs(self.repo)
        os.makedirs(self.marks)
        stand_in = self.program("bin/gh", "exit 1")
        self.env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
        self.env.update({"PATH": os.path.dirname(stand_in) + os.pathsep + SYSTEM_PATH,
                         "HOME": os.path.join(self.root, "home"), "GIT_CONFIG_NOSYSTEM": "1",
                         "XDG_CONFIG_HOME": os.path.join(self.root, "home", ".config"),
                         "ENGINEERING_LOOP_HOME": os.path.join(self.root, "loop"), "NO_PROXY": "127.0.0.1",
                         "ENGINEERING_LOOP_MARKETPLACE_URL": "file:///nonexistent", **IDENTITY})
        self.env.pop("ENGINEERING_LOOP_SPECS", None)
        os.makedirs(self.env["HOME"])
        self.git("init", "-q", "-b", "main")
        write(self.repo, "README.md", "start\n")
        write(self.repo, "a.txt", "start\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "start")
        if on_loop_branch:
            self.git("checkout", "-q", "-b", "loop/001-export")
            specs = os.path.join(self.root, "specs")
            os.makedirs(specs)
            self.git("init", "-q", "-b", "main", repo=specs)
            write(specs, "README.md", "specs\n")
            self.git("add", "-A", repo=specs)
            self.git("commit", "-q", "-m", "start", repo=specs)
            done = self.script("loop_paths.py", "set", "--specs", specs, "--name", "project", "--repo", self.repo)
            case.assertEqual(done.returncode, 0, done.stderr)

    def git(self, *args, repo=None, stdin=None):
        """Run git for the fixture, before anything is planted; return its output."""
        done = subprocess.run([REAL_GIT, "-C", repo or self.repo, *args], env=self.env, check=True, input=stdin,
                              capture_output=True, text=True)
        return done.stdout.strip()

    def program(self, name, then="exit 0"):
        """Write a harmless program under the root that leaves a mark named after it; return its path."""
        path = os.path.join(self.root, *name.split("/"))
        mark = os.path.join(self.marks, os.path.basename(name))
        write(os.path.dirname(path), os.path.basename(path), f"#!/bin/sh\n: > '{mark}'\n{then}\n")
        os.chmod(path, 0o700)
        return path

    def ran(self):
        """Return the marks that appeared, without the stand-in gh's own."""
        return sorted(name for name in os.listdir(self.marks) if name != "gh")

    def run(self, argv, stdin="", env=None):
        """Run a command in the project, as a hook or a stage command is run."""
        return subprocess.run(argv, cwd=self.repo, env={**self.env, **(env or {})}, input=stdin, text=True,
                              capture_output=True, timeout=120, check=False)

    def script(self, name, *args, stdin="", env=None):
        """Run a plugin script."""
        return self.run([sys.executable, os.path.join(SCRIPTS, name), *args], stdin, env)

    def hook(self, tool, tool_input, env=None):
        """Run the gate as the PreToolUse hook does."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": self.repo, "session_id": "s",
                   "tool_input": tool_input}
        return self.script("loop_gate.py", "hook", stdin=json.dumps(payload), env=env)

    def config(self, text):
        """Add lines to the project's own git config, as a prepared .git folder holds them."""
        with open(os.path.join(self.repo, ".git", "config"), "a", encoding="utf-8") as handle:
            handle.write(text)

    def poison(self):
        """Name a marker for each program setting the plugin's git commands could reach, and hooks."""
        mark = {name: self.program(f"set/{name}") for name in ("fsmonitor", "textconv", "external", "clean", "process")}
        self.config(f"[core]\n\tfsmonitor = {mark['fsmonitor']}\n[diff]\n\texternal = {mark['external']}\n"
                    f'[diff "x"]\n\ttextconv = {mark["textconv"]}\n[filter "x"]\n\tclean = {mark["clean"]}\n'
                    f'[filter "y"]\n\tprocess = {mark["process"]}\n')
        for name in HOOKS:
            self.program(f"project/.git/hooks/{name}")
        write(self.repo, ".gitattributes", "*.md filter=x diff=x\n*.txt filter=y\n")
        os.utime(os.path.join(self.repo, "README.md"), (1, 1))
        write(self.repo, "a.txt", "changed\n")

    def partial(self):
        """Turn the project into a partial clone whose trees and blobs are gone; a fetch would start the marker."""
        fetch = self.program("set/fetch")
        for line in self.git("rev-list", "--objects", "--all").splitlines():
            sha = line.split()[0]
            if self.git("cat-file", "-t", sha) != "commit":
                os.remove(os.path.join(self.repo, ".git", "objects", sha[:2], sha[2:]))
        self.config("[core]\n\trepositoryformatversion = 1\n[extensions]\n\tpartialClone = origin\n"
                    f'[remote "origin"]\n\tpromisor = true\n\turl = {self.root}/nowhere\n\tuploadpack = {fetch}\n')


def read(world, **env):
    return world.hook("Bash", {"command": "cat README.md"}, **env)


def edit(world, **env):
    path = os.path.join(world.repo, "a.txt")
    return world.hook("Edit", {"file_path": path, "old_string": "start", "new_string": "next"}, **env)


def status(world, **env):
    return world.hook("Bash", {"command": "git status"}, **env)


def commit(world, **env):
    return world.hook("Bash", {"command": "git commit -am x"}, **env)


def pr_merge(world, **env):
    return world.hook("Bash", {"command": "gh pr merge 1"}, **env)


def agent(world, **env):
    return world.hook("Agent", {"prompt": "x"}, **env)


def quick_open(world, **env):
    return world.script("quick_step.py", "open", "export-csv", "--model-write", "sonnet", "--model-review", "sonnet",
                        **env)


def lean_next(world, **env):
    return world.script("lean_step.py", "next", "export-csv", "--model-write", "sonnet", "--model-review", "sonnet",
                        **env)


def lean_status(world, **env):
    return world.script("lean_step.py", "status", **env)


def lean_drop(world, **env):
    return world.script("lean_step.py", "drop", "export-csv", **env)


def setup_status(world, **env):
    return world.script("onboard.py", "status", **env)


def doctor(world, **env):
    return world.script("onboard.py", "doctor", **env)


def setup_run(world, **env):
    return world.script("onboard.py", "run", "--remote", "local", "--git-hooks", "no", *MODELS, **env)


def paths_show(world, **env):
    return world.script("loop_paths.py", "show", **env)


def view_status(world, **env):
    return world.script("loop_git.py", "status", world.repo, **env)


def view_diff(world, **env):
    return world.script("loop_git.py", "diff", world.repo, "HEAD", "HEAD", **env)


ENTRIES = (read, edit, status, commit, pr_merge, agent, quick_open, lean_next, lean_status, lean_drop, setup_status,
           doctor, paths_show, view_status, view_diff)


@unittest.skipIf(os.name == "nt", "the stand-in programs are sh scripts; the Windows lookup has its own stand-in here")
class Case(unittest.TestCase):
    """Run every entry point on both kinds of project and list what ran."""

    def sweep(self, prepare, entries=ENTRIES):
        found = {}
        for loop in (False, True):
            for entry in entries:
                world = World(self, loop)
                env = prepare(world)
                entry(world, **({"env": env} if env else {}))
                if world.ran():
                    found[f"{entry.__name__}, {'loop branch' if loop else 'plain'}"] = world.ran()
        return found


class InProject(Case):
    """A git or gh lying in the project is never the one started."""

    def lying(self, world):
        for name, then in (("git", f'exec {REAL_GIT} "$@"'), ("gh", "exit 1")):
            write(world.repo, name, f"#!/bin/sh\n: > '{world.marks}/planted-{name}'\n{then}\n")
            os.chmod(os.path.join(world.repo, name), 0o700)

    def test_a_dot_entry_on_path(self):
        def prepare(world):
            self.lying(world)
            return {"PATH": "." + os.pathsep + SYSTEM_PATH}
        self.assertEqual(self.sweep(prepare), {})

    def test_an_empty_entry_on_path(self):
        def prepare(world):
            self.lying(world)
            return {"PATH": os.pathsep + SYSTEM_PATH}
        self.assertEqual(self.sweep(prepare), {})

    def test_the_windows_lookup_of_the_current_folder(self):
        def prepare(world):
            self.lying(world)
            write(world.root, "standin/sitecustomize.py", WINDOWS_LOOKUP)
            return {"PYTHONPATH": os.path.join(world.root, "standin"), "PATH": SYSTEM_PATH}
        self.assertEqual(self.sweep(prepare), {})

    def test_setup_run(self):
        world = World(self)
        self.lying(world)
        setup_run(world, env={"PATH": "." + os.pathsep + SYSTEM_PATH})
        self.assertEqual(world.ran(), [])


class Settings(Case):
    """A program the project's own git settings or hooks name is not started by what the plugin reads."""

    def test_every_entry_point(self):
        self.assertEqual(self.sweep(World.poison), {})

    def test_setup_run(self):
        world = World(self)
        world.poison()
        done = setup_run(world)
        self.assertEqual((done.returncode, world.ran()), (0, []), done.stdout + done.stderr)

    def set_up(self):
        world = World(self)
        done = setup_run(world)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        for name in os.listdir(world.marks):
            os.remove(os.path.join(world.marks, name))
        return world

    def test_after_the_yes_the_projects_own_git_stays_as_it_is(self):
        world = self.set_up()
        ssh = world.program("set/sshCommand", "exit 1")
        world.config(f'[core]\n\tsshCommand = {ssh}\n[remote "origin"]\n\turl = ssh://example.invalid/x.git\n')
        quick_open(world)
        self.assertEqual(world.ran(), ["sshCommand"])

    def test_after_the_yes_an_ordinary_lfs_style_filter_is_the_persons(self):
        world = self.set_up()
        clean, smudge = world.program("set/lfs-clean", "exec cat"), world.program("set/lfs-smudge", "exec cat")
        world.config(f'[filter "lfs"]\n\tclean = {clean}\n\tsmudge = {smudge}\n\trequired = true\n')
        write(world.repo, ".gitattributes", "*.bin filter=lfs -text\n")
        write(world.repo, "data.bin", "payload\n")
        world.git("add", "-A")
        world.git("commit", "-q", "-m", "data")
        for name in os.listdir(world.marks):
            os.remove(os.path.join(world.marks, name))
        os.utime(os.path.join(world.repo, "data.bin"), (1, 1))
        for entry, said in ((lean_next, "NEXT:"), (lean_status, "Run export-csv"), (lean_drop, "is dropped")):
            done = entry(world)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertIn(said, done.stdout)
        self.assertIn("lfs-clean", world.ran())

    def test_a_conflict_is_still_said_before_the_yes(self):
        world = World(self)
        world.git("checkout", "-q", "-b", "other")
        write(world.repo, "a.txt", "theirs\n")
        world.git("commit", "-q", "-am", "theirs")
        world.git("checkout", "-q", "main")
        write(world.repo, "a.txt", "ours\n")
        world.git("commit", "-q", "-am", "ours")
        with self.assertRaises(subprocess.CalledProcessError):
            world.git("merge", "other")
        done = lean_next(world)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("with 1 file in conflict: a.txt", done.stdout)

    def test_a_signature_program_on_a_commit_the_gate_reads(self):
        found = {}
        for entry in (commit, pr_merge):
            world = World(self, True)
            tree, head = world.git("rev-parse", "HEAD^{tree}"), world.git("rev-parse", "HEAD")
            signed = (f"tree {tree}\nparent {head}\nauthor T <t@e> 1 +0000\ncommitter T <t@e> 1 +0000\n"
                      "gpgsig -----BEGIN PGP SIGNATURE-----\n \n iQ\n -----END PGP SIGNATURE-----\n\nsigned\n")
            world.git("update-ref", "HEAD", world.git("hash-object", "-t", "commit", "-w", "--stdin", stdin=signed))
            world.config(f"[gpg]\n\tprogram = {world.program('set/gpg', 'exit 1')}\n[log]\n\tshowSignature = true\n")
            done = entry(world)
            if world.ran():
                found[entry.__name__] = world.ran()
            self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(found, {})


class Ask(http.server.BaseHTTPRequestHandler):
    """An https server that asks for a login, so git looks for a credential."""

    def do_GET(self):
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="x"')
        self.end_headers()

    def log_message(self, *args):
        pass


@unittest.skipIf(os.name == "nt" or not shutil.which("openssl"), "needs sh stand-ins and openssl for a certificate")
class DoctorOverHttps(unittest.TestCase):
    """The doctor's read of the project's remote starts no credential program the project names."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        crt, key = os.path.join(folder.name, "c.pem"), os.path.join(folder.name, "k.pem")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj",
                        "/CN=localhost", "-keyout", key, "-out", crt], check=True, capture_output=True)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(crt, key)
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Ask)
        cls.server.socket = context.wrap_socket(cls.server.socket, server_side=True)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)

    def asked(self, section):
        world = World(self)
        program = world.program("set/login", "exit 1")
        world.config(f'[remote "origin"]\n\turl = https://127.0.0.1:{self.server.server_port}/x.git\n'
                     "[http]\n\tsslVerify = false\n" + section.format(program))
        doctor(world)
        return world.ran()

    def test_a_credential_helper(self):
        self.assertEqual(self.asked("[credential]\n\thelper = !{}\n"), [])

    def test_an_askpass_program(self):
        self.assertEqual(self.asked("[core]\n\taskPass = {}\n"), [])


class LazyFetch(Case):
    """A read in a partial clone with objects gone fetches nothing by itself. Closed before this change."""

    def test_the_fixture_fetches_under_plain_git(self):
        world = World(self)
        world.partial()
        subprocess.run([REAL_GIT, "-C", world.repo, "status"], env=world.env, capture_output=True, check=False)
        self.assertEqual(world.ran(), ["fetch"])

    def test_every_entry_point(self):
        self.assertEqual(self.sweep(World.partial), {})


if __name__ == "__main__":
    unittest.main()
