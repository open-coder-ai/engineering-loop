"""Who builds a lean run and what the builder is told: the size rule, the model, the order, the fix step."""
import json
import os
import re
import sys
import tempfile
import unittest
from types import SimpleNamespace

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import lean_builder as builder
import lean_place
import model_choice

PLUGIN = os.path.dirname(SCRIPTS)
SMALL, OTHER = "haiku", "sonnet"
FULL = {SMALL: "claude-haiku-5-5", OTHER: "claude-sonnet-5-6"}
DEAR = "claude-opus-5-6[1m]"
SHEET = """Request:
Add a --top option to the report command, keep the default output as it is, and say so in the help.

P1: the report command takes --top N and prints the N largest rows
P2: without --top the output is what it is today
P3: the help names --top
Files: report.py, tests/test_report.py
Touches: none
Assumed: N below 1 is refused
"""


def write(folder, name, text):
    path = os.path.join(folder, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return path


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def tokens(text):
    """Words times 1.4."""
    return len(text.split()) * 1.4


def names(count):
    return [f"f{number}.py" for number in range(count)]


def choose(points=3, files=2, touches=(), settings="", flags=None, session=DEAR, client="claude"):
    return builder.choose(["p"] * points, names(files), touches, settings, flags or {}, session, client)


class Folder(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = holder.name


class Size(unittest.TestCase):
    def test_at_the_limits_is_small(self):
        for points, files, touches in ((1, 1, ()), (3, 5, ()), (3, 5, ["none"]), (2, 2, "none"), (0, 1, [])):
            with self.subTest(points=points, files=files, touches=touches):
                got = choose(points, files, touches)
                self.assertEqual((got["small"], got["model"]), (True, SMALL))

    def test_past_a_limit_or_a_touch_is_not_small(self):
        cases = [(4, 1, (), "4 points"), (1, 6, (), "6 files"), (1, 0, (), "No file is named yet"),
                 (1, 1, "public, data", "it changes what others build on and it touches stored data")]
        cases += [(1, 1, [area], words) for area, words in (
            ("public", "what others build on"), ("data", "stored data"), ("security", "security"), ("package", "packages"))]
        for points, files, touches, said in cases:
            with self.subTest(said=said):
                got = choose(points, files, touches)
                self.assertEqual((got["small"], got["model"]), (False, OTHER))
                self.assertIn(said.lower(), got["why"].lower())

    def test_a_file_named_twice_counts_once(self):
        self.assertTrue(builder.choose(["p"], names(5) + names(5), [], "", {}, DEAR, "claude")["small"])

    def test_the_line_for_the_person(self):
        self.assertTrue(choose()["why"].startswith("A small task: a helper on the model "))
        self.assertTrue(choose(files=7)["why"].startswith("Not a small task (it changes 7 files): a helper on "))
        self.assertNotIn("\n", choose(files=7)["why"])


    def test_shared_stored_or_secure_work_is_told_how_to_be_planned_first(self):
        for area in ("public", "data", "security", "package, security"):
            for given in ({"touches": area}, {"touches": area, "flags": {"model_write": "opus"}},
                          {"touches": area, "files": 1, "session": OTHER}):
                with self.subTest(area, given=given):
                    got = choose(**given)
                    self.assertTrue(got["why"].endswith(" To plan it first, ask for --full."), got)
                    self.assertNotIn("\n", got["why"])
        for given in ({}, {"files": 7}, {"points": 9}, {"files": 0}, {"touches": "none"}, {"touches": "package"}):
            with self.subTest(given=given):
                self.assertNotIn("--full", choose(**given)["why"])


class Model(Folder):
    def settings(self, models):
        return write(self.root, "config.md", f"- Models: {models}\n")

    def test_the_same_model_starts_no_helper(self):
        for wanted, files in ((SMALL, 2), (OTHER, 7)):
            for session in (FULL[wanted], wanted, FULL[wanted] + "[1m]", f"us.anthropic.{FULL[wanted]}-v1:0"):
                with self.subTest(session=session):
                    got = choose(files=files, session=session)
                    self.assertEqual((got["who"], got["model"]), ("self", wanted))
                    self.assertIn("this session builds it itself", got["why"])

    def test_another_or_an_unknown_model_starts_a_helper(self):
        for session in (DEAR, FULL[OTHER], None, "", "opusplan", "some-other-model", "haikus"):
            with self.subTest(session=session):
                self.assertEqual(choose(session=session)["who"], "helper")
        self.assertEqual(choose(files=7, session=FULL[SMALL])["who"], "helper")

    def test_a_named_write_model_counts_for_both_sizes(self):
        for files in (2, 7):
            self.assertEqual(choose(files=files, flags={"model_write": "opus"})["model"], "opus")
            self.assertEqual(choose(files=files, settings=self.settings("write [opus] · review x"))["model"], "opus")

    def test_the_flag_beats_the_settings_file(self):
        settings = self.settings("explore a · write opus · review b")
        self.assertEqual(choose(settings=settings)["model"], "opus")
        self.assertEqual(choose(settings=settings, flags={"model_write": "fable"})["model"], "fable")

    def test_unset_inherit_or_nothing_is_not_named(self):
        for line in ("write [unset] · review [unset]", "write inherit", "write: none", "review opus", ""):
            with self.subTest(line=line):
                self.assertEqual(choose(settings=self.settings(line))["model"], SMALL)
        self.assertEqual(choose(flags={"model_write": "inherit", "model_review": "opus"})["model"], SMALL)
        self.assertEqual(choose(settings=os.path.join(self.root, "missing.md"))["model"], SMALL)

    def test_a_named_full_id_is_the_session_only_when_it_is_that_model(self):
        flags = {"model_write": "claude-sonnet-5-6"}
        self.assertEqual(choose(flags=flags, session="claude-sonnet-5-6[1m]")["who"], "self")
        self.assertEqual(choose(flags=flags, session="claude-sonnet-4-5")["who"], "helper")

    def test_a_name_that_is_no_model_name_is_refused(self):
        with self.assertRaises(model_choice.Refused):
            choose(flags={"model_write": "a b;c"})

    def test_another_client_builds_itself_unless_the_person_named_a_model(self):
        for client in ("codex", "cursor", "other", "never-heard-of"):
            with self.subTest(client=client):
                got = choose(client=client, session=None)
                self.assertEqual((got["who"], got["model"]), ("self", ""))
        self.assertEqual(choose(client="codex", flags={"model_write": "x-1"}, session=None)["who"], "helper")

    def test_the_client_is_seen_from_its_variable(self):
        self.assertEqual(builder.client({"CLAUDE_CODE_SESSION_ID": "abc"}), "claude")
        self.assertEqual(builder.client({}), "other")


class SessionModel(Folder):
    def transcript(self, *rows, name="s-1"):
        return write(self.root, f"projects/p/{name}.jsonl", "".join(json.dumps(row) + "\n" for row in rows))

    @staticmethod
    def answer(model, **more):
        return {"type": "assistant", "message": {"model": model}, **more}

    def model_of(self, path):
        env = {"CLAUDE_CODE_SESSION_ID": os.path.basename(path)[:-6], "CLAUDE_CONFIG_DIR": self.root}
        return builder.session_model(None, env)

    def test_the_latest_own_answer_counts(self):
        path = self.transcript(self.answer("a-1"), self.answer("b-2"), self.answer("c-3", isSidechain=True),
                               self.answer("<synthetic>"), {"type": "user", "message": {"model": "d-4"}})
        self.assertEqual(self.model_of(path), "b-2")

    def test_found_by_the_session_id_the_client_gives(self):
        self.transcript(self.answer("a-1"))
        env = {"CLAUDE_CODE_SESSION_ID": "s-1", "CLAUDE_CONFIG_DIR": self.root}
        self.assertEqual(builder.session_model(SimpleNamespace(), env), "a-1")

    def test_not_known(self):
        broken = self.transcript(name="s-2")
        write(self.root, "projects/p/s-2.jsonl", '{"type": "assistant", "model"\n[1]\n')
        self.assertEqual(self.model_of(broken), "")
        for session in ("", "no-such", "*"):
            with self.subTest(session=session):
                env = {"CLAUDE_CODE_SESSION_ID": session, "CLAUDE_CONFIG_DIR": self.root}
                self.assertEqual(builder.session_model(None, env), "")


class Defaults(unittest.TestCase):
    def test_the_two_sizes_by_client(self):
        self.assertEqual(builder.default_model("small", "claude"), SMALL)
        self.assertEqual(builder.default_model("middle", "claude"), OTHER)
        for client in ("codex", "other", "never-heard-of"):
            self.assertEqual(builder.default_model("middle", client), "")


class Orders(Folder):
    def setUp(self):
        super().setUp()
        repo, spec = os.path.join(self.root, "repo"), os.path.join(self.root, "specs", "001-top")
        for name in ("AGENTS.md", "CLAUDE.md", "CONTRIBUTING.md", "README.md", "notes.md"):
            write(repo, name, "x\n")
        settings = write(self.root, "config.md", "- Unit tests: `python -m pytest -q`\n- Lint / format / type check: "
                         "`ruff check .`\n")
        run = os.path.join(spec, ".run")
        write(run, "points.md", SHEET)
        self.ctx = SimpleNamespace(repo=repo, spec=spec, run=run, feature="top", branch="loop/top", base="b",
                                   default="main", settings=settings, flags={})
        self.helper = {"small": True, "model": SMALL, "who": "helper", "why": ""}

    def prompt(self, name="build.md"):
        return read(os.path.join(lean_place.folder(self.ctx.spec), name))

    def test_the_helper_is_ordered_with_the_file(self):
        said = builder.order(self.ctx, self.helper)
        self.assertTrue(said.startswith(f"DO: start engineering-loop:coder-agent, model {SMALL}, "))
        self.assertIn("stage=build agent=coder-agent", said)
        self.assertIn(f'Read "{lean_place.folder(self.ctx.spec)}/build.md"', said)
        self.assertNotIn(os.path.basename(self.ctx.spec), said.split("RUN-LOG: ")[1], "no word of the run in a call")
        self.assertNotIn("\\", said)

    def test_the_builder_is_told_to_run_the_tests_near_its_change_only(self):
        builder.order(self.ctx, self.helper)
        self.assertIn("- Run only the tests near your change, never every test: the program runs them all. "
                      f"{builder.table()['run_seconds']} seconds a run at most.", self.prompt())

    def test_a_full_id_is_given_to_the_agent_call_by_its_short_name(self):
        said = builder.order(self.ctx, dict(self.helper, model="claude-opus-5-6"))
        self.assertIn("model opus,", said)

    def test_the_session_builds_from_the_same_file(self):
        said = builder.order(self.ctx, dict(self.helper, who="self"))
        self.assertNotIn("start ", said)
        self.assertIn("build.md", said)
        self.assertIn("P2: without --top", self.prompt())

    def test_the_file_says_what_the_builder_needs_and_no_more(self):
        builder.order(self.ctx, self.helper)
        text = self.prompt()
        for part in ("Add a --top option", "P1: ", "P3: ", "Assumed: N below 1", "AGENTS.md, CLAUDE.md",
                     "CONTRIBUTING.md", "They count", "`python -m pytest -q`", "`ruff check .`",
                     "fails without your change", "not done", "no test", "That is no failure", "shown.md",
                     "P2: not done: <why>", "300 seconds", "only what the points need",
                     "Never change an old test to make it pass", "counts as not done",
                     "P1: <tests>; changes: <old test>; removes: <old test>"):
            self.assertIn(part, text)
        fixed = text.replace(self.root.replace("\\", "/"), "")  # a random folder name may hold "__"
        self.assertNotEqual(fixed, text)
        for part in ("Touches:", "notes.md", "README", "__", "orchestrator", "pull request"):
            self.assertNotIn(part, fixed)

    def test_rules_files_of_the_named_files_folders(self):
        for name in ("pkg/AGENTS.md", "pkg/sub/CLAUDE.md", "pkg/README.md", "other/AGENTS.md", "GEMINI.md"):
            write(self.ctx.repo, name, "x\n")
        got = builder.rule_names(self.ctx.repo, [" pkg/sub/a.py", "`pkg/b.py`", "../x/c.py", "/etc/d"])
        self.assertEqual(got, ["AGENTS.md", "CLAUDE.md", "GEMINI.md", "pkg/sub/CLAUDE.md", "pkg/AGENTS.md"])
        self.assertEqual(builder.rule_names(self.ctx.repo), ["AGENTS.md", "CLAUDE.md", "GEMINI.md", "CONTRIBUTING.md"])
        write(self.ctx.run, "points.md", SHEET.replace("Files: report.py", "Files: pkg/sub/report.py"))
        builder.order(self.ctx, self.helper)
        self.assertIn("pkg/sub/CLAUDE.md", self.prompt())

    def test_only_the_sheets_own_touches_line_is_left_out(self):
        write(self.ctx.run, "points.md", SHEET.replace("Add a --top", "Touches: nothing else. Add a --top"))
        builder.order(self.ctx, self.helper)
        self.assertIn("Touches: nothing else", self.prompt())
        self.assertNotIn("Touches: none", self.prompt())

    def test_the_do_texts_are_short(self):
        for said in (builder.order(self.ctx, self.helper), builder.again(self.ctx, self.helper, ["x" * 900] * 40)):
            self.assertLessEqual(tokens(said), 140)
            self.assertNotIn("Build what the points ask", said)

    def test_text_in_the_request_is_not_filled_again(self):
        write(self.ctx.run, "points.md", SHEET.replace("Add a --top", "Keep __REPO__ and __NONE__, add --top"))
        builder.order(self.ctx, self.helper)
        self.assertIn("Keep __REPO__ and __NONE__", self.prompt())

    def test_with_no_settings_line_the_project_files_say_how(self):
        self.ctx.settings = os.path.join(self.root, "none.md")
        builder.order(self.ctx, self.helper)
        self.assertIn("Run the tests with: no command is set", self.prompt())
        write(self.ctx.repo, "go.mod", "module x\n")
        builder.order(self.ctx, self.helper)
        self.assertIn("`go test ./...`", self.prompt())

    def test_the_prompt_file_is_short(self):
        builder.order(self.ctx, self.helper)
        request = SHEET.split("P1:")[0].split("Request:\n")[1].strip()
        self.assertLessEqual(tokens(self.prompt().replace(request, "")), 700)

    def test_the_brief_asks_the_two_questions_before_the_work_in_three_lines(self):
        builder.order(self.ctx, self.helper)
        text = self.prompt()
        start = text.index("Before you write")
        asked = text[start:text.index("\n\n", start)]
        self.assertLessEqual(len(asked.splitlines()), 3)
        for words in ("three other ways", "two ordinary, correct inputs"):
            self.assertIn(words, asked)
        self.assertLess(start, text.index("- Change only what the points need."))

    def test_the_agent_text_is_short(self):
        self.assertLessEqual(tokens(read(os.path.join(PLUGIN, "skills", "run", "agents", "coder-agent.md"))), 300)

    def test_the_fix_step_goes_to_the_same_helper(self):
        said = builder.again(self.ctx, self.helper, ["test_a broke", "lint is red"], tries=2)
        self.assertIn("Try 2 of 3. Find the cause first.", said)
        self.assertIn("SendMessage", said)
        self.assertIn(f"start engineering-loop:coder-agent, model {SMALL}", said)
        self.assertTrue(said.endswith('/fix.md" and do what is written there.'))
        text = self.prompt("fix.md")
        for part in ("Try 2 of 3", "Find the cause first", "- test_a broke\n- lint is red", "shown.md", "build.md",
                     "Never change an old test", "removes:"):
            self.assertIn(part, text)

    def test_the_fix_step_of_the_session_itself(self):
        said = builder.again(self.ctx, dict(self.helper, who="self"), ["x"])
        self.assertIn("fix it yourself", said)
        self.assertNotIn("SendMessage", said)

    def test_at_most_25_lines_of_rows(self):
        for count, shown, more in ((25, 25, False), (26, 24, True), (90, 24, True)):
            builder.again(self.ctx, self.helper, ["\n".join(f"line{n}" for n in range(count))])
            text = self.prompt("fix.md")
            rows = re.findall(r"(?m)^(?:- )?line\d+$", text)
            self.assertEqual((len(rows), "more lines not shown" in text), (shown, more), count)


class Names(unittest.TestCase):
    def test_model_names_stand_only_in_the_table(self):
        families = builder.table()["families"]
        for path in (os.path.join(SCRIPTS, "lean_builder.py"),
                     os.path.join(PLUGIN, "skills", "run", "agents", "coder-agent.md")):
            with self.subTest(path=path):
                self.assertEqual([one for one in families if re.search(rf"\b{one}\b", read(path).lower())], [])


if __name__ == "__main__":
    unittest.main()
