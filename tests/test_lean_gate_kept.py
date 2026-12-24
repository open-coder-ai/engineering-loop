"""The lean twins of the small path's gate tests: what those protected holds on a lean run too."""
import json
import os
import shlex
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, run_script, write
from test_lean_gate import LeanBase

sys.path.insert(0, SCRIPTS)
import check_tests_locked_red  # noqa: E402
import gate_readings  # noqa: E402
import gate_wrappers  # noqa: E402
import lean_record  # noqa: E402
import loop_gate  # noqa: E402
import loop_gate_hook  # noqa: E402
from gate_shell import program_name  # noqa: E402

KEY = "AKIA" + "QWERTYUIOP234567"
LINE = f'KEY = "{KEY}"\n'
SECRET = "a secret-shaped value is added"


class Kept(LeanBase):
    """A lean run at the build step, judged as a command of the agent is."""

    def hooked(self, command, env=None):
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command},
                   "cwd": self.repo, "session_id": "s-1"}
        code, out, err = run_script("loop_gate.py", "hook", env={**self.env, **(env or {})}, cwd=self.repo,
                                    stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out)["permissionDecisionReason"] if out.strip() else ""


class Windows(Kept):
    """Quoted Windows paths."""

    def test_a_push_to_main_through_a_quoted_windows_path_stays_refused(self):
        self.build()
        loop_gate.known.cache_clear()
        with mock.patch.object(gate_readings, "WINDOWS", True), mock.patch.object(loop_gate_hook, "WINDOWS", True):
            self.assertEqual(loop_gate_hook.judge("git status", self.repo), [])
            for command in ("'C:\\Program Files\\Git\\cmd\\git.exe' push origin main", '"C:\\x\\git" push --force',
                            "'C:\\x\\sh.exe' -c 'git push origin main'"):
                self.assertTrue(loop_gate_hook.judge(command, self.repo), command)

    def test_a_drive_path_is_literal_on_windows_and_nothing_else_is(self):
        def found(word, windows=True):
            with mock.patch.object(gate_readings, "WINDOWS", windows):
                return gate_wrappers.hidden(["python3", word, "check", "push"], program_name)

        for word in ("D:\\a\\plugin\\scripts\\lean_step.py", "\\\\host\\share\\lean_step.py"):
            self.assertIsNone(found(word), word)
            self.assertEqual(found(word, windows=False), ("unread", 1), word)
        for word in ("D:\\a\\$x\\lean_step.py", "D:\\a\\`x`", "D:\\a b\\x.py", "a\\b.py", "gi\\t"):
            self.assertEqual(found(word), ("unread", 1), word)


class Held(Kept):
    """A started run is held, and stays held."""

    def test_a_commit_before_build_is_refused(self):
        lean_record.put(self.spec, "step", "points")
        write(self.repo, "slug.py", "x = 1\n")
        self.assert_finds(self.check("commit"), "before the build step")

    def test_the_gate_holds_a_started_run_before_any_points_exist(self):
        other = self.feature("fresh")
        self.git("checkout", "-q", "-b", "loop/fresh", "main")
        lean_record.start(other, self.repo, "main")
        write(self.repo, "slug.py", "x = 1\n")
        self.assert_finds(self.check("commit"), "no builder is chosen")

    def test_a_second_start_keeps_the_first_base(self):
        self.build()
        self.assertEqual(lean_record.start(self.spec, self.repo, "HEAD"), self.base)
        self.assertEqual(lean_record.entry(self.spec)["base"], self.base)

    def test_removing_a_run_file_does_not_leave_the_path(self):
        self.built()
        shutil.rmtree(os.path.join(self.spec, ".run"))
        self.assertTrue(lean_record.is_lean(self.spec))
        self.assert_finds(self.check("push"), "points.md changed")
        os.remove(os.path.join(self.spec, "feature.md"))  # the folder is no longer a run's: the full path's rules
        self.assert_finds(self.check("push"), "spec first")

    def test_an_agent_cannot_leave_it(self):
        record = os.path.join(self.home, "close-review-accepted.json")
        for command in (f"rm {record}", f"mv {record} /tmp/gone", f"echo '{{}}' > {record}",
                        f"python3 -c \"import lean_record; lean_record.put('{self.spec}', 'step', None)\""):
            self.assertTrue(self.said(command), command)
        with self.assertRaises(SystemExit):
            lean_record.main(["full", self.spec, "--by", "agent"])  # there is no command that leaves
        self.assertTrue(lean_record.is_lean(self.spec))

    def test_the_hook_run_as_a_command_is_refused_by_the_gate(self):
        line = shlex.join(["python3", os.path.join(SCRIPTS, "run_log_hook.py"), "post"])
        self.assertIn("the Agent hook is run by the app", self.hooked(line))

    def test_the_gate_refuses_a_forged_origin_main(self):
        self.assertTrue(self.said("git update-ref refs/remotes/origin/main HEAD"))

    def test_a_local_commit_on_main_stays_in_the_diff(self):
        self.build()
        self.git("checkout", "-q", "main")
        write(self.repo, "local.py", LINE)
        self.commit("on the local main only")
        local = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", f"loop/{self.NAME}")
        self.git("merge", "-q", "--no-edit", "main")
        self.facts()
        self.end()
        self.assert_finds(self.check("push"), SECRET)
        self.facts(base=local)  # and facts taken from that commit on would not count
        self.assert_finds(self.check("push"), "another base")

    def test_a_run_started_in_a_dry_runs_loop_home_is_held_by_the_hand_driven_gate(self):
        root = os.path.realpath(self.folder_())
        home, temp, sandbox = (os.path.join(root, name) for name in ("home", "tmp", "sandbox"))
        os.makedirs(home)
        os.makedirs(temp)
        env = {"HOME": home, "USERPROFILE": home, "TMPDIR": temp, "TMP": temp, "TEMP": temp,
               "ENGINEERING_LOOP_HOME": "", "ENGINEERING_LOOP_SPECS": ""}
        code, out, err = run_script("dry_run.py", "start", "--dir", sandbox, "--case", "word-count", env=env)
        self.assertEqual(code, 0, out + err)
        production = os.path.join(sandbox, "production")
        for words in (("split", "add", "--name", "single"), ("add", "--name", "top-words", "--split", "single")):
            code, out, err = run_script("dry_run.py", "exec", "loop_features.py", *words, env=env, cwd=production)
            self.assertEqual(code, 0, out + err)
        folder = os.path.join(sandbox, "specs", "word-count", "single", "top-words")
        self.git("checkout", "-q", "-B", "loop/top-words", repo=production)
        with mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": os.path.join(sandbox, "loop-home")}):
            lean_record.start(folder, production, "main")
        write(production, "wordcount/top.py", "TOP = 1\n")
        self.git("add", "-A", repo=production)
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": production,
                   "tool_input": {"command": 'git commit -s -m "feat: top"'}}
        code, out, err = run_script("loop_gate.py", "hook", env=env, cwd=production, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        self.assertIn("lean: no builder is chosen", out)


class Secrets(Kept):
    """Secrets at commit, push and pull request; a refusal names the place, never the value."""

    def test_a_secret_in_a_staged_file_is_refused(self):
        write(self.repo, ".env", LINE)
        self.git("add", "-f", ".env")
        self.assert_finds(self.check("commit"), ".env")

    def test_a_secret_in_an_untracked_file_the_same_command_adds_is_refused(self):
        write(self.repo, "notes.py", LINE)
        write(self.home, "list.txt", "notes.py\n")
        named = "git add --pathspec-from-file=" + shlex.quote(os.path.join(self.home, "list.txt"))
        for add in ("git add notes.py", "git add -A", "git add .", named):
            self.assertIn(SECRET, self.hooked(f"{add} && git commit -s -m 'feat: slug'"), add)

    def test_a_secret_in_an_untracked_file_the_points_name_is_refused(self):
        fresh = self.feature("named")
        self.git("checkout", "-q", "-b", "loop/named", "main")
        lean_record.start(fresh, self.repo, "main")
        write(fresh, ".run/points.md", "Request:\nx\nP1: x\nFiles: `./new.py`, slug.py, .env.local\nTouches: none\n")
        lean_record.put(fresh, "choice", {})
        lean_record.put(fresh, "step", "build")
        write(self.repo, "new.py", LINE)
        self.assert_finds(self.check("commit"), SECRET)
        os.remove(os.path.join(self.repo, "new.py"))
        write(self.repo, ".env.local", LINE)  # named, but a secret-named file is never the run's
        self.assertEqual(self.check("commit"), [])
        self.git("add", "-f", ".env.local")
        self.assert_finds(self.check("commit"), ".env.local")  # one that somebody staged stays refused
        self.git("rm", "-q", "--cached", ".env.local")
        os.remove(os.path.join(self.repo, ".env.local"))
        write(self.repo, "mine.py", LINE)  # a person's own file that the run never named
        self.assertEqual(self.check("commit"), [])

    def test_a_secret_is_refused_at_commit_and_at_the_pull_request_and_never_printed(self):
        write(self.repo, "slug.py", LINE)
        found = self.check("commit")
        self.assert_finds(found, SECRET)
        self.assertNotIn(KEY, " ".join(found))
        self.commit("key")
        self.facts()
        self.end()
        self.push()
        for event in ("push", "pr"):
            found = self.check(event)
            self.assert_finds(found, SECRET)
            self.assertNotIn(KEY, " ".join(found))


class Lines(Kept):
    """A line that does several things is refused for what it would be refused one at a time."""

    def test_the_one_line_commit(self):
        write(self.repo, ".env", LINE)
        write(self.repo, "other.py", "x = 1\n")
        line = "git add -f {} && git commit {}-s -m 'feat: x'"
        self.assertIn("secret", self.said(line.format(".env", "")))
        self.assertIn("--no-verify", self.said(line.format("other.py", "--no-verify ")))

    def test_push_and_pull_request_lines(self):
        found = self.built()
        path = self.body(self.block(found))
        self.assertIn("default branch", self.said("git push origin main"))
        self.assertEqual(self.said(self.create(path)), "")
        self.build("x = 2\n")
        self.push()
        self.assertIn("end block", self.said(self.create(path)))


class FullPathLock(unittest.TestCase):
    """The full path's rule that lived beside the small path's exception."""

    def test_a_folder_with_no_run_log_asks_for_no_red_record(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(check_tests_locked_red.refuse_missing_red(folder, "T01", {"tests/t.py": "0"}, [], {}))


if __name__ == "__main__":
    unittest.main()
