"""Tests that an item session's allowed-tools list covers every command the skills tell it to run."""
import contextlib
import glob
import io
import json
import ntpath
import os
import pathlib
import re
import sys
import shutil
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, skill_text

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402

ROOT = os.path.dirname(SCRIPTS)
CASE = os.path.join(SCRIPTS, "dry_run_cases", "project-three-items", "project-folder", "preflight.md")
TEMPLATE = os.path.join(ROOT, "skills", "rules", "templates", "project-preflight.md")
SPECS = os.path.join(os.sep, "specs-repo")
MODELS = {"explore": "haiku", "write": "sonnet", "review": "opus", "lead": "fable"}  # the person's recorded answer

# Run by a person, never by an item session: the driver adds no rule for them.
PERSON_SCRIPTS = {"dry_run.py", "import_spec_publish.py", "preflight.py", "project_run.py", "project_verify.py",
                  "check_settings.py", "run_models.py",
                  "folder_backend.py"}  # TYPED-2: its snapshot is a person's step; an item session is not given it  # step 0 of a standalone run, never of a project item (an item
# session is launched with its models on flags)
# git forms the skills only name as refused, as gate documentation, or in setup (a person runs setup).
NOT_RUN = (
    "git reset", "git restore --source", "git send-pack", "git bisect run", "git difftool -x",
    "git submodule foreach", "git worktree add", "git branch -f", "git config", "git -c core.fsmonitor=",
    "git add -A && git commit",
)
# Spans that name a command without running it (a project lists git checkout or git switch itself).
NAMES = ("git -C", "git switch", "git ls-remote")
# Skill folders a person's session runs (their commands are not an item session's).
PERSON_SKILLS = ("idea-to-pr", "import-spec", "dry-run", "setup", "retro", "project-lead", "quick")
# Built in read-only commands: Claude Code runs them without a rule (permissions page, "Read-only commands").
READ_ONLY = ("git status", "git diff")
# gh is allowed only through a project's own prefixes (its preflight.md); the driver adds none.
GH = re.compile(r"^gh ")


def rules_of(argv):
    """Return the Bash rules a session command line carries: in its settings file, or in the allowed-tools value."""
    found = [rule for rule in argv[argv.index("--allowedTools") + 1].split(",") if rule.startswith("Bash(")]
    if "--settings" in argv:
        with open(argv[argv.index("--settings") + 1], encoding="utf-8") as handle:
            found += json.load(handle)["permissions"]["allow"]
    return found


WRAPPER = re.compile(r"^(?:timeout(?: -\S+)* \d+\S*|time|nice(?: -n \d+| -\d+)?|nohup|stdbuf(?: -\w\S*)*) ")


def matches(rule, command):
    """Say whether a Bash(...) rule matches one simple command as Claude Code documents: text before a * is literal."""
    body = rule[len("Bash("):-1]
    pattern = ".*".join(re.escape(part) for part in body.split("*"))
    if body.endswith(" *") and body.count("*") == 1:
        pattern = re.escape(body[:-2]) + "(?: .*)?"
    return re.fullmatch(pattern, command) is not None  # . does not match a newline


def parts(command):
    """Split a command on && || ; | |& & and newline outside quotes (a redirect's & is no separator)."""
    found, current, quote, index = [], "", None, 0
    while index < len(command):
        char, pair = command[index], command[index:index + 2]
        step = 1
        if quote:
            quote = None if char == quote else quote
        elif char in "\"'":
            quote = char
        elif pair in ("&&", "||", "|&"):
            found.append(current)
            current, step = "", 2
            index += step
            continue
        elif char in ";|\n" or (char == "&" and not current.endswith((">", "<"))):
            found.append(current)
            current = ""
            index += 1
            continue
        current += char
        index += step
    return [part.strip() for part in found + [current] if part.strip()]


def allowed(command, rules):
    """Say whether every part of a command matches a rule once the documented wrappers are stripped."""
    for part in parts(command):
        while WRAPPER.match(part):
            part = WRAPPER.sub("", part, count=1)
        if not any(matches(rule, part) for rule in rules):
            return False
    return True


def skill_commands():
    """Return (file, command) for every code span in skills/**/*.md that starts python, git or gh, expanded."""
    found = []
    person = tuple(os.path.join(ROOT, "skills", name) + os.sep for name in PERSON_SKILLS)
    for path in sorted(glob.glob(os.path.join(ROOT, "skills", "**", "*.md"), recursive=True)):
        if path.startswith(person):
            continue
        relative = os.path.relpath(path, os.path.join(ROOT, "skills"))
        skill = relative.split(os.sep)[0]
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        for span in re.findall(r"(?<!`)`([^`\n]+(?:\n[^`\n]+)*)`(?!`)", text):
            command = re.sub(r"\s+", " ", span).strip()
            if re.match(r"^(?:timeout \d+ )?(?:python3?|git|gh)\b", command):
                command = re.sub(r"\"?\[plugin scripts path\]/(\w+\.py)\"?", r'"${CLAUDE_SKILL_DIR}/../../scripts/\1"', command)
                command = command.replace("${CLAUDE_SKILL_DIR}", f"{ROOT}/skills/{skill}")
                found.append((relative, command))
    return found


def session_rules():
    """Return the Bash rules the driver builds for the case's own project."""
    with open(CASE, encoding="utf-8") as handle:
        commands = project_run.allowed_commands(handle.read())
    with tempfile.TemporaryDirectory() as where:
        return rules_of(project_run.session_argv("claude", "p", commands, add_dir=SPECS,
                                                 settings=os.path.join(where, "s.json")))


# The quick path is a person's standalone run (--quick does not go with --item): no item session reads its file,
# so its own scripts have no item rule. Only these scripts, and only in that file, are left out.
QUICK_FILE = os.path.join("quick", "SKILL.md")
QUICK_SCRIPTS = ("quick_record.py", "quick_build.py", "check_size.py", "check_sizing.py", "check_new_dependencies.py")


# The lean path is a person's standalone run (run/SKILL.md sends --item to full.md first): no rule for this one line.
LEAN_LINE = (os.path.join("run", "SKILL.md"), "lean_step.py")


class EveryCommandTheSkillsGive(unittest.TestCase):
    """What the skills tell a session to run is allowed, and only what is listed above is left out."""

    def test_the_extraction_finds_the_scripts_and_git_dash_c(self):
        commands = [command for _, command in skill_commands()]
        self.assertGreater(sum("/scripts/" in command for command in commands), 40)
        self.assertTrue(any(command.startswith("git -C ") for command in commands))
        self.assertFalse(any("/skills/setup/" in command or "/skills/idea-to-pr/" in command for command in commands))

    def test_every_script_call_is_allowed_unless_only_a_person_runs_it(self):
        rules, refused = session_rules(), []
        for relative, command in skill_commands():
            script = re.search(r"/scripts/([a-z_]+\.py)\"", command)
            quick = script and relative == QUICK_FILE and script.group(1) in QUICK_SCRIPTS
            lean = script and (relative, script.group(1)) == LEAN_LINE
            if script and not quick and not lean and script.group(1) not in PERSON_SCRIPTS and not allowed(command, rules):
                refused.append((relative, command))
        self.assertEqual(refused, [])

    def test_no_file_of_the_full_path_names_the_lean_line(self):
        skills = os.path.join(os.path.dirname(SCRIPTS), "skills")
        named = [os.path.relpath(path, skills) for path in glob.glob(os.path.join(skills, "**", "*.md"), recursive=True)
                 if "lean_step" in pathlib.Path(path).read_text(encoding="utf-8")]
        self.assertEqual(named, [LEAN_LINE[0]])
        self.assertFalse(any("lean_step" in rule for rule in session_rules()))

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
        for command in (f'python "{base}/project_run.py" start',
                        f'python "{base}/project_run.py" accept --repo x', f'python "{base}/dry_run.py" start',
                        f'python "{base}/preflight.py" check x', f'python "{ROOT}/../elsewhere/scripts/loop_paths.py" show',
                        f'python "{base}/loop_paths.py"; rm -rf x', f'python "{base}/other.py" x', "python -c pass",
                        "python3 -c pass", "git -C x reset --hard", "git -C x branch -D y", "git -c core.fsmonitor=x add .",
                        "git clean -fd", "gh pr merge", "rm -rf x"):
            self.assertFalse(allowed(command, rules), command)

    def test_the_script_rules_name_real_skill_folders_with_no_wildcard_in_the_path(self):
        rules = [rule for rule in session_rules() if "/skills/" in rule and "/scripts/" in rule]
        self.assertEqual(len(rules), len(set(rules)))
        real = {name for name in os.listdir(os.path.join(ROOT, "skills"))}
        for rule in rules:
            found = re.fullmatch(r'Bash\(python (?:-B )?"(.*)/skills/([a-z-]+)/\.\./\.\./scripts/([a-z_]+)\.py" (?:[a-z-]+ )?\*\)', rule)
            self.assertTrue(found, rule)
            self.assertEqual(found.group(1), ROOT)
            self.assertIn(found.group(2), real)
            self.assertNotIn(found.group(3) + ".py", PERSON_SCRIPTS)
            self.assertNotIn("*", rule[:rule.rindex(" *")])
        self.assertLess(len(",".join(rules)), 20000)

    def test_the_plain_path_rules_have_no_wildcard_in_the_path_and_a_quoted_and_an_unquoted_form(self):
        plain = [rule for rule in session_rules() if "/skills/" not in rule and "/scripts/" in rule
                 and not rule.startswith("Bash(python -B ")]
        self.assertTrue(plain)
        for rule in plain:
            found = re.fullmatch(r'Bash\(python ("?)(.*)/scripts/([a-z_]+)\.py\1 (?:[a-z-]+ )?\*\)', rule)
            self.assertTrue(found, rule)
            self.assertNotIn("*", rule[:rule.rindex(" *")])
            self.assertNotIn(found.group(3) + ".py", PERSON_SCRIPTS)
        for quote in ('"', ""):
            self.assertIn(f"Bash(python {quote}{ROOT}/scripts/verify_record.py{quote} *)", plain)

    def test_a_script_outside_the_plugin_is_not_reached_through_dot_dot(self):
        rules = session_rules()
        for command in (f'python "{ROOT}/skills/run/../../../evil/skills/run/../../scripts/loop_paths.py" show',
                        f'python "{ROOT}/skills/a/../../elsewhere/b/../../scripts/loop_paths.py" show',
                        f'python "{ROOT}/skills/nosuch/../../scripts/loop_paths.py" show'):
            self.assertFalse(allowed(command, rules), command)

    def test_check_backlog_is_allowed_for_check_only(self):
        rules, base = session_rules(), f"{ROOT}/skills/plan/../../scripts/check_backlog.py"
        self.assertTrue(allowed(f'python "{base}" check proj', rules))
        for sub in ("approve proj --by x", "verify-approval proj", "", "--help"):
            self.assertFalse(allowed(f'python "{base}" {sub}'.strip(), rules), sub)

    def test_git_ls_remote_and_merge_carry_only_the_forms_the_skills_write(self):
        rules = session_rules()
        for command in ("git ls-remote origin loop/012-x", "git merge --abort", "git merge origin/main",
                        "git merge --no-edit origin/main"):
            self.assertTrue(allowed(command, rules), command)
        for command in ("git ls-remote --upload-pack=x origin", "git ls-remote", "git ls-remote /tmp/x loop/a",
                        "git merge main", "git merge --abort now", "git merge -s ours origin/main",
                        "git merge --squash x", "git merge feature"):
            self.assertFalse(allowed(command, rules), command)


def rules_with(*prefixes):
    """Return the session rules for the case's commands and more project prefixes, as the driver builds them."""
    with open(CASE, encoding="utf-8") as handle:
        commands = project_run.allowed_commands(handle.read()) + list(prefixes)
    with tempfile.TemporaryDirectory() as where:
        return rules_of(project_run.session_argv("claude", "p", commands, add_dir=SPECS,
                                                 settings=os.path.join(where, "s.json")))


CHECKOUT = os.path.join(os.sep, "scratch", "engineering-loop-verify-abcd1234")
SHA = "0123456789abcdef0123456789abcdef01234567"
SPEC_FOLDER = os.path.join(os.sep, "specs-repo", "proj", "001-export")


def read(*parts):
    """Return a plugin file's text."""
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as handle:
        return handle.read()


class RunThreeDenials(unittest.TestCase):
    """The commands run 3's item sessions were denied (2026-11-25) are allowed, or no skill asks for them."""

    def setUp(self):
        """Build the rules of a project whose own commands are python -m unittest and python -m tally.

        The verify box is forced off: in strict with the box on, no python rule is written (W2-30; see
        test_python_boxed_only), and these cases are the rules that remain where it is not. Its one line goes to stderr.
        """
        with mock.patch("verify_box.available", return_value=(False, "forced by the test")), \
                contextlib.redirect_stderr(io.StringIO()):
            self.rules = rules_with("python -m tally")

    def test_a_plugin_script_by_its_plain_path_is_allowed_quoted_and_unquoted(self):
        for quote in ('"', ""):
            for command in (f"python {quote}{ROOT}/scripts/check_tests_locked.py{quote} verify-lock {SPEC_FOLDER}",
                            f"python {quote}{ROOT}/scripts/verify_record.py{quote} check {SPEC_FOLDER}"):
                self.assertTrue(allowed(command, self.rules), command)

    def test_the_plain_path_stays_exact(self):
        for command in (f'python "{ROOT}/scripts/../../elsewhere/scripts/verify_record.py" check x',
                        f'python "{ROOT}/../elsewhere/scripts/verify_record.py" check x',
                        f'python "{ROOT}/scripts/project_run.py" start', f'python "{ROOT}/scripts/other.py" x',
                        f'python {ROOT}/scripts/dry_run.py start', f'python "{ROOT}/scripts/check_backlog.py" approve p',
                        f"python {ROOT}/scripts/check_backlog.py", f"python {ROOT}/scripts/verify_record.py x; rm y"):
            self.assertFalse(allowed(command, self.rules), command)
        self.assertTrue(allowed(f'python "{ROOT}/scripts/check_backlog.py" check p', self.rules))

    def test_python_dash_b_is_allowed_wherever_python_is_and_dash_x_is_not(self):
        for command in ("python -B -m unittest discover -s tests", "python -B -m tally --version"):
            self.assertTrue(allowed(command, self.rules), command)
        for command in ("python -B -m pip install x", "python -B -c pass", "python -B", "python -B -B -m tally",
                        f'python -B "{ROOT}/scripts/verify_record.py" check x',
                        f'python -X utf8 "{ROOT}/skills/verify/../../scripts/check_coverage.py" --stage verify --task T01',
                        f'python -X utf8 -B "{ROOT}/scripts/check_coverage.py" x'):
            self.assertFalse(allowed(command, self.rules), command)
        for prefix in ("python -m unittest", "python -m tally"):
            self.assertIn(f"Bash({prefix.replace('python ', 'python -B ')} *)", self.rules)
        self.assertFalse([rule for rule in self.rules if "-X" in rule])

    def test_no_skill_writes_a_git_option_that_runs_a_program_or_a_diff_that_writes_or_leaves_the_repo(self):
        bad = re.compile(r"^git (?:-C \S+ )?(?:-c|--config-env|--exec-path)|--ext-diff|--no-index|--output(?:\s|=|$)")
        found = [(name, command) for name, command in skill_commands()
                 if bad.search(command) and not command.startswith(NOT_RUN)]
        self.assertEqual(found, [])

    def test_python_dash_b_twins_only_the_projects_own_commands(self):
        self.assertIn("Bash(python -B -m unittest *)", self.rules)
        self.assertFalse([rule for rule in self.rules if rule.startswith("Bash(python -B ") and "/scripts/" in rule])

    def test_no_skill_asks_for_python_dash_x(self):
        self.assertEqual([found for found in skill_commands() if "python -X" in found[1]], [])

    def test_no_git_dash_c_rule_reads_a_diff_a_status_or_a_tree_and_loop_git_does_it_with_exact_path_rules(self):
        for command in ("git -C ../specs diff --stat", f"git -C {CHECKOUT} diff {SHA} HEAD", f"git -C {CHECKOUT} status --short",
                        f"git ls-tree -r {SHA}", f"git -C {CHECKOUT} ls-tree -r --name-only {SHA}", "git -C x diffx",
                        "git -C x difftool -x sh", "git -C x config core.pager x", "git -C x reset --hard", "git -C x ls-files",
                        "git -C x ${x}-c core.fsmonitor=x status", "git -C x diff ${x:-}--output=/srv/p", "git ls-treex",
                        "git status --short; rm x"):
            self.assertFalse(allowed(command, self.rules), command)
        self.assertEqual([rule for rule in self.rules if re.search(r"git -C \* (?:diff|status|ls-tree)|ls-tree", rule)], [])
        base = f"{ROOT}/skills/verify/../../scripts/loop_git.py"
        for command in (f'python "{base}" status {CHECKOUT}', f'python "{base}" diff-stat {CHECKOUT} {SHA} HEAD',
                        f'python "{ROOT}/scripts/loop_git.py" diff {CHECKOUT} {SHA} HEAD',
                        f"python {ROOT}/scripts/loop_git.py status {CHECKOUT}"):
            self.assertTrue(allowed(command, self.rules), command)
        for command in (f'python "{ROOT}/skills/verify/../../../evil/scripts/loop_git.py" status x',
                        f'python "{base}" status x; rm x'):
            self.assertFalse(allowed(command, self.rules), command)

    def test_the_known_limits_of_the_gate_match_no_rule_an_item_session_gets(self):
        for command in ("git send-pack --receive-pack=CMD ../o main", "git fetch-pack --upload-pack=CMD ../o",
                        "git -c remote.origin.uploadpack=CMD pull", "git -c remote.origin.uploadpack=CMD pull origin",
                        "bash -c 'GIT_SSH_COMMAND=CMD git push'", "declare -x GIT_SSH_COMMAND=CMD", "export GIT_SSH_COMMAND=CMD",
                        "xargs env GIT_SSH_COMMAND=CMD git push", "find . -exec env GIT_SSH_COMMAND=CMD git push ;",
                        "git remote add o ../o", "git remote set-url origin ../o", "git config remote.origin.url ../o"):
            self.assertFalse(allowed(command, self.rules), command)

    def test_the_program_is_run_from_the_checkout_in_the_preflight_form(self):
        self.assertTrue(allowed("python -m tally --version", self.rules))
        self.assertFalse(allowed(f"python {CHECKOUT}/tally/__main__.py --version", self.rules))
        text = " ".join(skill_text("verify").split())
        self.assertIn("only through a command the project's preflight allows (`python -m [package] [arguments]` when "
                      "that is listed)", text)
        self.assertIn("never a command the preflight does not list", text)
        self.assertNotIn(" cd ", text)
        self.assertIn("never `python` and the path of the package's main file", text)

    def test_no_rule_for_cp_rm_or_redirection_and_no_skill_asks_for_one(self):
        for command in ("cp -r tests scratch", "rm -r scratch", "cat x > baseline.log", "echo x >> baseline.log"):
            self.assertFalse(allowed(command, self.rules), command)
        for rule in self.rules:
            self.assertNotRegex(rule, r"Bash\((?:cp|rm|mv|tee|cat|echo)\b")
        asked = [found for found in skill_commands() if re.match(r"(?:cp|rm) ", found[1]) or "baseline.log" in found[1]]
        self.assertEqual(asked, [])

    def test_the_build_skill_writes_baseline_log_with_the_write_tool(self):
        text = " ".join(read("skills", "build", "references", "before-first-task.md").split())
        self.assertIn("`[spec-folder]/.run/handoff/baseline.log` with the Write tool (never a shell redirection", text)
        self.assertNotRegex(text, r"baseline\.log[^.]{0,40}2>&1")

    def test_the_verify_skill_keeps_scratch_in_the_checkout_and_writes_without_cp_or_rm(self):
        text = " ".join(skill_text("verify").split())
        self.assertIn("never a shell redirection, `cp` or `rm`", text)
        self.assertIn("under `build/scratch/` in the checkout folder; it is never removed", text)
        self.assertIn("`clean` removes it with the checkout", text)
        agent = " ".join(read("skills", "verify", "agents", "verifier-agent.md").split())
        self.assertIn("scratch copy under `build/scratch/` in the checkout folder", agent)
        self.assertNotIn("discard the copy", agent)


class Matcher(unittest.TestCase):
    """The test's matcher is as strict as the documented Bash rule semantics."""

    def test_every_part_of_a_compound_command_must_match(self):
        rules = ["Bash(git add *)", "Bash(git commit *)"]
        self.assertTrue(allowed("git add x && git commit -m y", rules))
        for command in ("git add x && rm -rf y", "git add x; rm y", "git add x | rm y", "git add x |& rm y",
                        "git add x || rm y", "git add x & rm y", "git add x\nrm y"):
            self.assertFalse(allowed(command, rules), command)
        self.assertTrue(allowed('git commit -m "a && b; c"', rules))
        self.assertTrue(allowed("git add x 2>&1", rules))

    def test_a_star_does_not_span_a_newline(self):
        self.assertFalse(matches("Bash(git add *)", "git add x\ny"))

    def test_the_documented_wrappers_are_stripped_and_no_others(self):
        rules = ["Bash(git add *)"]
        for wrapper in ("timeout 30 ", "time ", "nice ", "nice -n 5 ", "nohup ", "stdbuf -oL "):
            self.assertTrue(allowed(wrapper + "git add x", rules), wrapper)
        for wrapper in ("sudo ", "env ", "xargs -n1 ", "watch ", "FOO=1 "):
            self.assertFalse(allowed(wrapper + "git add x", rules), wrapper)

    def test_a_trailing_star_matches_the_bare_command_only_when_it_is_the_one_wildcard(self):
        self.assertTrue(matches("Bash(ls *)", "ls"))
        self.assertFalse(matches("Bash(ls *)", "lsof"))
        self.assertFalse(matches("Bash(git * x *)", "git x"))


    def test_the_template_and_the_case_allow_no_bare_python(self):
        for path in (TEMPLATE, CASE):
            with open(path, encoding="utf-8") as handle:
                names = project_run.allowed_commands(handle.read().replace("[and the project's own prefixes, "
                                                                           "comma-separated]", "`./run.sh`"))
            self.assertFalse([name for name in names if re.fullmatch(r"python[0-9.]*", name)], path)


class WindowsPlainPaths(unittest.TestCase):
    """Dry run 12 (native Windows): the judge was denied loop_git.py by the path the OS gives, backslashes throughout."""

    HERE = "C:\\Users\\owner\\.claude\\plugins\\cache\\engineering-loop\\engineering-loop\\0.1.0\\scripts"

    def rules(self, here):
        """Return the driver's rules built as if the plugin's scripts were at here."""
        with mock.patch.object(project_run, "HERE", here), \
                mock.patch.object(project_run.os.path, "isdir", return_value=True), \
                mock.patch.object(project_run.os.path, "dirname", ntpath.dirname), \
                mock.patch.object(project_run.os.path, "realpath", side_effect=lambda value: value):
            return project_run.driver_rules("claude")

    def test_a_plugin_script_by_its_windows_path_is_allowed_quoted_and_unquoted(self):
        rules, root = self.rules(self.HERE), ntpath.dirname(self.HERE)
        script = f"{root}\\scripts\\loop_git.py"
        for command in (f'python "{script}" diff-stat D:\\work\\specs 0123abc HEAD',
                        f'python "{script}" status D:\\work\\specs', f"python {script} status D:\\work\\specs",
                        f'python "{root}\\scripts\\check_backlog.py" check D:\\work\\specs\\proj'):
            self.assertTrue(allowed(command, rules), command)
        for command in (f'python "{root}\\scripts\\..\\..\\evil\\scripts\\loop_git.py" status x',
                        f'python "{root}\\scripts\\check_backlog.py" approve D:\\work\\specs\\proj --by me',
                        f'python "{root}\\scripts\\project_run.py" start', f'python "{script}" status x; rm x'):
            self.assertFalse(allowed(command, rules), command)
        self.assertFalse([rule for rule in rules if "\\" in rule and "*" in rule[:rule.index(".py")]])

    def test_a_posix_plugin_path_gets_no_backslash_rule(self):
        rules = self.rules("/home/owner/.claude/plugins/cache/engineering-loop/engineering-loop/0.1.0/scripts")
        self.assertFalse([rule for rule in rules if "\\" in rule])


class RulesInASettingsFile(unittest.TestCase):
    """The allow rules ride in a per-session settings file, so the command line does not grow with them."""

    def scratch(self):
        """Return a new empty folder that is removed when the test ends."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        return folder

    def argv(self, here):
        """Return (argv, settings path) built as if the plugin were at here."""
        path = os.path.join(self.scratch(), "session-0001.settings.json")
        with mock.patch.object(project_run, "HERE", here), \
                mock.patch.object(project_run.os.path, "isdir", return_value=True), \
                mock.patch.object(project_run.os.path, "realpath", side_effect=lambda value: value + "/r"):
            return project_run.session_argv("claude", "p", ["git status"], add_dir=SPECS, settings=path), path

    def test_the_command_line_is_short_for_a_linux_and_a_windows_plugin_path(self):
        windows = "C:\\Users\\owner\\.claude\\plugins\\cache\\engineering-loop\\engineering-loop\\1.0.0\\scripts"
        long_root = "C:/Users/abcdefghijklmnopqrst/.claude/plugins/cache/engineering-loop/engineering-loop/0.12.4/scripts"
        for here in (long_root, windows, "/home/owner/.claude/plugins/cache/engineering-loop/engineering-loop/1.0.0/scripts"):
            argv, path = self.argv(here)
            self.assertLess(len(" ".join(argv)), 2000, here)
            self.assertNotIn("Bash(python", " ".join(argv))
            with open(path, encoding="utf-8") as handle:
                saved = json.load(handle)
            self.assertEqual(list(saved), ["permissions"])
            self.assertEqual(list(saved["permissions"]), ["allow"])
            self.assertGreater(len(saved["permissions"]["allow"]), 90)
            # 45,085 bytes measured at the widest fixed root on Linux (posixpath), after run_in_checkout.py gained its
            # plain-path rules (dry run 8, strict); 44,497 before. A regression tripwire: the settings travel as a
            # file path, so no command-line limit applies. This does not measure Windows: the Windows rule form waits
            # for the owner's Windows dry run.
            # 45,999 bytes measured after the evidence script joined the headless list (SM6b); 45,085 before.
            # 46,903 bytes measured after keep_run_log joined the headless list (W3-30); 45,999 before.
            # 48,939 bytes measured after close_review joined the headless list (SEC-1d); 46,903 before.
            # 49,863 bytes measured after run_in_worktree joined the headless list (W2-30 Part 2b); 48,939 before.
            # 52,975 bytes measured after render_task_extract joined the headless list (L3), at the longest root; unchanged after the merge with L4 (#686).
            # 53,917 bytes measured after agent_seal_ask joined the headless list for build (2026-12-24); 52,975 before.
            with open(path, "rb") as handle:  # text mode writes CRLF on Windows: the bound is on the rules, not the CRs
                self.assertLess(len(handle.read().replace(b"\r\n", b"\n")), 54000, here)
            self.assertEqual(argv[argv.index("--settings") + 1], path)

    def test_the_settings_file_is_written_fresh_for_each_session(self):
        argv, path = self.argv(SCRIPTS)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("stale")
        again = project_run.session_argv("claude", "p", ["git diff"], settings=path)
        with open(argv[argv.index("--settings") + 1], encoding="utf-8") as handle:
            allow = json.load(handle)["permissions"]["allow"]
        self.assertIn("Bash(git diff *)", allow)
        self.assertNotIn("Bash(git status *)", allow)
        self.assertEqual(again[again.index("--settings") + 1], path)

    def test_the_built_in_tools_stay_on_the_command_line_and_a_stand_in_gets_no_settings(self):
        argv, _ = self.argv(SCRIPTS)
        self.assertEqual(argv[argv.index("--allowedTools") + 1], "Read,Glob,Grep,Edit,Write,Skill,Agent")
        stand_in = project_run.session_argv("claude", "p", ["git status"], "echo __PROMPT__ __ALLOWED__ __MODE__",
                                            settings=os.path.join(self.scratch(), "x.json"))
        self.assertNotIn("--settings", stand_in)

    def test_the_driver_passes_a_settings_path_beside_the_session_files(self):
        ctx = {"agent": "claude", "commands": ["git status"], "agent_command": None, "specs": SPECS,
               "cfg": {"session_limits": {"turns": None, "usd": None}}, "sessions_dir": "/sessions"}
        with mock.patch.object(project_run, "session_argv", side_effect=RuntimeError) as built, \
                mock.patch.object(project_run, "budget_stop"):
            with self.assertRaises(RuntimeError):
                project_run.run_session(ctx, {"totals": {"sessions": 6}, "models": MODELS}, "p")
        self.assertEqual(built.call_args[0][-2], "/sessions/session-0007.settings.json")
        self.assertRegex(built.call_args[0][-1], r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")


WINDOWS_HERE = "C:\\Users\\owner\\.claude\\plugins\\cache\\engineering-loop\\engineering-loop\\1.0.0\\scripts"


class WindowsRootSpellings(unittest.TestCase):
    """A Windows root (backslashes, a real path in another case) adds no skill-folder rule and keeps the file small."""

    def scratch(self):
        """Return a new empty folder that is removed when the test ends."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        return folder

    def build(self, real, call):
        """Return call(), run as if the plugin were at WINDOWS_HERE on Windows and realpath gave real(path)."""
        with mock.patch.object(project_run, "HERE", WINDOWS_HERE), \
                mock.patch.object(project_run.os.path, "isdir", return_value=True), \
                mock.patch.object(project_run.os.path, "dirname", ntpath.dirname), \
                mock.patch.object(project_run.os.path, "realpath", side_effect=real):
            return call()

    def test_a_real_path_in_another_case_adds_no_skill_folder_rule_but_keeps_its_plain_rules(self):
        rules = self.build(lambda value: value.replace("owner", "Owner"), lambda: project_run.driver_rules("claude"))
        root = ntpath.dirname(WINDOWS_HERE)
        folder = [rule for rule in rules if "/skills/" in rule and "/scripts/" in rule]
        self.assertTrue(folder)
        for rule in folder:
            self.assertIn(root + "/skills/", rule)
            self.assertNotIn("Owner", rule)
        self.assertTrue([rule for rule in rules if "Owner" in rule and "/skills/" not in rule])
        self.assertTrue([rule for rule in rules if "C:/Users/owner" in rule and "/skills/" not in rule])

    def test_the_settings_file_for_a_windows_root_stays_under_the_cap(self):
        path = os.path.join(self.scratch(), "session-0001.settings.json")
        self.build(lambda value: value + "/r", lambda: project_run.session_argv(
            "claude", "p", ["git status"], add_dir=SPECS, settings=path))
        # 80,104 bytes measured before the fix for this Windows-shaped root on Linux (ntpath.dirname, a real path that
        # is another folder); 44,624 after. The cap is the one RulesInASettingsFile holds.
        self.assertLess(os.path.getsize(path), 50500)

    def test_the_settings_path_the_driver_passes_has_forward_slashes_only(self):
        ctx = {"agent": "claude", "commands": ["git status"], "agent_command": None, "specs": SPECS,
               "cfg": {"session_limits": {"turns": None, "usd": None}}, "sessions_dir": "/sessions"}
        with mock.patch.object(project_run, "session_argv", side_effect=RuntimeError) as built, \
                mock.patch.object(project_run, "budget_stop"), mock.patch.object(project_run, "check_plugin"), \
                mock.patch.object(project_run.os.path, "join", ntpath.join), \
                mock.patch.object(project_run.os, "sep", "\\"):
            with self.assertRaises(RuntimeError):
                project_run.run_session(ctx, {"totals": {"sessions": 6}, "models": MODELS}, "p")
        self.assertEqual(built.call_args[0][-2], "/sessions/session-0007.settings.json")


class LeanSessions(unittest.TestCase):
    """A session starts with no MCP servers and no per-machine text in the cached prefix; the plugin stays."""

    def argv(self, *args, **kwargs):
        return project_run.session_argv("claude", "p", ["git status"], *args, **kwargs)

    def test_the_claude_command_line_carries_both_flags(self):
        argv = self.argv()
        self.assertIn("--strict-mcp-config", argv)
        self.assertIn("--exclude-dynamic-system-prompt-sections", argv)

    def test_no_mcp_server_is_named_so_none_loads(self):
        self.assertNotIn("--mcp-config", self.argv(add_dir=SPECS, session_id="s"))

    def test_nothing_that_drops_the_plugin_its_hooks_or_skills_is_passed(self):
        argv = self.argv(add_dir=SPECS, session_id="s", permissions="auto", lead=True)
        for flag in ("--bare", "--setting-sources", "--disable-slash-commands", "--restricted", "--tools"):
            self.assertNotIn(flag, argv)

    def test_the_flags_come_after_the_prompt_and_before_the_limits(self):
        argv = self.argv(limits={"usd": 1})
        self.assertLess(argv.index("--strict-mcp-config"), argv.index("--max-budget-usd"))
        self.assertEqual(argv[1:3], ["-p", "p"])

    def test_a_stand_in_command_is_left_alone(self):
        argv = project_run.session_argv("claude", "p", ["git status"], "echo __PROMPT__ __MODE__")
        self.assertNotIn("--strict-mcp-config", argv)

    def test_the_generated_headless_file_holds_the_flags(self):
        with open(project_run.HEADLESS, encoding="utf-8") as handle:
            lean = json.load(handle)["claude"]["lean"]
        self.assertEqual(lean, ["--strict-mcp-config", "--exclude-dynamic-system-prompt-sections"])


class SpecsFolder(unittest.TestCase):
    """The specs repo is outside the item session's folder, so the session is given it."""

    def test_the_claude_command_line_adds_the_specs_repo(self):
        argv = project_run.session_argv("claude", "p", ["git status"], add_dir=SPECS)
        self.assertEqual(argv[argv.index("--add-dir") + 1], SPECS)
        self.assertNotIn("--add-dir", project_run.session_argv("claude", "p", ["git status"]))

    def test_a_stand_in_command_is_not_given_the_flag(self):
        self.assertNotIn("--add-dir", project_run.session_argv("claude", "p", ["git status"], "echo __PROMPT__ __MODE__",
                                                               None, SPECS))

    def test_the_driver_passes_the_specs_repo_when_it_starts_a_session(self):
        ctx = {"agent": "claude", "commands": ["git status"], "agent_command": None, "specs": SPECS,
               "cfg": {"session_limits": {"turns": None, "usd": None}}, "sessions_dir": os.devnull + "x"}
        with mock.patch.object(project_run, "session_argv", side_effect=RuntimeError) as built, \
                mock.patch.object(project_run, "budget_stop"):
            with self.assertRaises(RuntimeError):
                project_run.run_session(ctx, {"totals": {"sessions": 0}, "models": MODELS}, "p")
        self.assertEqual(built.call_args[0][5], SPECS)


if __name__ == "__main__":
    unittest.main()
