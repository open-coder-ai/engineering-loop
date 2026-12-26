"""ES-4: every command the quick start shows is run, or checked to exist, and the Allow table names real steps."""
import json
import os
import re
import shlex
import subprocess
import sys
import unittest

from helpers import SCRIPTS, run_script
import test_onboard
import test_onboard_es3

sys.path.insert(0, SCRIPTS)
import check_settings
import onboard
import person_step

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")
SECTIONS = (("README.md", ("Quick start", "Bigger work")), ("docs/quick-start.md", (None,)),
            ("docs/getting-started.md", ("Quick start",)),
            ("plugins/engineering-loop/README.md", ("Quick start", "Install")))
LONG = "docs/quick-start.md"  # the whole story: the README holds the short start and links here
MODEL = "mid-y"


def read(name):
    """Return a repo file's text."""
    with open(os.path.join(ROOT, *name.split("/")), encoding="utf-8") as handle:
        return handle.read()


def section(text, heading):
    """Return the text under a '## heading' up to the next '## ' heading, or all of it for heading None."""
    if heading is None:
        return text
    return re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", text, re.M | re.S).group(1)


def commands(text):
    """Return each command line of a section: an indented block or a fenced one, comments and blank lines left out."""
    found, fenced = [], False
    for raw in text.splitlines():
        if raw.startswith("```"):
            fenced = not fenced
            continue
        indented = raw.startswith("    ") and not raw.startswith("    -")
        if (fenced or indented) and raw.strip() and not raw.strip().startswith("#"):
            found.append(raw.strip())
    return found


def boxes(text):
    """Return each box of a page as its command lines: what one copy button, or one selection, takes."""
    found, fenced, held = [], False, []
    for raw in text.splitlines() + [""]:
        indented = raw.startswith("    ") and not raw.startswith("    -")
        if raw.startswith("```"):
            fenced = not fenced
        elif fenced or indented:
            held += [raw.strip()] if raw.strip() and not raw.strip().startswith("#") else []
            continue
        if held:
            found.append(held)
        held = []
    return found


def shown():
    """Return (file, command) for every command in every quick-start section."""
    return [(name, line) for name, headings in SECTIONS for heading in headings
            for line in commands(section(read(name), heading))]


class EveryCommandIsChecked(unittest.TestCase):
    """A line in a quick-start block is one of four known forms, and each form has its check; any other line fails."""

    def test_every_command_shown_has_a_check(self):
        lines = shown()
        self.assertGreaterEqual(len(lines), 12, lines)
        market = json.loads(read(".claude-plugin/marketplace.json"))
        plugin = json.loads(read("plugins/engineering-loop/.claude-plugin/plugin.json"))
        slug = plugin["repository"].split("github.com/")[1]
        for name, line in lines:
            where = f"{name}: {line}"
            if line.startswith("/plugin marketplace add "):
                self.assertEqual(line.split()[-1], slug, where)
            elif line.startswith("/plugin install "):
                self.assertEqual(line.split()[-1], f"{plugin['name']}@{market['name']}", where)
                self.assertIn(plugin["name"], [entry["name"] for entry in market["plugins"]], where)
            elif line.startswith("claude plugin "):
                # the terminal forms: add the marketplace, install, update, uninstall the plugin
                words = line.split()
                if words[2] == "marketplace" and words[3] == "update":
                    self.assertEqual(words[4:], [market["name"]], where)
                elif words[2] == "marketplace":
                    self.assertEqual(words[3:], ["add", slug], where)
                else:
                    self.assertIn(words[2], ("install", "update", "uninstall"), where)
                    self.assertEqual(words[3:], [f"{plugin['name']}@{market['name']}"], where)
            elif line.startswith("/engineering-loop:"):
                skill = line.split()[0].split(":")[1]
                self.assertTrue(os.path.isfile(os.path.join(PLUGIN, "skills", skill, "SKILL.md")), where)
            elif line.startswith("node docs/assets/engineering-loop.mjs "):
                self.assertTrue(os.path.isfile(os.path.join(ROOT, "docs", "assets", line.split()[-1] + ".json")), where)
            elif line.startswith("python3 <plugin-folder>/scripts/"):
                words = shlex.split(line)
                self.assertTrue(os.path.isfile(os.path.join(PLUGIN, "scripts", words[1].split("/")[-1])), where)
                self.assertIn(words[2], ("doctor", "run", "status"), where)
            else:
                self.fail(f"a command with no check: {where}")

    def test_the_two_install_lines_and_the_start_command_are_in_every_page_that_tells_the_start(self):
        for name in ("README.md", LONG, "docs/getting-started.md", "plugins/engineering-loop/README.md"):
            lines = [line for file, line in shown() if file == name]
            for needed in ("/plugin marketplace add open-coder-ai/engineering-loop",
                           "/plugin install engineering-loop@engineering-loop",
                           "/engineering-loop:idea-to-pr add CSV export to the reports page"):
                self.assertIn(needed, lines, name)


class TheOneCommandRuns(unittest.TestCase):
    """The commands that name onboard.py are run as written, with the placeholders filled and a fake gh."""

    setUp, onboard, git = test_onboard.Onboard.setUp, test_onboard.Onboard.onboard, test_onboard.Onboard.git
    fake_gh, doctor = test_onboard_es3.Doctor.fake_gh, test_onboard_es3.Doctor.doctor

    def run_shown(self, line):
        """Run a quick-start command with the plugin folder and each <model> filled; return (code, output)."""
        words = shlex.split(line.replace("<plugin-folder>", PLUGIN.replace(os.sep, "/")).replace("<model>", MODEL))
        result = subprocess.run([sys.executable, *words[1:]], cwd=self.project, capture_output=True, text=True,
                                encoding="utf-8", errors="replace", check=False, env={**os.environ, **self.env})
        return result.returncode, result.stdout + result.stderr

    def readme_lines(self, script):
        """Return the README's quick-start commands that run one script."""
        return [line for file, line in shown() if file == LONG and f"/scripts/{script}" in line]

    def test_the_readme_start_command_makes_both_repos_the_settings_file_and_the_hooks(self):
        specs, project = self.fake_gh()
        (line,) = self.readme_lines("onboard.py run")
        code, said = self.run_shown(line)
        self.assertEqual(code, 0, said)
        self.assertIn("project repo: octo/proj (private", said)
        self.assertEqual(self.git(self.project, "remote", "get-url", "origin").strip(), project)
        self.assertIn("settings and project claim", self.git(specs, "log", "--format=%s", "-1", "HEAD"))
        self.assertTrue(os.path.isfile(os.path.join(self.project, ".git", "hooks", "pre-push")))
        with open(os.path.join(self.top, "proj-specs", "proj", "engineering-loop.md"), encoding="utf-8") as handle:
            self.assertIn("explore [mid-y] · write [mid-y] · review [mid-y] · lead [mid-y]", handle.read())

    def test_the_readme_doctor_command_prints_one_line_per_check_and_makes_nothing(self):
        self.fake_gh()
        (line,) = self.readme_lines("onboard.py doctor")
        code, said = self.run_shown(line)
        self.assertEqual(code, 0, said)
        lines = 8 if os.name == "nt" else 7  # Windows has one more: the shell the Bash tool needs
        self.assertEqual(len(re.findall(r"^doctor: pass: ", said, re.M)), lines, said)
        self.assertEqual(os.listdir(self.project), [])

    def test_the_command_names_every_flag_the_setup_message_answers(self):
        (line,) = self.readme_lines("onboard.py run")
        helptext = run_script("onboard.py", "run", "--help")[1]
        for flag in re.findall(r"--[a-z-]+", line):
            self.assertRegex(helptext, rf"(?<![\w-]){flag}(?![\w-])", flag)
        for group in check_settings.GROUPS:
            self.assertIn(f"--model-{group} <model>", line)


class WhatTheTextClaims(unittest.TestCase):
    """The prose of the README's quick start says what the code does."""

    TEXT = read(LONG)

    def test_the_allow_table_names_each_person_step_and_the_bootstrap_push(self):
        table = [row for row in self.TEXT.splitlines() if row.startswith("| `")]
        steps = [row.split("`")[1] for row in table]
        for step in steps:
            if step.startswith("git push origin"):
                self.assertTrue(os.path.isfile(os.path.join(SCRIPTS, "gate_bootstrap.py")), step)
                continue
            script, command = step.split()
            self.assertIn(command, person_step.STEPS[script], step)
            self.assertIn(command, person_step.WHAT, step)
        self.assertEqual(len(steps), 7)
        self.assertIn("Seven steps are yours alone", self.TEXT)

    def test_the_four_model_groups_the_budget_and_the_assumed_heading_are_the_ones_the_loop_uses(self):
        text = re.sub(r"\s+", " ", self.TEXT)
        self.assertIn("(explore, write, review, lead:", text)
        self.assertEqual(check_settings.GROUPS, ("explore", "write", "review", "lead"))
        self.assertIn("default 80 agent runs", text)
        self.assertEqual(run_script("onboard.py", "run", "--help")[1].count("(default 80)"), 1)
        self.assertIn("Assumed while you were away",
                      read("plugins/engineering-loop/skills/rules/references/autonomy.md"))
        self.assertIn("Assumed while you were away",
                      read("plugins/engineering-loop/skills/ship/references/pull-request.md"))
        self.assertIn('"Assumed while you were away"', text)

    def test_the_windows_steps_are_the_ones_setup_prints(self):
        text = self.TEXT
        for command in re.findall(r"`(wsl[^`]*)`", text):
            self.assertIn(command, onboard.WSL)
        self.assertIn("`wsl --install`", text)
        self.assertIn("gh auth login", text)
        with open(os.path.join(SCRIPTS, "onboard_doctor.py"), encoding="utf-8") as handle:
            self.assertIn("gh auth login", handle.read())
        self.assertRegex(re.sub(r"\s+", " ", read(LONG)),
                         r"The loop's tests pass on native Windows; a person's real run there is still missing\. "
                         r"For now use WSL for real work\.")

    def test_the_no_stop_claims_match_the_rules_the_run_reads(self):
        rules = read("plugins/engineering-loop/skills/rules/references/autonomy.md")
        for claim in ("A decision already made is never a question", "One more round", "Never ask whether to continue",
                      "A blocking security finding is the exception"):
            self.assertIn(claim.lower(), re.sub(r"\s+", " ", rules).lower(), claim)


class TheReadmeFitsOneScreen(unittest.TestCase):
    """Owner, 2026-12-16: no engineer reads the text; it is short, with pictures and a demo. Nothing is deleted: the
    long sections moved to docs/."""

    TEXT = read("README.md")

    def text_lines(self, text):
        """Count the lines that are text: not blank, not code, not an image, not a comment."""
        count, fenced = 0, False
        for line in text.splitlines():
            fenced = fenced != line.startswith("```")
            if line.startswith("```") or fenced or not line.strip() or line.startswith("    "):
                continue
            count += not line.strip().startswith(("<p><img", "<picture", "<img", "![", "<!--"))
        return count

    def test_the_readme_is_short_and_starts_with_the_small_task(self):
        self.assertLess(self.text_lines(self.TEXT), 40)
        self.assertLessEqual(len(self.TEXT.splitlines()), 90)
        def picture(narrow, wide):
            return f'<picture><source media="(max-width: 600px)" srcset="docs/assets/{narrow}.svg"><img src="docs/assets/{wide}.svg"'

        self.assertTrue(self.TEXT.splitlines()[0].startswith(picture("hero-narrow", "hero")))
        self.assertEqual(self.TEXT.splitlines()[2], "# Open Coder Engineering Loop")
        self.assertTrue(section(self.TEXT, "What happens").lstrip().startswith(picture("small-task", "small-task-wide")))
        self.assertIn("\n" + picture("bigger-work", "bigger-work-wide"), section(self.TEXT, "Bigger work"))
        self.assertEqual(re.findall(r'<img src="([^"]+)"', self.TEXT),
                         ["docs/assets/hero.svg", "docs/assets/small-task-wide.svg", "docs/assets/bigger-work-wide.svg",
                          "docs/videos/how-it-works.svg"])
        self.assertIn("/engineering-loop:run make slugify join words with hyphens",
                      commands(section(self.TEXT, "Quick start")))

    def test_no_box_mixes_install_with_uninstall_and_the_first_holds_the_two_install_lines(self):
        install = ["claude plugin marketplace add open-coder-ai/engineering-loop",
                   "claude plugin install engineering-loop@engineering-loop"]
        for name in ("README.md", "docs/quick-start.md", "docs/getting-started.md",
                     "plugins/engineering-loop/README.md"):
            held = boxes(read(name))
            terminal = [box for box in held if any(line.startswith("claude plugin ") for line in box)]
            self.assertEqual(terminal[0], install, name)
            for box in held:
                verbs = {word for line in box for word in ("install", "uninstall", "update")
                         if re.match(rf"(claude |/)plugin (marketplace )?{word}\b", line)}
                self.assertLessEqual(len(verbs), 1, f"{name}: {box}")
            removes = [box for box in held if any(" uninstall " in line for line in box)]
            self.assertTrue(removes and all(len(box) == 1 for box in removes), f"{name}: {removes}")

    def test_the_readme_speaks_of_coding_agents_and_says_once_which_were_tried(self):
        self.assertEqual(self.TEXT.count("A plugin for coding agents. A model builds"), 1)
        self.assertNotIn("A plugin for Claude Code", self.TEXT)
        start = section(self.TEXT, "Quick start")
        self.assertIn("Today it runs in Claude Code. Packages for twelve other agents are included, but nobody has tried "
                      "them yet. In a terminal:", start)
        self.assertIn("In Claude Code's message box, not in the terminal:", start)
        self.assertIn("Then, in Claude Code, in your project's folder:", start)
        self.assertIn("You need Claude Code on Linux", start)
        self.assertEqual(self.TEXT.count("twelve other agents"), 1)

    def test_every_picture_and_link_in_the_readme_and_the_moved_pages_exists(self):
        for name in ("README.md", "docs/quick-start.md", "docs/overview.md"):
            text, folder = read(name), os.path.dirname(os.path.join(ROOT, *name.split("/")))
            targets = re.findall(r'(?:\]\(|src=")([^)"\s]+)', text)
            for target in targets:
                if re.match(r"(https?:|mailto:|#)", target):
                    continue
                self.assertTrue(os.path.exists(os.path.join(folder, target.split("#")[0])), f"{name}: {target}")

    def test_the_long_sections_moved_to_the_docs_and_were_not_deleted(self):
        overview, quick = read("docs/overview.md"), read(LONG)
        for needed in ("## Guardrails", "### Folder mode: what is and is not guarded", "supported-agents:begin",
                       "measured-runs:begin", "| 17 | Default branch |", "## Two ways to start", "## Skills and agents"):
            self.assertIn(needed, overview, needed)
        for needed in ("**5. What each Allow prompt means.**", "**4. What you are asked, and when.**", "**6. Windows.**"):
            self.assertIn(needed, quick, needed)

    def test_the_video_slot_is_one_marked_comment_and_the_pictures_are_small(self):
        self.assertEqual(self.TEXT.count("<!-- video: how-it-works -->"), 1)
        slot = self.TEXT.split("<!-- video: how-it-works -->\n", 1)[1].splitlines()[0]
        self.assertIn('<img src="docs/videos/how-it-works.svg"', slot, "the video exists: show it in the slot")
        for name in ("hero.svg", "hero-narrow.svg", "small-task-wide.svg", "small-task.svg", "bigger-work-wide.svg",
                     "bigger-work.svg", "skills-and-agents.svg"):
            self.assertLess(os.path.getsize(os.path.join(ROOT, "docs", "assets", name)), 3 * 1024 * 1024, name)


def helpers_text(skill):
    """Return a skill's SKILL.md text."""
    return read(f"plugins/engineering-loop/skills/{skill}/SKILL.md")


if __name__ == "__main__":
    unittest.main()
