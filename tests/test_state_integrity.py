"""Tests for C2: the gate refuses an agent's shell writes to the loop's own state, and the driver notices a changed file."""
import hashlib
import json
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, fake_gh, run_script, write
from test_command_census import SHAPES, census

sys.path.insert(0, SCRIPTS)
import loop_gate  # noqa: E402
import project_run  # noqa: E402

MARKER = "is the loop's own state"


class StateGateBase(RepoCase):
    """A repository on a loop branch whose specs repo holds a project folder, a spec folder and the state files."""

    def setUp(self):
        """Branch for item 001, link the specs repo, and write the state files the gate protects."""
        super().setUp()
        self.git("checkout", "-q", "-b", "loop/001-export")
        self.specs, self.folder = self.specs_repo()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.env = {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": home.name}
        fake_gh(self, self.env)
        self.inner = os.path.join(self.folder, "project")
        self.spec = os.path.join(self.folder, "001-export")
        for name in ("status.json", "status.md", "approval.json", "tests-lock.json"):
            write(self.inner, name, "{}\n")
        write(self.spec, "item.json", "{}\n")
        write(self.spec, "tests-lock.json", "{}\n")
        write(self.spec, ".run/run-log.jsonl", "{}\n")
        write(self.spec, "spec.md", "spec\n")
        write(self.folder, "engineering-loop.md", "settings\n")
        write(self.folder, ".production-key", self.repo + "\n")
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "state", repo=self.specs)
        code, _, err = run_script("loop_paths.py", "set", "--specs", self.specs, "--name", os.path.basename(self.repo),
                                  "--repo", self.repo, env=self.env)
        self.assertEqual(code, 0, err)

    def refusals(self, command, cwd=None):
        """Return the findings of the gate for a shell command, in this process, as the hook would judge it."""
        loop_gate.known.cache_clear()
        with mock.patch.dict(os.environ, self.env):
            return loop_gate.Judge().run(command, cwd or self.repo)

    def state_refused(self, command, cwd=None):
        """Say whether the gate refuses the command as a write to the loop's own state."""
        return any(MARKER in finding for finding in self.refusals(command, cwd))

    def targets(self):
        """Return the state files the gate protects, as absolute paths."""
        names = ("status.json", "status.md", "approval.json", "tests-lock.json")
        return [os.path.join(self.inner, name) for name in names] + [
            os.path.join(self.spec, "item.json"), os.path.join(self.spec, "tests-lock.json"),
            os.path.join(self.spec, ".run", "run-log.jsonl")]

    def file_tool(self, tool, path, key="file_path"):
        """Send a pre-tool hook event shaped as Claude Code sends it and return the parsed answer, or None when silent."""
        edit = {"old_string": "a", "new_string": "b", "replace_all": False}
        body = {"Edit": edit, "MultiEdit": {"edits": [edit, edit]},
                "NotebookEdit": {"new_source": "x", "cell_id": "c1", "edit_mode": "replace"}}.get(tool, {"content": "x\n"})
        payload = {"session_id": "s", "transcript_path": "t.jsonl", "cwd": self.repo, "permission_mode": "default",
                   "hook_event_name": "PreToolUse", "tool_name": tool, "tool_use_id": "toolu_1",
                   "tool_input": {key: path, **body}}
        code, out, err = run_script("loop_gate.py", "hook", env=self.env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out) if out.strip() else None


class StateGate(StateGateBase):
    """The shell, Write and Edit tests on the repository StateGateBase builds."""

    def test_C2_each_shell_write_to_each_state_file_is_refused(self):
        for target in self.targets():
            for command in (f"echo x > {target}", f"echo x >> {target}", f"printf x | tee {target}",
                            f"tee -a {target} < /dev/null", f"sed -i s/a/b/ {target}", f"sed -i.bak s/a/b/ {target}",
                            f"cp /dev/null {target}", f"cp other.json {target}", f"mv other.json {target}",
                            f"mv {target} other.json", f"rm {target}", f"rm -f {target}", f"truncate -s 0 {target}",
                            f"dd of={target} < /dev/null", f"install -m 644 other {target}",
                            f"python3 -c \"open('{target}', 'w').write('x')\"",
                            f"python3 -c \"import pathlib; pathlib.Path('{target}').write_text('x')\"",
                            f"python -c \"import os; os.remove('{target}')\"",
                            f"cd {os.path.dirname(target)} && echo x > {os.path.basename(target)}"):
                with self.subTest(command=command):
                    self.assertTrue(self.state_refused(command), self.refusals(command))

    def test_C2_the_refusal_names_the_file_and_the_way_it_was_written(self):
        found = self.refusals(f"sed -i s/a/b/ {os.path.join(self.inner, 'status.json')}")
        self.assertEqual(len(found), 1, found)
        self.assertIn("status.json", found[0])
        self.assertIn("sed", found[0])

    def test_C2_reading_the_state_files_and_writing_beside_them_stay_silent(self):
        for target in self.targets():
            for command in (f"cat {target}", f"sed -n p {target}", f"sed s/a/b/ {target}", f"cp {target} copy.json",
                            f"head -n 1 {target}", f"python3 -c \"print(open('{target}').read())\"",
                            f"python3 -c \"print(open('{target}', 'r').read())\"", f"ls {target}", f"grep x {target}"):
                with self.subTest(command=command):
                    self.assertFalse(self.state_refused(command), self.refusals(command))
        for name in ("spec.md", "plan.md", "verify.md", "run-summary.md", "notes.json"):
            for command in (f"echo x > {os.path.join(self.spec, name)}", f"sed -i s/a/b/ {os.path.join(self.spec, name)}"):
                with self.subTest(command=command):
                    self.assertFalse(self.state_refused(command), self.refusals(command))
        for command in (f"echo x >> {os.path.join(self.spec, '.run', 'progress.md')}",
                        f"echo x > {os.path.join(self.spec, '.run', 'run-log.md')}",
                        f"echo x > {os.path.join(self.inner, 'notes.md')}",
                        f"echo x > {os.path.join(self.folder, 'findings.md')}"):
            self.assertFalse(self.state_refused(command), command)

    def test_C2_the_same_names_in_the_production_repo_are_not_the_loops_state(self):
        write(self.repo, "project/status.json", "{}\n")
        write(self.repo, "src/item.json", "{}\n")
        for command in ("echo x > project/status.json", "sed -i s/a/b/ project/status.json", "echo x > status.md",
                        "echo x > src/item.json", "echo x > .run/run-log.jsonl", "rm project/status.json"):
            self.assertFalse(self.state_refused(command), command)

    def test_C2_a_state_file_is_refused_off_a_loop_branch_too(self):
        self.git("checkout", "-q", "main")
        loop_gate.known.cache_clear()
        with mock.patch.dict(os.environ, {**self.env, "CLAUDE_PROJECT_DIR": self.repo}):
            for target in self.targets():
                self.assertTrue(any(MARKER in finding for finding in loop_gate.Judge().run(f"echo x > {target}", self.repo)))

    def test_C2_the_hook_answers_deny_for_a_redirect_onto_status_json(self):
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": self.repo,
                   "tool_input": {"command": f"echo x > {os.path.join(self.inner, 'status.json')}"}}
        code, out, _ = run_script("loop_gate.py", "hook", env=self.env, stdin=json.dumps(payload))
        self.assertEqual(code, 0)
        answer = json.loads(out)
        self.assertEqual(answer["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn(MARKER, answer["permissionDecisionReason"])

    def test_C2_the_real_hooks_file_matches_every_file_tool_the_gate_judges(self):
        path = os.path.join(os.path.dirname(SCRIPTS), "hooks", "claude-hooks.json")
        with open(path, encoding="utf-8") as handle:
            matcher = json.load(handle)["hooks"]["PreToolUse"][0]["matcher"]
        self.assertEqual(matcher.partition("|mcp__")[0], "Bash|PowerShell|Monitor|Write|Edit|MultiEdit|NotebookEdit")
        tools = ("Bash", "PowerShell", "Write", "Edit", "MultiEdit", "NotebookEdit", "mcp__github__merge_pull_request")
        self.assertEqual({tool for tool in tools if re.fullmatch(matcher, tool)}, set(tools))
        self.assertEqual(set(loop_gate.FILE_TOOLS), {"Write", "Edit", "MultiEdit", "NotebookEdit"})

    def test_C2_a_write_and_an_edit_are_refused_on_each_state_file(self):
        for target in self.targets():
            for tool in ("Write", "Edit"):
                answer = self.file_tool(tool, target)
                self.assertEqual(answer["hookSpecificOutput"]["permissionDecision"], "deny", (tool, target))
                self.assertIn(MARKER, answer["permissionDecisionReason"], (tool, target))
                self.assertIn(f"the {tool} tool", answer["permissionDecisionReason"])
                self.assertIn(os.path.basename(target), answer["permissionDecisionReason"])

    def test_C2_a_write_and_an_edit_are_refused_on_the_specs_repos_settings_and_key(self):
        for name in ("engineering-loop.md", ".production-key"):
            for tool in ("Write", "Edit"):
                answer = self.file_tool(tool, os.path.join(self.folder, name))
                self.assertEqual(answer["hookSpecificOutput"]["permissionDecision"], "deny", (tool, name))

    def test_C2_a_write_and_an_edit_are_silent_on_an_item_sessions_ordinary_files(self):
        spec_files = [os.path.join(self.spec, name) for name in ("spec.md", "plan.md", "verify.md", "run-summary.md",
                                                                "notes.json")]
        other = [os.path.join(self.repo, "src", "app.py"), os.path.join(self.repo, "README.md"),
                 os.path.join(self.folder, "README.md"), os.path.join(self.inner, "notes.md"),
                 os.path.join(self.spec, ".run", "progress.md"), os.path.join(self.specs, "other", "spec.md")]
        for path in spec_files + other:
            for tool in ("Write", "Edit"):
                self.assertIsNone(self.file_tool(tool, path), (tool, path))

    def test_C2_a_notebook_edit_names_its_path_as_notebook_path(self):
        target = os.path.join(self.inner, "status.json")
        self.assertIn(MARKER, self.file_tool("NotebookEdit", target, key="notebook_path")["permissionDecisionReason"])

    def test_C2_no_command_the_skills_write_is_refused_as_a_write_to_state(self):
        for name, shape in SHAPES.items():
            rows = census(shape)
            self.assertGreater(len(rows), 90, name)
            for _, _, filled in rows:
                command = filled.replace(shape["specs"] + "/proj", self.folder).replace(shape["specs"], self.specs)
                with self.subTest(shape=name, command=command):
                    self.assertFalse(self.state_refused(command), self.refusals(command))

    def test_C2_a_symbolic_link_to_a_state_file_is_refused_by_write_and_edit_and_by_a_shell_write(self):
        target = os.path.join(self.inner, "status.json")
        link = os.path.join(self.repo, "lnk.json")
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError, AttributeError) as error:
            self.skipTest(f"no symbolic links here: {error}")
        for tool in ("Write", "Edit"):
            self.assertIn(MARKER, self.file_tool(tool, link)["permissionDecisionReason"], tool)
        self.assertTrue(self.state_refused(f"echo x > {link}"), self.refusals(f"echo x > {link}"))
        dangling = os.path.join(self.repo, "dangling.json")
        os.symlink(os.path.join(self.inner, "approval.json"), dangling)
        self.assertIn(MARKER, self.file_tool("Write", dangling)["permissionDecisionReason"])
        beside = os.path.join(self.repo, "ok-link.json")
        os.symlink(os.path.join(self.spec, "spec.md"), beside)
        self.assertIsNone(self.file_tool("Write", beside))

    def test_C2_a_hard_link_to_a_state_file_is_refused_where_the_file_exists(self):
        target = os.path.join(self.inner, "status.json")
        link = os.path.join(self.repo, "hard.json")
        try:
            os.link(target, link)
        except (OSError, NotImplementedError, AttributeError) as error:
            self.skipTest(f"no hard links on this filesystem: {error}")
        for tool in ("Write", "Edit"):
            self.assertIn(MARKER, self.file_tool(tool, link)["permissionDecisionReason"], tool)
        self.assertTrue(self.state_refused(f"echo x > {link}"), self.refusals(f"echo x > {link}"))
        other = os.path.join(self.repo, "hard-spec.md")
        os.link(os.path.join(self.spec, "spec.md"), other)
        self.assertIsNone(self.file_tool("Write", other))
        record = self.record()
        os.makedirs(os.path.dirname(record), exist_ok=True)
        write(os.path.dirname(record), os.path.basename(record), "{}\n")
        again = os.path.join(self.repo, "hard-record.json")
        os.link(record, again)
        self.assertIn(MARKER, self.file_tool("Write", again)["permissionDecisionReason"])

    def test_C2_name_variants_of_a_state_file_are_refused(self):
        for target in self.targets() + [self.record()]:
            folder, name = os.path.split(target)
            base, dot, ext = name.partition(".")
            for variant in (name.upper(), name.title(), name + ".", name + " ", name + "..", name + "/",
                            base.upper() + dot + ext.swapcase()):
                for tool in ("Write", "Edit"):
                    answer = self.file_tool(tool, os.path.join(folder, variant))
                    self.assertIn(MARKER, (answer or {}).get("permissionDecisionReason", ""), (tool, variant))
                command = f"echo x > {os.path.join(folder, variant.replace(' ', ''))}"
                self.assertTrue(self.state_refused(command), command)
        long_form = "\\\\?\\" + os.path.join(self.inner, "status.json")
        self.assertIn(MARKER, self.file_tool("Write", long_form)["permissionDecisionReason"])

    def test_C2_a_path_with_a_nul_byte_is_refused_as_unreadable(self):
        answer = self.file_tool("Write", os.path.join(self.spec, "spec.md\0status.json"))
        self.assertEqual(answer["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("could not read the hook input", answer["permissionDecisionReason"])

    def test_C2_ordinary_paths_stay_silent_through_the_hook(self):
        write(self.repo, "project/status.json", "{}\n")
        write(self.repo, "src/item.json", "{}\n")
        outside = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(outside, ignore_errors=True))
        for path in (os.path.join(self.repo, "src", "deep", "new", "dir", "mod.py"), os.path.join(self.repo, "tests", "t.py"),
                     os.path.join(self.repo, "docs", "a.md"), "src/app.py", "../elsewhere/status.json",
                     os.path.join(self.spec, "..", "..", "x", "status.json"), "~/notes/item.json",
                     "C:\\work\\a.txt", "/c/work/a.txt", "C:\\..\\status.json", os.path.join(outside, "status.json"),
                     os.path.join(self.repo, "project", "status.json"), os.path.join(self.repo, "src", "item.json"),
                     os.path.join(self.repo, "status.md"), os.path.join(self.repo, "run-log.jsonl"),
                     os.path.join(self.repo, "x.state.json"), os.path.join(outside, "demo-abc.state.json"),
                     os.path.join(self.spec, "spec.md."), os.path.join(self.spec, "SPEC.MD")):
            for tool in ("Write", "Edit"):
                self.assertIsNone(self.file_tool(tool, path), (tool, path))
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Write", "cwd": outside,
                   "tool_input": {"file_path": os.path.join(outside, "status.json"), "content": "x"}}
        code, out, _ = run_script("loop_gate.py", "hook", env=self.env, stdin=json.dumps(payload))
        self.assertEqual((code, out.strip()), (0, ""))

    def test_C2_a_file_tool_call_without_a_path_is_silent_and_one_with_a_path_that_is_not_text_is_refused(self):
        self.assertIsNone(self.file_tool("Write", ""))
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Write", "cwd": self.repo,
                   "tool_input": {"file_path": 5, "content": "x"}}
        _, out, _ = run_script("loop_gate.py", "hook", env=self.env, stdin=json.dumps(payload))
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_C2_unreadable_bash_and_powershell_input_still_fails_closed(self):
        for tool in ("Bash", "PowerShell"):
            for tool_input in ({}, {"command": 5}, "git commit", None):
                payload = {"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": self.repo,
                           "tool_input": tool_input}
                code, out, _ = run_script("loop_gate.py", "hook", env=self.env, stdin=json.dumps(payload))
                self.assertEqual(code, 0, (tool, tool_input))
                answer = json.loads(out)
                self.assertEqual(answer["hookSpecificOutput"]["permissionDecision"], "deny", (tool, tool_input))
                self.assertIn("could not read the hook input", answer["permissionDecisionReason"])
        code, out, _ = run_script("loop_gate.py", "hook", env=self.env, stdin="not json")
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")

    def record(self):
        """Return the path the driver keeps its hash record at, in the loop home's project-run folder."""
        return os.path.join(self.env["ENGINEERING_LOOP_HOME"], "project-run", "demo-abc.state.json")

    def test_C2_every_shell_write_to_the_drivers_hash_record_is_refused_from_anywhere(self):
        target = self.record()
        for command in (f"echo x > {target}", f"echo x >> {target}", f"tee {target}", f"sed -i s/a/b/ {target}",
                        f"cp /dev/null {target}", f"mv x {target}", f"rm {target}", f"truncate -s 0 {target}",
                        f"dd of={target}", f"install x {target}", f"rsync x {target}",
                        f"python3 -c \"open('{target}', 'w').write('x')\""):
            for cwd in (self.repo, self.spec, tempfile.gettempdir()):
                with self.subTest(command=command, cwd=cwd):
                    self.assertTrue(self.state_refused(command, cwd), self.refusals(command, cwd))
        for command in (f"cat {target}", f"cp {target} x", f"echo x > {os.path.join(self.repo, 'demo-abc.state.json')}"):
            self.assertFalse(self.state_refused(command), command)
        # P5b: the driver lock and its breaker are the driver's too (this list held x.lock as a file that passes)
        for name in ("x.lock", "x.lock.break"):
            lock = os.path.join(os.path.dirname(target), name)
            for command in (f"echo x > {lock}", f"rm {lock}", f"mv {lock} y", f"cp /dev/null {lock}",
                            f"python3 -c \"open('{lock}', 'w').write('x')\""):
                self.assertTrue(self.state_refused(command), command)
            self.assertFalse(self.state_refused(f"cat {lock}"), lock)

    def test_C2_a_write_or_edit_tool_call_on_the_drivers_hash_record_is_refused(self):
        for tool in ("Write", "Edit"):
            answer = self.file_tool(tool, self.record())
            self.assertIn(MARKER, (answer or {}).get("permissionDecisionReason", ""), tool)
        self.assertIsNone(self.file_tool("Write", os.path.join(self.repo, "demo-abc.state.json")))

    def test_C2_the_driver_saves_with_the_hash_record_in_place_and_is_not_refused(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": root}):
            ctx = {"status": os.path.join(root, "status.json"), "status_md": os.path.join(root, "status.md"),
                   "state": os.path.join(root, "project-run", "demo-abc.state.json"), "sessions_dir": root}
            status = {"items": {}, "totals": {"sessions": 0}, "stopped": None, "project": "demo"}
            with mock.patch.object(project_run, "render", return_value="md\n"):
                project_run.save(ctx, status)
                project_run.save(ctx, status)
            self.assertTrue(os.path.exists(ctx["state"]))

    def test_C2_the_loops_own_scripts_write_the_run_log_through_a_shell_command_no_gate_refuses(self):
        script = os.path.join(SCRIPTS, "collect_run_summary.py")
        command = f"python3 {script} {self.spec}"
        self.assertFalse(self.state_refused(command), self.refusals(command))


class DriverRecord(unittest.TestCase):
    """The driver's record of the hashes of the status files, kept outside the specs repo."""

    def setUp(self):
        """Make a context with a project folder and a state record in a temporary folder."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = os.path.realpath(folder.name)
        self.ctx = {"status": os.path.join(root, "p", "status.json"), "status_md": os.path.join(root, "p", "status.md"),
                    "state": os.path.join(root, "home", "x.state.json"), "sessions_dir": os.path.join(root, "home", "s")}
        os.makedirs(os.path.dirname(self.ctx["status"]))
        self.status = {"project": "demo", "branch": "project/demo", "items": {"W001": project_run.new_item()},
                       "totals": {"agent_runs": 0, "tokens": None, "started_at": "t", "sessions": 0},
                       "stopped": None, "session": None, "incomplete": False, "final_pr": None, "streak": 0,
                       "repair": None, "plugin_sha256": "p" * 64}  # as start pins it

    def test_C2_a_save_records_the_hash_of_each_file_and_a_second_save_passes(self):
        project_run.save(self.ctx, self.status)
        with open(self.ctx["state"], encoding="utf-8") as handle:
            files = json.load(handle)["files"]
        with open(self.ctx["status"], "rb") as handle:
            self.assertEqual(files["status.json"], [hashlib.sha256(handle.read()).hexdigest()])
        project_run.save(self.ctx, self.status)
        project_run.check_state(self.ctx)
        self.assertEqual(project_run.load_status(self.ctx)["project"], "demo")

    def test_C2_a_changed_file_stops_the_next_save_and_the_next_read(self):
        project_run.save(self.ctx, self.status)
        for name in ("status", "status_md"):
            with open(self.ctx[name], "a", encoding="utf-8") as handle:
                handle.write(" ")
            for call in (lambda: project_run.save(self.ctx, self.status), lambda: project_run.load_status(self.ctx),
                         lambda: project_run.check_state(self.ctx)):
                with self.assertRaises(project_run.StateChanged) as caught:
                    call()
                self.assertEqual(caught.exception.reason, f"{os.path.basename(self.ctx[name])} changed outside the driver")
            project_run.save(self.ctx, self.status, force=True)
            self.assertEqual(self.status["stopped"]["reason"], f"{os.path.basename(self.ctx[name])} changed outside the driver")
            self.status["stopped"] = None
            project_run.save(self.ctx, self.status)

    def test_C2_a_deleted_file_counts_as_changed_and_the_session_that_ran_last_is_named(self):
        self.ctx["last_session"] = {"item": "W002", "session_id": "abc", "number": 3}
        project_run.save(self.ctx, self.status)
        os.remove(self.ctx["status"])
        with self.assertRaises(project_run.StateChanged) as caught:
            project_run.check_state(self.ctx)
        self.assertIn("item W002 session abc", caught.exception.needs)

    def test_C2_nothing_is_judged_before_the_first_save_and_the_save_after_a_kill_between_the_writes_passes(self):
        project_run.check_state(self.ctx)
        project_run.save(self.ctx, self.status)
        with open(self.ctx["state"], encoding="utf-8") as handle:
            kept = json.load(handle)
        old = kept["files"]["status.json"][0]
        kept["files"]["status.json"] = [old, hashlib.sha256(b"next").hexdigest()]  # killed before the file was replaced
        with open(self.ctx["state"], "w", encoding="utf-8") as handle:
            json.dump(kept, handle)
        self.ctx.pop("written", None)  # the kill: the next driver process starts with no hashes in memory
        project_run.check_state(self.ctx)

    def test_C2_reading_for_the_status_command_does_not_judge(self):
        project_run.save(self.ctx, self.status)
        with open(self.ctx["status"], "a", encoding="utf-8") as handle:
            handle.write(" ")
        self.assertEqual(project_run.load_status(self.ctx, guard=False)["project"], "demo")
        with self.assertRaises(project_run.StateChanged):
            project_run.load_status(self.ctx)


if __name__ == "__main__":
    unittest.main()
