"""A first task on a machine with no setup: one setup message, one answer, the brief; and the parts of that way."""
import contextlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import helpers
from helpers import SCRIPTS, RepoCase, bashed, fake_gh, run_script, write
import test_quick_path as pieces
from quick_walk import CHECKS_TEST, FEATURE, SKILLS, Walk, read

sys.path.insert(0, SCRIPTS)
import onboard_detect  # noqa: E402
import onboard_quick  # noqa: E402
import onboard_rules  # noqa: E402

MODEL = "session-model-1"
UNITTEST = ("import unittest\nfrom slug import slugify\n\n\nclass T(unittest.TestCase):\n"
            "    def test_same(self):\n        self.assertEqual(slugify('a'), 'a')\n")
PY = onboard_quick.python_word()
NEVER = ("check_backlog", "quick_record", "close_review", "push", "gh ", "git ", "approve")


def lay(root, files):
    """Write a fixture's files into a folder."""
    for name, text in files.items():
        write(root, name, text)


class Detect(unittest.TestCase):
    """The test command of each kind of project, from its own files."""

    CASES = {
        "plain unittest": ({"tests/test_a.py": ""}, [f"{PY} -m unittest discover -s tests"]),
        "unittest at the root": ({"test_a.py": ""}, [f"{PY} -m unittest discover"]),
        "pytest": ({"tests/test_a.py": "", "pyproject.toml": "[tool.pytest.ini_options]\n"}, [f"{PY} -m pytest"]),
        "conftest": ({"tests/test_a.py": "", "conftest.py": ""}, [f"{PY} -m pytest"]),
        "npm": ({"package.json": json.dumps({"scripts": {"test": "jest"}})}, ["npm test"]),
        "pnpm": ({"package.json": json.dumps({"scripts": {"test": "jest"}}), "pnpm-lock.yaml": ""}, ["pnpm test"]),
        "yarn": ({"package.json": json.dumps({"scripts": {"test": "jest"}}), "yarn.lock": ""}, ["yarn test"]),
        "placeholder": ({"package.json": json.dumps({"scripts": {"test": "echo \"Error: no test specified\""}})}, []),
        "go": ({"go.mod": "module p\n"}, ["go test ./..."]),
        "cargo": ({"Cargo.toml": ""}, ["cargo test"]),
        "dotnet": ({"app.sln": ""}, ["dotnet test"]),
        "dotnet project": ({"app.csproj": ""}, ["dotnet test"]),
        "maven": ({"pom.xml": ""}, ["mvn test"]),
        "maven wrapper": ({"pom.xml": "", "mvnw": ""}, ["./mvnw test"]),
        "gradle": ({"build.gradle": ""}, ["gradle test"]),
        "gradle wrapper": ({"build.gradle.kts": "", "gradlew": ""}, ["./gradlew test"]),
        "make": ({"Makefile": "test:\n\ttrue\n"}, ["make test"]),
        "just": ({"justfile": "test:\n    true\n"}, ["just test"]),
        "tox": ({"tox.ini": "[tox]\n"}, ["tox"]),
        "nox": ({"noxfile.py": ""}, ["nox"]),
        "two": ({"Makefile": "test:\n\ttrue\n", "go.mod": "module p\n"}, ["make test", "go test ./..."]),
        "none": ({"a.txt": ""}, []),
    }

    def test_each_kind_of_project_gets_its_command(self):
        for name, (files, want) in self.CASES.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as root:
                lay(root, files)
                self.assertEqual([one["command"] for one in onboard_quick.candidates(root)], want)


class Machine(Walk):
    """A machine with no setup: a small Python project with unittest tests, and nothing of the loop yet."""

    def setUp(self):
        RepoCase.setUp(self)
        lay(self.repo, {"slug.py": "def slugify(text):\n    return text\n", "tests/__init__.py": "",
                        "tests/test_slug.py": UNITTEST, ".gitignore": "__pycache__/\n"})
        self.commit("slug as it is")
        top = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, top, True)
        self.home = os.path.join(top, "loop-home")
        config = os.path.join(top, ".gitconfig")
        lay(top, {".gitconfig": "[user]\n\tname = Test Person\n\temail = person@example.com\n"})
        self.env = {"ENGINEERING_LOOP_HOME": self.home, "ENGINEERING_LOOP_SPECS": "", "HOME": top,
                    "USERPROFILE": top, "GIT_CONFIG_GLOBAL": config,
                    "ENGINEERING_LOOP_MARKETPLACE_URL": helpers.file_url(
                        os.path.join(SCRIPTS, "..", ".claude-plugin", "plugin.json"))}
        fake_gh(self, self.env)
        self.specs = os.path.realpath(self.repo) + "-specs"
        self.addCleanup(shutil.rmtree, self.specs, True)
        self.typed = []

    def offered(self):
        """Open with no setup; return (what it printed, the setup command with the session's model filled in)."""
        out = self.q("open", FEATURE, code=1)
        line = next(line.strip() for line in out.splitlines() if "onboard.py" in line and " run " in line)
        return out, line.split(" && ")[0].replace("[model]", MODEL)


class AnotherWriter(Machine):
    """A plain "yes" keeps the session's model, so the message says how to name another one that writes."""

    def test_under_claude_code_the_words_to_answer_name_its_mid_model(self):
        out, line = self.offered()  # the walk's shell is marked as Claude Code's
        self.assertIn('To let a cheaper model write, answer: "yes, but sonnet writes".', out)
        self.assertIn(f"--model-write {MODEL}", line.replace("'", ""))  # the default is unchanged

    def test_another_writer_also_explores_and_the_session_still_leads(self):
        line = self.offered()[1].replace(f"--model-write '{MODEL}'", "--model-write 'other-model'")
        code, said = self.shell(line)
        self.assertEqual(code, 0, said)
        settings = read(self.specs, os.path.basename(self.repo), "engineering-loop.md")
        self.assertIn(f"explore [other-model] · write [other-model] · review [{MODEL}] · lead [{MODEL}]", settings)

    def test_where_the_plugin_has_no_name_the_words_name_none(self):
        with mock.patch.dict(os.environ, {"CLAUDECODE": ""}):
            words = onboard_quick.other_writer()
        self.assertEqual(words, 'To let a cheaper model write, answer: "yes, but NAME writes", NAME being that model.')


class ByMode(unittest.TestCase):
    """Claude Code usually starts in auto mode: the words say what is asked there, and Manual mode is named."""

    def test_setups_words_are_auto_modes_first_and_give_no_unmeasured_number(self):
        for words in ("In auto mode", "the brief's approval", "run without a question", "Manual mode"):
            self.assertIn(words, onboard_quick.ASK_LESS)
        self.assertNotIn("asks before each step", onboard_quick.ASK_LESS)
        self.assertNotRegex(onboard_quick.ASK_LESS, r"\d")

    def test_the_rules_give_auto_mode_two_ask_rules_before_the_manual_list(self):
        said = "\n".join(onboard_rules.rules_block(["python3 -m unittest"], "/w/specs", "tool"))
        auto, manual = said.split("The rest is for Manual mode")
        self.assertEqual(re.findall(r"(?m)^ {4}(.+)$", auto), ["Bash(git push *)", "Bash(gh pr create *)"])
        self.assertIn("they ask in auto mode too", auto)
        self.assertNotIn("about 40", manual)


class AnotherAgent(unittest.TestCase):
    """The rules are Claude Code's: another agent hears one line and gets no rule text."""

    def test_the_words_offer_the_rules_only_where_the_shell_is_claude_codes(self):
        self.assertEqual(onboard_quick.ask_less({}), onboard_quick.OTHER_AGENT)
        self.assertNotIn("show me the rules", onboard_quick.OTHER_AGENT)
        self.assertIn('Say "show me the rules"', onboard_quick.ASK_LESS)

    def test_the_rules_command_then_says_one_line_and_prints_no_rule(self):
        out = io.StringIO()
        other = mock.patch.object(onboard_quick, "ask_less", return_value=onboard_quick.OTHER_AGENT)
        with other, contextlib.redirect_stdout(out):
            self.assertEqual(onboard_quick.rules(None), 0)
        self.assertEqual(out.getvalue().strip(), onboard_quick.OTHER_AGENT)


class NoSetup(Machine):
    def test_open_says_it_once_and_offers_one_command_and_one_message(self):
        out, line = self.offered()
        self.assertNotIn("error:", out)
        self.assertEqual(len([row for row in out.splitlines() if "onboard.py" in row]), 1, out)
        questions = re.findall(r"(?m)^\d\. .+$", out)
        self.assertEqual(len(questions), 4, out)
        for question, words in zip(questions, ("Models", "Budget", "Tests", "git hooks")):
            self.assertIn(words, question)
        self.assertIn("this session", questions[0])
        self.assertIn(f"`{PY} -m unittest discover -s tests`", questions[2])
        self.assertIn(f"`{FEATURE}`", out)
        self.assertIn(self.specs, out)
        self.assertIn("nothing is published", out)
        self.assertFalse(os.path.exists(self.specs))
        self.assertFalse(os.path.exists(self.home))

    def test_a_project_with_submodules_hears_that_before_any_setup_question(self):
        head = self.git("rev-parse", "HEAD").strip()
        self.git("update-index", "--add", "--cacheinfo", f"160000,{head},vendor/lib")
        self.git("commit", "-q", "-m", "a submodule")
        out = self.q("open", FEATURE, code=2)
        self.assertIn("submodules are not supported", out)
        self.assertNotIn("onboard.py", out)
        self.assertNotIn("Send the person", out)
        self.assertFalse(os.path.exists(self.specs))
        self.assertFalse(os.path.exists(self.home))
        self.assertEqual(self.git("branch", "--list", "loop/*").strip(), "")

    def test_the_one_command_line_sets_up_and_opens_the_run(self):
        out = self.q("open", FEATURE, code=1)
        line = next(line.strip() for line in out.splitlines() if "onboard.py" in line and " run " in line)
        self.assertRegex(line, rf"&& .*quick_step\.py\S* open {FEATURE}$")
        said = self.run_line(line.replace("[model]", MODEL), line.split()[0])
        self.assertIn("quick run open: branch loop/", said)

    def test_the_command_refuses_a_model_nobody_filled_in(self):
        out = self.q("open", FEATURE, code=1)
        line = next(line.strip() for line in out.splitlines() if "onboard.py" in line and " run " in line)
        code, said = self.shell(line.split(" && ")[0])
        self.assertEqual(code, 1, said)
        self.assertIn("model", said)
        self.assertFalse(os.path.exists(self.specs))

    def test_setup_runs_the_tests_once_saves_four_models_and_open_asks_nothing_more(self):
        code, said = self.shell(self.offered()[1])
        self.assertEqual(code, 0, said)
        self.assertRegex(said, r"Unit tests: .*passed")
        self.assertIn("Ran 1 test", said)
        settings = read(self.specs, os.path.basename(self.repo), "engineering-loop.md")
        self.assertIn(f"explore [{MODEL}] · write [{MODEL}] · review [{MODEL}] · lead [{MODEL}]", settings)
        self.assertIn(f"- Unit tests: `{PY} -m unittest discover -s tests`", settings)
        self.assertIn("- Lint / format / type check: `none`", settings)
        self.assertNotIn("[to detect]", settings)
        self.assertTrue(os.path.isfile(os.path.join(self.repo, ".git", "hooks", "pre-push")))
        out = self.q("open", FEATURE)
        self.assertIn("quick run open", out)
        self.assertNotIn("Guardrail offer", out)

    def test_setup_leaves_nothing_new_in_the_project(self):
        write(self.repo, ".gitignore", "")
        self.commit("nothing ignored")
        code, said = self.shell(self.offered()[1])
        self.assertEqual(code, 0, said)
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=all"), "")

    def test_no_git_name_is_the_first_line_of_the_message_and_stops_setup_before_the_tests(self):
        lay(os.path.dirname(self.env["GIT_CONFIG_GLOBAL"]), {".gitconfig": "[user]\n\tuseConfigOnly = true\n"})
        out, line = self.offered()
        first = out[out.index("Send the person"):].split("\n\n", 1)[1].splitlines()[0]
        for command in ('git config --global user.name "Your Name"',
                        'git config --global user.email "you@example.com"'):
            self.assertIn(command, first)
        code, said = self.shell(line)
        self.assertEqual(code, 1, said)
        self.assertIn("git does not know your name and email yet", said)
        self.assertNotIn("Please tell me who you are", said)
        self.assertNotIn("ran `", said)
        self.assertFalse(os.path.exists(self.specs))

    def test_the_words_are_for_a_person_who_sees_the_loop_first(self):
        out, line = self.offered()
        self.assertIn("up to 80 agent runs and 5 million tokens (a safety limit)", out)
        self.assertNotIn("measured", out)
        self.assertNotIn("git does not know", out)
        code, said = self.shell(line)
        self.assertEqual(code, 0, said)
        for words in ("stand-in", "measured", "settings file is complete", "Specs, plans and records",
                      "doctor: fix: gh", "doctor: fix: network"):
            self.assertNotIn(words, said)
        self.assertIn('Say "show me the rules"', said)
        self.assertEqual(said.strip().splitlines()[-1], "Before the pull request: sign in with `gh auth login`.")

    def test_a_failing_test_command_is_shown_and_nothing_is_made_until_the_person_keeps_it(self):
        write(self.repo, "tests/test_slug.py", UNITTEST.replace("'a')\n", "'b')\n"))
        line = self.offered()[1]
        code, said = self.shell(line)
        self.assertEqual(code, 1, said)
        self.assertIn("failed (exit 1)", said)
        self.assertIn("--save-failing", said)
        self.assertFalse(os.path.exists(self.specs))
        code, said = self.shell(line + " --save-failing")
        self.assertEqual(code, 0, said)
        self.assertIn(f"- Unit tests: `{PY} -m unittest discover -s tests`",
                      read(self.specs, os.path.basename(self.repo), "engineering-loop.md"))

    def test_no_test_command_is_asked_for_and_the_one_given_is_saved_unrun(self):
        """The gate does not read a command inside another's argument, so setup runs none that the caller typed."""
        os.remove(os.path.join(self.repo, "tests", "test_slug.py"))
        out, line = self.offered()
        self.assertRegex(out, r"(?m)^3\. Tests: I found no test command")
        code, said = self.shell(line.replace("[command]", "touch ran-by-setup"))
        self.assertEqual(code, 0, said)
        self.assertFalse(os.path.exists(os.path.join(self.repo, "ran-by-setup")))
        self.assertIn("not run by setup", said)
        self.assertIn("- Unit tests: `touch ran-by-setup`",
                      read(self.specs, os.path.basename(self.repo), "engineering-loop.md"))

    def test_the_allow_rules_cover_the_plugins_scripts_only(self):
        code, said = self.shell(self.offered()[1])
        self.assertEqual(code, 0, said)
        self.assertNotIn("Bash(", said)  # the end of setup says how to be asked less, and prints no rule
        said = self.q("rules")
        first = said.split("The rest is for Manual mode")[1].split("More, if you want.")[0]
        rules = re.findall(r"(?m)^ +Bash\((.+)\)$", first)
        self.assertEqual(len(rules), 3, said)
        for rule in rules:
            self.assertIn(SCRIPTS.replace(os.sep, "/") + "/", rule)
            for word in NEVER:
                self.assertNotIn(word, rule.replace(SCRIPTS.replace(os.sep, "/"), ""), rule)
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".claude")))

    def further(self, said):
        """Return the rules printed apart, and what is said of them."""
        apart = said.split("More, if you want.")[1]
        return re.findall(r"(?m)^ {4}((?:Bash|Read|Edit)\(.+\))$", apart), apart

    def message_lines(self, out):
        """Return the lines of the one setup message."""
        return out.split("name of your session's model:\n\n")[1].split("\n\nAfter their answer")[0].splitlines()

    def test_the_first_message_is_short_and_holds_no_rule(self):
        out = self.offered()[0]
        lines = self.message_lines(out)
        self.assertLessEqual(len(lines), 9, out)  # the six of 0.3.140, and three more at most
        self.assertIn('Say "show me the rules"', lines[-1])
        self.assertNotIn("Bash(", out)

    def test_the_further_rules_are_printed_apart_with_what_they_give_up(self):
        line = self.offered()[1]
        before = self.q("rules")
        self.assertFalse(os.path.exists(self.specs))  # printed before setup, and nothing made
        code, said = self.shell(line)
        self.assertEqual(code, 0, said)
        after = self.q("rules")
        self.assertEqual(before, after)
        plugin = os.path.dirname(SCRIPTS).replace(os.sep, "/")
        own = os.path.join(self.specs, os.path.basename(self.repo)).replace(os.sep, "/")
        for where, text in (("before setup", before), ("after setup", after)):
            with self.subTest(where):
                rules, apart = self.further(text)
                for rule in ("Bash(git add -- *)", "Bash(git commit -s -m *)", f"Bash({PY} -m unittest discover -s "
                             "tests *)", f"Read(/{onboard_rules.rule_path(plugin)[1:]}/**)",
                             f"Read({onboard_rules.rule_path(own)}/**)", f"Edit({onboard_rules.rule_path(own)}/**)"):
                    self.assertIn(rule, rules)
                self.assertIn("What you give up: when the tests run, code the agent wrote runs too", apart)
                self.assertIn("In Manual mode the brief's approval, every push and every gh command still ask", apart)
                read_only = [r for r in rules if "verify_record.py check *" in r or "loop_git.py *" in r]
                self.assertEqual(len(read_only), 2, rules)
                self.assertFalse([r for r in rules if r.startswith("Edit(") and plugin in r], rules)
                for rule in rules:
                    bare = rule.replace(plugin, "").replace(own, "")
                    for word in ("push", "gh ", "approve", "check_backlog", "quick_record", "close_review",
                                 "run_in_checkout", "sed ", "cp ", "python3 *", "python *"):
                        self.assertNotIn(word, bare, rule)
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".claude")))

    def test_one_sentence_and_one_answer_reach_the_brief(self):
        messages = 1  # the one setup message; the brief's approval comes after
        code, said = self.shell(self.offered()[1])
        self.assertEqual(code, 0, said)
        self.q("open", FEATURE)
        spec = self.spec_folder()
        write(spec, ".run/request.md", "Make slugify join the words with a hyphen.\n")
        out = self.q("brief")
        self.agent(out, "writer-agent", "written: spec.md, plan.md", lambda _: pieces.folder_with(spec))
        out = self.q("brief")
        self.agent(out, "critic-agent", json.dumps({"stage": "quick", "tasks": [{"id": "T01"}], "findings": [],
                                                    "verdict": "ok"}))
        self.assertIn("THE BRIEF", self.q("brief"))
        commands = [line for line in self.typed if line.startswith(("python3 ", "git ", "gh "))]
        self.assertEqual((len(commands), messages), (6, 1), commands)

    def spec_folder(self):
        import glob
        (found,) = glob.glob(os.path.join(self.specs, os.path.basename(self.repo), "*", FEATURE))
        return found


class NoRemote(Machine):
    """A project that was never pushed anywhere: said at open, and the run ends with the commits on its branch."""

    SAID = (f"This project has no remote, so the run ends with the commits on the branch loop/{FEATURE}, without a "
            "pull request.")

    def built(self):
        out = self.q("open", FEATURE, code=1)
        self.assertIn(self.SAID, out)  # before anything is set up or started
        code, said = self.shell(self.offered()[1])
        self.assertEqual(code, 0, said)
        spec = self.approved()
        self.build(spec)
        self.commit_reviewed()
        self.verified(spec)
        return spec

    def spec_folder(self):
        import glob
        (found,) = glob.glob(os.path.join(self.specs, os.path.basename(self.repo), "*", FEATURE))
        return found

    def test_the_run_ends_with_the_commits_on_the_branch_and_says_how_to_go_on(self):
        spec = self.built()
        out = self.q("ship")
        for words in (f"No remote: the run stops with the commits on loop/{FEATURE}", "no push", "no pull request",
                      "were not run", "add a remote", "merge the branch yourself"):
            self.assertIn(words, out)
        self.assertNotIn("gh pr create", out)
        self.assertIn("quick_step.py done --ci not-run", out)
        out = self.q("done", "--ci", "not-run")
        self.assertNotIn("pull request link", out)
        summary = read(spec, "run-summary.md")
        self.assertIn(f"no remote: stopped with the commits on loop/{FEATURE}", summary)
        self.assertNotIn("PR open", summary)
        self.assertEqual(self.git("branch", "--show-current").strip(), f"loop/{FEATURE}")
        self.assertIn("feat:", self.git("log", "--oneline", "main..HEAD"))

    def test_the_persons_own_merge_of_the_branch_is_not_refused(self):
        self.built()
        self.q("ship")
        self.q("done", "--ci", "not-run")
        branch = self.git("branch", "--show-current").strip()
        self.git("checkout", "-q", "main")
        done = subprocess.run(["git", "-C", self.repo, "merge", "--no-ff", "--no-edit", branch], capture_output=True,
                              text=True, env={**os.environ, **self.env, "CLAUDECODE": ""}, check=False)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


class WithARemote(Walk):
    def test_done_still_needs_the_pull_request(self):
        self.approved()
        out = self.q("done", "--ci", "not-run", code=2)
        self.assertIn("done needs --pr [n]", out)

    def test_a_missing_upstream_is_still_refused_at_ship(self):
        spec = self.approved()
        self.build(spec)
        self.commit_reviewed()
        self.verified(spec)
        self.assertIn("git push -u origin", self.q("ship"))
        code, out, _ = run_script("loop_gate.py", "check", "pr", "--repo", self.repo, env=self.env, cwd=self.repo)
        self.assertEqual(code, 1, out)
        self.assertIn("the branch has no upstream", out)


class Prompts(Walk):
    """The number setup prints is the stand-in walk's own."""

    def test_the_printed_prompt_counts_are_the_walks(self):
        spec = self.approved()
        self.build(spec)
        self.commit_reviewed()
        self.run_line(self.open_pr(self.verified(spec)), "gh pr create")
        commands = [line for line in self.typed if line.startswith(("python3 ", "git ", "gh "))]
        prefixes = [rule[:-len(" *")] for rule in onboard_quick.allow_rules()]
        asks = [line for line in commands
                if not all(any(part.startswith(prefix + " ") for prefix in prefixes) for part in line.split(" && "))]
        measured = onboard_quick.facts()["stand_in_walk"]
        self.assertEqual((len(commands), len(asks)), (measured["commands"], measured["still_ask"]), asks)


    def test_with_every_offered_rule_only_the_persons_steps_and_github_ask(self):
        spec = self.approved()
        self.build(spec)
        self.commit_reviewed()
        self.run_line(self.open_pr(self.verified(spec)), "gh pr create")
        rules = onboard_rules.allow_rules() + [rule[len("Bash("):-1] for rule in onboard_rules.more_rules(
            [CHECKS_TEST], self.specs, "project")[0] if rule.startswith("Bash(")]
        prefixes = [rule[:-len(" *")] for rule in rules]

        def covered(part):
            return any(part == prefix or part.startswith(prefix + " ") for prefix in prefixes)

        lines = [line for line in self.typed if line.startswith(("python3 ", "git ", "gh "))]
        asks = [line for line in lines if not all(map(covered, line.split(" && ")))]
        self.assertEqual([line.split()[1] if line.startswith("git ") else line.split()[0] for line in asks],
                         ["python3", "push", "gh"], asks)
        self.assertIn("check_backlog.py approve", asks[0])
        for agents in ("verify_record.py check x --form", "loop_git.py diff x a b"):
            self.assertTrue(covered("python3 " + bashed(os.path.join(SCRIPTS, agents.split()[0])) + " "
                                    + agents.split(" ", 1)[1]), agents)


class Text(unittest.TestCase):
    def test_the_reference_holds_what_the_walk_measured(self):
        walk = onboard_quick.facts()["stand_in_walk"]
        text = " ".join(read(SKILLS, "..", "..", "..", "docs", "reference.md").split())
        self.assertIn(f"{walk['commands']} shell commands", text)
        self.assertIn(f"{walk['still_ask']} still ask", text)

    def test_the_lead_text_and_the_run_skill_say_where_setup_comes_from(self):
        flat = " ".join(read(SKILLS, "quick", "SKILL.md").split())
        self.assertIn("No setup yet", flat)
        self.assertIn("one message", flat)
        run = " ".join(read(SKILLS, "run", "SKILL.md").split())
        self.assertIn("prints the one setup command", run[:run.index("Load the `engineering-loop:rules` skill")])


if __name__ == "__main__":
    unittest.main()
