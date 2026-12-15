"""Tests for the driver's order of checks at delivery, the session dollar cap, a failed fetch and the finish probe."""
import os
import sys
import tempfile
from unittest import mock

from guard_fixtures import AWS
from helpers import MODELS, SCRIPTS, RepoCase, write
import test_preflight
import test_project_guard_deliver as guard_deliver

sys.path.insert(0, SCRIPTS)
import preflight  # noqa: E402
import project_run  # noqa: E402
import suite_box  # noqa: E402

REASON = "finish starts no session"


class SuiteAfterChecks(guard_deliver.Base):
    """An item that adds a made-up key, delivered with a suite command that records that it ran."""

    def prepare(self):
        """Add the commit holding the key, verify the item again and swap in the recording suite."""
        write(self.repo, "config.py", f'KEY = "{AWS}"\n')
        self.commit(f"[{self.number}] T02: config")
        self.verify_again()
        self.started = []  # counted outside the box, which stops a marker file a suite command writes outside its clone
        real = suite_box.passes

        def counted(ctx, command, *rest):
            """Count the suite commands started, then run them."""
            self.started.append(command)
            return real(ctx, command, *rest)

        patcher = mock.patch.object(suite_box, "passes", counted)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.ctx["cfg"]["suite"] = [f"{sys.executable} -c pass"]

    def test_an_enforce_blocker_never_runs_the_items_tests(self):
        outcome, _ = self.run_as("enforce")
        self.assertEqual(outcome[0], "parked")
        self.assertEqual(self.started, [], "the candidate's suite ran before the guard scan refused it")
        self.assertEqual(self.project_head(), self.project_tip)

    def test_a_gate_refusal_never_runs_the_items_tests(self):
        self.ctx["gate_check"] = [sys.executable, "-c", "import sys; sys.exit(1)"]
        outcome, _ = self.run_as("report")
        self.assertEqual(outcome, ("failed", "loop_gate.py check merge refuses the item tip"))
        self.assertEqual(self.started, [])

    def test_the_items_tests_do_not_see_the_production_remote(self):
        remote = self.git("remote", "get-url", "origin")
        self.assertNotEqual(remote, project_run.suite_clone.NO_REMOTE)
        # the suite passes only when the clone's origin is the cut-off one, not the production remote
        self.ctx["cfg"]["suite"] = [f'test "$(git remote get-url origin)" = "{project_run.suite_clone.NO_REMOTE}"']
        self.assertIsNone(self.run_as("report")[0])
        self.assertEqual(len(self.started), 1)
        self.assertEqual(self.project_head(), self.tip)

    def test_when_nothing_refuses_the_suite_still_runs_once_before_the_branch_moves(self):
        outcome, _ = self.run_as("report")
        self.assertIsNone(outcome)
        self.assertEqual(len(self.started), 1)
        self.assertEqual(self.project_head(), self.tip)


class SessionDollars(RepoCase):
    """The dollar cap a session is started with."""

    def ctx(self, cap, per_session, spent=9.99, sessions=3, costed=3):
        """Return a context and a status with the given caps and spend."""
        cfg = {"usd_cap": cap, "session_limits": {"turns": None, "usd": per_session}}
        return {"cfg": cfg}, {"totals": {"sessions": sessions, "sessions_costed": costed, "usd": spent}}

    def test_the_remaining_project_dollars_cap_the_session(self):
        self.assertEqual(project_run.session_usd(*self.ctx(10.0, 5.0)), 0.01)

    def test_the_session_cap_wins_while_the_project_has_more_left(self):
        self.assertEqual(project_run.session_usd(*self.ctx(10.0, 5.0, spent=1.0)), 5.0)

    def test_without_a_session_cap_the_remainder_is_the_cap_and_without_a_project_cap_none(self):
        self.assertEqual(project_run.session_usd(*self.ctx(10.0, None)), 0.01)
        self.assertIsNone(project_run.session_usd(*self.ctx(None, None)))
        self.assertEqual(project_run.session_usd(*self.ctx(None, 5.0)), 5.0)

    def test_an_unreported_session_counts_at_the_session_cap_in_the_remainder(self):
        self.assertEqual(project_run.session_usd(*self.ctx(10.0, 2.0, spent=1.0, sessions=3, costed=2)), 2.0)
        self.assertEqual(project_run.session_usd(*self.ctx(10.0, 2.0, spent=7.0, sessions=3, costed=2)), 1.0)

    def test_less_than_a_cent_left_stops_the_driver_before_a_session(self):
        ctx, status = self.ctx(10.0, 5.0, spent=9.9999999)
        ctx["cfg"]["limits"] = {"sessions": None, "tokens": None, "hours": None}
        status["totals"]["sessions_measured"] = 3
        with self.assertRaises(project_run.Stopped):
            project_run.budget_stop(ctx, status)
        status["totals"]["usd"] = 9.98
        project_run.budget_stop(ctx, status)

    def test_the_session_starts_with_that_flag_value(self):
        ctx = {"cfg": {"usd_cap": 10.0, "session_limits": {"turns": None, "usd": 5.0}, "limits": {
            "sessions": None, "tokens": None, "hours": None}}, "agent": "claude", "commands": ["git status"],
            "agent_command": None, "specs": self.repo, "sessions_dir": self.repo}
        status = {"totals": {"sessions": 3, "sessions_costed": 3, "usd": 9.99}, "items": {}, "models": MODELS}
        with mock.patch.object(project_run, "session_argv", side_effect=project_run.Refused("stop here")) as built:
            with self.assertRaises(project_run.Refused):
                project_run.run_session(ctx, status, "p")
        self.assertEqual(built.call_args[0][4], {"turns": None, "usd": 0.01})


class FetchFails(RepoCase):
    """The project branch tip when git fetch fails."""

    def setUp(self):
        """Give the repo a project branch."""
        super().setUp()
        self.git("branch", "project/demo")
        self.ctx, self.status = {"production": self.repo}, {"branch": "project/demo"}

    def test_a_remote_that_cannot_be_fetched_is_refused_not_answered_with_a_stale_tip(self):
        self.git("remote", "add", "origin", os.path.join(self.repo, "missing", "gone.git"))
        with self.assertRaises(project_run.Refused) as caught:
            project_run.project_tip(self.ctx, self.status)
        self.assertIn("cannot fetch origin", str(caught.exception))

    def test_a_repo_with_no_origin_still_answers_with_its_own_branch(self):
        self.assertEqual(project_run.project_tip(self.ctx, self.status), self.base)


class FinishProbe(test_preflight.Case):
    """Check 11 when the driver's finish says it starts no session."""

    def test_the_probe_is_skipped_with_the_reason_and_no_agent_runs(self):
        log = os.path.join(self.tools, "agent.log")
        spy = f"{sys.executable} -c \"open({log!r}, 'a').write('ran')\" __PROMPT__ __MODE__"
        with mock.patch.dict(os.environ, {project_run.NO_PROBE: REASON}):
            self.assertEqual(self.status(preflight.check_agent, agent_command=spy), ("skipped", REASON))
        self.assertFalse(os.path.exists(log))

    def test_the_driver_sets_the_reason_only_for_finish(self):
        seen = []
        ctx = {"sessions_dir": self.tools, "preflight": ["x"], "cfg": {"suite": []}}
        with mock.patch.object(project_run, "check_run", side_effect=lambda *a: seen.append(a[4])):
            project_run.run_preflight(ctx, REASON)
            with mock.patch.dict(os.environ, {project_run.NO_PROBE: "left over"}):
                project_run.run_preflight(ctx)
        self.assertEqual(seen[0][project_run.NO_PROBE], REASON)
        self.assertNotIn(project_run.NO_PROBE, seen[1])


class PreflightRepo(test_preflight.Case):
    """C2: the preflight starts in the production repo, because its --repo defaults to the folder it starts in."""

    def test_the_preflight_command_starts_in_the_production_repo(self):
        repo, elsewhere = (os.path.realpath(tempfile.mkdtemp()) for _ in range(2))
        seen = os.path.join(self.tools, "cwd")
        code = f"import os; open({seen!r}, 'w').write(os.getcwd())"
        ctx = {"sessions_dir": self.tools, "preflight": [sys.executable, "-c", code], "cfg": {"suite": []},
               "folder": elsewhere, "production": repo}
        start = os.getcwd()
        os.chdir(elsewhere)
        try:
            project_run.run_preflight(ctx)
        finally:
            os.chdir(start)
        with open(seen, encoding="utf-8") as handle:
            self.assertEqual(os.path.realpath(handle.read()), repo)
