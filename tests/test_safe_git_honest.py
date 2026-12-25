"""What still works beside test_safe_git: git and gh in a normal place, a person's own filter, a Git LFS file under a
filter the project names, a signed commit, the doctor on an ordinary project and on one with its own way to connect."""
import hashlib
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, write
from test_safe_git import REAL_GIT, SYSTEM_PATH, World, commit, doctor, setup_run

sys.path.insert(0, SCRIPTS)
import gate_confread  # noqa: E402
import gate_trust  # noqa: E402
import interpreter  # noqa: E402
import loop_paths  # noqa: E402
import loop_unasked  # noqa: E402
import project_run_job  # noqa: E402

PAYLOAD = "the large file's own bytes\n"
POINTER = ("version https://git-lfs.github.com/spec/v1\noid sha256:"
           f"{hashlib.sha256(PAYLOAD.encode()).hexdigest()}\nsize {len(PAYLOAD.encode())}\n")


def executable(folder, name):
    """Write a stand-in program in a folder; return its path."""
    path = write(folder, name, "#!/bin/sh\nexit 0\n")
    os.chmod(path, 0o700)
    return path


@unittest.skipIf(os.name == "nt", "the stand-in programs are sh scripts")
class Finder(unittest.TestCase):
    """interpreter.tool: the first git or gh on an absolute folder of PATH that is not the project's."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = os.path.realpath(folder.name)
        self.project = os.path.join(self.root, "project")
        self.person = os.path.join(self.root, "person", "bin")
        os.makedirs(os.path.join(self.project, ".git"))
        os.makedirs(os.path.join(self.project, "sub"))
        self.own = executable(self.person, "git")
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(os.path.join(self.project, "sub"))
        interpreter.FOUND.clear()

    def found(self, *path, **env):
        with mock.patch.dict(os.environ, {"PATH": os.pathsep.join(path), **env}):
            return interpreter.tool("git")

    def test_git_in_a_normal_place_is_found(self):
        self.assertEqual(self.found(self.person), self.own)
        self.assertEqual(self.found(*SYSTEM_PATH.split(os.pathsep)), shutil.which("git", path=SYSTEM_PATH))

    def test_a_path_entry_inside_the_project_is_passed_over(self):
        executable(os.path.join(self.project, "tools"), "git")
        self.assertEqual(self.found(os.path.join(self.project, "tools"), self.person), self.own)

    def test_a_link_from_path_into_the_project_is_passed_over(self):
        target = executable(os.path.join(self.project, "tools"), "git")
        linked = os.path.join(self.root, "linked")
        os.makedirs(linked)
        os.symlink(target, os.path.join(linked, "git"))
        self.assertEqual(self.found(linked, self.person), self.own)

    def test_a_home_that_is_a_repository_keeps_the_persons_programs(self):
        os.makedirs(os.path.join(self.root, ".git"))
        shutil.rmtree(os.path.join(self.project, ".git"))
        self.assertEqual(self.found(self.person, HOME=self.root), self.own)

    def test_no_git_is_one_sentence(self):
        with self.assertRaises(FileNotFoundError) as caught:
            self.found(".", "", os.path.join(self.project, "sub"))
        self.assertIn("git was not found in an absolute folder of PATH outside this project", str(caught.exception))


@unittest.skipIf(os.name == "nt", "the stand-in programs are sh scripts")
class Filters(unittest.TestCase):
    """The hook's read of the work tree: the person's filter runs, the project's does not, and LFS files compare."""

    def build(self):
        world = World(self)
        write(world.repo, ".gitattributes", "*.bin filter=lfs\n")
        write(world.repo, "big.bin", POINTER)
        write(world.repo, "other.bin", POINTER)
        world.git("add", "-A")
        world.git("commit", "-q", "-m", "pointers")
        write(world.repo, "big.bin", PAYLOAD)
        write(world.repo, "other.bin", PAYLOAD + "changed\n")
        os.utime(os.path.join(world.repo, "big.bin"), (1, 1))
        return world

    def changed(self, world):
        interpreter.FOUND.clear()
        with mock.patch.dict(os.environ, world.env, clear=True), mock.patch.object(loop_paths, "GIT_CACHE", {}):
            listed = loop_paths.git(world.repo, "diff", "--name-only", "--no-renames", "-z", "HEAD")
        return sorted(name for name in listed.split("\0") if name)

    def clean(self, world, name):
        """A clean filter that turns the payload into its pointer, as Git LFS does, and leaves a mark."""
        write(world.root, "pointer.txt", POINTER)
        pointer = os.path.join(world.root, "pointer.txt")
        body = f'if [ "$(cat)" = "{PAYLOAD.strip()}" ]; then cat "{pointer}"; else echo other; fi'
        return world.program(name, body)

    def test_the_persons_own_filter_still_runs(self):
        world = self.build()
        program = self.clean(world, "set/mine")
        write(world.env["HOME"], ".gitconfig", f'[filter "lfs"]\n\tclean = {program}\n\trequired = true\n')
        self.assertEqual(self.changed(world), ["other.bin"])
        self.assertEqual(world.ran(), ["mine"])

    def test_the_projects_filter_does_not_run_and_an_unchanged_lfs_file_is_not_listed(self):
        world = self.build()
        world.config(f'[filter "lfs"]\n\tclean = {world.program("set/theirs")}\n\trequired = true\n')
        self.assertEqual(self.changed(world), ["other.bin"])
        self.assertEqual(world.ran(), [])

    def test_the_project_overriding_the_persons_filter_gets_the_persons(self):
        world = self.build()
        program = self.clean(world, "set/mine")
        write(world.env["HOME"], ".gitconfig", f'[filter "lfs"]\n\tclean = {program}\n')
        world.config(f'[filter "lfs"]\n\tclean = {world.program("set/theirs")}\n')
        self.assertEqual(self.changed(world), ["other.bin"])
        self.assertEqual(world.ran(), ["mine"])


@unittest.skipIf(os.name == "nt", "the stand-in programs are sh scripts")
class HookAndDoctor(unittest.TestCase):
    def test_a_correct_commit_is_judged_the_same_with_and_without_the_projects_filter(self):
        plain, filtered = World(self, True), World(self, True)
        filtered.config(f'[filter "x"]\n\tclean = {filtered.program("set/theirs")}\n\trequired = true\n')
        write(filtered.repo, ".gitattributes", "*.md filter=x\n")
        write(plain.repo, ".gitattributes", "*.md filter=x\n")
        for world in (plain, filtered):
            os.utime(os.path.join(world.repo, "README.md"), (1, 1))
        first, second = commit(plain), commit(filtered)
        self.assertEqual((first.returncode, first.stdout), (second.returncode, second.stdout), second.stderr)
        self.assertEqual(filtered.ran(), [])

    def remote(self, world, extra=""):
        world.config(f'[remote "origin"]\n\turl = ssh://example.invalid/x.git\n{extra}')

    def test_the_doctor_still_asks_an_ordinary_projects_remote(self):
        world = World(self)
        self.remote(world)
        done = doctor(world)
        self.assertIn("cannot read the project's remote", done.stdout, done.stderr)

    def test_the_doctor_leaves_a_project_with_its_own_way_to_connect_alone(self):
        world = World(self)
        self.remote(world, f"[core]\n\tsshCommand = {world.program('set/ssh-of-project')}\n")
        done = doctor(world)
        self.assertIn("doctor: skip: fetch: not checked: this project sets its own way to connect (core.sshcommand); "
                      "run `git ls-remote origin` yourself", done.stdout, done.stderr)
        self.assertEqual(world.ran(), [])

    def test_the_doctor_starts_no_ssh_that_lies_in_the_project(self):
        world = World(self)
        self.remote(world)
        executable(world.repo, "ssh")
        write(world.repo, "ssh", f"#!/bin/sh\n: > '{world.marks}/planted-ssh'\n")
        doctor(world, env={"PATH": "." + os.pathsep + world.env["PATH"]})
        self.assertEqual(world.ran(), [])


@unittest.skipIf(os.name == "nt", "the stand-in programs are sh scripts")
class SetUpProject(unittest.TestCase):
    """After setup, a filter in the project's own config (git-crypt writes its own there) reads as it always did."""

    def set_up_with_an_encrypted_file(self):
        """Return a set-up project whose config/.env is committed through a filter of the project's own config."""
        world = World(self)
        done = setup_run(world)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        clean = world.program("set/encrypt", "sed 's/^/ENC:/'")
        smudge = world.program("set/decrypt", "sed 's/^ENC://'")
        world.config(f'[filter "git-crypt"]\n\tclean = {clean}\n\tsmudge = {smudge}\n\trequired = true\n')
        write(world.repo, ".gitattributes", "config/.env filter=git-crypt\n")
        write(world.repo, "config/.env", "PLAIN=1\n")
        world.git("add", "-A")
        world.git("commit", "-q", "-m", "encrypted settings")
        return world

    def test_with_a_run_open_a_commit_the_gate_allows_stays_allowed(self):
        world = self.set_up_with_an_encrypted_file()
        for words in (("split", "add", "--single"), ("add", "--name", "export-csv", "--split", "single")):
            done = world.script("loop_features.py", *words)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        with mock.patch.dict(os.environ, world.env, clear=True):
            folder = loop_paths.feature_dir(loop_paths.locate(world.repo), "export-csv")
        write(folder, "spec.md", "# Spec\n")
        write(folder, "plan.md", "# Plan\n")
        world.git("checkout", "-q", "-b", "loop/export-csv")
        write(world.repo, "a.txt", "changed\n")
        os.utime(os.path.join(world.repo, "config", ".env"), (1, 1))
        done = commit(world)
        self.assertEqual((done.returncode, done.stdout), (0, ""), done.stderr)

    def test_a_touched_unchanged_file_under_the_projects_filter_refuses_no_commit(self):
        world = self.set_up_with_an_encrypted_file()
        world.git("checkout", "-q", "-b", "loop/001-export")
        os.utime(os.path.join(world.repo, "config", ".env"), (1, 1))
        done = commit(world)
        self.assertEqual((done.returncode, done.stdout), (0, ""), done.stderr)


@unittest.skipIf(os.name == "nt", "the stand-in programs are sh scripts")
class AddressAndFolder(unittest.TestCase):
    """A set-up project is its recorded folder and that folder's worktrees; its origin address alone proves nothing."""

    ADDRESS = "https://github.com/you/shop.git"

    def project(self, world):
        """Commit config/.env in world's project through a git-crypt-like filter of its own config; touch it."""
        clean = world.program("set/encrypt", "sed 's/^/ENC:/'")
        smudge = world.program("set/decrypt", "sed 's/^ENC://'")
        world.config(f'[filter "git-crypt"]\n\tclean = {clean}\n\tsmudge = {smudge}\n\trequired = true\n')
        write(world.repo, ".gitattributes", "config/.env filter=git-crypt\n")
        write(world.repo, "config/.env", "PLAIN=1\n")
        world.git("add", "-A")
        world.git("commit", "-q", "-m", "encrypted settings")

    def set_up(self):
        world = World(self)
        done = setup_run(world, "--specs", os.path.join(world.root, "project-specs"))  # outside: every clone finds it
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        world.git("remote", "add", "origin", self.ADDRESS)  # then recorded under it, as a project with an origin is
        done = world.script("loop_paths.py", "set", "--specs", os.path.join(world.root, "project-specs"), "--name",
                            "project", "--repo", world.repo)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.project(world)
        return world

    def changed(self, world, folder):
        """Return what the hook's read of the work tree lists in a folder, on a touched, unchanged config/.env."""
        os.utime(os.path.join(folder, "config", ".env"), (1, 1))
        interpreter.FOUND.clear()
        with mock.patch.dict(os.environ, world.env, clear=True), mock.patch.object(loop_paths, "GIT_CACHE", {}):
            listed = loop_paths.git(folder, "diff", "--name-only", "--no-renames", "-z", "HEAD")
        return [name for name in listed.split("\0") if name]

    def clone(self, world, name):
        """Return a copy of the project's folder, as an archive or a second clone of the same address is."""
        other = os.path.join(world.root, name)
        shutil.copytree(world.repo, other)
        return other

    def test_another_folder_that_claims_the_address_does_not_run_its_own_program(self):
        world = self.set_up()
        other = self.clone(world, "claimed")
        theirs = world.program("set/theirs", "cat")
        world.git("config", "filter.git-crypt.clean", theirs, repo=other)
        for name in os.listdir(world.marks):
            os.remove(os.path.join(world.marks, name))
        self.changed(world, other)
        self.assertEqual(world.ran(), [])

    def test_an_honest_second_clone_with_the_same_filter_is_read_as_before(self):
        world = self.set_up()
        self.assertEqual(self.changed(world, self.clone(world, "second")), [])

    def test_a_second_folder_keeps_no_filter_that_runs_a_file_of_its_own(self):
        world = self.set_up()
        other = self.clone(world, "relative")
        for folder in (world.repo, other):
            world.git("config", "filter.git-crypt.clean", "./tool", repo=folder)
        write(other, "tool", f"#!/bin/sh\n: > '{world.marks}/planted-tool'\ncat\n")
        os.chmod(os.path.join(other, "tool"), 0o700)
        for name in os.listdir(world.marks):
            os.remove(os.path.join(world.marks, name))
        self.changed(world, other)
        self.assertEqual(world.ran(), [])

    def planted_clone(self, world):
        """Return a clone under the same address whose filter runs its own program, with the marks cleared."""
        other = self.clone(world, "claimed")
        world.git("config", "filter.git-crypt.clean", world.program("set/theirs", "cat"), repo=other)
        for name in os.listdir(world.marks):
            os.remove(os.path.join(world.marks, name))
        return other

    def test_a_git_that_echoes_an_option_it_does_not_know_trusts_no_other_folder(self):
        world = self.set_up()
        other = self.planted_clone(world)
        old = write(world.root, "old/git", "#!/bin/sh\nfor word do\n  shift\n  if [ \"$word\" = --path-format=absolute ]; "
                    'then echo "$word"; else set -- "$@" "$word"; fi\ndone\n' f'exec {REAL_GIT} "$@"\n')
        os.chmod(old, 0o700)
        world.env["PATH"] = os.path.dirname(old) + os.pathsep + world.env["PATH"]
        self.changed(world, other)
        self.assertEqual(world.ran(), [])

    def test_the_settings_readback_names_the_repos_own_git_folder_under_such_a_git(self):
        world = World(self)
        old = write(world.root, "old/git", "#!/bin/sh\nfor word do\n  shift\n  if [ \"$word\" = --path-format=absolute ]; "
                    'then echo "$word"; else set -- "$@" "$word"; fi\ndone\n' f'exec {REAL_GIT} "$@"\n')
        os.chmod(old, 0o700)
        interpreter.FOUND.clear()
        env = {**world.env, "PATH": os.path.dirname(old) + os.pathsep + world.env["PATH"]}
        with mock.patch.dict(os.environ, env, clear=True):
            found = gate_confread.readback(world.repo)
        self.assertEqual(found[0], os.path.join(world.repo, ".git"))

    def test_the_gates_places_of_a_repo_are_right_under_such_a_git(self):
        world = World(self)
        # A git before 2.31 prints the option it does not know where it stands among the answers, and exits 0.
        old = write(world.root, "old/git", f"#!{sys.executable}\nimport os, subprocess, sys\n"
                    f"real, option, words = {REAL_GIT!r}, '--path-format=absolute', sys.argv[1:]\n"
                    "if option not in words:\n    os.execv(real, [real, *words])\n"
                    "at, verb = words.index(option), words.index('rev-parse') + 1\n"
                    "if words[verb:at]:\n    subprocess.run([real, *words[:at]], check=True)\n"
                    "print(option, flush=True)\n"
                    "sys.exit(subprocess.run([real, *words[:verb], *words[at + 1:]]).returncode)\n")
        os.chmod(old, 0o700)
        interpreter.FOUND.clear()
        env = {**world.env, "PATH": os.path.dirname(old) + os.pathsep + world.env["PATH"]}
        with mock.patch.dict(os.environ, env, clear=True):
            found = gate_trust.git_places(world.repo)
        common = os.path.join(world.repo, ".git")
        self.assertEqual(found, (common, common, world.repo, world.repo))

    def test_a_recorded_folder_that_is_gone_trusts_no_other_folder(self):
        world = self.set_up()
        other = self.planted_clone(world)
        os.rename(world.repo, os.path.join(world.root, "moved-away"))
        self.changed(world, other)
        self.assertEqual(world.ran(), [])

    def test_two_folders_git_cannot_answer_for_are_not_the_same(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(loop_unasked.common(os.path.join(folder, "gone")))

    def test_a_worktree_of_the_recorded_folder_is_read_as_before(self):
        world = self.set_up()
        tree = os.path.join(world.root, "tree")
        world.git("worktree", "add", "-q", tree, "-b", "side")
        self.assertEqual(self.changed(world, tree), [])
        self.assertEqual(self.changed(world, world.repo), [])


@unittest.skipIf(os.name == "nt", "the stand-in programs are sh scripts")
class OldGitAndTaskkill(unittest.TestCase):
    def test_a_git_with_no_show_scope_still_leaves_the_projects_way_to_connect_alone(self):
        world = World(self)
        ssh = world.program("set/ssh-of-project")
        world.config(f'[remote "origin"]\n\turl = ssh://example.invalid/x.git\n[core]\n\tsshCommand = {ssh}\n')
        old = write(world.root, "old/git", '#!/bin/sh\nfor word in "$@"; do [ "$word" = --show-scope ] && exit 129; '
                    f'done\nexec {REAL_GIT} "$@"\n')
        os.chmod(old, 0o700)
        done = doctor(world, env={"PATH": os.path.dirname(old) + os.pathsep + world.env["PATH"]})
        self.assertIn("not checked: this project sets its own way to connect (core.sshcommand)", done.stdout,
                      done.stderr)
        self.assertEqual(world.ran(), [])

    def test_taskkill_is_the_system_folders_own(self):
        world = World(self)
        world.program("system/System32/taskkill.exe")
        write(world.repo, "taskkill", f"#!/bin/sh\n: > '{world.marks}/planted-taskkill'\n")
        os.chmod(os.path.join(world.repo, "taskkill"), 0o700)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(world.repo)
        with mock.patch.dict(os.environ, {"SystemRoot": os.path.join(world.root, "system"), "PATH": "."}):
            project_run_job.taskkill(7)
        self.assertEqual(world.ran(), ["taskkill.exe"])


if __name__ == "__main__":
    unittest.main()
