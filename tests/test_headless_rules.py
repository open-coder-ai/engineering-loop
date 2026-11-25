"""Tests that an item session's allowed-tools list covers every command the skills tell it to run."""
import glob
import os
import re
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402

ROOT = os.path.dirname(SCRIPTS)
CASE = os.path.join(SCRIPTS, "dry_run_cases", "project-three-items", "project-folder", "preflight.md")
TEMPLATE = os.path.join(ROOT, "skills", "rules", "templates", "project-preflight.md")
SPECS = os.path.join(os.sep, "specs-repo")

# Run by a person, never by an item session: the driver adds no rule for them.
PERSON_SCRIPTS = {"dry_run.py", "preflight.py", "project_run.py"}
# git forms the skills only name as refused, as gate documentation, or in setup (a person runs setup).
NOT_RUN = (
    "git reset", "git restore --source", "git send-pack", "git bisect run", "git difftool -x",
    "git submodule foreach", "git worktree add", "git branch -f", "git config", "git -c core.fsmonitor=",
    "git add -A && git commit",
)
# Spans that name a command without running it (a project lists git checkout or git switch itself).
NAMES = ("git -C", "git switch")
# Built in read-only commands: Claude Code runs them without a rule (permissions page, "Read-only commands").
READ_ONLY = ("git status", "git diff")
# gh is allowed only through a project's own prefixes (its preflight.md); the driver adds none.
GH = re.compile(r"^gh ")


def rules_of(argv):
    """Return the Bash rules in a session command line's allowed-tools value."""
    return [rule for rule in argv[argv.index("--allowedTools") + 1].split(",") if rule.startswith("Bash(")]


def matches(rule, command):
    """Say whether a Bash(...) rule matches a command as Claude Code documents: text before a * is literal."""
    body = rule[len("Bash("):-1]
    pattern = ".*".join(re.escape(part) for part in body.split("*"))
    if body.endswith(" *") and body.count("*") == 1:
        pattern = re.escape(body[:-2]) + "(?: .*)?"
    return re.fullmatch(pattern, command, re.DOTALL) is not None


def allowed(command, rules):
    """Say whether any rule matches the command, or a stripped timeout wrapper leaves one that does."""
    command = re.sub(r"^timeout \d+ ", "", command)
    return any(matches(rule, command) for rule in rules)


def skill_commands():
    """Return (file, command) for every code span in skills/**/*.md that starts python, git or gh, expanded."""
    found = []
    for path in sorted(glob.glob(os.path.join(ROOT, "skills", "**", "*.md"), recursive=True)):
        relative = os.path.relpath(path, os.path.join(ROOT, "skills"))
        skill = relative.split(os.sep)[0]
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        for span in re.findall(r"(?<!`)`([^`\n]+(?:\n[^`\n]+)*)`(?!`)", text):
            command = re.sub(r"\s+", " ", span).strip()
            if re.match(r"^(?:timeout \d+ )?(?:python3?|git|gh)\b", command):
                command = command.replace("${CLAUDE_SKILL_DIR}", f"{ROOT}/skills/{skill}")
                found.append((relative, command))
    return found


def session_rules():
    """Return the Bash rules the driver builds for the case's own project."""
    with open(CASE, encoding="utf-8") as handle:
        commands = project_run.allowed_commands(handle.read())
    return rules_of(project_run.session_argv("claude", "p", commands, add_dir=SPECS))


class EveryCommandTheSkillsGive(unittest.TestCase):
    """What the skills tell a session to run is allowed, and only what is listed above is left out."""

    def test_the_extraction_finds_the_scripts_and_git_dash_c(self):
        commands = [command for _, command in skill_commands()]
        self.assertGreater(sum("/scripts/" in command for command in commands), 40)
        self.assertTrue(any(command.startswith("git -C ") for command in commands))

    def test_every_script_call_is_allowed_unless_only_a_person_runs_it(self):
        rules, refused = session_rules(), []
        for relative, command in skill_commands():
            script = re.search(r"/scripts/([a-z_]+\.py)\"", command)
            if script and script.group(1) not in PERSON_SCRIPTS and not allowed(command, rules):
                refused.append((relative, command))
        self.assertEqual(refused, [])

    def test_every_git_command_is_allowed_built_in_or_listed_as_not_run(self):
        rules, refused = session_rules(), []
        for relative, command in skill_commands():
            if not command.startswith("git ") or command in NAMES or command.startswith(NOT_RUN) or command.startswith(READ_ONLY):
                continue
            if not allowed(command, rules):
                refused.append((relative, command))
        self.assertEqual(refused, [])

    def test_no_gh_command_is_allowed_by_the_driver_and_none_by_the_case(self):
        rules = session_rules()
        for _, command in skill_commands():
            if GH.match(command):
                self.assertFalse(allowed(command, rules), command)

    def test_a_person_only_script_and_other_commands_stay_refused(self):
        rules = session_rules()
        base = f"{ROOT}/skills/run/../../scripts"
        for command in (f'python "{base}/project_run.py" start', f'python "{base}/dry_run.py" start',
                        f'python "{base}/preflight.py" check x', f'python "{ROOT}/../elsewhere/scripts/loop_paths.py" show',
                        f'python "{base}/loop_paths.py"; rm -rf x', f'python "{base}/other.py" x', "python -c pass",
                        "python3 -c pass", "git -C x reset --hard", "git -C x branch -D y", "git -c core.fsmonitor=x add .",
                        "git clean -fd", "gh pr merge", "rm -rf x"):
            self.assertFalse(allowed(command, rules), command)

    def test_the_script_rules_are_one_per_script_and_name_the_real_plugin_folder(self):
        rules = session_rules()
        scripts = [rule for rule in rules if "/scripts/" in rule]
        self.assertEqual(len(scripts), len(set(scripts)))
        for rule in scripts:
            self.assertIn(f'python "{ROOT}/skills/*/../../scripts/', rule)
        names = {re.search(r"scripts/([a-z_]+)\.py", rule).group(1) + ".py" for rule in scripts}
        self.assertFalse(names & PERSON_SCRIPTS)
        self.assertTrue(names <= {os.path.basename(path) for path in glob.glob(os.path.join(SCRIPTS, "*.py"))})

    def test_the_template_and_the_case_allow_no_bare_python(self):
        for path in (TEMPLATE, CASE):
            with open(path, encoding="utf-8") as handle:
                names = project_run.allowed_commands(handle.read().replace("[and the project's own prefixes, "
                                                                           "comma-separated]", "`./run.sh`"))
            self.assertFalse([name for name in names if re.fullmatch(r"python[0-9.]*", name)], path)


class SpecsFolder(unittest.TestCase):
    """The specs repo is outside the item session's folder, so the session is given it."""

    def test_the_claude_command_line_adds_the_specs_repo(self):
        argv = project_run.session_argv("claude", "p", ["git status"], add_dir=SPECS)
        self.assertEqual(argv[argv.index("--add-dir") + 1], SPECS)
        self.assertNotIn("--add-dir", project_run.session_argv("claude", "p", ["git status"]))

    def test_a_stand_in_command_is_not_given_the_flag(self):
        self.assertNotIn("--add-dir", project_run.session_argv("claude", "p", ["git status"], "echo __PROMPT__", None, SPECS))

    def test_the_driver_passes_the_specs_repo_when_it_starts_a_session(self):
        ctx = {"agent": "claude", "commands": ["git status"], "agent_command": None, "specs": SPECS,
               "cfg": {"session_limits": {"turns": None, "usd": None}}, "sessions_dir": os.devnull + "x"}
        with mock.patch.object(project_run, "session_argv", side_effect=RuntimeError) as built, \
                mock.patch.object(project_run, "budget_stop"):
            with self.assertRaises(RuntimeError):
                project_run.run_session(ctx, {"totals": {"sessions": 0}}, "p")
        self.assertEqual(built.call_args[0][-1], SPECS)


if __name__ == "__main__":
    unittest.main()
