"""W2-48: a git read the loop makes never runs a clean or process filter the repository's config names."""
import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import helpers
from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import loop_git
import loop_md
import loop_md_gitenv
from guard_checks import gitchange

IDENTITY = ["-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false"]
CLEAN = ("clean", "smudge", "process")


def plain_env():
    """Return os.environ without the settings under test, as a read made before this change had it."""
    return {key: value for key, value in os.environ.items() if not key.startswith("GIT_CONFIG")}


def run(repo, *args, env=None):
    """Run git in a folder and return its output; fail the test when git fails."""
    result = subprocess.run(["git", "-C", repo, *IDENTITY, *args], capture_output=True, text=True, check=True,
                            env=env or plain_env())
    return result.stdout.strip()


def repository(root, names=("f",), commits=3):
    """Create a repo whose every file goes through a filter in .gitattributes, with an unstaged edit; return it.

    Each filter in names is a clean command and a process command that each leave a marker (marker(root, name, kind)),
    so a work-tree comparison that runs either one is seen. The edited, newly touched file makes git compare content.
    """
    folder = os.path.join(root, "repo")
    os.makedirs(folder)
    run(folder, "init", "-q", "-b", "main")
    with open(os.path.join(folder, ".gitattributes"), "w", encoding="utf-8") as handle:
        handle.write("".join(f"{name}/* filter={name}\n" for name in names) + "* filter=" + names[0] + "\n")
    for number in range(commits):
        for name in ("a/f0.txt", "b/g0.txt"):
            os.makedirs(os.path.dirname(os.path.join(folder, name)), exist_ok=True)
            with open(os.path.join(folder, name), "w", encoding="utf-8") as handle:
                handle.write(f"{number}\n")
        run(folder, "add", "-A")
        run(folder, "commit", "-q", "-m", f"commit {number}")
    for name in names:
        marks = {kind: marker(root, name, kind) for kind in ("clean", "process")}
        run(folder, "config", f"filter.{name}.clean", f"touch '{marks['clean']}'; cat")
        run(folder, "config", f"filter.{name}.process", f"touch '{marks['process']}'; false")
        run(folder, "config", f"filter.{name}.required", "true")
    with open(os.path.join(folder, "a", "f0.txt"), "a", encoding="utf-8") as handle:
        handle.write("edit\n")
    with open(os.path.join(folder, "new.txt"), "w", encoding="utf-8") as handle:
        handle.write("new\n")
    return folder


def marker(root, name, kind):
    """Return the path a filter's command touches."""
    return os.path.join(root, f"MARK-{kind}-{name}").replace("\\", "/")


def shapes(repo):
    """Return the 17 call shapes of the loop's read helpers that can meet a filter, as (label, callable)."""
    newer, older = "HEAD", "HEAD~1"
    git = loop_md.git
    return [
        ("git ls-files", lambda: git(repo, "ls-files", "-z")),
        ("git ls-files --others", lambda: git(repo, "ls-files", "--others", "--exclude-standard", "-z")),
        ("git diff HEAD", lambda: git(repo, "diff", "--name-only", "--no-renames", "-z", "HEAD")),
        ("git diff HEAD~2", lambda: git(repo, "diff", "--name-only", "--no-renames", "-z", "HEAD~2")),
        ("git diff HEAD~1 -- paths", lambda: git(repo, "diff", "--name-only", "--no-renames", "-z", "HEAD~1", "--",
                                                 "a", "b")),
        ("git diff two commits", lambda: git(repo, "diff", "--name-only", "--no-renames", "-z", older, newer)),
        ("git diff-tree HEAD", lambda: git(repo, "diff-tree", "--no-commit-id", "--name-only", "-r", "-z", "HEAD")),
        ("git diff-tree HEAD~1", lambda: git(repo, "diff-tree", "--no-commit-id", "--name-only", "-r", "-z", "HEAD~1")),
        ("git diff-tree --root", lambda: git(repo, "diff-tree", "--no-commit-id", "--name-only", "-r", "-z", "--root",
                                              "HEAD~2")),
        ("git log", lambda: git(repo, "log", "--format=", "--name-only", "-z", "HEAD")),
        ("untracked", lambda: loop_md.untracked(repo)),
        ("untracked build output", lambda: loop_md.untracked(repo, build_output=True)),
        ("tracked_at HEAD", lambda: loop_md.tracked_at(repo)),
        ("tracked_at HEAD~1", lambda: loop_md.tracked_at(repo, "HEAD~1")),
        ("read status", lambda: loop_md.read(repo, "status", "--short")),
        ("loop_git status", lambda: loop_git.git(repo, "status", "--short")),
        ("gitchange diff", lambda: gitchange.run_git(repo, "diff", "--raw", "HEAD")),
    ]


class Hostile(unittest.TestCase):
    """No read of the loop runs the clean or process command a repo's config names, in any of 17 call shapes."""

    def setUp(self):
        """Build the repo with a marker-writing filter in a temporary folder."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = os.path.realpath(folder.name)
        self.repo = repository(self.root)

    def marks(self, names=("f",)):
        """Return the markers that exist."""
        return [(name, kind) for name in names for kind in ("clean", "process")
                if os.path.exists(marker(self.root, name, kind))]

    def clear(self, names=("f",)):
        """Remove the markers."""
        for name in names:
            for kind in ("clean", "process"):
                with contextlib.suppress(OSError):
                    os.remove(marker(self.root, name, kind))

    def test_there_are_17_shapes(self):
        self.assertEqual(len(shapes(self.repo)), 17)

    def test_the_fixture_runs_a_filter_on_a_plain_work_tree_diff(self):
        subprocess.run(["git", "-C", self.repo, "diff", "--name-only", "HEAD"], capture_output=True, check=False,
                       env=plain_env())
        self.assertTrue(self.marks(), "the fixture must show the defect a plain read has")

    def test_no_shape_runs_a_filter(self):
        with mock.patch.dict(os.environ, plain_env(), clear=True):
            for label, call in shapes(self.repo):
                self.clear()
                with contextlib.suppress(SystemExit):
                    call()
                self.assertEqual(self.marks(), [], label)

    def test_every_filter_the_config_names_is_switched_off_dotted_and_included_names_too(self):
        names = ("a.b", "other", "x y")
        helpers.rmtree(self.repo)
        self.repo = repository(self.root, names)
        include = os.path.join(self.root, "extra.cfg")
        with open(include, "w", encoding="utf-8") as handle:
            handle.write(f'[filter "late"]\n\tclean = touch \'{marker(self.root, "late", "clean")}\'; cat\n')
        run(self.repo, "config", "include.path", include.replace("\\", "/"))
        names += ("late",)
        with mock.patch.dict(os.environ, plain_env(), clear=True):
            for label, call in shapes(self.repo):
                self.clear(names)
                with contextlib.suppress(SystemExit):
                    call()
                self.assertEqual(self.marks(names), [], label)

    def test_a_clean_only_filter_and_a_process_only_filter_run_nothing(self):
        for dropped in ("process", "clean"):
            run(self.repo, "config", "--unset", f"filter.f.{dropped}")
            self.clear()
            with mock.patch.dict(os.environ, plain_env(), clear=True):
                for label, call in shapes(self.repo):
                    with contextlib.suppress(SystemExit):
                        call()
                    self.assertEqual(self.marks(), [], f"{label} without {dropped}")
            run(self.repo, "config", f"filter.f.{dropped}", f"touch '{marker(self.root, 'f', dropped)}'; cat")

    def test_a_filter_the_callers_environment_names_is_switched_off_too(self):
        env = {**plain_env(), "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "filter.f.clean",
               "GIT_CONFIG_VALUE_0": f"touch '{marker(self.root, 'f', 'clean')}'; cat"}
        run(self.repo, "config", "--unset", "filter.f.clean")
        run(self.repo, "config", "--unset", "filter.f.process")
        probe = subprocess.run(["git", "-C", self.repo, "diff", "--name-only", "HEAD"], capture_output=True,
                               check=False, env=env)
        self.assertEqual(probe.returncode, 0)
        self.assertTrue(self.marks(), "the fixture must show the caller's filter runs on a plain read")
        self.clear()
        with mock.patch.dict(os.environ, env, clear=True):
            for label, call in shapes(self.repo):
                with contextlib.suppress(SystemExit):
                    call()
                self.assertEqual(self.marks(), [], label)

    def test_a_filter_name_with_an_equals_sign_stops_and_runs_nothing(self):
        run(self.repo, "config", "filter.k=v.clean", f"touch '{marker(self.root, 'f', 'clean')}'; cat")
        err = io.StringIO()
        with mock.patch.dict(os.environ, plain_env(), clear=True), contextlib.redirect_stderr(err), \
                self.assertRaises(SystemExit) as stopped:
            loop_md.git(self.repo, "diff", "--name-only", "-z", "HEAD")
        self.assertEqual(stopped.exception.code, 2)
        self.assertIn("k=v", err.getvalue())
        self.assertEqual(self.marks(), [])

    def test_the_cli_status_and_diff_run_no_filter(self):
        for command in (("status",), ("diff", "HEAD~1", "HEAD")):
            self.clear()
            result = subprocess.run([sys.executable, os.path.join(SCRIPTS, "loop_git.py"), *command, self.repo],
                                    capture_output=True, check=False, env=plain_env())
            self.assertEqual(self.marks(), [], result.stderr)

    def test_a_config_read_that_fails_stops_and_runs_nothing(self):
        with open(os.path.join(self.repo, ".git", "config"), "a", encoding="utf-8") as handle:
            handle.write("[broken\n")
        with mock.patch.dict(os.environ, plain_env(), clear=True), contextlib.redirect_stderr(io.StringIO()), \
                self.assertRaises(SystemExit) as stopped:
            loop_md.git(self.repo, "diff", "--name-only", "-z", "HEAD")
        self.assertEqual(stopped.exception.code, 2)
        self.assertEqual(self.marks(), [])


class Programs(unittest.TestCase):
    """No read runs the textconv or external-diff program a repo's config names, nor a filter on a blob it prints."""

    PRINTS = (
        ("cat-file --textconv", ("cat-file", "--textconv", "HEAD:a/f0.txt")),
        ("cat-file --filters", ("cat-file", "--filters", "HEAD:a/f0.txt")),
        ("log -p", ("log", "-p", "HEAD")),
        ("show", ("show", "HEAD")),
        ("diff -p two commits", ("diff", "-p", "HEAD~1", "HEAD")),
        ("diff -p work tree", ("diff", "-p", "HEAD")),
        ("diff-tree -p --textconv", ("diff-tree", "-p", "--textconv", "HEAD")),
        ("grep --textconv", ("grep", "--textconv", "edit")),
        ("log --ext-diff", ("log", "-p", "--ext-diff", "HEAD")),
        ("an option first", ("-c", "core.abbrev=7", "diff", "-p", "HEAD")),
    )

    def setUp(self):
        """Build the repo with a marker-writing textconv and external diff on every .txt file."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = os.path.realpath(folder.name)
        self.repo = repository(self.root)
        with open(os.path.join(self.repo, ".gitattributes"), "a", encoding="utf-8") as handle:
            handle.write("*.txt diff=d\n")
        run(self.repo, "config", "diff.d.textconv", f"touch '{self.mark('textconv')}'; cat")
        run(self.repo, "config", "diff.d.command", f"touch '{self.mark('command')}'; true")
        run(self.repo, "config", "diff.external", f"touch '{self.mark('external')}'; true")

    def mark(self, kind):
        """Return the path a program's command touches."""
        return marker(self.root, "prog", kind)

    def marks(self):
        """Return the program markers that exist, and the filter ones."""
        return [kind for kind in ("textconv", "command", "external") if os.path.exists(self.mark(kind))] + [
            kind for name, kind in ((n, k) for n in ("f",) for k in ("clean", "process"))
            if os.path.exists(marker(self.root, name, kind))]

    def clear(self):
        """Remove every marker."""
        for path in [self.mark(kind) for kind in ("textconv", "command", "external")] + [
                marker(self.root, "f", kind) for kind in ("clean", "process")]:
            with contextlib.suppress(OSError):
                os.remove(path)

    def calls(self, args):
        """Return the helpers that can take these git arguments, as callables."""
        return [lambda: loop_md.git(self.repo, *args), lambda: loop_md.read(self.repo, *args),
                lambda: loop_git.git(self.repo, *args), lambda: gitchange.run_git(self.repo, *args, check=False)]

    def test_each_print_runs_a_program_on_a_plain_git_read(self):
        for label, args in self.PRINTS:
            self.clear()
            subprocess.run(["git", "-C", self.repo, *args], capture_output=True, check=False, env=plain_env())
            self.assertTrue(self.marks(), f"the fixture must show {label} runs a program on a plain read")

    def test_no_read_runs_one_in_any_helper(self):
        with mock.patch.dict(os.environ, plain_env(), clear=True):
            for label, args in self.PRINTS:
                for call in self.calls(args):
                    self.clear()
                    with contextlib.suppress(SystemExit):
                        call()
                    self.assertEqual(self.marks(), [], label)

    def test_an_ordinary_patch_read_still_answers(self):
        with mock.patch.dict(os.environ, plain_env(), clear=True):
            for helper in (loop_md.read, loop_git.git):
                for args in (("diff", "-p", "HEAD~1", "HEAD"), ("log", "-p", "HEAD"), ("show", "HEAD")):
                    done = helper(self.repo, *args)
                    self.assertEqual(done.returncode, 0, (helper.__name__, args, done.stderr))
                    self.assertIn("+2", done.stdout if isinstance(done.stdout, str) else done.stdout.decode())
        self.assertEqual(self.marks(), [])

    def test_a_driver_name_with_an_equals_sign_stops_and_runs_nothing(self):
        run(self.repo, "config", "diff.k=v.textconv", f"touch '{self.mark('textconv')}'; cat")
        err = io.StringIO()
        with mock.patch.dict(os.environ, plain_env(), clear=True), contextlib.redirect_stderr(err), \
                self.assertRaises(SystemExit) as stopped:
            loop_md.git(self.repo, "log", "-p", "HEAD")
        self.assertEqual(stopped.exception.code, 2)
        self.assertIn("k=v", err.getvalue())
        self.assertEqual(self.marks(), [])

    def test_a_name_listing_read_takes_no_extra_config_read(self):
        with mock.patch.object(loop_md_gitenv.subprocess, "run", wraps=loop_md_gitenv.subprocess.run) as spy, \
                mock.patch.dict(os.environ, plain_env(), clear=True):
            loop_md.read(self.repo, "ls-tree", "-r", "--name-only", "-z", "HEAD")
        self.assertEqual(len(spy.call_args_list), 1)
        with mock.patch.object(loop_md_gitenv.subprocess, "run", wraps=loop_md_gitenv.subprocess.run) as spy, \
                mock.patch.dict(os.environ, plain_env(), clear=True):
            loop_md.read(self.repo, "log", "-p", "HEAD")
        self.assertEqual(len(spy.call_args_list), 2)
        for call in spy.call_args_list:  # the config read gets the same stops as the read it guards
            self.assertEqual(call.kwargs["env"]["GIT_NO_LAZY_FETCH"], "1")
            self.assertEqual(call.kwargs["env"]["GIT_ALLOW_PROTOCOL"], "")


class Signatures(unittest.TestCase):
    """No read runs gpg.program, a hook under core.hooksPath or an editor the repo's config names."""

    SHAPES = (
        ("log with log.showSignature", ("log", "HEAD")),
        ("log --format=%G?", ("log", "--format=%G?", "HEAD")),
        ("show with log.showSignature", ("show", "HEAD")),
        ("rev-list --format=%G?", ("rev-list", "--format=%G?", "HEAD")),
    )

    def setUp(self):
        """Build a repo whose HEAD carries a gpgsig header, with a marker-writing gpg.program and a hook."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = os.path.realpath(folder.name)
        self.repo = repository(self.root)
        self.mark = marker(self.root, "gpg", "run")
        program = os.path.join(self.root, "fake-gpg.sh")
        with open(program, "w", encoding="utf-8") as handle:
            handle.write(f"#!/bin/sh\ntouch '{self.mark}'\ncat >/dev/null\n"
                         "echo '-----BEGIN PGP SIGNATURE-----'; echo; echo YWJj; echo '-----END PGP SIGNATURE-----'\n"
                         "echo '[GNUPG:] SIG_CREATED D 1 8 00 0 ABC' >&2\n")
        os.chmod(program, 0o700)
        self.program = program.replace("\\", "/")
        run(self.repo, "config", "--remove-section", "filter.f")  # the fixture's failing filter would stop the commit
        run(self.repo, "-c", "gpg.format=openpgp", "-c", f"gpg.program={self.program}", "-c", "user.signingkey=ABC", "commit", "-q", "-S",
            "--allow-empty", "-m", "signed")
        for name, value in (("gpg.format", "openpgp"), ("gpg.program", self.program), ("log.showSignature", "true")):
            run(self.repo, "config", name, value)
        hooks = os.path.join(self.root, "hooks")
        os.makedirs(hooks)
        self.hook_mark = marker(self.root, "hook", "run")
        hook = os.path.join(hooks, "post-index-change")
        with open(hook, "w", encoding="utf-8") as handle:
            handle.write(f"#!/bin/sh\ntouch '{self.hook_mark}'\n")
        os.chmod(hook, 0o700)
        run(self.repo, "config", "core.hooksPath", hooks.replace("\\", "/"))
        run(self.repo, "config", "core.editor", f"touch '{marker(self.root, 'editor', 'run')}'; true")
        self.clear()

    def marks(self):
        """Return which of the program, hook and editor markers exist."""
        return [kind for kind in ("gpg", "hook", "editor") if os.path.exists(marker(self.root, kind, "run"))]

    def clear(self):
        """Remove the markers."""
        for kind in ("gpg", "hook", "editor"):
            with contextlib.suppress(OSError):
                os.remove(marker(self.root, kind, "run"))

    def test_the_fixture_runs_the_program_on_a_plain_read(self):
        for label, args in self.SHAPES:
            self.clear()
            subprocess.run(["git", "-C", self.repo, *args], capture_output=True, check=False, env=plain_env())
            self.assertEqual(self.marks(), ["gpg"], label)

    def test_no_helper_runs_gpg_on_any_shape(self):
        with mock.patch.dict(os.environ, plain_env(), clear=True):
            for label, args in self.SHAPES:
                for call in (lambda a=args: loop_md.git(self.repo, *a), lambda a=args: loop_md.read(self.repo, *a),
                             lambda a=args: loop_git.git(self.repo, *a),
                             lambda a=args: gitchange.run_git(self.repo, *a, check=False)):
                    self.clear()
                    with contextlib.suppress(SystemExit):
                        call()
                    self.assertEqual(self.marks(), [], label)

    def test_a_signed_commit_still_reads(self):
        with mock.patch.dict(os.environ, plain_env(), clear=True):
            done = loop_md.read(self.repo, "log", "--format=%s", "HEAD")
        self.assertEqual((done.returncode, done.stdout.split()[0]), (0, b"signed"))

    def test_status_runs_no_hook_in_any_helper(self):
        touch = os.path.join(self.repo, "b", "g0.txt")
        control = subprocess.run(["git", "-C", self.repo, "status", "--short"], capture_output=True, check=False,
                                 env=plain_env())
        self.assertEqual(control.returncode, 0)
        os.utime(touch, (1, 1))
        subprocess.run(["git", "-C", self.repo, "status", "--short"], capture_output=True, check=False,
                       env=plain_env())
        self.assertTrue(os.path.exists(self.hook_mark), "the fixture must show a plain status runs the hook")
        with mock.patch.dict(os.environ, plain_env(), clear=True):
            for stamp, call in enumerate((lambda: loop_md.read(self.repo, "status", "--short"),
                                          lambda: loop_md.git(self.repo, "status", "--short"),
                                          lambda: loop_git.git(self.repo, "status", "--short"),
                                          lambda: gitchange.run_git(self.repo, "status", "--short", check=False)), 2):
                os.utime(touch, (stamp, stamp))  # a new mtime each time, so the index needs a write
                self.clear()
                call()
                self.assertFalse(os.path.exists(self.hook_mark))

    def test_config_edit_stops_and_opens_no_editor(self):
        subprocess.run(["git", "-C", self.repo, "config", "--local", "--edit"], capture_output=True, check=False,
                       env={**{k: v for k, v in plain_env().items() if k != "GIT_EDITOR"}, "TERM": "xterm"},
                       stdin=subprocess.DEVNULL)
        self.assertEqual(self.marks(), ["editor"], "the fixture must show a plain config --edit runs the editor")
        self.clear()
        for flag in ("--edit", "-e"):
            err = io.StringIO()
            with mock.patch.dict(os.environ, plain_env(), clear=True), contextlib.redirect_stderr(err), \
                    self.assertRaises(SystemExit) as stopped:
                loop_md.git(self.repo, "config", "--local", flag)
            self.assertEqual(stopped.exception.code, 2)
            self.assertEqual(self.marks(), [])


class Ordinary(unittest.TestCase):
    """A repo that uses a filter ordinarily reads as it did: no new refusal, the same answer."""

    def test_an_identity_filter_gives_the_names_a_read_gave_before(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = os.path.realpath(folder.name)
        repo = repository(root)
        run(repo, "config", "filter.f.clean", "cat")
        run(repo, "config", "--unset", "filter.f.process")
        run(repo, "config", "--unset", "filter.f.required")
        with mock.patch.dict(os.environ, plain_env(), clear=True):
            for base in ("HEAD", "HEAD~2"):
                before = subprocess.run(["git", "-C", repo, "diff", "--name-only", "--no-renames", "-z", base],
                                        capture_output=True, check=True, env=plain_env())
                names = before.stdout.decode().split("\0")[:-1]
                self.assertEqual(loop_md.git(repo, "diff", "--name-only", "--no-renames", "-z", base), names)
            self.assertEqual(sorted(loop_md.untracked(repo)), ["new.txt"])


if __name__ == "__main__":
    unittest.main()
