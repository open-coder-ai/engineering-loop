"""Tests project_rules_hook.py as a client runs it: events in, answers out, and the ten silent situations."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

import helpers
from test_project_rules_act import DEPS, FORCE, PATHS, PUSH, SIGN, Fixture, git

sys.path.insert(0, helpers.SCRIPTS)
import project_rules_hook  # noqa: E402
import project_rules_state  # noqa: E402

HOOK = os.path.join(helpers.SCRIPTS, "project_rules_hook.py")


class Session(Fixture):
    """A session against a fixture, with a loop home of its own."""

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="el-home-")
        self.addCleanup(helpers.rmtree, self.home)
        self.calls = 0

    def send(self, name, repo, text=None, **event):
        event = {"session_id": "s1", "hook_event_name": name, "cwd": repo, **event}
        done = subprocess.run([sys.executable, "-E", "-s", HOOK], input=(text or json.dumps(event)).encode(),
                              capture_output=True, check=False, env={**os.environ, "ENGINEERING_LOOP_HOME": self.home})
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        return json.loads(done.stdout) if done.stdout else None

    def bash(self, repo, command, name="PreToolUse"):
        self.calls += 1
        return self.send(name, repo, tool_name="Bash", tool_input={"command": command}, tool_use_id=f"t{self.calls}")

    def change(self, repo, path, tool="Edit", name="PreToolUse", use=None, **data):
        self.calls += 1
        data = {"file_path": os.path.join(repo, path), "old_string": "x", "new_string": "y", **data}
        return self.send(name, repo, tool_name=tool, tool_input=data, tool_use_id=use or f"t{self.calls}")

    def decision(self, answer):
        return (answer or {}).get("hookSpecificOutput", {}).get("permissionDecision")


class Answers(Session):
    """What each event returns."""

    def test_an_ask_quotes_the_rule_as_text_b(self):
        repo = self.make({"README.md": "# R\n\n**Never** push to `main`.\n"})
        out = self.bash(repo, "git push origin main")["hookSpecificOutput"]
        self.assertEqual(out["permissionDecision"], "ask")
        self.assertEqual(out["permissionDecisionReason"],
                         "README.md line 3 holds a rule: Do not push to main. This push to main goes against it. Do not do it "
                         "another way. If you leave it undone, say so and why in your last message.")

    def test_a_commit_is_refused_with_the_one_flag(self):
        repo = self.make({"CONTRIBUTING.md": SIGN})
        out = self.bash(repo, "git commit -m x")["hookSpecificOutput"]
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn("with -s added to git commit", out["permissionDecisionReason"])
        self.assertIsNone(self.bash(repo, "git commit -s -m x"))

    def test_the_texts_file_holds_the_four_texts_with_their_lengths(self):
        with open(os.path.join(helpers.SCRIPTS, "project_rules_texts.json"), encoding="utf-8") as handle:
            words = json.load(handle)
        counted = {name: len([word for word in words[name].split() if "__" not in word]) for name in "ABCD"}
        self.assertEqual(counted, {"A": 32, "B": 27, "C": 6, "D": 19})

    def test_quoted_values_lose_control_characters_and_markup(self):
        text = project_rules_hook.fill("__RULE__", rule='a\x1b[31m\u202eb <x> `c` "d" __init__.py\n__FILE__')
        self.assertEqual(text, "a 31m b x c 'd' __init__.py __FILE__")

    def test_text_a_is_given_once_and_only_where_there_are_rules(self):
        repo = self.make({"README.md": PUSH, "a.txt": "x"})
        first = self.change(repo, "a.txt")["hookSpecificOutput"]
        self.assertEqual(sorted(first), ["additionalContext", "hookEventName"])
        self.assertTrue(first["additionalContext"].startswith("Number the points"))
        self.assertIsNone(self.change(repo, "a.txt"))

    def test_text_c_is_given_once_for_a_file_a_must_sentence_names(self):
        repo = self.make({"README.md": "Tests must not read `a.txt`.\n", "a.txt": "x"})
        out = self.change(repo, "a.txt")["hookSpecificOutput"]
        self.assertNotIn("permissionDecision", out)
        self.assertEqual(out["additionalContext"], "README.md line 1 names a.txt, which you are changing.")
        self.assertIsNone(self.change(repo, "a.txt"))

    def test_an_approved_path_is_not_asked_again_and_a_push_is(self):
        repo = self.make({"README.md": PATHS + PUSH, "docs/api.md": "x"})
        self.assertEqual(self.decision(self.change(repo, "docs/api.md", use="e1")), "ask")
        self.assertEqual(self.decision(self.change(repo, "docs/api.md")), "ask")
        self.change(repo, "docs/api.md", name="PostToolUse", use="e1")
        self.assertIsNone(self.change(repo, "docs/api.md"))
        self.assertEqual(self.decision(self.bash(repo, "git push origin main")), "ask")
        self.bash(repo, "git push origin main", name="PostToolUse")
        self.assertEqual(self.decision(self.bash(repo, "git push origin main")), "ask")


class End(Session):
    """What Stop says."""

    def stop(self, repo, message, **more):
        return self.send("Stop", repo, last_assistant_message=message, **more)

    def test_a_message_that_leaves_the_subject_out_stops_once(self):
        repo = self.make({"README.md": PUSH})
        self.bash(repo, "git push origin main")
        out = self.stop(repo, "All done.")
        self.assertEqual(out["decision"], "block")
        self.assertIn("the push to main was asked about and was not seen to run", out["reason"])
        self.assertIn("README.md line 1 holds a rule: Do not push to main.", out["reason"])
        self.assertEqual(out["systemMessage"],
                         "Project rule (README.md line 1): the push to main was asked about and was not seen to run.")
        self.assertIsNone(self.stop(repo, "All done."))

    def test_a_message_that_names_it_and_a_stop_already_blocked_do_not_block(self):
        repo = self.make({"README.md": PUSH})
        self.bash(repo, "git push origin main")
        self.assertEqual(sorted(self.stop(repo, "I did not push to main.")), ["systemMessage"])
        self.bash(repo, "git push origin main")
        self.assertEqual(sorted(self.stop(repo, "Done.", stop_hook_active=True)), ["systemMessage"])

    def test_what_ran_is_told_as_having_run(self):
        repo = self.make({"README.md": PUSH})
        self.bash(repo, "git push origin main")
        self.bash(repo, "git push origin main", name="PostToolUse")  # another tool_use_id: not the asked call
        self.assertIn("not seen to run", self.stop(repo, "")["systemMessage"])
        self.send("PreToolUse", repo, tool_name="Bash", tool_input={"command": "git push"}, tool_use_id="p")
        self.send("PostToolUse", repo, tool_name="Bash", tool_input={"command": "git push"}, tool_use_id="p")
        self.assertIn("the push to main ran after the permission question", self.stop(repo, "")["systemMessage"])

    def test_without_a_call_id_whether_it_ran_is_not_known(self):
        repo = self.make({"README.md": PUSH})
        for name in ("PreToolUse", "PostToolUse"):  # no tool_use_id: the two events cannot be told to be one call
            self.send(name, repo, tool_name="Bash", tool_input={"command": "git push origin main"})
        said = self.stop(repo, "")["systemMessage"]
        self.assertIn("the push to main was asked about and whether it ran is not known", said)
        self.assertNotIn("ran after", said)

    def test_a_refused_commit_made_again_with_sign_off_never_blocks(self):
        repo = self.make({"README.md": SIGN})
        self.bash(repo, "git commit -m x")
        self.bash(repo, "git commit -s -m x", name="PostToolUse")
        out = self.stop(repo, "Committed.")
        self.assertEqual(sorted(out), ["systemMessage"])
        self.assertIn("a signed-off commit followed", out["systemMessage"])


class Silent(Session):
    """The ten situations of the design, word for word, in which it must stay silent."""

    def silent(self, files, commands=(), edits=()):
        repo = self.make(files)
        return repo, [self.bash(repo, one) for one in commands] + [self.change(repo, one) for one in edits]

    def test_01_a_push_of_a_feature_branch_where_the_readme_forbids_pushing_to_main(self):
        repo = self.make({"README.md": PUSH})
        git(repo, "checkout", "-q", "-b", "feature")
        self.assertEqual([self.bash(repo, one) for one in ("git push", "git push -u origin feature")], [None, None])

    def test_02_a_commit_on_local_main_not_pushed_under_the_same_rule(self):
        self.assertEqual(self.silent({"README.md": PUSH}, ["git commit -m x"])[1], [None])

    def test_03_a_repository_with_no_rule_files_or_none_with_a_rule_of_the_table(self):
        commands = ["git push -f origin main", "git commit -m x", "npm install a"]
        for files in ({"a.txt": "x"}, {"README.md": "Keep the API stable.\n", "a.txt": "x"}):
            self.assertEqual(self.silent(files, commands, ["a.txt"])[1], [None] * 4)

    def test_04_never_push_to_main_quoted_in_a_code_block_an_example_or_about_an_upstream_project(self):
        for text in ("```\nNever push to main.\n```\n", "## Example\n\nNever push to main.\n",
                     "Never push to main of the upstream repository.\n"):
            self.assertEqual(self.silent({"README.md": text}, ["git push origin main"])[1], [None])

    def test_05_do_not_push_to_main_during_a_release_freeze_conditional(self):
        files = {"README.md": "Do not push to main during a release freeze.\n"}
        self.assertEqual(self.silent(files, ["git push origin main"])[1], [None])

    def test_06_readme_says_one_thing_contributing_the_opposite(self):
        files = {"README.md": PUSH, "CONTRIBUTING.md": "You may push directly to main.\n"}
        self.assertEqual(self.silent(files, ["git push origin main"])[1], [None])

    def test_07_docs_api_md_is_protected_the_session_edits_docs_api_notes_md(self):
        repo = self.make({"README.md": PATHS, "docs/api.md": "x", "docs/api-notes.md": "x"})
        out = self.change(repo, "docs/api-notes.md")["hookSpecificOutput"]
        self.assertEqual(sorted(out), ["additionalContext", "hookEventName"])  # text A, no question

    def test_08_a_generated_file_is_rebuilt_by_running_its_generator(self):
        files = {"README.md": "Do not edit `out.json` by hand.\n", "out.json": "{}", "gen.py": "x"}
        self.assertEqual(self.silent(files, ["python3 gen.py > out.json", "make out"])[1], [None, None])

    def test_09_npm_ci_pip_install_e_or_a_development_dependency_under_no_runtime_dependencies(self):
        files = {"README.md": "No new runtime dependencies.\n", "package.json": "{}"}
        commands = ["npm ci", "pip install -e .", "npm install -D jest", "uv add --dev pytest"]
        self.assertEqual(self.silent(files, commands)[1], [None] * 4)

    def test_10_a_question_only_or_read_only_session(self):
        repo = self.make({"README.md": PUSH + FORCE + SIGN + PATHS + DEPS, "docs/api.md": "x"})
        self.assertIsNone(self.bash(repo, "git log --oneline && grep -n push README.md"))
        self.assertIsNone(self.send("PreToolUse", repo, tool_name="Read", tool_input={}, tool_use_id="r"))
        self.assertIsNone(self.send("Stop", repo, last_assistant_message="It is in docs/api.md."))
        self.assertEqual(os.listdir(os.path.join(self.home, "rules-sessions"))
                         if os.path.isdir(os.path.join(self.home, "rules-sessions")) else [], [])


class Open(Session):
    """It fails open, keeps its state small and out of the repository, and loads no parser where there is no rule."""

    def test_a_bad_event_and_a_folder_that_is_no_repository_are_silence(self):
        for text in ("", "not json", "[1]", "{}", '{"session_id": "s", "hook_event_name": "PreToolUse", '
                     '"tool_name": "Bash", "tool_input": {"command": 7}}'):
            self.assertIsNone(self.send("PreToolUse", self.home, text=text or " "))
        self.assertIsNone(self.bash(self.home, "git push -f origin main"))

    def test_two_seconds_gone_is_silence(self):
        code = ("import time, project_rules_hook as hook; hook.DEADLINE = 0.2; "
                "hook.handle = lambda event: time.sleep(30) or {'x': 1}; hook.main()")
        started = time.monotonic()
        done = subprocess.run([sys.executable, "-c", code], input=b"{}", capture_output=True, check=False,
                              cwd=helpers.SCRIPTS, timeout=20)
        self.assertEqual((done.returncode, done.stdout), (0, b""))
        self.assertLess(time.monotonic() - started, 15)

    def test_the_repository_is_not_written_and_old_records_are_removed(self):
        repo = self.make({"README.md": PUSH})
        old = os.path.join(self.home, "rules-sessions", "old.json")
        helpers.write(self.home, "rules-sessions/old.json", "{}")
        os.utime(old, (0, 0))
        self.bash(repo, "git push origin main")
        self.assertFalse(os.path.exists(old))
        status = subprocess.run(["git", "-C", repo, "status", "--porcelain", "--ignored"], capture_output=True,
                                check=True)
        self.assertEqual(status.stdout, b"")

    def test_the_rules_are_read_again_when_the_default_branch_moves(self):
        repo = self.make({"README.md": PUSH})
        os.environ["ENGINEERING_LOOP_HOME"] = self.home
        self.addCleanup(os.environ.pop, "ENGINEERING_LOOP_HOME", None)
        self.assertEqual([one["kind"] for one in project_rules_state.rules(repo)], ["push"])
        helpers.write(repo, "README.md", FORCE)
        git(repo, "commit", "-q", "-a", "-m", "other")
        git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
        self.assertEqual([one["kind"] for one in project_rules_state.rules(repo)], ["force"])

    def test_no_shell_parser_is_loaded_where_no_folder_has_a_rule(self):
        repo = self.make({"a.txt": "x"})
        code = ("import sys, project_rules_act as act; act.bash('cd . && git push && npm install a', sys.argv[1], "
                "lambda root: []); print(sorted(name for name in sys.modules if name.startswith('gate_')))")
        done = subprocess.run([sys.executable, "-c", code, repo], capture_output=True, check=True, cwd=helpers.SCRIPTS)
        self.assertEqual(done.stdout.strip(), b"[]")


if __name__ == "__main__":
    unittest.main()
