"""Census: every shell command a skill or agent file tells an item session to run is allowed by its rules or listed."""
import contextlib
import glob
import io
import json
import ntpath
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS
from test_headless_rules import allowed, rules_of

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402

PLUGIN = os.path.dirname(SCRIPTS)
SKILLS = os.path.join(PLUGIN, "skills")
CASE = os.path.join(SCRIPTS, "dry_run_cases", "project-three-items", "project-folder", "preflight.md")
# The folders a command's placeholders and ${CLAUDE_SKILL_DIR} expand to, for a POSIX plugin path and a Windows one
# (Windows with forward slashes throughout, and with the plugin root as the OS gives it: backslashes, then /skills/...).
SHAPES = {
    "posix": {"root": "/home/owner/.claude/plugins/cache/engineering-loop/engineering-loop/0.12.4",
              "specs": "/home/owner/specs", "scratch": "/tmp/scratch"},
    "windows": {"root": "C:/Users/owner/.claude/plugins/cache/engineering-loop/engineering-loop/0.12.4",
                "specs": "D:/work/specs", "scratch": "C:/Users/owner/AppData/Local/Temp"},
    "windows native": {"root": "C:\\Users\\owner\\.claude\\plugins\\cache\\engineering-loop\\engineering-loop\\0.12.4",
                       "specs": "D:\\work\\specs", "scratch": "C:\\Users\\owner\\AppData\\Local\\Temp"},
}

# What starts a command in a span or fence line, after an optional `timeout N`: a new program here is a new census row.
PROGRAMS = {"python", "python3", "py", "git", "gh", "cd", "cp", "rm", "mv", "cat", "ls", "echo", "mkdir", "bash", "sh",
            "node", "npm", "npx", "pip", "pipx", "chock", "pytest", "make", "curl", "sed", "grep", "find", "chmod"}
# The one file that lists what the gate refuses: its spans name a command so that a session never runs it.
REFUSED_LIST = "rules/gate-layers.md"
# A value for each placeholder a skill writes (any other gets "value"); {specs}, {scratch} are folders in the sandbox.
VALUES = {
    "spec-folder": "{specs}/proj/001-export", "specs repo": "{specs}", "project": "{specs}/proj",
    "project folder": "{specs}/proj", "nn": "01", "nnn": "001", "slug": "export", "stage": "build",
    "owner/repo": "acme/tool", "owner": "acme", "repo": "tool", "n": "2", "checkout folder": "{scratch}/verify-abcd1234",
    "file": "{specs}/proj/findings.md", "package": "tally", "arguments": "--version", "default branch": "origin/main",
    "commit the task started from": "0123456789abcdef0123456789abcdef01234567",
    "tests commit": "0123456789abcdef0123456789abcdef01234567",
    "where the branch left the default branch": "0123456789abcdef0123456789abcdef01234567",
    "project branch": "project/tally", "Tests, Code or Review": "Code", "model, or inherit": "inherit",
}
# Commands the item files name that an item session of the built-in project case gets no rule for: key -> why.
# The key is the command with the plugin's scripts folder as <scripts> and the sandbox folders as <specs> and <scratch>.
DENIED_ON_PURPOSE = {
    'python "<scripts>/project_run.py" start': "a person starts the driver; an item session never does",
    'python "<scripts>/project_verify.py" stamp <specs>/proj': "a person stamps the project record; the driver does the rest",
    'python "<scripts>/preflight.py" check <specs>/proj': "a person checks the preflight before the driver starts",
    "gh pr list --head loop/001-export --state all --json number,state,isCrossRepository":
        "resume by pull request: a project item opens none (project-mode.md, Shipping an item)",
    "gh pr list --head loop/001-export --state all --json number,state,isCrossRepository,headRepositoryOwner,"
    "headRepository": "ship step 3 is skipped in project mode: the driver delivers the item (project-mode.md)",
    "gh pr create": "ship step 3 is skipped in project mode: only a person merges, the driver delivers",
    'python "<scripts>/check_settings.py" check': "run step 0 of a standalone run only: a project item is checked by the "
                                                  "project's own preflight and approval, so the skill skips it there",
    'python "<scripts>/run_models.py" record value --model-explore value --model-write value --model-review value '
    '--model-lead value': "a standalone run records the person's models once at intake; an item session is launched "
                        "with them on flags",
    'python "<scripts>/folder_backend.py" --state value snapshot <specs>/proj':
        "folder mode: a snapshot is a person's step (an Allow prompt); an item session is never given it",
    "gh pr checks value": "ship step 4 is skipped in project mode: no pull request, no CI watch",
    "gh run rerun --failed": "ship step 5 is skipped in project mode: no pull request, no CI run",
    "gh issue list --json number,title": "spec step 1 by issue: a project item comes from the backlog",
    "gh pr list --json number,title": "spec step 1 by issue: a project item comes from the backlog",
    "gh api user --jq .login": "author check by issue: a project item has no issue author",
    "chock sync --committed": "an item session never arms a clone; the person arms it before the project",
    "chock init": "named as forbidden: only a person changes enforcement (guardrails.md)",
    "git -C": "names the option the skill's commands use, not a command",
    "git switch": "names the alternative a project may list in its preflight, not a command",
    "git ls-remote": "names the command whose one allowed form is `git ls-remote origin loop/<branch>`",
    # rules/quick-path.md: a person's standalone run only (--quick does not go with --item), so no item session takes it
    **{command: "the opt-in quick path: an item never takes it" for command in (
        'python "<scripts>/quick_record.py" start <specs>/proj/001-export --repo . --base value',
        'python "<scripts>/quick_record.py" trigger <specs>/proj/001-export --repo . --base value',
        'python "<scripts>/check_size.py" <specs>/proj/001-export --stage plan --quick',
        'python "<scripts>/check_sizing.py" <specs>/proj/001-export/plan.md T01 --quick --base value',
        'python "<scripts>/check_new_dependencies.py" <specs>/proj/001-export/plan.md --task T01 --base value --repo .',
        'python "<scripts>/quick_build.py" check <specs>/proj/001-export --repo . --base value',
        "python value/quick_record.py full <specs>/proj/001-export --by value",
        "python value/check_backlog.py approve <specs>/proj/001-export --by value")},
}
# Every skill folder, by who runs it: item stages run headless; these run in a person's own session.
PERSON_SKILLS = {"idea-to-pr", "import-spec", "dry-run", "setup", "retro", "project-lead"}


def fill(text, shape, skill):
    """Return a command with ${CLAUDE_SKILL_DIR} and each [placeholder] swapped for a realistic value."""
    text = text.replace("${CLAUDE_SKILL_DIR}", f"{shape['root']}/skills/{skill}")
    inner = re.compile(r"\[([^\[\]]*)\]")
    while inner.search(text):
        text = inner.sub(lambda found: (found.group(1) if found.group(1).startswith("-") else VALUES.get(found.group(1), "value"))
                         .replace("{specs}", shape["specs"]).replace("{scratch}", shape["scratch"]), text)
    return re.sub(r"<[a-z /-]+>", "value", text)


def key_of(filled, shape):
    """Return a filled command as DENIED_ON_PURPOSE keys it: the scripts folder, specs and scratch folders by name."""
    filled = re.sub(re.escape(shape["root"]) + r"/skills/[a-z-]+/\.\./\.\./scripts/", "<scripts>/", filled)
    return filled.replace(shape["specs"], "<specs>").replace(shape["scratch"], "<scratch>")


def spans_and_lines(text):
    """Return every code span and every fenced-block line of a markdown text, white space folded to one space."""
    found = []
    for block in re.findall(r"^[ \t]*```[a-z]*\n(.*?)^[ \t]*```", text, re.DOTALL | re.MULTILINE):
        found += [line.strip().removeprefix("$ ") for line in block.splitlines() if line.strip()]
    bare = re.sub(r"^[ \t]*```.*?^[ \t]*```", "", text, flags=re.DOTALL | re.MULTILINE)
    found += re.findall(r"(?<!`)`([^`\n]+(?:\n[^`\n]+)*)`(?!`)", bare)
    return [" ".join(item.split()) for item in found]


def is_command(span):
    """Say whether a span starts with a program (after an optional timeout) and has an operand: a name alone is no command."""
    words = span.split()
    if words[:1] == ["timeout"] and len(words) > 2:
        words = words[2:]
    return len(words) > 1 and words[0] in PROGRAMS


def skill_files():
    """Return every markdown file under skills/ (stage skills, agent files, rules, templates), as a path from skills/."""
    return sorted(os.path.relpath(path, SKILLS).replace(os.sep, "/")
                  for path in glob.glob(os.path.join(SKILLS, "**", "*.md"), recursive=True))


def item_skills():
    """Return the skill folders an item session runs, as headless.json lists them."""
    with open(os.path.join(SCRIPTS, "headless.json"), encoding="utf-8") as handle:
        return set(json.load(handle)["claude"]["item_skills"])


def census(shape):
    """Return (file, command as written, command filled in) for every command the item session's files give."""
    found = []
    for relative in skill_files():
        skill = relative.split("/")[0]
        if skill not in item_skills() or relative == REFUSED_LIST:
            continue
        with open(os.path.join(SKILLS, relative), encoding="utf-8") as handle:
            text = handle.read()
        found += [(relative, span, fill(span, shape, skill)) for span in spans_and_lines(text) if is_command(span)]
    return found


def rules_for(shape):
    """Return the Bash rules the driver builds for the built-in project case when the plugin sits at the shape's root.

    The verify box is taken as off: in strict with the box on, the project's python gets no Bash rule and runs only
    through run_in_checkout.py (W2-30; test_python_boxed_only), which this census does not model. Its one line goes
    to stderr, kept here.
    """
    with open(CASE, encoding="utf-8") as handle:
        commands = project_run.allowed_commands(handle.read())
    with tempfile.TemporaryDirectory() as folder, \
            mock.patch.object(project_run, "HERE", shape["root"] + "/scripts"), \
            mock.patch.object(project_run.os.path, "isdir", return_value=True), \
            mock.patch.object(project_run.os.path, "realpath", side_effect=lambda value: value), \
            mock.patch.object(project_run.os.path, "dirname", side_effect=ntpath.dirname), \
            mock.patch("verify_box.available", return_value=(False, "forced by the census")), \
            contextlib.redirect_stderr(io.StringIO()):
        where = os.path.join(folder, "s.json")
        return rules_of(project_run.session_argv("claude", "p", commands, add_dir=shape["specs"], settings=where))


def refused(found, rules, shape):
    """Return the (file, command) of each census row that no rule allows and no DENIED_ON_PURPOSE row covers."""
    return [(relative, command) for relative, command, filled in found
            if not allowed(filled, rules) and key_of(filled, shape) not in DENIED_ON_PURPOSE]


class Census(unittest.TestCase):
    """Each command the item files write is allowed for a POSIX and a Windows plugin path, or listed as denied."""

    def test_every_command_is_allowed_or_listed_as_denied_on_purpose(self):
        for name, shape in SHAPES.items():
            with self.subTest(name):
                self.assertEqual(refused(census(shape), rules_for(shape), shape), [])

    def test_a_new_command_that_no_rule_allows_fails_the_census(self):
        shape = SHAPES["posix"]
        new = [("build/SKILL.md", command, fill(command, shape, "build")) for command in (
            'python "${CLAUDE_SKILL_DIR}/../../scripts/brand_new.py" [spec-folder]', "npm test", "chock sync", "cp -r a b",
            'python "${CLAUDE_SKILL_DIR}/../../scripts/project_run.py" start --now')]
        self.assertEqual([command for _, command in refused(new, rules_for(shape), shape)], [row[1] for row in new])

    def test_every_denied_row_is_still_found_and_still_denied(self):
        shape = SHAPES["posix"]
        rules, found = rules_for(shape), {key_of(filled, shape) for _, _, filled in census(shape)}
        for key in DENIED_ON_PURPOSE:
            self.assertIn(key, found, key)
        for _, _, filled in census(shape):
            if key_of(filled, shape) in DENIED_ON_PURPOSE:
                self.assertFalse(allowed(filled, rules), filled)

    def test_the_census_finds_scripts_git_dash_c_chock_and_fence_lines_and_leaves_no_placeholder(self):
        for name, shape in SHAPES.items():
            found = census(shape)
            filled = [row[2] for row in found]
            self.assertGreater(len(found), 90, name)
            self.assertGreater(sum("/scripts/" in command for command in filled), 40, name)
            for start in ("git -C ", "chock check", "chock status", "chock doctor", "chock sync --committed", "gh pr create"):
                self.assertTrue(any(command.startswith(start) for command in filled), (name, start))
            self.assertEqual([command for command in filled if re.search(r"[\[\]{}]|<[a-z]", command)], [], name)
        text = "Run:\n\n```sh\n$ python x.py a\ngit status\n```\n\nand `git diff\n  [base]` then `gh`.\n"
        self.assertEqual(spans_and_lines(text), ["python x.py a", "git status", "git diff [base]", "gh"])
        self.assertEqual(fill("a [--x [spec-folder]] T[nn] [odd one] <owner/repo>", SHAPES["posix"], "run"),
                         "a --x /home/owner/specs/proj/001-export T01 value value")

    def test_no_item_skill_writes_git_dash_c_diff_status_or_ls_tree_and_the_verify_skill_writes_loop_git(self):
        for name, shape in SHAPES.items():
            filled = [row[2] for row in census(shape)]
            self.assertEqual([command for command in filled if re.match(r"git -C \S+ (?:diff|status|ls-tree)\b", command)], [], name)
            for sub in ("status", "diff-stat", "diff"):
                self.assertTrue(any(re.search(rf"/scripts/loop_git\.py\" {sub} \S", command) for command in filled), (name, sub))

    def test_every_skill_folder_is_an_item_stage_or_a_persons(self):
        folders = {name for name in os.listdir(SKILLS) if os.path.isdir(os.path.join(SKILLS, name))}
        self.assertEqual(folders, item_skills() | PERSON_SKILLS)
        self.assertEqual(item_skills() & PERSON_SKILLS, set())

    def test_the_chock_checks_the_guardrails_skill_asks_for_are_allowed_exactly_and_nothing_else_of_chock(self):
        rules = rules_for(SHAPES["posix"])
        for command in ("chock doctor", "chock status", "chock check"):
            self.assertTrue(allowed(command, rules), command)
        for command in ("chock sync --committed", "chock init", "chock init .", "chock sync", "chock add x",
                        "chock remove x", "chock enable x", "chock disable x", "chock check --fix", "chock status; rm x", "chock sync --committed --force",
                        "chock sync --committed && rm x", "chock"):
            self.assertFalse(allowed(command, rules), command)

    def test_the_guardrails_rule_arms_nothing_and_finds_the_repo_level_only_from_committed_files(self):
        """Q1: run 5 synced in a repo with no .chock/ committed and left 11 Chock files; the rule forbids it."""
        with open(os.path.join(SKILLS, "rules", "guardrails.md"), encoding="utf-8") as handle:
            text = " ".join(handle.read().split())
        self.assertIn("`git ls-files .chock`", text)
        self.assertIn("run no `chock` command and record the repo level as absent", text)
        self.assertIn("never runs `chock sync --committed`, nor any other form of sync", text)
        self.assertNotIn("then `chock doctor` and `chock status`. Agent level", text)
        with open(os.path.join(SKILLS, "setup", "SKILL.md"), encoding="utf-8") as handle:
            self.assertNotIn("arm this clone with", handle.read())


if __name__ == "__main__":
    unittest.main()
