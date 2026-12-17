"""Tests for loop_features.py: layout 2 (specs/[project]/[split]/[feature]/): add, list, show, move, drop, recover."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unicodedata
from unittest import mock

from helpers import SCRIPTS, RepoCase, run_script, write, allow_remote

sys.path.insert(0, SCRIPTS)
import loop_features  # noqa: E402
import loop_features_git  # noqa: E402
import loop_features_reserve  # noqa: E402
import loop_features_state  # noqa: E402
import loop_paths  # noqa: E402

NAME = "demo"
PARTS = (loop_features_git, loop_features_state, loop_features_reserve, loop_features)


@contextlib.contextmanager
def patch_moved(name, *args, **kwargs):
    """Patch a name loop_features moved, in every module that now calls it (one patch of the old one module)."""
    with contextlib.ExitStack() as stack:
        callers = [stack.enter_context(mock.patch.object(part, name, *args, **kwargs))
                   for part in PARTS if hasattr(part, name)]
        assert callers, name
        yield


HOSTILE_FORMS = {"ESC": "\x1b[2J", "BEL": "\x07", "NEL": "\x85", "CSI": "\x9b", "ZWSP": "\u200b", "RLO": "\u202e",
                 "LRI": "\u2066", "newline": "\nforged-row  release-9  merged  approved  -"}


class Features(RepoCase):
    """A production repo, a specs repo with a bare remote, a second clone of it, and the person's settings folder."""

    def setUp(self):
        """Create the specs repo with a remote and a second clone; save the specs link for the production repo."""
        super().setUp()
        self.specs, _ = self.specs_repo()
        self.project = os.path.join(self.specs, NAME)
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.env = {"ENGINEERING_LOOP_HOME": home.name, "ENGINEERING_LOOP_SPECS": ""}
        remote = tempfile.TemporaryDirectory()
        self.addCleanup(remote.cleanup)
        self.remote = os.path.realpath(remote.name)
        self.git("init", "-q", "--bare", "-b", "main", repo=self.remote)
        allow_remote(self.remote, home.name)
        self.git("remote", "add", "origin", self.remote, repo=self.specs)
        self.git("push", "-q", "-u", "origin", "main", repo=self.specs)
        clone = tempfile.TemporaryDirectory()
        self.addCleanup(clone.cleanup)
        self.clone = os.path.realpath(clone.name)
        self.git("clone", "-q", self.remote, self.clone, repo=self.specs)
        for repo in (self.specs, self.clone):
            self.git("config", "user.name", "Test", repo=repo)
            self.git("config", "user.email", "test@example.com", repo=repo)
        self.assertEqual(run_script("loop_paths.py", "set", "--specs", self.specs, "--name", NAME, "--repo", self.repo,
                                    env=self.env)[0], 0)

    def features(self, *args, specs=None):
        """Run loop_features.main in this process; return (exit code, stdout, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, self.env), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = loop_features.main([*args, "--repo", self.repo, "--specs", specs or self.specs])
        return code, out.getvalue(), err.getvalue()

    def ok(self, *args, specs=None):
        """Run a command that must succeed; return its stdout."""
        code, out, err = self.features(*args, specs=specs)
        self.assertEqual(code, 0, err)
        return out

    def paths(self, specs=None):
        """Return the resolved paths of the project in a specs clone."""
        with mock.patch.dict(os.environ, self.env):
            return loop_paths.locate(self.repo, specs or self.specs)

    def where(self, *parts, specs=None):
        """Return a path under the project folder of a specs clone."""
        return os.path.join(specs or self.specs, NAME, *parts)

    def read(self, path):
        """Return a file's text."""
        with open(path, encoding="utf-8") as handle:
            return handle.read()

    def remote_files(self):
        """Return the files the bare remote holds on main."""
        return self.git("ls-tree", "-r", "--name-only", "main", repo=self.remote).splitlines()

    def status(self, split, text):
        """Write a split's status.json."""
        write(self.where(split), "status.json", json.dumps(text))

    def mark_pushed_branch(self, name):
        """Give the production repo an origin that holds loop/[name]."""
        origin = tempfile.TemporaryDirectory()
        self.addCleanup(origin.cleanup)
        self.git("init", "-q", "--bare", "-b", "main", repo=origin.name)
        allow_remote(origin.name, self.env["ENGINEERING_LOOP_HOME"])
        self.git("remote", "add", "origin", origin.name)
        self.git("push", "-q", "origin", f"main:refs/heads/loop/{name}")


class Splits(Features):
    """Creating splits and the layout marker."""

    def test_first_split_is_release_1_and_writes_the_marker_and_split_md(self):
        out = self.ok("split", "add")
        self.assertIn("split: release-1", out)
        self.assertEqual(self.read(self.where(".layout")), "specs-layout: 2\n")
        self.assertEqual(self.read(self.where("release-1", "split.md")), "kind: project\n")
        self.assertIn(f"{NAME}/release-1/split.md", self.remote_files())
        self.assertIn(f"{NAME}/.layout", self.remote_files())
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=no", repo=self.specs), "")

    def test_the_default_name_is_the_highest_release_plus_one(self):
        self.ok("split", "add", "--name", "release-4")
        self.assertIn("split: release-5", self.ok("split", "add"))

    def test_single_split_is_named_single_and_has_kind_single(self):
        self.assertIn("split: single", self.ok("split", "add", "--single"))
        self.assertEqual(loop_paths.split_kind(self.where("single")), "single")
        self.assertEqual(self.features("split", "add", "--single")[0], 2)

    def test_a_split_name_is_checked(self):
        for bad in ("Release 1", "x" * 41, "checks", "repair-1", "-a", "2025-h1", "003-old"):
            code, _, err = self.features("split", "add", f"--name={bad}")
            self.assertEqual(code, 2, bad)
            self.assertIn("not a split name", err)

    def test_a_split_may_not_take_a_feature_name_and_a_feature_not_a_split_name(self):
        self.ok("add", "--name", "payments")
        code, _, err = self.features("split", "add", "--name", "payments")
        self.assertEqual(code, 2)
        self.assertIn("already a split or a feature name", err)
        code, _, err = self.features("add", "--name", "release-1")
        self.assertEqual(code, 2)
        self.assertIn("name of a split", err)

    def test_a_layout_1_project_folder_is_refused_and_the_message_names_migrate(self):
        write(self.project, "001-old/spec.md", "x\n")
        code, _, err = self.features("split", "add")
        self.assertEqual(code, 2)
        self.assertIn("layout 1", err)
        self.assertIn("loop_features.py migrate", err)
        self.assertFalse(os.path.exists(self.where(".layout")))

    def test_two_clones_creating_one_split_name_the_second_is_refused(self):
        self.ok("split", "add", "--name", "release-1")
        self.git("pull", "-q", repo=self.clone)
        self.ok("split", "add", "--name", "spare", specs=self.clone)
        code, _, err = self.features("split", "add", "--name", "spare")
        self.assertEqual(code, 2)
        self.assertIn("already a split", err)


class SplitAndFeatureNamesUpstream(Features):
    """A name in the other clone's fetched tree counts, in both directions, before and after a refused push."""

    def test_a_feature_name_is_checked_against_splits_upstream_that_are_not_pulled(self):
        self.ok("split", "add", "--name", "release-b")
        self.git("pull", "-q", repo=self.clone)
        self.ok("split", "add", "--name", "pay", specs=self.clone)
        code, _, err = self.features("add", "--name", "pay", "--split", "release-b")
        self.assertEqual(code, 2)
        self.assertIn("name of a split", err)
        self.assertFalse(any("pay" in f and "feature.md" in f for f in self.remote_files()))

    def test_a_split_name_is_checked_against_features_upstream_that_are_not_pulled(self):
        self.ok("split", "add")
        self.git("pull", "-q", repo=self.clone)
        self.ok("add", "--name", "pay", specs=self.clone)
        code, _, err = self.features("split", "add", "--name", "pay")
        self.assertEqual(code, 2)
        self.assertIn("already a split or a feature name", err)

    def test_a_split_named_like_my_feature_pushed_while_i_was_pushing_reverts_my_reservation(self):
        self.ok("split", "add")
        self.git("pull", "-q", repo=self.clone)
        with patch_moved("fetch"):
            self.ok("split", "add", "--name", "csv-export", specs=self.clone)
            code, _, err = self.features("add", "--name", "csv-export", "--split", "release-1")
        self.assertEqual(code, 2)
        self.assertIn("csv-export", err)
        self.assertFalse(os.path.exists(self.where("release-1", "csv-export")))
        self.assertEqual([f for f in self.remote_files() if "csv-export" in f], [f"{NAME}/csv-export/split.md"])

    def test_recover_reverts_a_local_reservation_whose_name_became_a_split_upstream(self):
        self.ok("split", "add")
        self.git("pull", "-q", repo=self.clone)
        real = loop_features.publish

        def never(*_args):
            """Stop where a crash would."""
            raise loop_paths.Failed("the session ended")
        with patch_moved("publish", never):
            self.assertEqual(self.features("add", "--name", "csv-export")[0], 2)
        self.ok("split", "add", "--name", "csv-export", specs=self.clone)
        self.assertIn("lost csv-export", self.ok("recover"))
        self.assertFalse(os.path.exists(self.where("release-1", "csv-export")))
        self.assertIs(real, loop_features.publish)

    def test_a_split_added_while_a_feature_of_that_name_was_pushed_reverts_the_split(self):
        self.ok("split", "add")
        self.git("pull", "-q", repo=self.clone)
        with patch_moved("fetch"):
            self.ok("add", "--name", "csv-export", specs=self.clone)
            code, _, err = self.features("split", "add", "--name", "csv-export")
        self.assertEqual(code, 2)
        self.assertIn("csv-export", err)
        self.assertFalse(os.path.exists(self.where("csv-export")))


class SplitAddRace(Features):
    """Two clones adding one split name: the loser reverts its own commit and says why, whatever the kind."""

    def race(self, other_args, my_args):
        """The clone adds a split first; this clone, which fetched before that, then adds one of the same name."""
        self.ok("split", "add", "--name", "release-1")
        self.git("pull", "-q", repo=self.clone)
        with patch_moved("fetch"):
            # another commit time: two clones adding at one second would make one and the same commit
            with mock.patch.dict(os.environ, {"GIT_COMMITTER_DATE": "2020-01-01T00:00:00Z"}):
                self.ok("split", "add", *other_args, specs=self.clone)
            return self.features("split", "add", *my_args)

    def test_the_same_kind_of_split_pushed_first_makes_the_loser_refuse_not_succeed(self):
        code, _, err = self.race(("--name", "dup"), ("--name", "dup"))
        self.assertEqual(code, 2)
        self.assertIn("taken: dup is a split upstream", err)
        self.assertEqual(self.read(self.where("dup", "split.md")), "kind: project\n")
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=no", repo=self.specs), "")

    def test_a_different_kind_pushed_first_is_refused_with_a_reason_and_leaves_nothing_local_only(self):
        code, _, err = self.race(("--name", "dup", "--single"), ("--name", "dup"))
        self.assertEqual(code, 2)
        self.assertIn("taken: dup is a split upstream", err)
        self.assertNotIn("did not merge", err)
        self.assertEqual(self.read(self.where("dup", "split.md")), "kind: single\n")
        self.git("fetch", "-q", repo=self.specs)
        self.assertEqual(self.git("diff", "--stat", "origin/main", "--", NAME, repo=self.specs), "")
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=no", repo=self.specs), "")


class Add(Features):
    """Reserving a feature."""

    def test_with_no_split_one_is_created_and_said_so(self):
        out = self.ok("add", "--name", "csv-export")
        self.assertIn("created release-1", out)
        self.assertIn("branch: loop/csv-export", out)
        self.assertTrue(os.path.isfile(self.where("release-1", "csv-export", "feature.md")))
        claim = self.read(self.where("release-1", "csv-export", "claim"))
        self.assertRegex(claim, r"Reserved: production repo .*, branch loop/csv-export\nReservation: [0-9a-f]{32}\n")
        self.assertIn(f"{NAME}/release-1/csv-export/claim", self.remote_files())
        self.assertEqual(self.git("log", "-1", "--format=%s", repo=self.specs),
                         f"chore(loop): {NAME} release-1/csv-export: reserved")

    def test_only_the_reservation_files_are_in_the_reservation_commit(self):
        self.ok("split", "add")
        write(self.specs, "stray.md", "x\n")
        self.git("add", "stray.md", repo=self.specs)
        self.ok("add", "--name", "csv-export")
        self.assertEqual(self.git("show", "--format=", "--name-only", "HEAD", repo=self.specs).splitlines(),
                         [f"{NAME}/release-1/csv-export/claim", f"{NAME}/release-1/csv-export/feature.md"])
        self.assertEqual(self.git("diff", "--cached", "--name-only", repo=self.specs), "stray.md")

    def test_one_open_split_is_the_default_and_several_are_refused_and_listed(self):
        self.ok("split", "add")
        self.assertIn("split: release-1", self.ok("add", "--name", "one-thing"))
        self.ok("split", "add")
        code, _, err = self.features("add", "--name", "two-thing")
        self.assertEqual(code, 2)
        self.assertIn("release-1, release-2", err)
        self.assertFalse(os.path.exists(self.where("release-1", "two-thing")))
        self.assertIn("split: release-2", self.ok("add", "--name", "two-thing", "--split", "release-2"))

    def test_a_shipped_split_takes_no_feature_and_is_not_the_default(self):
        self.ok("split", "add")
        self.ok("split", "add")
        self.status("release-1", {"shipped": {"at": "x"}})
        code, _, err = self.features("add", "--name", "late", "--split", "release-1")
        self.assertEqual((code, "shipped" in err), (2, True))
        self.assertIn("split: release-2", self.ok("add", "--name", "late"))

    def test_a_named_split_that_does_not_exist_is_refused(self):
        self.assertEqual(self.features("add", "--name", "late", "--split", "nowhere")[0], 2)

    def test_bad_names_are_refused_with_the_nearest_valid_name_and_never_applied(self):
        code, _, err = self.features("add", "--name", "Csv Export")
        self.assertEqual(code, 2)
        self.assertIn("nearest valid name: csv-export", err)
        for bad in ("ab", "x" * 49, "-abc", "abc-", "a--b", "é-name", "ABC"):
            self.assertEqual(self.features("add", f"--name={bad}")[0], 2, bad)
        self.assertEqual(loop_paths.feature_dirs(self.paths()), [])

    def test_reserved_names_are_refused(self):
        for name in ("checks", "design", "ref", "project", "features", "shared", "repair-1", "con", "nul", "com1",
                     "lpt9", "prn", "aux"):
            code, _, err = self.features("add", "--name", name)
            self.assertEqual(code, 2, name)
            self.assertIn("reserved", err)

    def test_a_taken_name_is_refused_naming_where_it_lives_and_is_never_suffixed(self):
        self.ok("split", "add")
        self.ok("split", "add")
        self.ok("add", "--name", "csv-export", "--split", "release-1")
        code, _, err = self.features("add", "--name", "csv-export", "--split", "release-2")
        self.assertEqual(code, 2)
        self.assertIn("taken: release-1/csv-export (open)", err)
        self.assertEqual([name for name, _, _ in loop_paths.feature_dirs(self.paths())], ["csv-export"])

    def test_a_name_taken_upstream_in_another_clone_is_refused_by_the_check_after_the_fetch(self):
        self.ok("add", "--name", "csv-export", specs=self.clone)
        code, _, err = self.features("add", "--name", "csv-export")
        self.assertEqual(code, 2)
        self.assertIn("taken: release-1/csv-export (reserved upstream)", err)

    def test_a_name_whose_branch_is_on_origin_is_refused(self):
        self.mark_pushed_branch("csv-export")
        code, _, err = self.features("add", "--name", "csv-export")
        self.assertEqual(code, 2)
        self.assertIn("loop/csv-export exists on origin", err)
        self.assertEqual(self.features("add", "--name", "other-name")[0], 0)

    def test_a_legacy_folder_name_is_a_valid_feature_name(self):
        self.assertEqual(self.features("add", "--name", "003-csv-export")[0], 0)

    def test_a_dropped_feature_keeps_its_name_reserved(self):
        self.ok("add", "--name", "csv-export")
        self.ok("drop", "csv-export")
        code, _, err = self.features("add", "--name", "csv-export")
        self.assertEqual(code, 2)
        self.assertIn("taken: release-1/csv-export (dropped)", err)

    def test_duplicates_in_two_splits_refuse_the_whole_project(self):
        self.ok("split", "add")
        self.ok("split", "add")
        self.ok("add", "--name", "csv-export", "--split", "release-1")
        write(self.where("release-2", "csv-export"), "feature.md", "# x\n")
        with self.assertRaises(loop_paths.Ambiguous) as caught:
            loop_paths.feature_dir(self.paths(), "csv-export")
        self.assertIn("release-1", str(caught.exception))
        self.assertIn("release-2", str(caught.exception))
        for command in (("add", "--name", "other-name", "--split", "release-1"), ("list",), ("show", "csv-export"),
                        ("drop", "csv-export"), ("move", "csv-export", "--to", "release-2")):
            code, _, err = self.features(*command)
            self.assertEqual(code, 2, command)
            self.assertIn("duplicate feature name csv-export", err, command)

    def test_a_crash_between_folder_and_commit_leaves_nothing_behind_when_the_commit_fails(self):
        self.ok("split", "add")
        real = loop_features.settle

        def fail(paths, files, message):
            """Fail the reservation's commit, as a crash would."""
            if "reserved" in message:
                raise loop_paths.Failed("boom")
            return real(paths, files, message)
        with patch_moved("settle", fail):
            self.assertEqual(self.features("add", "--name", "csv-export")[0], 2)
        self.assertFalse(os.path.exists(self.where("release-1", "csv-export")))

    def test_a_commit_that_fails_after_the_files_were_staged_leaves_nothing_staged(self):
        self.ok("split", "add")
        real = loop_paths.must

        def must(paths, what, *args, **kwargs):
            """Stage for real, then fail the commit (no identity, a full disk, a hook)."""
            if what == "commit the files":
                raise loop_paths.Failed("could not commit the files (set user.name and user.email)")
            return real(paths, what, *args, **kwargs)
        before = self.git("status", "--porcelain", repo=self.specs)
        with mock.patch.object(loop_paths, "must", must):
            code, _, err = self.features("add", "--name", "csv-export")
        self.assertEqual(code, 2, err)
        self.assertIn("could not commit", err)
        self.assertFalse(os.path.exists(self.where("release-1", "csv-export")))
        self.assertEqual(self.git("status", "--porcelain", repo=self.specs), before)
        self.assertEqual(self.git("diff", "--cached", "--name-only", repo=self.specs), "")
        self.ok("add", "--name", "csv-export")  # the name is free again, and a plain commit carries nothing stale
        self.assertEqual(self.git("diff", "--cached", "--name-only", repo=self.specs), "")


class Race(Features):
    """Two sessions picking one name: one wins, the other stops, nothing is renumbered or suffixed."""

    def test_the_loser_of_a_refused_push_reverts_its_own_commit_and_refuses_naming_the_winner(self):
        self.ok("split", "add")
        self.git("pull", "-q", repo=self.clone)
        with patch_moved("fetch"):  # the clone fetched before the other pushed
            self.ok("add", "--name", "csv-export", "--split", "release-1", specs=self.clone)
            winner = self.git("show", "main:" + f"{NAME}/release-1/csv-export/claim", repo=self.remote)
            code, _, err = self.features("add", "--name", "csv-export", "--split", "release-1")
        self.assertEqual(code, 2)
        self.assertIn("was reserved first by another session", err)
        self.assertEqual(self.git("show", "main:" + f"{NAME}/release-1/csv-export/claim", repo=self.remote), winner)
        self.assertEqual([name for name, _, _ in loop_paths.feature_dirs(self.paths())], ["csv-export"])
        self.assertEqual(self.read(self.where("release-1", "csv-export", "claim")).strip(), winner.strip())
        self.assertEqual(loop_features.reservations(self.paths()), [])
        self.assertEqual([row["state"] for row in loop_features.rows(self.paths())], ["open"])
        log = self.git("log", "--format=%s", "-3", repo=self.specs).splitlines()
        self.assertTrue(log[0].startswith("Merge") or log[0].startswith("Revert"), log)
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=no", repo=self.specs), "")

    def test_the_loser_in_another_split_is_refused_too(self):
        self.ok("split", "add")
        self.ok("split", "add")
        self.git("pull", "-q", repo=self.clone)
        with patch_moved("fetch"):
            self.ok("add", "--name", "csv-export", "--split", "release-1", specs=self.clone)
            code, _, err = self.features("add", "--name", "csv-export", "--split", "release-2")
        self.assertEqual(code, 2)
        self.assertIn("taken: release-1/csv-export", err)
        self.assertEqual(sorted(name for name in os.listdir(self.where("release-2")) if name != "split.md"), [])
        self.assertEqual([f for f in self.remote_files() if "csv-export" in f],
                         [f"{NAME}/release-1/csv-export/{n}" for n in ("claim", "feature.md")])

    def test_a_push_refused_for_another_reason_is_merged_and_pushed_again(self):
        self.ok("split", "add")
        self.git("pull", "-q", repo=self.clone)
        self.ok("add", "--name", "other-name", specs=self.clone)
        self.ok("add", "--name", "csv-export", "--split", "release-1")
        self.assertIn(f"{NAME}/release-1/csv-export/claim", self.remote_files())
        self.assertIn(f"{NAME}/release-1/other-name/claim", self.remote_files())

    def test_two_processes_adding_one_name_at_once_one_wins_and_none_is_suffixed(self):
        self.ok("split", "add")
        self.git("pull", "-q", repo=self.clone)
        env = {**os.environ, **self.env}
        runs = [subprocess.Popen([sys.executable, os.path.join(SCRIPTS, "loop_features.py"), "add", "--name",
                                  "csv-export", "--repo", self.repo, "--specs", specs], env=env, text=True,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE) for specs in (self.specs, self.clone)]
        done = [(run.returncode, *out) for run, out in ((run, run.communicate()) for run in runs)]
        self.assertEqual(sorted(code for code, _, _ in done), [0, 2], done)
        self.assertEqual([f for f in self.remote_files() if "csv-export" in f],
                         [f"{NAME}/release-1/csv-export/{n}" for n in ("claim", "feature.md")])


class Recover(Features):
    """A reservation committed and not pushed, or a folder never committed."""

    def local_only(self, name, specs=None, split=None):
        """Reserve a name in a clone with the push failing, as a crash between commit and push would."""
        def never(*_args):
            """Stop where a crash would."""
            raise loop_paths.Failed("the session ended")
        with patch_moved("publish", never):
            self.assertEqual(self.features("add", "--name", name, *(["--split", split] if split else []),
                                           specs=specs)[0], 2)

    def test_a_reservation_that_was_never_pushed_shows_as_unpushed_and_recover_pushes_it(self):
        self.ok("split", "add")
        self.local_only("csv-export")
        self.assertNotIn(f"{NAME}/release-1/csv-export/claim", self.remote_files())
        rows = loop_features.rows(self.paths())
        self.assertEqual([(row["feature"], row["state"]) for row in rows], [("csv-export", "unpushed")])
        self.assertIn("pushed the reservation of release-1/csv-export", self.ok("recover"))
        self.assertIn(f"{NAME}/release-1/csv-export/claim", self.remote_files())
        self.assertEqual(self.ok("recover"), "nothing to recover\n")

    def test_the_same_name_is_refused_again_in_the_clone_that_holds_it_unpushed(self):
        self.ok("split", "add")
        self.local_only("csv-export")
        with patch_moved("recover", lambda *_a, **_k: []):
            code, _, err = self.features("add", "--name", "csv-export")
        self.assertEqual(code, 2)
        self.assertIn("taken: release-1/csv-export (unpushed)", err)

    def test_add_list_and_move_run_recover_first(self):
        self.ok("split", "add")
        self.local_only("csv-export")
        self.ok("list")
        self.assertIn(f"{NAME}/release-1/csv-export/claim", self.remote_files())
        self.local_only("other-name")
        self.ok("add", "--name", "third-name")
        self.assertIn(f"{NAME}/release-1/other-name/claim", self.remote_files())

    def test_recover_reverts_a_local_reservation_another_session_won_and_reports_the_loss(self):
        self.ok("split", "add")
        self.git("pull", "-q", repo=self.clone)
        self.local_only("csv-export")
        self.ok("add", "--name", "csv-export", specs=self.clone)
        winner = self.git("show", "main:" + f"{NAME}/release-1/csv-export/claim", repo=self.remote)
        out = self.ok("recover")
        self.assertIn("lost csv-export", out)
        self.assertEqual(self.read(self.where("release-1", "csv-export", "claim")).strip(), winner.strip())
        self.assertEqual(self.git("show", "main:" + f"{NAME}/release-1/csv-export/claim", repo=self.remote), winner)
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=no", repo=self.specs), "")

    def test_an_untracked_folder_with_only_claim_and_feature_md_is_removed(self):
        self.ok("split", "add")
        write(self.where("release-1", "half-made"), "claim", "Reserved: x\n")
        write(self.where("release-1", "half-made"), "feature.md", "# x\n")
        write(self.where("release-1", "kept"), "claim", "Reserved: x\n")
        write(self.where("release-1", "kept"), "feature.md", "# x\n")
        write(self.where("release-1", "kept"), "spec.md", "mine\n")
        self.assertIn("removed release-1/half-made", self.ok("recover"))
        self.assertFalse(os.path.exists(self.where("release-1", "half-made")))
        self.assertTrue(os.path.isfile(self.where("release-1", "kept", "spec.md")))

    def test_with_no_remote_the_commit_is_the_reservation_and_recover_does_nothing(self):
        self.git("remote", "remove", "origin", repo=self.specs)
        self.ok("split", "add")
        self.ok("add", "--name", "csv-export")
        self.assertEqual(self.ok("recover"), "nothing to recover\n")
        self.assertEqual([r["state"] for r in loop_features.rows(self.paths())], ["open"])

    def test_list_still_works_when_recover_cannot_reach_the_remote(self):
        self.ok("split", "add")
        self.local_only("csv-export")
        self.git("remote", "set-url", "origin", os.path.join(self.remote, "gone"), repo=self.specs)
        loop_paths.ANCHORS.clear()  # the person changed the config on purpose; the steps run in this one process
        code, out, err = self.features("list")
        self.assertEqual(code, 0, err)
        self.assertIn("csv-export", out)
        self.assertIn("unpushed", out)
        self.assertIn("recover did not finish", err)


class ListShow(Features):
    """The view of the project: list, show, state, approval."""

    def setUp(self):
        """Two splits and three features."""
        super().setUp()
        self.ok("split", "add")
        self.ok("split", "add")
        self.ok("add", "--name", "csv-export", "--split", "release-1")
        self.ok("add", "--name", "bug-fix-login", "--split", "release-1")
        self.ok("add", "--name", "dark-mode", "--split", "release-2")

    def test_list_shows_every_feature_with_its_split_state_and_approval(self):
        out = self.ok("list")
        lines = [line.split() for line in out.splitlines()]
        self.assertEqual(lines[0], ["feature", "split", "state", "approved", "overlaps"])
        self.assertEqual(sorted(lines[1:]), sorted([["bug-fix-login", "release-1", "open", "no", "-"],
                                                    ["csv-export", "release-1", "open", "no", "-"],
                                                    ["dark-mode", "release-2", "open", "no", "-"]]))

    def hostile_split(self, form):
        """Write a split folder whose name holds the form, with one feature in it; return (split name, feature name)."""
        bad, feature = "s" + HOSTILE_FORMS[form] + "x", "hostile-" + form.lower()
        folder = os.path.join(self.project, bad)
        write(folder, "split.md", "kind: project\n")
        write(folder, f"{feature}/feature.md", f"# Feature: {feature}\n")
        return bad, feature

    def test_a_hostile_split_name_is_escaped_in_list_and_show(self):
        """ESC, BEL, NEL, CSI, ZWSP, RLO, LRI and a newline in a split folder's name never reach the table raw."""
        for form, hostile in HOSTILE_FORMS.items():
            with self.subTest(form=form):
                bad, feature = self.hostile_split(form)
                for text in (self.ok("list", "--split", bad), self.ok("show", feature)):
                    for char in [one for one in hostile if unicodedata.category(one) in ("Cc", "Cf")]:
                        self.assertNotIn(char, text.replace("\n", ""))
                    self.assertEqual([line for line in text.splitlines() if line.startswith("forged-row")], [])
                self.assertEqual(len(self.ok("list", "--split", bad).splitlines()), 2)
                self.assertEqual(json.loads(self.ok("list", "--split", bad, "--json"))[0]["split"], bad)

    def test_plain_names_print_unchanged(self):
        """A split and a feature name made of letters, digits and hyphens are printed as they are."""
        for name in ("release-1", "csv-export", "x" * 70):
            self.assertEqual(loop_features.shown(name), name)

    def test_list_takes_a_split_and_prints_json(self):
        rows = json.loads(self.ok("list", "--split", "release-2", "--json"))
        self.assertEqual(rows, [{"approved": "no", "feature": "dark-mode", "overlaps": [], "split": "release-2",
                                 "state": "open"}])

    def test_state_comes_from_the_tree_and_the_splits_status_json(self):
        self.status("release-1", {"items": {"csv-export": {"state": "merged", "overlaps": ["bug-fix-login"]},
                                            "bug-fix-login": {"state": "parked"}}})
        self.status("release-2", {"shipped": {"at": "x"}})
        self.ok("drop", "dark-mode")
        rows = {row["feature"]: row for row in json.loads(self.ok("list", "--json"))}
        self.assertEqual({name: row["state"] for name, row in rows.items()},
                         {"csv-export": "merged", "bug-fix-login": "parked", "dark-mode": "dropped"})
        self.assertEqual(rows["csv-export"]["overlaps"], ["bug-fix-login"])

    def test_open_hides_delivered_shipped_and_dropped(self):
        self.status("release-1", {"items": {"csv-export": {"state": "merged"}, "bug-fix-login": {"state": "failed"}}})
        self.ok("drop", "dark-mode")
        names = [row["feature"] for row in json.loads(self.ok("list", "--open", "--json"))]
        self.assertEqual(names, ["bug-fix-login"])
        self.status("release-1", {"shipped": {"at": "x"}})
        self.assertEqual(json.loads(self.ok("list", "--open", "--json")), [])

    def test_a_feature_with_a_live_run_claim_is_running(self):
        self.status("release-1", {"runs": {"csv-export": {"pid": os.getpid(), "start": None}}})
        rows = {row["feature"]: row["state"] for row in json.loads(self.ok("list", "--json"))}
        self.assertEqual(rows["csv-export"], "running")
        self.status("release-1", {"runs": {"csv-export": {"pid": 2 ** 22 + 12345, "start": None}}})
        rows = {row["feature"]: row["state"] for row in json.loads(self.ok("list", "--json"))}
        self.assertEqual(rows["csv-export"], "open")

    def test_approval_is_yes_only_when_the_feature_names_the_splits_current_approved_content(self):
        files = {"brief.md": "a" * 64}
        write(self.where("release-1"), "approval.json", json.dumps({"files": files, "by": "x", "at": "1"}))
        content = loop_paths.approved_content(self.where("release-1", "approval.json"))
        write(self.where("release-1", "csv-export"), "approval.json", json.dumps({"split_content": content}))
        write(self.where("release-1", "bug-fix-login"), "approval.json", json.dumps({"split_content": "0" * 64}))
        rows = {row["feature"]: row["approved"] for row in json.loads(self.ok("list", "--json"))}
        self.assertEqual(rows, {"csv-export": "yes", "bug-fix-login": "stale", "dark-mode": "no"})
        write(self.where("release-1"), "approval.json", json.dumps({"files": files, "by": "y", "at": "2"}))
        self.assertEqual({row["feature"]: row["approved"] for row in json.loads(self.ok("list", "--json"))}
                         ["csv-export"], "yes")
        write(self.where("release-1"), "approval.json", json.dumps({"files": {"brief.md": "b" * 64}}))
        self.assertEqual({row["feature"]: row["approved"] for row in json.loads(self.ok("list", "--json"))}
                         ["csv-export"], "stale")

    def test_a_single_split_has_no_approval(self):
        self.ok("split", "add", "--single")
        self.ok("add", "--name", "one-off", "--split", "single")
        rows = {row["feature"]: row["approved"] for row in json.loads(self.ok("list", "--json"))}
        self.assertEqual(rows["one-off"], "n/a")

    def test_show_prints_the_folder_split_branch_state_and_approval(self):
        shown = dict(line.split(": ", 1) for line in self.ok("show", "csv-export").splitlines())
        self.assertEqual(shown, {"feature": "csv-export", "split": "release-1", "kind": "project",
                                 "feature folder": self.where("release-1", "csv-export"),
                                 "branch": "loop/csv-export", "state": "open", "approval": "no"})
        self.assertEqual(self.features("show", "nothing-here")[0], 2)



class Move(Features):
    """Moving a feature before it first runs."""

    def setUp(self):
        """Two project splits and one feature in the first."""
        super().setUp()
        self.ok("split", "add")
        self.ok("split", "add")
        self.ok("add", "--name", "csv-export", "--split", "release-1")

    def refused(self, text, *args):
        """Run a move that must be refused with this text; the feature must not have moved."""
        code, _, err = self.features("move", "csv-export", "--to", *(args or ("release-2",)))
        self.assertEqual(code, 2)
        self.assertIn(text, err)
        self.assertTrue(os.path.isdir(self.where("release-1", "csv-export")))

    def test_a_move_keeps_the_name_the_branch_and_the_claim_and_is_one_commit_pushed(self):
        before = self.read(self.where("release-1", "csv-export", "claim"))
        out = self.ok("move", "csv-export", "--to", "release-2")
        self.assertIn("moved: csv-export from release-1 to release-2", out)
        self.assertFalse(os.path.exists(self.where("release-1", "csv-export")))
        self.assertEqual(self.read(self.where("release-2", "csv-export", "claim")), before)
        self.assertIn(f"{NAME}/release-2/csv-export/feature.md", self.remote_files())
        self.assertNotIn(f"{NAME}/release-1/csv-export/feature.md", self.remote_files())
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=no", repo=self.specs), "")
        self.assertEqual(self.git("log", "-1", "--format=%s", repo=self.specs),
                         f"chore(loop): {NAME} csv-export: moved release-1 to release-2")

    def test_a_moved_features_approval_no_longer_matches_the_new_split(self):
        files = {"brief.md": "a" * 64}
        for split, digest in (("release-1", "a"), ("release-2", "b")):
            write(self.where(split), "approval.json", json.dumps({"files": {"brief.md": digest * 64}}))
        content = loop_paths.approved_content(self.where("release-1", "approval.json"))
        write(self.where("release-1", "csv-export"), "approval.json", json.dumps({"split_content": content}))
        self.assertEqual(json.loads(self.ok("list", "--json"))[0]["approved"], "yes")
        self.ok("move", "csv-export", "--to", "release-2")
        self.assertEqual(json.loads(self.ok("list", "--json"))[0]["approved"], "stale")
        self.assertEqual(files, {"brief.md": "a" * 64})

    def test_refusals(self):
        self.refused("no split nowhere", "nowhere")
        self.refused("in release-1 already", "release-1")
        self.status("release-1", {"runs": {"csv-export": {"pid": os.getpid(), "start": None}}})
        self.refused("live run claim in release-1")
        self.status("release-1", {})
        self.status("release-2", {"runs": {"csv-export": {"pid": os.getpid(), "start": None}}})
        self.refused("live run claim in release-2")
        self.status("release-2", {})
        for state in ("merged", "failed", "parked"):
            self.status("release-1", {"items": {"csv-export": {"state": state}}})
            self.refused(f"it is {state} in release-1")
        self.status("release-1", {})
        self.status("release-2", {"shipped": {"at": "x"}})
        self.refused("release-2 is shipped")
        self.status("release-2", {})
        self.ok("split", "add", "--single")
        self.refused("not the same kind", "single")
        self.mark_pushed_branch("csv-export")
        self.refused("loop/csv-export is pushed")

    def test_a_split_in_another_clone_is_found_after_the_fetch(self):
        self.ok("split", "add", "--name", "release-3", specs=self.clone)
        self.assertEqual(self.features("move", "csv-export", "--to", "release-3")[0], 2)


class Drop(Features):
    """Dropping a feature: the folder and the name stay."""

    def test_drop_marks_the_feature_and_keeps_the_folder_and_pushes_it(self):
        self.ok("add", "--name", "csv-export")
        self.assertIn("dropped: release-1/csv-export", self.ok("drop", "csv-export"))
        text = self.read(self.where("release-1", "csv-export", "feature.md"))
        self.assertTrue(text.endswith("\ndropped: yes\n"))
        self.assertEqual(self.git("show", "main:" + f"{NAME}/release-1/csv-export/feature.md", repo=self.remote), text.strip())
        self.assertEqual(json.loads(self.ok("list", "--json"))[0]["state"], "dropped")
        self.assertEqual(self.ok("drop", "csv-export"), "csv-export is dropped already\n")

    def test_a_live_run_claim_refuses_the_drop(self):
        self.ok("add", "--name", "csv-export")
        self.status("release-1", {"runs": {"csv-export": {"pid": os.getpid(), "start": None}}})
        code, _, err = self.features("drop", "csv-export")
        self.assertEqual((code, "live run claim" in err), (2, True))
        self.assertNotIn("dropped", self.read(self.where("release-1", "csv-export", "feature.md")))

    def test_an_unknown_feature_is_refused(self):
        self.assertEqual(self.features("drop", "nothing-here")[0], 2)


class QuotedPathsUpstream(Features):
    """A split folder name with a non-ASCII or control byte is read back from git exactly: git quotes such a path
    unless asked for NUL-separated names, and a parser that read nothing let a duplicate reservation through.
    Each name runs in its own test, so one name's leftovers never decide another's verdict."""

    NAMES = {"non_ascii": "s\u00e9x", "esc": "s\x1bx", "tab": "s\tx"}

    def push_split(self, bad, feature="pay"):
        """Another clone pushes a split of this name holding a feature; this clone fetches it, nothing more."""
        self.git("pull", "-q", repo=self.clone)
        write(os.path.join(self.clone, NAME, bad), "split.md", "kind: project\n")
        write(os.path.join(self.clone, NAME, bad, feature), "feature.md", f"# Feature: {feature}\n")
        write(os.path.join(self.clone, NAME, bad, feature), "claim", "Reservation: " + "a" * 32 + "\n")
        self.git("add", "-A", repo=self.clone)
        self.git("commit", "-q", "-m", "split", repo=self.clone)
        self.git("push", "-q", repo=self.clone)
        self.git("fetch", "-q", repo=self.specs)

    def check_upstream_where(self, bad):
        """upstream_where, on a real fetched tree, returns the feature and the split under their real names."""
        self.push_split(bad)
        features, splits = loop_features.upstream_where(self.paths())
        self.assertEqual(features, {"pay": [bad]})
        self.assertEqual(splits, {bad})

    def check_add_refused(self, bad):
        """add --name of a feature an upstream split of this name holds exits 2 and makes no reservation."""
        self.ok("split", "add")
        self.push_split(bad)
        code, _, err = self.features("add", "--name", "pay", "--split", "release-1")
        self.assertEqual(code, 2, err)
        self.assertFalse(os.path.exists(self.where("release-1", "pay")))

    def check_reservations(self, bad):
        """reservations lists an unpushed reservation commit whose split folder has such a name."""
        write(os.path.join(self.specs, NAME, bad), "split.md", "kind: project\n")
        write(os.path.join(self.specs, NAME, bad, "mine"), "feature.md", "# Feature: mine\n")
        write(os.path.join(self.specs, NAME, bad, "mine"), "claim", "Reservation: " + "b" * 32 + "\n")
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "reserve", repo=self.specs)
        self.assertEqual([(split, name) for _, split, name in loop_features.reservations(self.paths())],
                         [(bad, "mine")])


for _label in QuotedPathsUpstream.NAMES:
    for _check, _what in (("check_upstream_where", "upstream_where_reads"), ("check_add_refused", "add_refuses"),
                          ("check_reservations", "reservations_finds")):
        def _test(self, _check=_check, _label=_label):
            """Run one check on one name."""
            getattr(self, _check)(self.NAMES[_label])
        _test.__name__ = f"test_{_what}_a_{_label}_split_name"
        setattr(QuotedPathsUpstream, _test.__name__, _test)

class HostileNames(Features):
    """Every name `loop_features` prints, to stdout or stderr, is escaped: a hostile split folder cannot forge a line."""

    def setUp(self):
        """Two plain splits, one feature in the first."""
        super().setUp()
        self.ok("split", "add")
        self.ok("split", "add")
        self.ok("add", "--name", "csv-export", "--split", "release-1")

    def commit_split(self, form, feature=None, specs=None, status=None):
        """Commit a split folder named with the form (and a feature in it) in a specs clone; return the split name."""
        bad, specs = "s" + HOSTILE_FORMS[form] + "x", specs or self.specs
        folder = os.path.join(specs, NAME, bad)
        write(folder, "split.md", "kind: project\n")
        if feature:
            write(folder, f"{feature}/feature.md", f"# Feature: {feature}\n")
            write(folder, f"{feature}/claim", "Reserved: production repo x, branch loop/x\nReservation: " + "a" * 32 + "\n")
        if status is not None:
            write(folder, "status.json", json.dumps(status))
        self.git("add", "-A", repo=specs)
        self.git("commit", "-q", "-m", "hostile split", repo=specs)
        return bad

    def assert_plain(self, form, *texts):
        """No text holds a control or format character of the form, and no line starts with the forged row."""
        for text in texts:
            for char in [one for one in HOSTILE_FORMS[form] if unicodedata.category(one) in ("Cc", "Cf")]:
                self.assertNotIn(char, text.replace("\n", ""))
            self.assertEqual([line for line in text.splitlines() if line.startswith("forged-row")], [])

    def refusal(self, *args):
        """Run a command that must be refused; return the refusal's text as the command raises it, before main escapes."""
        with (mock.patch.dict(os.environ, self.env), contextlib.redirect_stdout(io.StringIO()),
              self.assertRaises((loop_paths.NotSet, loop_paths.Failed)) as raised):
            loop_features.run([*args, "--repo", self.repo, "--specs", self.specs])
        return str(raised.exception)

    def test_drop_prints_the_split_escaped(self):
        """drop names the split of a dropped feature escaped."""
        for form in HOSTILE_FORMS:
            with self.subTest(form=form):
                self.commit_split(form, "dropme-" + form.lower())
                self.assert_plain(form, self.ok("drop", "dropme-" + form.lower()))

    def test_a_live_run_claim_refusal_names_the_split_escaped(self):
        """drop refused for a live run claim names the hostile split escaped."""
        for form in HOSTILE_FORMS:
            with self.subTest(form=form):
                feature = "running-" + form.lower()
                self.commit_split(form, feature, status={"runs": {feature: {"pid": os.getpid(), "start": None}}})
                text = self.refusal("drop", feature)
                self.assertIn("has a live run claim in s?", text)
                self.assert_plain(form, text)

    def test_a_taken_name_names_its_split_escaped(self):
        """add of a name another split holds says taken: <split>/<name> with the split escaped."""
        for form in HOSTILE_FORMS:
            with self.subTest(form=form):
                feature = "taken-" + form.lower()
                self.commit_split(form, feature)
                text = self.refusal("add", "--name", feature, "--split", "release-1")
                self.assertIn("taken: s?", text)
                self.assert_plain(form, text)

    def test_a_name_reserved_upstream_names_its_split_escaped(self):
        """The refusals for a name held upstream in a hostile split name it escaped (upstream listing faked: git
        quotes such a path, so the listing never returns it raw)."""
        for form, hostile in HOSTILE_FORMS.items():
            with self.subTest(form=form):
                bad = "s" + hostile + "x"
                with patch_moved("upstream_where", return_value=({"far-away": [bad]}, set())):
                    text = self.refusal("add", "--name", "far-away", "--split", "release-1")
                    self.assertIn("(reserved upstream)", text)
                    self.assert_plain(form, text)
                    with patch_moved("upstream_token", return_value="other"):
                        lost = loop_features.conflict(self.paths(), "release-1", "far-away", "mine")
                    self.assertIn("was reserved first by another session", lost)
                    self.assert_plain(form, lost)

    def test_more_than_one_open_split_lists_them_escaped(self):
        """add with no --split lists the open splits escaped."""
        for form in HOSTILE_FORMS:
            with self.subTest(form=form):
                self.commit_split(form)
                text = self.refusal("add", "--name", "new-" + form.lower())
                self.assertIn("more than one split is open", text)
                self.assert_plain(form, text)

    def test_add_prints_the_split_and_folder_escaped(self):
        """add --split <hostile> prints the split and the feature folder escaped."""
        for form in HOSTILE_FORMS:
            with self.subTest(form=form):
                bad = self.commit_split(form)
                out = self.ok("add", "--name", "made-" + form.lower(), "--split", bad)
                self.assertIn("split: s", out)
                self.assertIn("feature folder: ", out)
                self.assert_plain(form, out)

    def test_move_prints_the_split_and_folder_escaped(self):
        """move --to <hostile> prints the moved line and the new folder escaped; its commit subject is escaped too."""
        for form in HOSTILE_FORMS:
            with self.subTest(form=form):
                bad = self.commit_split(form)
                feature = "mover-" + form.lower()
                self.ok("add", "--name", feature, "--split", "release-1")
                out = self.ok("move", feature, "--to", bad)
                self.assertIn("moved: " + feature + " from release-1 to s", out)
                self.assertIn("feature folder: ", out)
                self.assert_plain(form, out, self.git("log", "-1", "--format=%B", repo=self.specs))

    def test_move_to_the_split_it_is_in_names_it_escaped(self):
        """move to the split the feature is already in is refused with the split escaped."""
        for form in HOSTILE_FORMS:
            with self.subTest(form=form):
                bad = self.commit_split(form, "inside-" + form.lower())
                text = self.refusal("move", "inside-" + form.lower(), "--to", bad)
                self.assertIn("already", text)
                self.assert_plain(form, text)

    def test_an_unknown_split_in_the_arguments_is_echoed_escaped(self):
        """A --to or --split that names no split is echoed in the refusal, escaped at the site."""
        for form, hostile in HOSTILE_FORMS.items():
            with self.subTest(form=form):
                for args in (("move", "csv-export", "--to", "z" + hostile),
                             ("add", "--name", "other-one", "--split", "z" + hostile)):
                    text = self.refusal(*args)
                    self.assertIn("there is no split z", text)
                    self.assert_plain(form, text)

    def test_a_shipped_split_in_the_arguments_is_echoed_escaped(self):
        """add --split <shipped hostile split> is refused with the split escaped."""
        for form in HOSTILE_FORMS:
            with self.subTest(form=form):
                bad = self.commit_split(form, status={"shipped": {"at": "x"}})
                text = self.refusal("add", "--name", "late-" + form.lower(), "--split", bad)
                self.assertIn("is shipped and takes no new feature", text)
                self.assert_plain(form, text)

    def test_a_duplicate_feature_error_names_the_folders_escaped(self):
        """loop_paths.Ambiguous prints the folders of a duplicated feature, one of them in a hostile split, escaped."""
        for form in HOSTILE_FORMS:
            with self.subTest(form=form):
                self.commit_split(form, "csv-export")
                text = self.refusal("show", "csv-export")
                self.assertIn("duplicate feature name csv-export", text)
                self.assert_plain(form, text)
                code, out, err = self.features("show", "csv-export")
                self.assertEqual(code, 2)
                self.assert_plain(form, out, err)

    def test_one_escape_helper_serves_every_module(self):
        """loop_features prints through the one helper in loop_md."""
        import loop_md
        self.assertIs(loop_features.shown, loop_md.clean_text)

    def test_a_split_upstream_names_the_feature_escaped(self):
        """conflict() says a feature name is a split upstream with the name escaped."""
        for form, hostile in HOSTILE_FORMS.items():
            with self.subTest(form=form):
                name = "f" + hostile + "x"
                with patch_moved("upstream_where", return_value=({}, {name})):
                    why = loop_features.conflict(self.paths(), "release-1", name, "mine")
                self.assertIn("is a split upstream", why)
                self.assert_plain(form, why)

    def test_the_recover_note_names_a_lost_feature_escaped(self):
        """The recover note "lost <name>: ..." prints the name escaped (a name comes from an unvalidated git path)."""
        for form, hostile in HOSTILE_FORMS.items():
            if os.name == "nt" and any(ord(char) < 32 for char in hostile):
                continue  # Windows cannot name a folder with a control character: the claim file is not there to read
            with self.subTest(form=form):
                name = "f" + hostile + "x"
                real = loop_features.reservations
                with (mock.patch.dict(os.environ, self.env),
                      patch_moved("reservations",
                                        lambda paths: [(sha, split, name) for sha, split, _ in real(paths)] or
                                        [("0" * 40, "release-1", name)]),
                      patch_moved("conflict", return_value="taken: elsewhere"),
                      patch_moved("revert"), patch_moved("sync_down"),
                      patch_moved("push"), patch_moved("fetch"),
                      patch_moved("upstream_where", return_value=({}, set())),
                      patch_moved("clear_untracked", return_value=[])):
                    notes = loop_features.recover(self.paths())
                lost = [note for note in notes if note.startswith("lost ")]
                self.assertEqual(len(lost), 1, notes)
                self.assert_plain(form, *notes)

    def test_main_escapes_any_refusal_it_prints_once(self):
        """A refusal that echoes the person's own argument (no site escapes it) is escaped where main prints it."""
        for form, hostile in HOSTILE_FORMS.items():
            with self.subTest(form=form):
                code, out, err = self.features("show", "q" + hostile)
                self.assertEqual(code, 2)
                self.assertIn("no feature named q", err)
                self.assert_plain(form, out, err)
