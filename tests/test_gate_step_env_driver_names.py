"""C-R R9 and G4-4 (the leftovers of GATE-FIX-2): the names the driver sets for an item session, and the text a person's
step is refused with in an agent that has no Claude Code permission modes.

R9: ENGINEERING_LOOP_ALLOWED (run_in_checkout.py) and ENGINEERING_LOOP_FEATURE and CLAUDE_PROJECT_DIR
(run_in_worktree.py) decide what those scripts run, and an agent that sets one in the command line chooses it. The gate
refuses each spelled way (a prefix, env, export, an earlier assignment, unset); the plain command, and a value that is
the session's own, pass.
"""
import json
import os
import shlex
import sys
import tempfile

from helpers import SCRIPTS, RepoCase, run_script
from test_gate_bootstrap import Case

sys.path.insert(0, SCRIPTS)
import gate_step_env  # noqa: E402
import person_step  # noqa: E402

SHELL_SCRIPTS = SCRIPTS.replace(os.sep, "/")  # Git Bash drops the backslash of an unquoted path
CHECKOUT = f"python3 {SHELL_SCRIPTS}/run_in_checkout.py -- python3 -m pytest -q"
WORKTREE = f"python3 {SHELL_SCRIPTS}/run_in_worktree.py --help"
CASES = (("ENGINEERING_LOOP_ALLOWED", '\'["bash"]\'', CHECKOUT), ("ENGINEERING_LOOP_FEATURE", "other", WORKTREE),
         ("CLAUDE_PROJECT_DIR", "/tmp/elsewhere", WORKTREE))


class FirstSight(Case):
    """Case, without the person's accept-config step in its setUp: the gate records a repo's settings at its first sight,
    so these tests need no person's step (and none can run in an agent's process tree, which is the point)."""

    def setUp(self):
        """Make origin and link the specs repo."""
        RepoCase.setUp(self)
        self.specs, self.project = self.specs_repo()
        home, remote = tempfile.TemporaryDirectory(), tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.addCleanup(remote.cleanup)
        self.home, self.bare = home.name, os.path.join(remote.name, "origin.git")
        self.env = {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": self.home}
        os.mkdir(self.bare)
        self.git("init", "-q", "--bare", repo=self.bare)
        self.git("remote", "add", "origin", self.bare)


class DriverNames(FirstSight):
    """A step that reads a name the driver sets is refused when the command sets it, and runs when it does not."""

    def test_each_spelled_way_to_set_a_name_is_refused(self):
        for name, value, script in CASES:
            for form in (f"{name}={value} {script}", f"export {name}={value}; {script}", f"{name}={value}\n{script}",
                         f"env {name}={value} {script}", f"{name}={value}; {script}", f"unset {name}; {script}",
                         f"env -u {name} {script}", f"export {name}={value} && {script}"):
                with self.subTest(form=form):
                    why = self.refused(form)
                    self.assertIn(f"the driver sets {name} for an item session", why)

    def test_a_name_built_by_printf_read_or_a_function_prefix_is_refused(self):
        for name, value, script in CASES:
            for form in (f"printf -v {name} x; {script}", f"read {name} <<< x; {script}",
                         f"f() {{ {script}; }}; {name}=x f", f"function f {{ {script}; }}; {name}=x f"):
                with self.subTest(form=form):
                    self.assertIn("sets what the driver sets", self.refused(form))

    def test_a_read_a_function_and_a_value_of_its_own_pass(self):
        own = {"ENGINEERING_LOOP_ALLOWED": '["python3 -m pytest -q"]', "ENGINEERING_LOOP_FEATURE": "001-export",
               "CLAUDE_PROJECT_DIR": self.repo}
        for name, _, script in CASES:
            for form in (f"read line; {script}", f"printf -v line x; {script}", f"f() {{ {script}; }}; f",
                         f"echo ${name}; {script}", f"echo ${{{name}:-none}}; {script}"):
                with self.subTest(form=form):
                    self.assertIsNone(self.hook(form, env=own), form)

    def test_the_plain_command_and_a_value_that_is_the_sessions_own_pass(self):
        own = {"ENGINEERING_LOOP_ALLOWED": '["python3 -m pytest -q"]', "ENGINEERING_LOOP_FEATURE": "001-export",
               "CLAUDE_PROJECT_DIR": self.repo}
        for name, _, script in CASES:
            with self.subTest(name=name):
                self.assertIsNone(self.hook(script, env=own))  # no prefix: nothing set
                self.assertIsNone(self.hook(f"{name}={shlex.quote(own[name])} {script}", env=own))  # its own value
                self.assertIsNone(self.hook(f"echo {name}=x; {script}", env=own))  # a word, not an assignment

    def test_the_names_do_not_change_what_other_steps_may_be_run_with(self):
        """Only the two scripts read these names: another step with one of them set is judged as before."""
        for name, value, _ in CASES:
            with self.subTest(name=name):
                self.assertIsNone(self.hook(f"{name}={value} python3 {SCRIPTS}/check_coverage.py --help"))

    def test_the_other_name_still_reads_as_before(self):
        why = self.refused(f"ENGINEERING_LOOP_HOME=/tmp/x python3 {SCRIPTS}/project_step.py run")
        self.assertIn("a step reads its records from the session's own loop home", why)
        self.assertEqual(gate_step_env.refusal("run_in_checkout.py", "ENGINEERING_LOOP_HOME"),
                         gate_step_env.REFUSAL.format(script="run_in_checkout.py", name="ENGINEERING_LOOP_HOME"))


class OtherAgentsText(FirstSight):
    """A person's step in an agent with no Claude Code permission modes is told the person's terminal, and the command."""

    STEP = f"python3 {SHELL_SCRIPTS}/loop_gate.py accept-config --repo X"
    MODES = ("permission mode", "default, acceptEdits", "plan mode", "Switch to")

    def refusal_for(self, agent, command=None):
        """Return the text the gate prints for a person's step called by a named agent."""
        payload = {"tool": "bash", "args": {"command": command or self.STEP}, "cwd": self.repo, "sessionID": "s1",
                   "tool_name": "Bash", "tool_input": {"command": command or self.STEP}, "hook_event_name": "PreToolUse"}
        code, out, err = run_script("loop_gate.py", "hook", "--agent", agent, env=self.env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return out

    def test_every_named_agent_is_told_its_own_way_and_no_claude_code_modes(self):
        for agent in ("codex", "cursor", "copilot", "droid", "gemini", "kimi", "opencode"):
            with self.subTest(agent=agent):
                text = person_step.mode_refusal(None, agent, self.STEP)
                self.assertIn("in their own terminal", text)
                self.assertIn(self.STEP, text)
                self.assertIn(agent, text)
                for words in self.MODES:
                    self.assertNotIn(words, text)

    def test_through_the_hook_a_named_agents_step_is_refused_with_that_text(self):
        for agent in ("codex", "opencode", "gemini"):
            with self.subTest(agent=agent):
                out = self.refusal_for(agent)
                self.assertIn("in their own terminal", out)
                for words in self.MODES:
                    self.assertNotIn(words, out)

    def test_claude_code_keeps_its_text_and_a_mode_that_asks_is_not_refused(self):
        for agent in (None, "claude"):
            text = person_step.mode_refusal("dontAsk", agent, self.STEP)
            self.assertIn("in permission mode dontAsk no prompt is assured", text)
            self.assertIn("Switch to default, acceptEdits, auto or plan mode", text)
            self.assertIsNone(person_step.mode_refusal("default", agent, self.STEP))
        self.assertIsNone(person_step.mode_refusal("plan", "codex", self.STEP))

    def test_a_long_command_is_shortened_and_the_text_is_one_line(self):
        text = person_step.mode_refusal(None, "codex", "python3 x.py\n" + "a " * 400)
        self.assertLess(len(text), 600)
        self.assertNotIn("\n", text)

    def test_opencodes_plugin_reads_an_ask_as_the_prompts_text_and_not_as_a_failed_gate(self):
        path = os.path.join(os.path.dirname(SCRIPTS), "hooks", "opencode-gate.js")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn('answer.permissionDecision === "ask"', text)
        self.assertIn("String(answer.permissionDecisionReason)", text)
