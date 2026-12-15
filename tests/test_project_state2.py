"""F-EL-STATE2: a clean catch-up is the driver's, a red or conflicting one still gets its session; status shows every
live session, the retry count and failures, and no fixed text; session output is cut and removed."""
import os
import subprocess
import sys
import tempfile
import time
import unittest

from helpers import SCRIPTS, write
from step_layout2 import StepLayout2

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402
import project_run_merge  # noqa: E402
import project_run_transcripts  # noqa: E402
import project_status_rebuild  # noqa: E402


class RedAfterTheMerge(StepLayout2):
    """Two features that are each green alone and red together: the merged tree fails, so a session catches it up."""

    def wait_for(self, names, limit=60):
        """Wait until the stand-in agent of each named feature has started."""
        end = time.monotonic() + limit
        while time.monotonic() < end:
            if all(os.path.exists(os.path.join(self.tmp, "started-" + name)) for name in names):
                return
            time.sleep(0.1)
        self.fail("the sessions did not both start")

    def test_a_merge_that_fails_the_suite_is_parked_for_a_session_not_failed_and_nothing_is_pushed_over_the_branch(self):
        write(self.repo, "check.py", "import os, sys\nsys.exit(1 if os.path.exists('alpha.txt') "
                                     "and os.path.exists('beta.txt') else 0)\n")
        self.commit("check that the two features are not both there")
        self.git("push", "-q", "origin", "main")
        self.started()
        self.plan(alpha="hang_until", beta="hang_until")
        first, second = (self.start_process("run", "--feature", name, split=False) for name in ("alpha", "beta"))
        self.wait_for(("alpha", "beta"))
        open(os.path.join(self.tmp, "go"), "w").close()
        for process in (first, second):
            process.communicate(timeout=120)
        status = self.status()
        parked = next(name for name in ("alpha", "beta") if status["items"][name]["state"] == "parked")
        other = "beta" if parked == "alpha" else "alpha"
        entry = status["items"][parked]
        self.assertEqual((entry["reason"], entry.get("moved")), ("project branch moved", True))
        self.assertNotIn("driver_merge", entry)
        self.assertEqual(status["items"][other]["state"], "merged")
        self.assertEqual(status["totals"]["sessions"], 2)  # the driver ran no session of its own to find that out
        head = self.git("ls-remote", "--heads", "origin", "project/release-1").split()[0]
        self.assertEqual(head, status["items"][other]["commit"])  # the branch is where the first delivery left it
        self.plan()
        self.ok("resume")
        self.ok("tip")
        out = self.ok("run", "--feature", parked, split=False, code=1)  # the catch-up session's tree is red too
        self.assertIn(f"session {parked} catch=1", self.events_text())
        self.assertEqual(self.status()["items"][parked]["state"], "failed", out)
        self.assertIn("the suite fails on the item tip", self.status()["items"][parked]["reason"])


class Merge(unittest.TestCase):
    """project_run_merge.merge on a real repository."""

    def setUp(self):
        """A repository with a base commit and two branches."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = os.path.realpath(folder.name)
        for command in (["init", "-q", "-b", "main"], ["config", "user.name", "T"], ["config", "user.email", "t@e.x"],
                        ["config", "commit.gpgsign", "false"]):
            self.git(*command)
        write(self.repo, "shared.txt", "base\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")
        self.base = self.git("rev-parse", "HEAD")

    def git(self, *args):
        """Run git in the repository and return its output."""
        return subprocess.run(["git", "-C", self.repo, *args], check=True, capture_output=True, text=True).stdout.strip()

    def commit_on(self, parent, name, text):
        """Commit one file on top of parent, leaving the work tree on that commit; return it."""
        self.git("checkout", "-q", "--detach", parent)
        write(self.repo, name, text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", name)
        return self.git("rev-parse", "HEAD")

    def test_a_clean_merge_has_both_parents_both_files_and_a_sign_off_and_moves_no_branch(self):
        item = self.commit_on(self.base, "item.txt", "item\n")
        tip = self.commit_on(self.base, "other.txt", "other\n")
        merged = project_run_merge.merge(self.repo, item, tip, "project/x", "feature")
        self.assertRegex(merged, "^[0-9a-f]{40}$")
        self.assertEqual(self.git("rev-list", "--parents", "-n", "1", merged).split()[1:], [item, tip])
        self.assertEqual(sorted(self.git("ls-tree", "--name-only", merged).split()),
                         ["item.txt", "other.txt", "shared.txt"])
        self.assertIn("Signed-off-by: T <t@e.x>", self.git("log", "-1", "--format=%B", merged))
        self.assertEqual(self.git("rev-parse", "main"), self.base)

    def test_a_conflict_gives_none_so_the_feature_keeps_its_session(self):
        item = self.commit_on(self.base, "shared.txt", "item\n")
        tip = self.commit_on(self.base, "shared.txt", "other\n")
        self.assertIsNone(project_run_merge.merge(self.repo, item, tip, "project/x", "feature"))

    def test_a_merge_driver_the_repo_config_names_is_never_run(self):
        marker = os.path.join(self.repo, "ran")
        self.git("config", "merge.evil.driver", f"touch {marker}; false")
        write(self.repo, ".gitattributes", "shared.txt merge=evil\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "attributes")
        base = self.git("rev-parse", "HEAD")
        item = self.commit_on(base, "shared.txt", "item\nbase\n")
        tip = self.commit_on(base, "shared.txt", "base\nother\n")
        merged = project_run_merge.merge(self.repo, item, tip, "project/x", "feature")
        self.assertFalse(os.path.exists(marker), "the repo's own merge driver ran")
        self.assertIsNone(merged)  # it will not merge where a program could run: the session does
        self.git("config", "--unset", "merge.evil.driver")
        self.assertRegex(project_run_merge.merge(self.repo, item, tip, "p", "f"),
                         "^[0-9a-f]{40}$")  # with no driver named the same edits merge, whatever the attributes say

    def test_a_commit_git_does_not_have_gives_none(self):
        self.assertIsNone(project_run_merge.merge(self.repo, "1" * 40, self.base, "project/x", "feature"))


class StatusText(unittest.TestCase):
    """status.md: every live session, the retry count with its failures, and no text that repeats."""

    def status(self, **more):
        """Return a status of two features."""
        items = {name: {**project_run.new_item(), "state": "running"} for name in ("alpha", "beta")}
        return {"project": "demo", "branch": "project/x", "items": items, "stopped": None, "streak": 0, "ended": [],
                "totals": {"started_at": "t", "sessions": 2, "tokens": None, "agent_runs": 0}, **more}

    def session(self, pid):
        """Return a live session record."""
        return {"pid": pid, "started_at": "then", "permissions": "auto", "heartbeat_at": "beat", "progress_at": "p"}

    def test_two_live_sessions_each_have_a_line_and_one_session_keeps_the_line_it_had(self):
        two = self.status(runs={"alpha": {"session": self.session(11)}, "beta": {"session": self.session(22)}})
        text = project_run.render(two)
        self.assertEqual(text.count("Session running"), 2)
        self.assertIn("Session running (auto) (alpha): process 11 since then, last heartbeat beat, last progress p", text)
        self.assertIn("(beta): process 22", text)
        one = self.status(session=self.session(11), runs={"alpha": {"session": self.session(11)}})
        self.assertIn("\nSession running (auto): process 11 since then, last heartbeat beat, last progress p\n",
                      project_run.render(one))
        self.assertEqual(project_run.render(one).count("Session running"), 1)
        self.assertNotIn("Session running", project_run.render(self.status()))

    def test_a_retried_item_shows_the_retry_count_and_the_failures_it_came_from(self):
        self.assertIsNone(project_status_rebuild.reason_cell({"reason": None}))
        self.assertEqual(project_status_rebuild.reason_cell({"reason": "slow"}), "slow")
        entry = {"reason": None, "retries": 1, "failures": ["the suite is red"]}
        self.assertEqual(project_status_rebuild.reason_cell(entry), "retry 1/2: earlier the suite is red")
        entry = {"reason": "timed out", "retries": 2, "failures": ["the suite is red", "no result"]}
        self.assertEqual(project_status_rebuild.reason_cell(entry),
                         "retry 2/2: earlier the suite is red / no result; now: timed out")
        old = {"reason": None, "retries": 1, "last_failure": "from before the list"}  # a status of the earlier version
        self.assertIn("from before the list", project_status_rebuild.reason_cell(old))
        status = self.status()
        status["items"]["beta"].update(state="waiting", **entry)
        self.assertIn("| retry 2/2: earlier the suite is red / no result; now: timed out |", project_run.render(status))

    def test_the_agent_runs_column_is_empty_when_none_were_reported_and_the_records_block_does_not_repeat_it(self):
        status = self.status()
        status["items"]["alpha"]["agent_runs"] = 3
        status["items"]["beta"].update(agent_runs=0, logged_seconds=90)
        text = project_run.render(status)
        self.assertRegex(text, r"\| alpha \|.*\| 3 \|")
        self.assertRegex(text, r"\| beta \|.* \|  \|")
        self.assertIn("- beta: 1m30s in the run log", text)
        self.assertNotIn("agent runs\n", text.split("From the records")[1])
        self.assertNotIn("- alpha:", text.split("From the records")[1])


class Transcripts(unittest.TestCase):
    """A session's output files: cut when over the size, never read once cut, removed when the split ships."""

    def setUp(self):
        """A sessions folder."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = os.path.realpath(folder.name)
        self.stem = os.path.join(self.folder, "session-0001")

    def test_a_file_within_the_size_is_left_alone(self):
        write(self.folder, "session-0001.out", "x" * 1000)
        self.assertEqual(project_run_transcripts.cap_output(self.stem), [])
        self.assertFalse(project_run_transcripts.was_cut(self.stem + ".out"))

    def test_a_file_past_the_size_keeps_its_last_lines_and_is_marked_cut_so_the_count_uses_the_transcripts(self):
        project_run_transcripts.CAP, project_run_transcripts.KEEP = 1000, 200
        self.addCleanup(lambda: setattr(project_run_transcripts, "CAP", 64 * 1024 * 1024))
        self.addCleanup(lambda: setattr(project_run_transcripts, "KEEP", 1024 * 1024))
        write(self.folder, "session-0001.out", "".join(f"line {number:04d}\n" for number in range(200)))
        write(self.folder, "session-0001.err", "e" * 10)
        self.assertEqual(project_run_transcripts.cap_output(self.stem), [self.stem + ".out"])
        with open(self.stem + ".out", encoding="utf-8") as handle:
            kept = handle.read()
        self.assertLessEqual(len(kept), 200)
        self.assertTrue(kept.startswith("line ") and kept.endswith("line 0199\n"), kept[:30])
        self.assertTrue(project_run_transcripts.was_cut(self.stem + ".out"))
        self.assertEqual(project_run.output_of(self.stem + ".out"), "")  # a cut output is not read for usage
        self.assertEqual(project_run.output_of(self.stem + ".err"), "e" * 10)

    def test_shipping_removes_the_sessions_outputs_and_nothing_else(self):
        for name in ("session-0001.out", "session-0001.err", "session-0001.cut", "session-0002.out", "keep.json",
                     "changed-x.json"):
            write(self.folder, name, "x")
        self.assertEqual(project_run_transcripts.drop_transcripts({"sessions_dir": self.folder}), 4)
        self.assertEqual(sorted(os.listdir(self.folder)), ["changed-x.json", "keep.json"])
        self.assertEqual(project_run_transcripts.drop_transcripts({}), 0)


if __name__ == "__main__":
    unittest.main()
