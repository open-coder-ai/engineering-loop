"""Tests that import_spec_publish.py refuses what the importer refused and never writes over another writer's file."""
import json
import os
import unittest
from unittest import mock

from helpers import SYMLINKS, write
from import_spec_helpers import DOCUMENTS, PLUGIN, SIX, Case, read

import import_spec_publish  # noqa: E402

MINE = "# a person's own brief, written while the import ran\n"


class Writes(Case):
    """What a publish writes."""

    def test_the_six_files_are_written_to_a_new_folder_and_nothing_else(self):
        out = os.path.join(self.tmp, "new")
        code, text, error = self.publish(self.stage(), out)
        self.assertEqual(code, 0, error)
        self.assertEqual(sorted(os.listdir(out)), sorted(SIX))
        self.assertEqual(oct(os.stat(out).st_mode & 0o777), "0o755")

    def test_the_six_files_are_written_to_an_existing_folder_and_no_lock_is_left(self):
        out = os.path.join(self.tmp, "held")
        write(out, "notes.txt", "mine\n")
        self.assertEqual(self.publish(self.stage(), out)[0], 0)
        self.assertEqual(sorted(os.listdir(out)), sorted([*SIX, "notes.txt"]))

    def test_staged_files_that_are_not_exactly_the_six_are_refused(self):
        for names in (SIX[:5], (*SIX, "approval.json"), (*SIX[:5], "other.md")):
            with self.subTest(names=names):
                out = os.path.join(self.tmp, f"o{len(names)}{names[-1]}")
                code, _, error = self.publish(self.stage(names), out)
                self.assertEqual(code, 2)
                self.assertIn("are not the six project files", error)
                self.assertFalse(os.path.exists(out))

    @SYMLINKS
    def test_a_link_in_the_staging_folder_or_the_destination_path_is_refused(self):
        stage = self.stage()
        os.symlink(os.path.join(stage, "brief.md"), os.path.join(stage, "link.md"))
        code, _, error = self.publish(stage, os.path.join(self.tmp, "a"))
        self.assertEqual((code, "is a symbolic link" in error), (2, True))
        real = os.path.join(self.tmp, "real")
        os.makedirs(real)
        os.symlink(real, os.path.join(self.tmp, "via"))
        code, _, error = self.publish(self.stage(name="s2"), os.path.join(self.tmp, "via", "out"))
        self.assertEqual((code, "lies under a symbolic link" in error), (2, True))
        self.assertEqual(os.listdir(real), [])

    def test_a_destination_outside_the_specs_repo_is_refused(self):
        repo = os.path.join(self.tmp, "specs")
        os.makedirs(repo)
        code, _, error = self.publish(self.stage(), os.path.join(self.tmp, "elsewhere"), "--within", repo)
        self.assertEqual((code, "is outside" in error), (2, True))
        self.assertEqual(self.publish(self.stage(name="s2"), os.path.join(repo, "proj"), "--within", repo)[0], 0)

    def test_a_staged_file_over_two_megabytes_or_not_utf8_is_refused(self):
        stage = self.stage()
        write(stage, "brief.md", "x" * 2_000_001)
        self.assertIn("is over 2000000 bytes", self.publish(stage, os.path.join(self.tmp, "a"))[2])
        with open(os.path.join(stage, "brief.md"), "wb") as handle:
            handle.write(b"\xff\xfe")
        self.assertIn("is not valid UTF-8", self.publish(stage, os.path.join(self.tmp, "a"))[2])
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "a")))


    def test_an_empty_staged_file_is_refused_and_nothing_is_written(self):
        stage = self.stage()
        write(stage, "preflight.md", "\n")
        out = os.path.join(self.tmp, "a")
        code, _, error = self.publish(stage, out)
        self.assertEqual((code, "preflight.md in the staging folder is empty" in error), (2, True), error)
        self.assertFalse(os.path.exists(out))


class Refusals(Case):
    """The publisher never writes an approval, never writes over one, and never writes over a draft."""

    def test_an_out_folder_that_holds_an_approval_is_refused_and_left_as_it_was(self):
        for place in ("approval.json", os.path.join("project", "approval.json")):
            with self.subTest(place):
                out = os.path.join(self.tmp, "approved-" + place.replace(os.sep, "-"))
                write(out, place, json.dumps({"approved_by": "a person"}))
                before = sorted(os.listdir(out))
                code, _, error = self.publish(self.stage(name="s" + str(len(place))), out)
                self.assertEqual(code, 2)
                self.assertIn("already holds approval.json", error)
                self.assertEqual(sorted(os.listdir(out)), before)

    def test_an_out_folder_that_already_holds_a_project_file_is_refused_and_not_changed(self):
        out = os.path.join(self.tmp, "held")
        write(out, "brief.md", "# a person's own brief\n")
        code, _, error = self.publish(self.stage(), out)
        self.assertEqual(code, 2)
        self.assertIn("already holds brief.md", error)
        self.assertEqual(read(out, "brief.md"), "# a person's own brief\n")
        self.assertEqual(os.listdir(out), ["brief.md"])

    def test_a_file_written_into_an_existing_folder_during_the_import_is_kept(self):
        out = os.path.join(self.tmp, "held")
        write(out, "notes.txt", "mine\n")
        real = import_spec_publish.refuse_unsafe
        calls = []

        def racing(folder, names=()):
            """Pass the first check, then let another writer put a file in before the second (under the lock)."""
            real(folder, names)
            calls.append(1)
            if len(calls) == 1:
                write(out, "brief.md", MINE)

        with mock.patch.object(import_spec_publish, "refuse_unsafe", racing), self.assertRaises(SystemExit) as stopped, \
                mock.patch("sys.stderr"):
            import_spec_publish.publish(self.stage(), out, None)
        self.assertEqual(stopped.exception.code, 2)
        self.assertEqual(read(out, "brief.md"), MINE)
        self.assertEqual(sorted(os.listdir(out)), ["brief.md", "notes.txt"])

    def test_a_folder_created_while_the_files_are_staged_is_kept_and_nothing_is_written(self):
        out = os.path.join(self.tmp, "new")
        real = import_spec_publish.tempfile.mkdtemp

        def mkdtemp(**kwargs):
            """Stage, after another writer has created out with a file in it."""
            write(out, "draft.md", MINE)
            return real(**kwargs)

        with mock.patch.object(import_spec_publish.tempfile, "mkdtemp", mkdtemp), self.assertRaises(SystemExit) as stopped, \
                mock.patch("sys.stderr"):
            import_spec_publish.publish(self.stage(), out, None)
        self.assertEqual(stopped.exception.code, 2)
        self.assertEqual(os.listdir(out), ["draft.md"])
        self.assertEqual([name for name in os.listdir(self.tmp) if name.startswith(".")], [])

    def test_the_lock_of_a_running_or_stopped_import_is_refused_and_named(self):
        out = os.path.join(self.tmp, "held")
        write(out, import_spec_publish.LOCK, "brief.md\n")
        with self.assertRaises(SystemExit) as stopped, mock.patch("sys.stderr") as err:
            import_spec_publish.publish(self.stage(), out, None)
        self.assertEqual(stopped.exception.code, 2)
        self.assertIn("stopped part way", "".join(str(call) for call in err.write.call_args_list))
        self.assertEqual(os.listdir(out), [import_spec_publish.LOCK])

    def test_a_stale_lock_names_only_the_files_its_import_wrote(self):
        out = os.path.join(self.tmp, "held")
        lock = os.path.join(out, import_spec_publish.LOCK)
        write(out, import_spec_publish.LOCK, "brief.md\nbacklog.md\n")
        write(out, "brief.md", "a half-written brief\n")
        message = import_spec_publish.stale_lock(out, lock)
        self.assertIn("check brief.md, which it may have written", message)
        self.assertNotIn("backlog.md", message.split("If none is running")[1])
        write(out, import_spec_publish.LOCK, "")
        os.remove(os.path.join(out, "brief.md"))
        self.assertIn("delete the lock: it wrote none of the six files", import_spec_publish.stale_lock(out, lock))


class Layout2(Case):
    """A layout-2 project folder in a scratch folder, and publishes into splits of it."""

    def setUp(self):
        super().setUp()
        self.project = os.path.join(self.tmp, "proj")
        write(self.project, ".layout", "specs-layout: 2\n")

    def into(self, split, stage=None):
        """Publish a staged split into a split of the project; return (exit code, stdout, stderr, split folder)."""
        out = os.path.join(self.project, split)
        code, text, error = self.publish(stage or self.split_stage(name="st-" + split), out)
        return code, text, error, out

    def test_a_split_gets_five_documents_a_split_file_and_a_folder_per_feature_and_no_approval(self):
        code, text, error, out = self.into("release-1")
        self.assertEqual(code, 0, text + error)
        names = sorted(name for name in os.listdir(out) if os.path.isfile(os.path.join(out, name)))
        self.assertEqual(names, sorted(DOCUMENTS))
        self.assertEqual(sorted(name for name in os.listdir(out) if os.path.isdir(os.path.join(out, name))),
                         ["keep-one-list", "setup"])
        self.assertFalse(os.path.exists(os.path.join(out, "approval.json")))

    def test_a_split_made_by_split_add_keeps_its_split_file(self):
        write(self.project, "release-1/split.md", "kind: project\n")
        stage = self.split_stage()
        os.remove(os.path.join(stage, "split.md"))
        code, text, error, out = self.into("release-1", stage)
        self.assertEqual(code, 0, text + error)
        self.assertEqual(read(out, "split.md"), "kind: project\n")

    def test_a_single_split_takes_no_project_documents(self):
        write(self.project, "solo/split.md", "kind: single\n")
        code, text, error, out = self.into("solo")
        self.assertEqual(code, 2, text + error)
        self.assertIn("is a single split", error)
        self.assertEqual(sorted(os.listdir(out)), ["split.md"])

    def test_a_split_that_holds_an_approval_or_a_document_is_refused_and_left_as_it_was(self):
        write(self.project, "release-1/split.md", "kind: project\n")
        write(self.project, "release-1/approval.json", "{}")
        stage = self.split_stage()
        os.remove(os.path.join(stage, "split.md"))
        code, text, error, out = self.into("release-1", stage)
        self.assertEqual((code, "never written over" in error), (2, True), text + error)
        os.remove(os.path.join(out, "approval.json"))
        write(out, "brief.md", "mine\n")
        code, text, error, _ = self.into("release-1", stage)
        self.assertEqual((code, "already holds brief.md" in error), (2, True), text + error)
        self.assertEqual(read(out, "brief.md"), "mine\n")
        self.assertEqual(sorted(os.listdir(out)), ["brief.md", "split.md"])

    def test_a_feature_name_another_split_holds_is_refused_and_nothing_is_written(self):
        write(self.project, "other/split.md", "kind: project\n")
        write(self.project, "other/setup/feature.md", "# Feature: setup\n")
        code, text, error, out = self.into("release-1")
        self.assertEqual(code, 2, text + error)
        self.assertIn("the feature name setup is already a feature of this project, in other", error)
        self.assertFalse(os.path.exists(out))

    def test_a_split_name_the_layout_keeps_is_refused(self):
        code, text, error, out = self.into("checks")
        self.assertEqual((code, "is not a split name" in error), (2, True), text + error)
        self.assertFalse(os.path.exists(out))

    def test_a_feature_name_that_is_not_valid_or_is_reserved_is_refused(self):
        for bad in ("UI", "ab", "design", "repair-1", "a_b"):
            with self.subTest(bad):
                code, _, error, out = self.into("release-2", self.split_stage((bad,), name="bad" + bad))
                self.assertEqual((code, "is not a feature name" in error), (2, True), error)
                self.assertFalse(os.path.exists(out))

    def test_staged_files_that_are_not_a_splits_are_refused(self):
        stage = self.split_stage()
        os.remove(os.path.join(stage, "rules.md"))
        code, _, error, out = self.into("release-3", stage)
        self.assertEqual((code, "are not a split's" in error), (2, True), error)
        stage = self.split_stage(name="s2")
        write(stage, "split.md", "kind: single\n")
        self.assertEqual(self.into("release-3", stage)[0], 2)
        self.assertFalse(os.path.exists(out))


class Classification(unittest.TestCase):
    """The publisher is run by a person's session: no item session may run it, and no item skill names it."""

    def test_the_driver_adds_no_rule_for_it_whatever_path_an_item_session_writes(self):
        from test_headless_rules import allowed, session_rules
        rules = session_rules()
        for base in (f"{PLUGIN}/skills/run/../../scripts", f"{PLUGIN}/scripts"):
            for quote in ('"', ""):
                command = f"python {quote}{base}/import_spec_publish.py{quote} publish stage --out out"
                self.assertFalse(allowed(command, rules), command)

    def test_it_is_not_in_the_scripts_headless_json_lets_an_item_session_run(self):
        with open(os.path.join(PLUGIN, "scripts", "headless.json"), encoding="utf-8") as handle:
            self.assertNotIn("import_spec", json.dumps(json.load(handle)["claude"]["scripts"]))

    def test_the_idea_to_pr_skill_names_the_import_skill_and_leaves_review_to_the_person(self):
        with open(os.path.join(PLUGIN, "skills", "idea-to-pr", "SKILL.md"), encoding="utf-8") as handle:
            text = " ".join(handle.read().split())
        self.assertIn("import-spec", text)
        for name in ("Spec Kit", "OpenSpec", "BMAD"):
            self.assertIn(name, text)
        self.assertIn("never writes `approval.json`", text)

    def test_no_item_skill_names_it(self):
        for stage in ("run", "rules", "spec", "plan", "build", "verify", "ship"):
            for root, _, names in os.walk(os.path.join(PLUGIN, "skills", stage)):
                for name in names:
                    with open(os.path.join(root, name), encoding="utf-8") as handle:
                        self.assertNotIn("import_spec", handle.read(), os.path.join(root, name))


if __name__ == "__main__":
    unittest.main()
