"""P5b round 6: every git call that can reach a specs repo goes through loop_paths.run_in (no program, no hook).

Each case plants `core.fsmonitor` (a program git would run) or any setting outside the allow-list in the specs repo's
config, then calls one script's git helper on the specs repo. Routed, the call is refused before git starts; unrouted,
git runs the program and leaves the marker file. Round 5 found `check_tests_locked.py record` with no file arguments
(loop_md.git, untracked and tracked_at), check_sizing.changed_files, dry_run.git/probe, verify_record, suite_clone and
preflight unrouted.
"""
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, SYMLINKS, write

sys.path.insert(0, SCRIPTS)
import check_sizing  # noqa: E402
import dry_run  # noqa: E402
import dry_run_agent  # noqa: E402
import loop_md  # noqa: E402
import loop_paths  # noqa: E402
import loop_paths_below  # noqa: E402
import preflight  # noqa: E402
import select_checks  # noqa: E402
import suite_clone  # noqa: E402
import verify_record  # noqa: E402


@unittest.skipIf(os.name == "nt", "the planted program is a shell script")
class UnroutedGit(RepoCase):
    """A specs repo whose config names a program, and a loop home; no git call may start in it."""

    def setUp(self):
        """Plant core.fsmonitor in a specs repo, name it and the loop home in the environment."""
        super().setUp()
        self.specs, _ = self.specs_repo()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = os.path.realpath(home.name)
        self.marker = os.path.join(self.home, "marker")
        program = os.path.join(self.home, "runs.sh")
        write(self.home, "runs.sh", "#!/bin/sh\necho ran > \"$MARKER\"\n")
        os.chmod(program, 0o755)
        write(self.specs, "t.md", "one\n")
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "t", repo=self.specs)
        write(self.specs, "t.md", "two\n")  # a change, so status, diff and ls-files read the index
        write(self.specs, "new.md", "new\n")  # an untracked file
        with open(os.path.join(self.specs, ".git", "config"), "a", encoding="utf-8") as handle:
            handle.write(f"[core]\n\tfsmonitor = {program}\n")
        env = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": self.home,
                                           "MARKER": self.marker})
        env.start()
        self.addCleanup(env.stop)
        loop_paths.ANCHORS.clear()
        self.addCleanup(loop_paths.ANCHORS.clear)

    def blocked(self, call):
        """Run a call that must not start git in the specs repo: it may raise or return a failure, never run it."""
        loop_paths.ANCHORS.clear()
        try:
            call()
        except (loop_paths.NotSet, SystemExit, dry_run.Stop):
            pass
        self.assertFalse(os.path.exists(self.marker), "git ran the planted program")

    def refused(self, call):
        """Run a call that must raise because the specs config is refused before git starts."""
        loop_paths.ANCHORS.clear()
        with self.assertRaises((loop_paths.NotSet, SystemExit, dry_run.Stop)) as caught:
            call()
        self.assertFalse(os.path.exists(self.marker), "git ran the planted program")
        return caught.exception

    def test_check_tests_locked_record_with_no_file_arguments_runs_no_program(self):
        manifest = os.path.join(self.home, "manifest.json")
        done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "check_tests_locked.py"), "record", "--manifest",
                               manifest, "--repo", self.specs], capture_output=True, text=True, check=False,
                              env={**os.environ})
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertIn("restore", done.stderr)
        self.assertFalse(os.path.exists(self.marker), "check_tests_locked.py record ran the planted program")
        self.assertFalse(os.path.exists(manifest))

    def test_loop_md_git_untracked_and_tracked_at_run_no_program(self):
        self.refused(lambda: loop_md.git(self.specs, "ls-files", "--others", "-z"))
        self.refused(lambda: loop_md.untracked(self.specs))
        self.refused(lambda: loop_md.tracked_at(self.specs))

    def test_check_sizing_changed_files_runs_no_program(self):
        self.refused(lambda: check_sizing.changed_files(self.specs, "HEAD", None))
        self.refused(lambda: check_sizing.changed_files(self.specs, "HEAD", "HEAD"))

    def test_select_checks_changed_lines_runs_no_program(self):
        self.refused(lambda: select_checks.diff_text(self.specs, "HEAD", None, ["t.md"]))

    def test_dry_run_git_probe_and_the_sandbox_preflight_run_no_program(self):
        self.refused(lambda: dry_run.git(self.specs, "status", "-s"))
        self.refused(lambda: dry_run.probe(self.specs, "status", "-s"))
        self.refused(lambda: dry_run.is_ancestor(self.specs, "HEAD", "HEAD"))
        self.blocked(lambda: dry_run.sandbox_preflight(mock.Mock(folder=self.specs)))
        self.refused(lambda: dry_run_agent.reflog(self.specs, "main"))

    def test_verify_record_git_calls_run_no_program(self):
        self.refused(lambda: verify_record.head(self.specs))
        self.refused(lambda: verify_record.in_repo(self.specs))
        self.refused(lambda: verify_record.tracked(self.specs))

    def test_suite_clone_git_runs_no_program(self):
        code, said = suite_clone.git(self.specs, "status", "-s")
        self.assertEqual(code, 1)
        self.assertIn("restore", said)
        self.assertFalse(os.path.exists(self.marker), "suite_clone ran the planted program")

    def test_preflight_run_starts_git_in_a_specs_repo_through_the_runner(self):
        code, said = preflight.run(["git", "-C", self.specs, "status", "-s"], self.specs)
        self.assertIsNone(code)
        self.assertIn("restore", said)
        code, said = preflight.run(["git", "-C", self.specs, "push", "--dry-run", "origin", "HEAD:refs/heads/x"],
                                   self.specs)
        self.assertIsNone(code)
        self.assertFalse(os.path.exists(self.marker), "preflight ran the planted program")

    def test_the_same_calls_work_on_an_ordinary_repo(self):
        write(self.repo, "t.md", "two\n")
        self.assertIsInstance(loop_md.tracked_at(self.repo), set)
        self.assertEqual(check_sizing.changed_files(self.repo, "HEAD", None), ["t.md"])
        self.assertTrue(verify_record.in_repo(self.repo))
        self.assertEqual(preflight.run(["git", "-C", self.repo, "rev-parse", "HEAD"], self.repo)[0], 0)


@unittest.skipIf(os.name == "nt", "the planted program is a shell script")
class AccountConfig(RepoCase):
    """The person's ~/.gitconfig and ~/.config/git/config: a program in them never runs in a specs repo."""

    def setUp(self):
        """Name a specs repo, a loop home and an account home in the environment."""
        super().setUp()
        self.specs, _ = self.specs_repo()
        base = tempfile.TemporaryDirectory()
        self.addCleanup(base.cleanup)
        self.home = os.path.realpath(os.path.join(base.name, "loop"))
        self.account = os.path.realpath(os.path.join(base.name, "account"))
        os.makedirs(self.home)
        os.makedirs(self.account)
        self.marker = os.path.join(self.home, "marker")
        self.program = os.path.join(self.home, "runs.sh")
        write(self.home, "runs.sh", "#!/bin/sh\necho ran > \"$MARKER\"\ncat\n")
        os.chmod(self.program, 0o755)
        env = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": self.home,
                                           "MARKER": self.marker, "HOME": self.account})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("XDG_CONFIG_HOME", None)
        os.environ.pop("GIT_CONFIG_GLOBAL", None)
        loop_paths.ANCHORS.clear()
        self.addCleanup(loop_paths.ANCHORS.clear)
        getattr(loop_paths, "ACCOUNT", {}).clear()
        self.addCleanup(getattr(loop_paths, "ACCOUNT", {}).clear)
        getattr(loop_paths, "REPORTED", set()).clear()
        self.addCleanup(getattr(loop_paths, "REPORTED", set()).clear)
        write(self.specs, ".gitattributes", "*.txt filter=x\n")
        write(self.specs, "f.txt", "a\n")

    def account_config(self, text, where=".gitconfig"):
        """Write the account's config file."""
        path = os.path.join(self.account, where)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def test_a_clean_filter_in_the_account_config_does_not_run(self):
        for where in (".gitconfig", ".config/git/config"):
            with self.subTest(where=where):
                self.account_config(f'[filter "x"]\n\tclean = {self.program}\n', where)
                loop_paths.ANCHORS.clear()
                done = loop_paths.run_in(self.specs, ["add", "f.txt"], capture_output=True, text=True, check=False)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertFalse(os.path.exists(self.marker), f"the filter in {where} ran")

    def test_an_alias_to_a_program_in_the_account_config_does_not_run(self):
        self.account_config(f"[alias]\n\tst = !{self.program}\n")
        done = loop_paths.run_in(self.specs, ["st"], capture_output=True, text=True, check=False)
        self.assertNotEqual(done.returncode, 0)
        self.assertFalse(os.path.exists(self.marker), "the alias ran")

    def test_fsmonitor_pager_and_the_config_variables_of_the_account_do_not_run(self):
        other = self.account_config(f"[core]\n\tfsmonitor = {self.program}\n\tpager = {self.program}\n", "other")
        for name, env in (("XDG_CONFIG_HOME", {"XDG_CONFIG_HOME": self.account}),
                          ("GIT_CONFIG_GLOBAL", {"GIT_CONFIG_GLOBAL": other}),
                          ("GIT_CONFIG_COUNT", {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.fsmonitor",
                                                "GIT_CONFIG_VALUE_0": self.program})):
            with self.subTest(source=name), mock.patch.dict(os.environ, env):
                write(self.specs, "f.txt", f"{name}\n")
                done = loop_paths.run_in(self.specs, ["status", "-s"], capture_output=True, text=True, check=False)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertFalse(os.path.exists(self.marker), f"{name} ran a program")

    def test_the_identity_of_the_account_reaches_git_in_the_specs_repo(self):
        self.account_config("[user]\n\tname = Account Person\n\temail = person@example.com\n\tuseConfigOnly = true\n")
        done = loop_paths.run_in(self.specs, ["var", "GIT_AUTHOR_IDENT"], capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(done.stdout.startswith("Account Person <person@example.com>"), done.stdout)
        self.assertEqual(loop_paths.run_git(self.specs, "config", "--get", "user.useconfigonly")[1], "true")

    def test_the_specs_repos_own_identity_wins_over_the_account(self):
        self.account_config("[user]\n\tname = Account Person\n\temail = person@example.com\n")
        self.git("config", "user.name", "Repo Person", repo=self.specs)
        done = loop_paths.run_in(self.specs, ["var", "GIT_AUTHOR_IDENT"], capture_output=True, text=True, check=False)
        self.assertTrue(done.stdout.startswith("Repo Person <person@example.com>"), done.stdout)

    def test_an_includeif_of_the_account_for_the_clone_still_gives_the_identity(self):
        included = self.account_config("[user]\n\tname = Included\n\temail = included@example.com\n", "included")
        self.account_config(f'[includeIf "gitdir:{self.specs}/"]\n\tpath = {included}\n')
        done = loop_paths.run_in(self.specs, ["var", "GIT_AUTHOR_IDENT"], capture_output=True, text=True, check=False)
        self.assertTrue(done.stdout.startswith("Included <included@example.com>"), done.stdout)

    def test_nothing_but_the_allow_list_of_the_account_reaches_git(self):
        self.account_config(f"[user]\n\tname = A\n\temail = a@example.com\n[credential]\n\thelper = /x/helper\n"
                            f"[core]\n\teditor = {self.program}\n\tautocrlf = input\n"
                            f"[engineeringloop]\n\tdryrun = true\n\tsandbox = /\n[http]\n\tproxy = http://x.invalid\n"
                            f"[url \"file:///x/\"]\n\tinsteadOf = file:///y/\n")
        passed = loop_paths.account_args(loop_paths.specs_top(self.specs))
        self.assertEqual(sorted(passed[1::2]), ["core.autocrlf=input", "user.email=a@example.com", "user.name=A"])
        for key in ("credential.helper", "core.editor", "engineeringloop.dryrun", "http.proxy", "url."):
            self.assertEqual(loop_paths.run_git(self.specs, "config", "--get-regexp", f"^{key}")[0], 1, key)


    def test_a_built_in_credential_helper_and_the_gh_form_pass_in_the_order_given(self):
        self.account_config("[credential]\n\thelper = store\n\thelper =\n\thelper = cache\n"
                            "\thelper = !gh auth git-credential\n\thelper = osxkeychain\n"
                            "[credential \"https://example.invalid\"]\n\thelper = manager\n\thelper = libsecret\n")
        passed = loop_paths.account_args(loop_paths.specs_top(self.specs))
        self.assertEqual(passed[1::2], ["credential.helper=store", "credential.helper=", "credential.helper=cache",
                                        "credential.helper=!gh auth git-credential", "credential.helper=osxkeychain",
                                        "credential.https://example.invalid.helper=manager",
                                        "credential.https://example.invalid.helper=libsecret"])
        self.assertEqual(loop_paths.run_git(self.specs, "config", "--get-all", "credential.helper")[1].splitlines(),
                         ["store", "", "cache", "!gh auth git-credential", "osxkeychain"])

    def test_a_path_helper_a_program_and_a_shell_helper_are_dropped_and_run_nothing(self):
        for helper in (self.program, f"!{self.program}", "!sh -c 'echo ran > \"$MARKER\"'", "store --file=/x", "!gh auth x",
                       "manager-extra", f"{self.program} get"):
            with self.subTest(helper=helper):
                self.account_config(f"[credential]\n\thelper = {helper}\n[user]\n\tname = A\n\temail = a@example.com\n")
                loop_paths.ACCOUNT.clear()
                loop_paths.REPORTED.clear()
                passed = loop_paths.account_args(loop_paths.specs_top(self.specs))
                self.assertEqual([word for word in passed if word.startswith("credential")], [])
                self.assertEqual(loop_paths.run_git(self.specs, "config", "--get-all", "credential.helper")[0], 1)
                done = loop_paths.run_in(self.specs, ["credential", "fill"], input="protocol=https\nhost=example.invalid\n\n",
                                         capture_output=True, text=True, check=False,
                                         env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
                self.assertNotEqual(done.returncode, 0)
                self.assertFalse(os.path.exists(self.marker), "a credential helper ran")

    def test_the_gh_helper_form_with_a_trailing_space_passes_as_given(self):
        self.account_config("[credential]\n\thelper = \"!gh auth git-credential \"\n")
        passed = loop_paths.account_args(loop_paths.specs_top(self.specs))
        self.assertEqual(passed[1::2], ["credential.helper=!gh auth git-credential "])

    def test_every_dropped_key_is_reported_once_by_name_without_its_value(self):
        import io
        self.account_config("[credential]\n\thelper = /secret/path/helper\n[http]\n\tproxy = http://user:pw@x.invalid\n"
                            "[url \"ssh://x/\"]\n\tinsteadOf = https://x/\n")
        self.git("remote", "add", "origin", "https://x.invalid/specs.git", repo=self.specs)
        for _ in range(2):
            loop_paths.ACCOUNT.clear()
            seen = io.StringIO()
            with mock.patch.object(sys, "stderr", seen):
                loop_paths.account_args(loop_paths.specs_top(self.specs))
            text = seen.getvalue()
            if _ == 0:
                for name in ("credential.helper", "http.proxy", "url.ssh://x/.insteadof"):
                    self.assertIn(name, text)
                self.assertNotIn("secret", text)
                self.assertNotIn("pw", text)
            else:
                self.assertEqual(text, "")  # once for the process

    def notice(self):
        """Return what account_args prints on stderr for the specs repo, as a fresh process would."""
        import io
        loop_paths.ACCOUNT.clear()
        loop_paths.REPORTED.clear()
        seen = io.StringIO()
        with mock.patch.object(sys, "stderr", seen):
            loop_paths.account_args(loop_paths.specs_top(self.specs))
        return seen.getvalue()

    def test_ordinary_settings_print_no_notice_even_with_a_remote(self):
        self.account_config("[http]\n\tproxyauthmethod = basic\n[core]\n\tcheckstat = minimal\n\ttrustctime = false\n"
                            "[push]\n\tnegotiate = true\n")
        self.git("remote", "add", "origin", "https://x.invalid/specs.git", repo=self.specs)
        self.assertEqual(self.notice(), "")

    def test_a_credential_route_prints_no_notice_when_the_specs_repo_has_no_remote(self):
        self.account_config("[credential]\n\thelper = /secret/path/helper\n")
        self.assertEqual(self.notice(), "")

    def test_a_credential_route_is_named_once_for_a_run_across_processes(self):
        self.account_config("[credential]\n\thelper = /secret/path/helper\n")
        self.git("remote", "add", "origin", "https://x.invalid/specs.git", repo=self.specs)
        self.addCleanup(lambda: os.path.exists(self.stamp()) and os.remove(self.stamp()))
        self.assertIn("credential.helper", self.notice())
        self.assertEqual(self.notice(), "")  # a second process of the same run

    def stamp(self):
        """Return the stamp file of the credential.helper notice for the specs repo."""
        top = os.path.realpath(loop_paths.specs_top(self.specs))
        return loop_paths.notice_stamp("dropped", top, "credential.helper")

    def test_a_system_with_neither_dir_fd_nor_the_windows_calls_stops_the_snapshot_with_one_line(self):
        import loop_paths_below
        with mock.patch.object(loop_paths_below, "IMPL", None):
            with self.assertRaises(loop_paths.NotSet) as stopped:
                loop_paths.need_dir_fd()
        self.assertIn("neither dir_fd nor the Windows file calls", str(stopped.exception))
        loop_paths.need_dir_fd()  # here dir_fd works: nothing is raised
        with mock.patch.object(os, "open", lambda *args, **kwargs: None):  # a wrapped os.open is not a missing dir_fd
            loop_paths.need_dir_fd()

    def test_the_windows_calls_alone_are_enough_for_the_snapshot(self):
        import loop_paths_below
        with mock.patch.object(loop_paths_below, "IMPL", object()):
            loop_paths.need_dir_fd()

    def test_no_file_lock_prints_one_line_once_per_run_and_a_lock_prints_nothing(self):
        import io
        seen = io.StringIO()
        stamp = loop_paths.notice_stamp("no-lock")
        if os.path.exists(stamp):
            os.remove(stamp)
        self.addCleanup(lambda: os.path.exists(stamp) and os.remove(stamp))
        with mock.patch.object(loop_paths_below, "fcntl", None), mock.patch.object(loop_paths_below, "msvcrt", None), \
                mock.patch.object(sys, "stderr", seen):
            self.assertIsNone(loop_paths.take_lock(self.specs, "commit"))
            self.assertIsNone(loop_paths.take_lock(self.specs, "commit"))
            self.assertIsNone(loop_paths.take_lock(self.specs, "status"))
        self.assertEqual(seen.getvalue().count("no file lock"), 1, seen.getvalue())

    def test_the_windows_lock_is_taken_waits_while_held_and_prints_nothing(self):
        import io
        calls = []

        class Locks:
            LK_NBLCK = 2

            @staticmethod
            def locking(descriptor, mode, size):
                calls.append((mode, size))
                if len(calls) < 3:
                    raise OSError("held")  # another process holds it for the first two tries

        seen = io.StringIO()
        with mock.patch.object(loop_paths_below, "fcntl", None), mock.patch.object(loop_paths_below, "msvcrt", Locks), \
                mock.patch.object(sys, "stderr", seen):
            descriptor = loop_paths.take_lock(self.specs, "commit")
            self.assertIsNotNone(descriptor)
            os.close(descriptor)
            self.assertIsNone(loop_paths.take_lock(self.specs, "status"))  # a reader takes none
        self.assertEqual(calls, [(2, 1)] * 3)
        self.assertEqual(seen.getvalue(), "")

    @SYMLINKS
    def test_a_git_folder_is_inside_the_repo_named_by_another_spelling_of_the_same_folder_on_windows_only(self):
        """A temporary folder comes by its 8.3 name on Windows while the git folder is resolved: a link stands for it."""
        import loop_paths_files
        link = os.path.join(tempfile.mkdtemp(), "short")
        self.addCleanup(os.rmdir, os.path.dirname(link))
        os.symlink(self.specs, link)
        self.addCleanup(os.remove, link)
        place = os.path.join(os.path.realpath(self.specs), ".git")
        self.assertTrue(loop_paths_files.within(place, link, windows=True))
        self.assertFalse(loop_paths_files.within(place, link, windows=False))  # elsewhere nothing is loosened
        self.assertFalse(loop_paths_files.within(os.path.dirname(place) + "-x/.git", link, windows=True))
        self.assertFalse(loop_paths_files.within(os.path.dirname(self.specs), link, windows=True))


if __name__ == "__main__":
    unittest.main()
