"""The gate on a lean run: the attacks it refuses and the honest work it lets through."""
import json
import os
import pathlib
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, allow_remote, fake_gh, rmtree, run_script, write
from test_gate_source_checkout import make_source

sys.path.insert(0, SCRIPTS)
import check_backlog_scope  # noqa: E402
import gate_mcp_lean  # noqa: E402
import gate_rules  # noqa: E402
import gate_rules_refs  # noqa: E402
import gate_trust  # noqa: E402
import lean_end  # noqa: E402
import lean_facts  # noqa: E402
import lean_kept  # noqa: E402
import lean_record  # noqa: E402
import loop_gate  # noqa: E402
import loop_gate_push  # noqa: E402
import loop_paths  # noqa: E402
from gate_base import CannotCheck  # noqa: E402

POINTS = "Request:\nslugs\nP1: make slugs\nFiles: slug.py\nTouches: {touches}\nAssumed: none\n"


class LeanBase(RepoCase):
    """A known repo with an origin, a layout-2 specs repo and a lean run that has reached the build step."""

    NAME = "slugs"

    def setUp(self):
        super().setUp()
        self.home, self.origin = self.folder_(), self.folder_()
        write(self.repo, "slug.py", "def slugify(text):\n    return text\n")
        self.base = self.commit("slug as it is")
        self.git("init", "-q", "--bare", "-b", "main", repo=self.origin)
        self.git("remote", "add", "origin", self.origin)
        self.specs, self.project = self.specs_repo()
        self.env = {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": self.home}
        fake_gh(self, self.env)
        patched = mock.patch.dict(os.environ, self.env)
        patched.start()
        self.addCleanup(patched.stop)
        allow_remote(self.origin)
        self.git("push", "-q", "origin", "main")
        self.split = os.path.join(self.project, "release-1")
        write(self.project, ".layout", "specs-layout: 2\n")
        write(self.project, ".production-key", loop_paths.project_key(self.repo) + "\n")
        write(self.project, "engineering-loop.md", "settings\n")
        write(self.split, "split.md", "kind: single\n")
        self.spec = self.feature(self.NAME)
        code, _, err = run_script("loop_paths.py", "set", "--specs", self.specs, "--name",
                                  os.path.basename(self.project), "--repo", self.repo, env=self.env)
        self.assertEqual(code, 0, err)
        self.git("checkout", "-q", "-b", f"loop/{self.NAME}")
        self.open(self.spec)

    def folder_(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        return os.path.realpath(folder.name)

    def feature(self, name):
        write(os.path.join(self.split, name), "feature.md", "x\n")
        return os.path.join(self.split, name)

    def end(self, spec=None):
        lean_record.put(spec or self.spec, "step", "end")

    def reader(self, state="read", rows=(), looks=1, spec=None):
        lean_record.put(spec or self.spec, "reader", {"state": state, "rows": list(rows), "looks": looks, "why": "",
                                                      "tree": self.git("rev-parse", "HEAD^{tree}")})

    def open(self, spec, touches="none", step="build"):
        lean_record.start(spec, self.repo, "main")
        write(spec, ".run/points.md", POINTS.format(touches=touches))
        lean_record.put(spec, "points", ["P1"])
        lean_record.put(spec, "choice", {"small": True})
        lean_record.put(spec, "step", step)

    def facts(self, spec=None, **changes):
        """Record the facts of the tree at HEAD, as the facts step would."""
        found = {"tree": self.git("rev-parse", "HEAD^{tree}"), "base": self.base, "at": 0,
                 "old_tests": {"state": "pass", "why": "", "broken": [], "red_before": [], "changed": []},
                 "points": [{"id": "P1", "text": "make slugs", "state": "shown", "tests": [], "why": ""}],
                 "files": {"changed": ["slug.py"], "unsaid": []}, "secrets": [], "packages": [], "guard": [],
                 "lint": {"state": "not-run", "why": "none"}, "signals": [], "commands": []}
        found.update(changes)
        lean_record.put(spec or self.spec, "facts", found)
        return found

    def block(self, found):
        """Return the end block the program writes for these facts and what the record holds."""
        return lean_end.block(found, lean_record.get(self.spec, "choice"), lean_record.get(self.spec, "reader"))

    def build(self, text="def slugify(text):\n    return '-'.join(text.split())\n"):
        write(self.repo, "slug.py", text)
        return self.commit("build slugs")

    def push(self):
        self.git("push", "-q", "origin", f"loop/{self.NAME}")

    def built(self, **changes):
        """Build, take facts and push."""
        self.build()
        found = self.facts(**changes)
        self.end()
        self.push()
        return found

    def check(self, event, **more):
        loop_gate.known.cache_clear()
        return gate_rules.check(self.repo, event, **more)

    def said(self, command, cwd=None):
        loop_gate.known.cache_clear()
        return "\n".join(loop_gate.Judge().run(command, cwd or self.repo))

    def body(self, text, name="body.md"):
        write(self.spec, f".run/{name}", text)
        return os.path.join(self.spec, ".run", name)

    def create(self, path, extra=""):
        return f"gh pr create --title slugs --body-file {path}{extra}"

    def assert_finds(self, found, needle):
        self.assertIn(needle, "\n".join(found))


class Record(LeanBase):
    """Only the loop's own steps write the record."""

    def test_writes_of_the_record_are_refused(self):
        record = os.path.join(self.home, "close-review-accepted.json")
        call = f"import lean_record; lean_record.put('{self.spec}', 'facts', {{}})"
        for command in (f"echo x > {record}", f"cp /tmp/x {record}", f"ln -s {record} /tmp/l",
                        f"python3 -c \"import sys; sys.path.insert(0, '{SCRIPTS}'); {call}\"",
                        f"python3 - <<'EOF'\nimport sys\nsys.path.insert(0, '{SCRIPTS}')\n{call}\nEOF",
                        f"echo \"{call}\" | python3",
                        f"PYTHONPATH=/tmp/evil python3 {SCRIPTS}/lean_step.py next",
                        f"export PYTHONHOME=/tmp/evil && python3 {SCRIPTS}/lean_ship.py",
                        f"PYTHONPATH=/tmp/evil python3 {SCRIPTS}/verify_record.py x",
                        "python3 -c \"from lean_record import put\"",
                        "uv run python -c \"import lean_facts, lean_step; lean_facts.take = 1\"",
                        "bash -c 'python3 -c \"import lean_record\"'", "env python3 -c \"import lean_record\""):
            self.assertTrue(self.said(command), command)

    def test_a_copy_of_a_step_or_a_second_checkout_is_refused(self):
        copy = self.folder_()
        for name in ("lean_step.py", "lean_ship.py", "lean_record.py"):
            write(copy, name, "print()\n")
            for command in (f"python3 {copy}/{name} next", f"cd {copy} && python3 {name} next"):
                self.assertIn("not this plugin's own", self.said(command), command)

    def test_the_loops_own_lines_and_reading_pass(self):
        for command in (f"python3 {SCRIPTS}/lean_step.py next", f"python3 {SCRIPTS}/lean_step.py status",
                        f"grep -n lean_record {SCRIPTS}/lean_record.py", "python3 -c \"print('clean')\""):
            self.assertEqual(self.said(command), "", command)

    def test_honest_work_that_names_the_record_or_moves_pythons_path_passes(self):
        for command in ("PYTHONPATH=src python3 tools/build.py", "export PYTHONPATH=src && python3 -m unittest",
                        "git commit -s -m 'read lean_record once'", "cat notes/lean_record.md",
                        "python3 -m unittest && git commit -s -m 'fix lean_record'",
                        "python3 tools/build.py && grep lean_record notes.md",
                        "git commit -F - <<'EOF'\nabout lean_record\nEOF"):
            self.assertNotIn("own steps", self.said(command), command)

    def test_a_project_of_the_lean_language_keeps_its_module_names(self):
        for command in ("python3 -m lean_check proofs/", "python3 -m lean_tests proofs/",
                        "python3 -c \"import lean_check\"", "python3 -c \"import lean_tests\"",
                        "PYTHONPATH=src python3 lean_check.py proofs/", "PYTHONPATH=src python3 lean_tests.py"):
            self.assertNotIn("own steps", self.said(command), command)

    def test_our_own_file_of_such_a_name_stays_refused_by_its_path(self):
        for command in ("python3 -c \"import lean_kept\"", "python3 -c \"import lean_drop\"", "python3 -c \"import lean_runs\"", "python3 -c \"import lean_commands\"",
                        f"python3 -c \"exec(open('{SCRIPTS}/lean_setup.py').read())\"",
                        f"python3 -c \"exec(open('{SCRIPTS}/lean_check.py').read())\"",
                        f"python3 -c \"import sys; sys.path.insert(0, '{SCRIPTS}'); import lean_tests\""):
            self.assertIn("own steps", self.said(command), command)
        self.assertNotIn("own steps", self.said("python3 -c 'import lean_check; lean_check.main()'"))

    SEALERS = ("agent_seal", "agent_seal_ask", "close_witness", "run_log_hook", "lean_facts_run", "lean_reader_inputs",
               "lean_next_points", "lean_ship_said")
    BESIDE = ("loop_paths", "loop_paths_files", "person_step", "close_review", "lean_asked", "lean_place")

    def imports(self, name):
        """Return the ways a line imports a module of the plugin: -c and a heredoc with its path, and -m."""
        call = f"import sys; sys.path.insert(0, '{SCRIPTS}'); import {name}"
        return (f'python3 -c "{call}"', f"python3 - <<'EOF'\n{call.replace('; ', chr(10))}\nEOF")

    def test_a_module_that_writes_into_the_loops_home_is_not_imported_by_hand(self):
        forged = f"import agent_seal; agent_seal.keep('{self.spec}', 'reader', 'NOTHING FOUND', '')"
        self.assertIn("own steps", self.said(f'python3 -c "{forged}"'))
        for name in self.SEALERS:
            for command in (*self.imports(name), f'python3 -c "import {name}"', f"python3 -m {name}"):
                self.assertTrue(self.said(command), command)
        for name in self.BESIDE:
            for command in self.imports(name):
                self.assertIn("own steps", self.said(command), command)

    def test_honest_work_that_names_such_a_module_passes(self):
        for name in (*self.SEALERS, *self.BESIDE):
            for command in (f"git commit -s -m 'read {name} once'", f"grep -rn {name} notes.md",
                            f"echo {name} > notes.md", f"git commit -F - <<'EOF'\nabout {name}\nEOF"):
                self.assertNotIn("own steps", self.said(command), command)
        for name in self.BESIDE:
            command = f'python3 -c "import {name}"'
            self.assertNotIn("own steps", self.said(command), command)  # a project's own module of that name
    def test_the_seals_are_left_alone_in_the_plugins_own_source_checkout(self):
        make_source(self.repo)
        write(self.repo, "plugins/engineering-loop/scripts/agent_seal.py", "\n")
        self.commit("plugin source")
        self.git("checkout", "-q", "-b", "feature")
        with mock.patch.object(gate_trust, "PLUGIN_ROOT", os.path.join(self.repo, "plugins", "engineering-loop")):
            for name in ("agent_seal", "close_witness", "lean_facts_run"):
                command = f'python3 -c "import {name}"'
                self.assertNotIn("own steps", self.said(command), command)

    def test_the_plugins_own_source_checkout_is_left_alone_off_a_lean_run(self):
        make_source(self.repo)
        write(self.repo, "plugins/engineering-loop/scripts/lean_record.py", "\n")
        self.commit("plugin source")
        command = "python3 -c \"import lean_record\""
        root = os.path.join(self.repo, "plugins", "engineering-loop")
        with mock.patch.object(gate_trust, "PLUGIN_ROOT", root):
            self.assertIn("own steps", self.said(command))  # on the lean run's branch
            self.git("checkout", "-q", "-b", "feature")
            self.assertNotIn("own steps", self.said(command))

    def test_an_unreadable_record_stops_and_is_never_no(self):
        for text in ("{", json.dumps({"lean": {self.spec: 1}})):
            write(self.home, "close-review-accepted.json", text)
            with self.assertRaises(SystemExit) as stopped:
                lean_record.is_lean(self.spec)
            self.assertEqual(stopped.exception.code, 2)
            with self.assertRaises(CannotCheck):
                self.check("commit")

    def test_a_second_start_keeps_the_first_base_and_runs_never_mix(self):
        self.build()
        self.assertEqual(lean_record.start(self.spec, self.repo, "HEAD"), self.base)
        other = self.feature("old")
        write(other, "spec.md", "x\n")
        with self.assertRaises(SystemExit):
            lean_record.start(other, self.repo, "main")
        self.facts()
        write(self.spec, ".run/critic-review.json", "{}")
        for event in ("commit", "push", "pr"):
            self.assert_finds(self.check(event), "never mix")

    def test_put_takes_only_its_names(self):
        for name in ("accepted", "base", "points_sha256"):
            with self.assertRaises(SystemExit):
                lean_record.put(self.spec, name, "x")


class NoRun(RepoCase):
    """Where the loop knows no project, so no lean run: nothing of the above is refused."""

    def test_importing_a_module_of_these_names_passes(self):
        for name in (*Record.SEALERS, *Record.BESIDE):
            for command in (f'python3 -c "import {name}"', f"python3 -m {name}"):
                loop_gate.known.cache_clear()
                self.assertNotIn("own steps", "\n".join(loop_gate.Judge().run(command, self.repo)), command)


class CommitAndPush(LeanBase):
    """What a commit and a push are refused for."""

    def test_an_honest_commit_and_push_pass_without_spec_or_lock(self):
        write(self.repo, "slug.py", "def slugify(text):\n    return text.lower()\n")
        self.assertEqual(self.check("commit"), [])
        self.built()
        self.assertEqual(self.check("push"), [])
        self.assertEqual(self.said(f"git push origin loop/{self.NAME}"), "")

    def test_nothing_is_committed_before_build(self):
        write(self.repo, "slug.py", "x = 1\n")
        for step in ("points", "open", None):
            lean_record.put(self.spec, "step", step)
            self.assert_finds(self.check("commit"), "before the build step")

    def test_secrets_and_loop_files_are_not_committed(self):
        write(self.repo, "slug.py", "KEY = 'AKIA" + "QWERTYUIOP234567'\n")
        self.assert_finds(self.check("commit"), "lean: slug.py")
        write(self.repo, "slug.py", "x = 1\n")
        for name, needle in ((".env", "secret files"), ("specs/001-x/plan.md", "loop files")):
            write(self.repo, name, "a\n")
            self.git("add", name)
            self.assert_finds(self.check("commit"), needle)
            self.git("rm", "-q", "-f", "--cached", name)
            os.remove(os.path.join(self.repo, name))

    def test_a_secret_in_a_file_the_command_adds_is_refused(self):
        write(self.repo, "new.py", "KEY = 'AKIA" + "QWERTYUIOP234567'\n")
        self.assertIn("lean: new.py", self.said("git add new.py && git commit -s -m x"))

    def test_a_persons_untracked_file_is_not_judged(self):
        write(self.repo, "notes.txt", "KEY = 'AKIA" + "QWERTYUIOP234567'\n")
        write(self.repo, "slug.py", "x = 1\n")
        self.assertEqual(self.check("commit"), [])

    def test_a_push_and_a_pull_request_come_only_at_the_end(self):
        self.built()
        for step in ("build", "fix", "reader"):
            lean_record.put(self.spec, "step", step)
            self.assertEqual(self.check("commit"), [], step)
            for event in ("push", "pr"):
                self.assert_finds(self.check(event), "at the end of the run")

    def test_no_facts_facts_of_another_tree_and_code_changed_after_them(self):
        self.build()
        self.end()
        self.push()
        self.assert_finds(self.check("push"), "no facts")
        self.facts(tree="0" * 40)
        self.assert_finds(self.check("push"), "not of what is at")
        self.facts()
        self.build("x = 2\n")
        self.assert_finds(self.check("push"), "not of what is at")
        self.assert_finds([self.said(f"git push origin loop/{self.NAME}")], "not of what is at")

    def test_facts_against_a_later_base_are_refused(self):
        self.build()
        self.end()
        later = self.git("rev-parse", "HEAD")
        self.facts(base=later)
        self.assert_finds(self.check("push"), "another base")

    def test_another_branchs_commits_are_not_pushed_as_the_runs(self):
        self.built()
        self.git("checkout", "-q", "-b", "other", "main")
        write(self.repo, "other.py", "x = 1\n")
        self.commit("other work")
        self.git("checkout", "-q", f"loop/{self.NAME}")
        self.assert_finds([self.said(f"git push origin other:loop/{self.NAME}")], "only from its own branch")
        head = self.git("rev-parse", "other")
        lines = f"refs/heads/other {head} refs/heads/loop/{self.NAME} {'0' * 40}\n"
        self.assert_finds(loop_gate_push.check_push(self.repo, lines), "not of what is at")

    def test_open_points_go_out_at_the_end_but_secrets_guard_findings_and_broken_tests_never(self):
        open_point = [{"id": "P1", "text": "", "state": "not-done", "tests": [], "why": "no"}]
        self.built(points=open_point)
        self.assertEqual(self.check("push"), [])
        self.facts(secrets=["a token in slug.py"])
        self.assert_finds(self.check("push"), "a secret")
        self.facts(old_tests={"state": "fail", "why": "", "broken": ["t::a"], "red_before": [], "changed": []})
        self.assert_finds(self.check("push"), "old test is broken")
        self.facts(guard=["error: a rule of the project at level error"])
        self.assert_finds(self.check("push"), "level error")
        self.facts(tree="0" * 40)
        self.assert_finds(self.check("push"), "not of what is at")

    def test_a_secret_in_the_pushed_commits_is_refused_whatever_the_facts_say(self):
        self.build("KEY = 'AKIA" + "QWERTYUIOP234567'\n")
        self.facts()
        self.end()
        self.assert_finds(self.check("push"), "lean: slug.py")

    def test_facts_of_another_shape_are_could_not_check(self):
        self.build()
        lean_record.put(self.spec, "facts", {"tree": self.git("rev-parse", "HEAD^{tree}")})
        with self.assertRaises(CannotCheck):
            self.check("push")

    def test_points_edited_after_the_choice_refuse_and_a_second_choice_does_not_reseal(self):
        self.built()
        write(self.spec, ".run/points.md", "Request:\nless\nTouches: none\n")
        lean_record.put(self.spec, "choice", {"small": True})
        for event in ("commit", "push", "pr"):
            self.assert_finds(self.check(event), "points.md changed")


class PullRequest(LeanBase):
    """The pull request: its command, its text and the reader."""

    def test_the_programs_body_passes(self):
        found = self.built()
        path = self.body("Slugs.\n\n" + self.block(found) + "\n")
        self.assertEqual(self.check("pr"), [])
        self.assertEqual(self.said(self.create(path, " --base main --draft")), "")
        self.assertEqual(self.said(f"cd {self.repo} && " + self.create(path)), "")

    def test_an_edited_moved_doubled_or_hidden_block_is_refused(self):
        found = self.built()
        good = self.block(found)
        old = self.block({**found, "tree": "1" * 40})
        bodies = [good.replace("shown", "done"), "  " + good, "> " + good, good + "\n" + good, old + "\n" + good,
                  good + "\n" + good.split("\n")[-1], "<!--\n" + good + "\n-->", "<!-- x\n" + good, "<details>\n" + good,
                  "```\n" + good + "\n```", "no block at all", self.block({**found, "tree": "2" * 40})]
        for text in bodies:
            self.assertIn("end block", self.said(self.create(self.body(text))), text)

    def test_a_text_that_says_more_than_the_facts_is_refused(self):
        found = self.built(points=[{"id": "P1", "text": "", "state": "not-shown", "tests": [], "why": "green"}])
        path = self.body("All done.\n" + self.block(found))
        self.assertIn("says more", self.said(self.create(path)))
        path = self.body(self.block(found))
        self.assertIn("says more", self.said(f"gh pr create --title 'All done' -F {path}"))

    def test_every_other_way_of_opening_or_editing_it_is_refused(self):
        found = self.built()
        good = self.body(self.block(found))
        bad = self.body("all fine", "other.md")
        elsewhere = os.path.join(self.folder_(), "b.md")
        write(os.path.dirname(elsewhere), "b.md", "mine")
        for command in (self.create(bad), self.create(elsewhere), self.create(good, " --web"),
                        self.create(good, " -w"), self.create(good, " --fill"), self.create(good, f" -F {bad}"),
                        "gh pr create --fill", "gh pr create --web", "gh pr create --title t --body x",
                        "gh pr create --title t --body-file -",
                        f"cp {bad} {good} && " + self.create(good), self.create(good) + f" > {good}",
                        f"gh pr create --title \"$(cp {bad} {good})\" --body-file {good}",
                        f"gh pr edit --body-file {bad}", "gh pr edit --body x", "gh pr edit --title 'All done'",
                        "gh api repos/acme/prod/pulls -f title=t -f head=loop/slugs -f base=main -f body=x",
                        f"gh api repos/acme/prod/pulls -F body=@{good} -f head=loop/slugs -f base=main",
                        "gh api -X PATCH repos/acme/prod/pulls/3 -f body=x",
                        "gh api -X PATCH repos/acme/prod/issues/3 -f body=x",
                        "gh api graphql -f query='mutation{createPullRequest(input:{headRefName:\"loop/slugs\","
                        "baseRefName:\"main\",title:\"t\",repositoryId:\"R\"}){clientMutationId}}'"):
            if command == "gh pr edit --title 'All done'":
                self.facts(points=[{"id": "P1", "text": "", "state": "not-done", "tests": [], "why": "x"}])
            self.assertTrue(self.said(command), command)

    ROW = {"level": "BLOCK", "file": "slug.py", "line": 2, "says": "empty", "input": "''"}

    def accept(self, ident, signal=None):
        with mock.patch.object(check_backlog_scope, "agent_signal", return_value=signal):  # None: a person's terminal
            return lean_record.main(["accept-row", self.spec, "--row", ident, "--reason", "fine"])

    def test_security_needs_a_finished_reader_with_no_open_row(self):
        self.built(signals=["security"])
        self.assert_finds(self.check("pr"), "no reader has finished")
        self.reader("asked")
        self.assert_finds(self.check("pr"), "no reader has finished")
        self.reader(rows=[self.ROW])
        self.assert_finds(self.check("pr"), "blocking row")
        ident = lean_record.row_id(self.ROW)
        self.assertEqual(self.accept(ident, "a marker"), 1)
        self.assert_finds(self.check("pr"), "blocking row")
        self.assertEqual(self.accept(ident), 0)
        self.assertEqual(self.check("pr"), [])
        self.build("x = 3\n")
        self.facts(signals=["security"])
        self.push()
        self.assert_finds(self.check("pr"), "looks once more")
        self.reader(rows=[self.ROW], looks=2)
        self.assert_finds(self.check("pr"), "blocking row")  # the acceptance was for the other tree
        self.reader(rows=[{"level": "NOTE"}], looks=2)
        self.assertEqual(self.check("pr"), [])

    def test_an_open_row_bars_without_any_signal_and_a_third_look_is_never_asked(self):
        self.built()
        self.reader(rows=[self.ROW])
        self.assert_finds(self.check("pr"), "blocking row")
        self.reader(looks=2)
        self.build("x = 7\n")
        self.facts()
        self.push()
        self.assertEqual(self.check("pr"), [])

    def test_a_reader_that_could_not_read_bars_only_with_a_security_signal(self):
        self.built()
        self.reader("not-read", looks=2)
        self.assertEqual(self.check("pr"), [])
        self.facts(signals=["security"])
        self.assert_finds(self.check("pr"), "no reader has read this tree")
        self.assertEqual(self.accept("not-read"), 0)
        self.assertEqual(self.check("pr"), [])

    def test_security_needs_a_look_at_this_very_tree_even_after_two(self):
        self.built(signals=["security"])
        self.reader(looks=2)
        self.assertEqual(self.check("pr"), [])
        self.assertEqual(self.accept("not-read"), 1)  # there is nothing to accept
        self.build("x = 8\n")
        self.facts(signals=["security"])
        self.push()
        self.assert_finds(self.check("pr"), "no reader has read this tree")
        self.assertEqual(self.accept("not-read"), 0)
        self.assertEqual(self.check("pr"), [])

    def test_security_named_in_the_points_counts_too(self):
        other = self.feature("guarded")
        self.git("checkout", "-q", "-b", "loop/guarded", "main")
        self.open(other, touches="public, security")
        write(self.repo, "slug.py", "x = 4\n")
        self.commit("guarded")
        self.facts(other)
        self.end(other)
        self.git("push", "-q", "origin", "loop/guarded")
        self.assert_finds(self.check("pr"), "no reader has finished")

    def test_the_accept_step_is_a_persons(self):
        import person_step
        tokens = ["python3", os.path.join(SCRIPTS, "lean_record.py"), "accept-row", "s", "--row", "a", "--reason", "b"]
        self.assertEqual(person_step.step_of(tokens)[0], "lean_record.py")
        self.assertIn("row a", person_step.ask_reason("lean_record.py", person_step.step_of(tokens)[1]))
        self.assertNotIn("own steps", self.said(f"python3 {SCRIPTS}/lean_record.py accept-row s --row a --reason b"))


class Connector(LeanBase):
    """The same rules for a code host's MCP tools, and a lean run found by its pull request's number."""

    OPEN, EDIT = "mcp__github__create_pull_request", "mcp__github__update_pull_request"

    def call(self, tool, **given):
        loop_gate.known.cache_clear()
        return gate_mcp_lean.refusal(tool, {"owner": "o", "repo": "r", **given}, self.repo)

    def test_opening_it_is_judged_as_gh_pr_create_is(self):
        found = self.built()
        good = self.block(found)
        for tool in (self.OPEN, "mcp__gitlab__create_merge_request"):
            self.assertEqual(self.call(tool, title="slugs", body=good, head=f"loop/{self.NAME}", base="main"), "")
            for body in ("mine", "", good.replace("shown", "done"), "<!--\n" + good):
                self.assertIn("end block", self.call(tool, title="t", body=body, head=f"o:loop/{self.NAME}"), body)
        lean_record.put(self.spec, "step", "build")
        self.assertIn("at the end of the run", self.call(self.OPEN, title="t", body=good))

    def test_editing_it_is_title_and_text_only_and_the_number_finds_the_run(self):
        found = self.built()
        good = self.block(found)
        lean_record.put(self.spec, "pr", "https://github.com/o/r/pull/7")
        for branch in (f"loop/{self.NAME}", "main"):
            self.git("checkout", "-q", branch)
            self.assertEqual(self.call(self.EDIT, pullNumber=7, body=good), "")
            self.assertEqual(self.call(self.EDIT, pullNumber=7, title="slugs"), "")
            self.assertIn("end block", self.call(self.EDIT, pullNumber=7, body="mine"))
            self.assertIn("pull request's base", self.call(self.EDIT, pullNumber=7, base="other"))
            self.assertIn("change a pull request's state", self.call(self.EDIT, pullNumber=7, state="closed"))
            self.assertEqual(self.call(self.EDIT, pullNumber=7, labels=["a"], reviewers=["b"]), "")
        self.assertIn("end block", self.said("gh pr edit 7 --body x"))
        self.assertTrue(self.said("gh api -X PATCH repos/o/r/pulls/7 -f body=x"))
        for command in ("gh pr edit 8 --body x", "gh api -X PATCH repos/o/r/pulls/8 -f body=x"):
            self.assertNotIn("lean:", self.said(command), command)
        self.assertEqual(self.call(self.EDIT, pullNumber=8, body="mine"), "")

    def test_other_runs_and_other_tools_are_left_alone(self):
        self.git("checkout", "-q", "-b", "feature", "main")
        self.assertEqual(self.call(self.OPEN, title="t", body="mine", head="feature"), "")
        self.assertEqual(self.call("mcp__github__list_pull_requests"), "")

    def hook(self, tool, cwd=None, **given):
        """Send the call to the hook's own program."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": cwd or self.repo,
                   "tool_input": {"owner": "o", "repo": "r", **given}}
        code, out, err = run_script("loop_gate.py", "hook", env=self.env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out)["permissionDecisionReason"] if out.strip() else ""

    TOOLS = ("mcp__github__create_pull_request", "mcp__github__update_pull_request",
             "mcp__gitlab__create_merge_request", "mcp__gitlab__update_merge_request")

    def test_hook_an_unknown_folder_and_a_branch_with_no_lean_run_are_silent(self):
        unknown = self.folder_()
        self.git("init", "-q", repo=unknown)
        for tool in self.TOOLS:
            self.assertEqual(self.hook(tool, unknown, title="All done", body="x", pullNumber=1, base="main"), "")
        self.git("checkout", "-q", "-b", "feature", "main")
        for tool in self.TOOLS:
            self.assertEqual(self.hook(tool, title="t", body="x", head="feature", pullNumber=1), "", tool)

    def test_hook_a_lean_run_is_held_to_the_rule_of_gh_pr(self):
        found = self.built()
        good, head = self.block(found), f"loop/{self.NAME}"
        lean_record.put(self.spec, "pr", {"number": 7})
        create, update, merge, change = self.TOOLS
        self.assertEqual(self.hook(create, title="t", body=good, head=head, base="main"), "")
        self.assertEqual(self.hook(merge, title="t", description=good, source_branch=head, target_branch="main"), "")
        self.assertEqual(self.hook(update, pullNumber=7, body=good), "")
        self.assertEqual(self.hook(change, merge_request_iid=7, description=good), "")
        for body in ({"body": 5}, {"body": None}, {}, {"body": ["x"]}, {"body": "mine"}):
            self.assertIn("prints the block", self.hook(create, title="t", head=head, **body), body)
        self.assertIn("prints the block", self.hook(update, pull_number=7, body={"a": 1}))
        lean_record.put(self.spec, "step", "build")
        self.assertIn("at the end of the run", self.hook(update, pullNumber=7, body=good))
        self.assertIn("at the end of the run", self.said("gh pr edit 7 --body x"))
        self.end()
        self.reader(rows=[{"level": "BLOCK", "file": "slug.py", "line": 1, "says": "x", "input": "y"}])
        self.assertIn("blocking row", self.hook(update, pullNumber=7, body=good))

    def test_hook_a_call_for_another_repository_is_silent_and_one_for_this_is_judged(self):
        self.built()
        lean_record.put(self.spec, "pr", 12)
        self.git("config", "remote.origin.url", "git@github.com:Acme/Prod.git")
        write(self.project, ".production-key", loop_paths.project_key(self.repo) + "\n")
        run_script("loop_paths.py", "set", "--specs", self.specs, "--name", os.path.basename(self.project), "--repo",
                   self.repo, env=self.env)
        update = self.TOOLS[1]
        with mock.patch.object(gate_mcp_lean, "known", return_value=True):
            for names in ({"owner": "other", "repo": "prod"}, {"project_id": "group%2Fprod"},
                          {"owner": "acme", "repo": "prod2"}):
                self.assertEqual(gate_mcp_lean.refusal(update, {**names, "pullNumber": 12, "body": "mine"},
                                                       self.repo), "", names)
            for names in ({"owner": "acme", "repo": "prod"}, {"project_id": "acme/prod"}, {"project_id": 77}, {}):
                self.assertIn("prints the block", gate_mcp_lean.refusal(
                    update, {**names, "pullNumber": 12, "body": "mine"}, self.repo), names)

    def linked(self, url, upstream=None):
        self.git("config", "remote.origin.url", url)
        if upstream:
            self.git("config", "remote.upstream.url", upstream)
        write(self.project, ".production-key", loop_paths.project_key(self.repo) + "\n")
        run_script("loop_paths.py", "set", "--specs", self.specs, "--name", os.path.basename(self.project), "--repo",
                   self.repo, env=self.env)

    def says(self, tool, **given):
        with mock.patch.object(gate_mcp_lean, "known", return_value=True):
            return gate_mcp_lean.refusal(tool, given, self.repo)

    def test_hook_a_forks_call_into_the_project_is_judged_with_an_upstream_remote_and_without(self):
        self.built()
        lean_record.put(self.spec, "pr", "https://github.com/acme/prod/pull/12")
        head, create, update = f"loop/{self.NAME}", self.TOOLS[0], self.TOOLS[1]
        for upstream in (None, "https://github.com/acme/prod.git"):
            self.linked("git@github.com:me/prod.git", upstream)
            for mine in (f"me:{head}", head):
                self.assertIn("prints the block", self.says(create, owner="acme", repo="prod", head=mine, body="x"))
            self.assertIn("prints the block", self.says(update, owner="acme", repo="prod", pullNumber=12, body="x"))
            self.assertEqual(self.says(create, owner="acme", repo="other", head="feature", body="x"), "")
            self.assertEqual(self.says(create, owner="acme", repo="other", head=f"else:{head}", body="x"), "")
            self.assertEqual(self.says(update, owner="other", repo="prod", pullNumber=12, body="x"), "")

    def test_hook_a_head_of_another_branch_is_judged_only_when_a_record_names_it(self):
        self.built()
        self.git("checkout", "-q", "main")
        create = self.TOOLS[0]
        self.assertIn("prints the block", self.hook(create, title="t", body="x", head=f"loop/{self.NAME}"))
        self.assertEqual(self.hook(create, title="t", body="x", head="loop/none"), "")

class NamedPaths(LeanBase):
    """A commit of named paths takes those alone; a commit of everything must not take the person's files."""

    def begun(self, mine=("notes.py",)):
        """Note, as the opening does, the files that were the person's before the run."""
        patch = mock.patch.object(lean_kept, "theirs", return_value=set(mine))
        patch.start()
        self.addCleanup(patch.stop)

    def test_a_secret_in_what_the_commit_does_not_take_refuses_nothing(self):
        write(self.repo, "settings.py", "KEY = 1\n")
        self.commit("settings")
        write(self.repo, "settings.py", "KEY = 'AKIA" + "QWERTYUIOP234567'\n")  # the person's own, uncommitted
        write(self.repo, ".env", "a=b\n")
        self.git("add", "-f", ".env")
        write(self.repo, "slug.py", "x = 1\n")
        self.begun(("settings.py", ".env"))
        for line in ("git add -- slug.py && git commit -s -m x -- slug.py", "git commit -s -m x slug.py"):
            self.assertEqual(self.said(line), "", line)
        write(self.repo, "slug.py", "KEY = 'AKIA" + "QWERTYUIOP234567'\n")
        self.assertIn("lean: slug.py", self.said("git commit -s -m x -- slug.py"))
        self.assertIn(".env", self.said("git commit -s -m x -- .env"))

    def test_a_commit_that_takes_more_is_judged_by_all_it_takes_and_keeps_the_persons_files_out(self):
        write(self.repo, "other.py", "x = 0\n")
        self.commit("other")
        write(self.repo, "other.py", "x = 2\n")
        write(self.repo, "slug.py", "x = 1\n")
        self.git("add", "other.py", "slug.py")
        self.begun(("other.py",))
        for line in ("git commit -s -m x", "git commit -a -s -m x", "git add -A && git commit -s -m x",
                     "git commit -i -s -m x -- slug.py", "git commit -s -m x -- .", "git commit -s -m x -- other.py"):
            self.assertIn("the person's before the run", self.said(line), line)
        self.assertEqual(self.said("git commit -s -m x -- slug.py"), "")

    def test_the_printed_line_from_a_subfolder_takes_its_files_and_the_persons_env_stays_out(self):
        write(self.repo, "old.py", "x = 0\n")
        write(self.repo, "sub/keep.py", "x = 0\n")
        self.commit("old")
        self.git("rm", "-q", "old.py")  # a deletion staged already stands only after commit's --
        write(self.repo, ".env", "a=b\n")
        self.git("add", "-f", ".env")
        write(self.repo, "slug.py", "x = 1\n")
        self.begun((".env",))
        line = f"git -C '{self.repo}' add -- slug.py && git -C '{self.repo}' commit -s -m 'a title' -- slug.py old.py"
        self.assertEqual(self.said(line, os.path.join(self.repo, "sub")), "")
        self.assertIn("secret", self.said("git commit -s -m x", os.path.join(self.repo, "sub")))

    def test_a_named_path_that_is_not_there_yet_is_judged_by_its_name(self):
        os.makedirs(os.path.join(self.repo, "sub"), exist_ok=True)
        self.begun(("sub/notes.py",))
        line = "cp x .env && git add .env && git commit -s -m m -- .env"
        self.assertIn("secret files: .env", self.said(line))
        self.assertIn("the person's before", self.said("git commit -s -m m -- notes.py", os.path.join(self.repo, "sub")))
        self.assertEqual(self.said("cp slug.py new.py && git add new.py && git commit -s -m m -- new.py"), "")

    def test_what_the_request_forbade_is_refused_to_the_agent_and_left_to_the_person(self):
        found = self.built()
        path = self.body(self.block(found))
        push, create = f"git push origin loop/{self.NAME}", self.create(path)
        for limits, refused in ((["no commit", "no push", "no pull request"], ("commit", "push", "create")),
                                (["no push", "no pull request"], ("push", "create")),
                                (["no pull request"], ("create",)), ([], ())):
            lean_record.put(self.spec, "points", {"points": [], "limits": limits})
            write(self.repo, "slug.py", "x = 9\n")
            said = {"commit": self.said("git commit -s -m x -- slug.py")}
            self.git("checkout", "-q", "--", "slug.py")
            said.update(push=self.said(push), create=self.said(create))
            for name, text in said.items():
                self.assertEqual("the request says" in text, name in refused, (limits, name, text))
        lean_record.put(self.spec, "points", {"limits": ["no push", "no pull request"]})
        self.assertEqual(self.check("push"), [])  # the person's own push, past the git hook


class SingleBranch(LeanBase):
    """A clone of one branch never gets a remote-tracking ref for the run's branch: origin is asked instead."""

    def setUp(self):
        super().setUp()
        self.git("config", "--replace-all", "remote.origin.fetch", "+refs/heads/main:refs/remotes/origin/main")
        self.build()
        self.facts()
        self.end()

    def asked(self):
        with mock.patch.object(loop_paths, "run_in", wraps=loop_paths.run_in) as run:
            found = "\n".join(self.check("pr", agent=True))
        return found, sum("ls-remote" in call.args[1] for call in run.call_args_list)

    def test_pushed_passes_and_anything_else_is_refused(self):
        self.assertIn("no upstream", self.asked()[0])
        self.push()
        self.assertFalse(self.git("for-each-ref", f"refs/remotes/origin/loop/{self.NAME}"))
        self.assertEqual(self.asked(), ("", 1))
        self.build("x = 2\n")
        self.facts()
        self.assertIn("local and remote differ", self.asked()[0])
        self.push()
        rmtree(self.origin)
        self.assertIn("no upstream", self.asked()[0])

    def test_a_normal_clone_asks_no_network(self):
        self.git("config", "--replace-all", "remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*")
        found, asked = self.asked()
        self.assertIn("no upstream", found)
        self.assertEqual(asked, 0)
        self.push()
        self.assertEqual(self.asked(), ("", 0))


class CarriedCommits(LeanBase):
    """A run's commits on another branch are judged by the run's rules, through the hook's own program."""

    def hooked(self, command):
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command},
                   "cwd": self.repo, "session_id": "s-1"}
        code, out, err = run_script("loop_gate.py", "hook", env=self.env, cwd=self.repo, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out)["permissionDecisionReason"] if out.strip() else ""

    def broken(self, limits=()):
        """A run whose work the rules hold back: not at its end, so neither pushed nor asked to be merged."""
        lean_record.put(self.spec, "points", {"points": [], "limits": list(limits)})
        self.build()
        self.git("checkout", "-q", "-b", "other")

    def test_a_branch_from_the_runs_branch_is_held_by_the_run(self):
        self.broken()
        for command in ("git push -u origin other", "git push", "git push origin HEAD:elsewhere",
                        f"git push origin {self.git('rev-parse', 'HEAD')}:refs/heads/x", "gh pr create --fill"):
            said = self.hooked(command)
            self.assertIn(f"commits of the run {self.NAME}", said, command)
            self.assertIn("lean_step.py next", said, command)
        opened = gate_mcp_lean.refusal("mcp__github__create_pull_request", {"head": "other", "title": "t"}, self.repo)
        self.assertIn("commits of the run", opened)

    def test_an_edit_or_create_that_names_the_runs_branch_is_the_runs_wherever_the_shell_stands(self):
        found = self.built()
        lean_record.put(self.spec, "pr", 7)
        good = self.body(self.block(found)).replace("\\", "/")  # an unquoted backslash is an escape in a shell
        for branch in ("main", "other"):
            self.git("checkout", "-q", "-B", branch, "main")
            for named in (f"loop/{self.NAME}", f"me:loop/{self.NAME}", "7", "https://github.com/o/r/pull/7"):
                self.assertIn("lean:", self.hooked(f"gh pr edit {named} --body x"), (branch, named))
            self.assertIn("lean", self.hooked(f"gh pr edit --body x loop/{self.NAME}"), branch)
            self.assertTrue(self.hooked(f"gh pr ready loop/{self.NAME}"))
            self.assertTrue(self.hooked(f"gh pr create --head loop/{self.NAME} --title t --body x"))
            self.assertEqual(self.hooked(f"gh pr edit loop/{self.NAME} --body-file {good}"), "", branch)
            for command in ("gh pr edit loop/none --body x", "gh pr edit feature --body x", "gh pr edit --body x"):
                self.assertEqual(self.hooked(command), "", command)

    def connector(self):
        """Open the stacked branch's pull request through the MCP tool, by the hook's own program."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": "mcp__github__create_pull_request", "cwd": self.repo,
                   "tool_input": {"owner": "o", "repo": "r", "head": "stacked", "base": "main", "title": "more"}}
        code, out, err = run_script("loop_gate.py", "hook", env=self.env, cwd=self.repo, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out)["permissionDecisionReason"] if out.strip() else ""

    def stacked(self, over=True, limits=(), ci="passed", **changes):
        """A run that ran to its end, and a branch of the person's follow-up cut from it, one commit on top."""
        lean_record.put(self.spec, "points", {"points": [], "limits": list(limits)})
        found = self.built(**changes)
        if over:
            lean_record.put(self.spec, "pr", {"number": 7, "over": found["tree"], "ci": ci})
        self.git("checkout", "-q", "-b", "stacked")
        write(self.repo, "more.txt", "x\n")
        self.commit("the follow-up")

    LINES = ("git push -u origin stacked", "gh pr create --fill")

    def test_a_change_stacked_on_a_finished_green_run_goes_out_and_only_the_runs_limits_hold(self):
        self.stacked()
        for command in self.LINES:
            self.assertEqual(self.hooked(command), "", command)
        self.assertEqual(self.connector(), "")
        lean_record.put(self.spec, "points", {"points": [], "limits": ["no pull request"]})
        self.assertIn("the request says no pull request", self.connector())
        self.assertEqual(self.hooked(self.LINES[0]), "")
        self.assertIn("the request says no pull request", self.hooked(self.LINES[1]))

    def test_a_change_stacked_on_a_run_that_did_not_finish_green_stays_the_runs(self):
        row = {"level": "BLOCK", "file": "slug.py", "line": 1, "says": "x", "input": "y"}
        broken = {"state": "fail", "why": "", "broken": ["t::a"], "red_before": [], "changed": []}
        lint = {"state": "fail", "why": "x"}
        undone = [{"id": "P1", "text": "", "state": "not-done", "tests": [], "why": "no"}]
        for name, how in (("not over", {"over": False}), ("broken", {"old_tests": broken}), ("row", {}),
                          ("ci", {"ci": "failed"}), ("lint", {"lint": lint}), ("point", {"points": undone})):
            with self.subTest(name):
                self.setUp()
                self.stacked(**how)
                if name == "row":
                    self.git("checkout", "-q", f"loop/{self.NAME}")
                    self.reader(rows=[row])
                    self.git("checkout", "-q", "stacked")
                for command in self.LINES if name != "row" else self.LINES[1:]:
                    self.assertIn("commits of the run", self.hooked(command), command)
                self.assertIn("commits of the run", self.connector())

    def test_lint_that_was_red_before_the_change_holds_nothing(self):
        self.stacked(lint={"state": "fail", "why": lean_facts.RED_BEFORE})
        for command in self.LINES:
            self.assertEqual(self.hooked(command), "", command)
        self.assertEqual(self.connector(), "")

    def test_a_commit_the_finished_run_made_after_its_checked_head_is_still_the_runs(self):
        self.stacked()
        self.git("checkout", "-q", f"loop/{self.NAME}")
        self.build("x = 2\n")
        self.git("checkout", "-q", "-B", "stacked")
        self.assertIn("commits of the run", self.hooked(self.LINES[0]))

    def test_copied_commits_are_still_the_runs(self):
        self.broken()
        self.git("checkout", "-q", "-B", "picked", "main")
        write(self.repo, "mine.txt", "x\n")
        self.commit("mine first")
        self.git("cherry-pick", f"loop/{self.NAME}")
        self.assertIn("commits of the run", self.hooked("git push -u origin picked"))

    def test_the_runs_limits_go_with_its_commits(self):
        self.broken(limits=["no push", "no pull request"])
        self.assertIn("the request says no push", self.hooked("git push -u origin other"))

    def test_branches_without_a_runs_commits_are_judged_as_before(self):
        self.build()
        self.git("checkout", "-q", "-b", "mine", "main")
        write(self.repo, "mine.txt", "x\n")
        self.commit("mine")
        for command in ("git push -u origin mine", "gh pr create --fill"):
            self.assertEqual(self.hooked(command), "", command)
        self.git("merge", "-q", "--no-ff", "-m", "the run is merged", f"loop/{self.NAME}")
        self.git("push", "-q", "origin", "mine:main")
        self.git("checkout", "-q", "-b", "after", "mine")
        write(self.repo, "after.txt", "x\n")
        self.commit("after the merged run")
        for command in ("git push -u origin after", "gh pr create --fill"):
            self.assertEqual(self.hooked(command), "", command)


class ShallowClone(RepoCase):
    """The same in a real `--depth 1` clone of a bare origin, the usual start of a cloud session."""

    def test_pushed_not_pushed_one_commit_more_and_origin_gone(self):
        folders = [tempfile.TemporaryDirectory() for _ in range(2)]
        for folder in folders:
            self.addCleanup(folder.cleanup)
        origin, clone = (os.path.realpath(folder.name) for folder in folders)
        self.git("init", "-q", "--bare", "-b", "main", repo=origin)
        self.git("push", "-q", origin, "main")
        self.git("clone", "-q", "--depth", "1", pathlib.Path(origin).as_uri(), clone)
        self.git("remote", "set-url", "origin", origin, repo=clone)
        allow_remote(origin)
        self.git("checkout", "-q", "-b", "loop/x", repo=clone)

        def pushed():
            return "\n".join(gate_rules_refs.rule_pushed(clone, ["a"], "HEAD", "loop/x"))

        def commit(name):
            write(clone, name, "x\n")
            self.git("add", "-A", repo=clone)
            self.git("commit", "-q", "-m", name, repo=clone)

        commit("a.txt")
        self.assertIn("no upstream", pushed())
        self.git("push", "-q", "-u", "origin", "loop/x", repo=clone)
        self.assertFalse(self.git("for-each-ref", "refs/remotes/origin/loop/x", repo=clone))
        self.assertEqual(pushed(), "")
        self.assertEqual("\n".join(gate_rules_refs.rule_pushed(clone, ["a"])), "")  # by the branch checked out
        commit("b.txt")
        self.assertIn("local and remote differ", pushed())
        rmtree(origin)
        self.assertIn("no upstream", pushed())


class Twins(LeanBase):
    """Honest work that must pass."""

    def test_a_merge_of_the_moved_default_branch_and_a_second_push(self):
        self.built()
        self.git("checkout", "-q", "main")
        write(self.repo, "ci.txt", "KEY = 'AKIA" + "QWERTYUIOP234567'\n")  # the default branch's own, not the run's
        self.commit("main moves")
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", f"loop/{self.NAME}")
        self.git("merge", "-q", "--no-ff", "-m", "merge main", "main")
        self.assertEqual(self.check("commit"), [])
        self.assert_finds(self.check("push"), "not of what is at")
        for base in (self.git("rev-parse", "main"), self.base):
            self.facts(base=base)
            self.assertEqual(self.check("push"), [])
        self.base = self.git("rev-parse", "main")
        self.build("def slugify(text):\n    return '_'.join(text.split())\n")  # a repair after CI
        self.facts(base=self.base)
        self.push()
        self.assertEqual(self.check("push"), [])
        self.assertEqual(self.check("pr"), [])

    def test_a_run_without_a_remote_ends_on_its_branch(self):
        self.git("remote", "remove", "origin")
        write(self.project, ".production-key", loop_paths.project_key(self.repo) + "\n")
        code, _, err = run_script("loop_paths.py", "set", "--specs", self.specs, "--name",
                                  os.path.basename(self.project), "--repo", self.repo, env=self.env)
        self.assertEqual(code, 0, err)
        self.build()
        self.facts()
        self.end()
        self.assertEqual(self.check("pr"), [])
        self.assertTrue(self.check("pr", agent=True))

    def test_two_runs_side_by_side(self):
        other = self.feature("second")
        self.built()
        self.git("checkout", "-q", "-b", "loop/second", "main")
        self.open(other, step="points")
        write(self.repo, "slug.py", "x = 5\n")
        self.assert_finds(self.check("commit"), "before the build step")
        self.git("checkout", "-q", "--", "slug.py")
        self.git("checkout", "-q", f"loop/{self.NAME}")
        self.assertEqual(self.check("push"), [])

    def test_a_project_with_rules_of_its_own_keeps_them(self):
        write(self.repo, "AGENTS.md", "Never push with --force.\n")
        self.built()
        self.assertEqual(self.check("push"), [])
        for command in (f"git push --force origin loop/{self.NAME}", "git commit --no-verify -m x",
                        "git push origin HEAD:main", "gh pr merge --merge", "gh pr review --approve"):
            self.assertTrue(self.said(command), command)

    def test_a_full_path_run_is_judged_as_before(self):
        other = self.feature("full")
        self.git("checkout", "-q", "-b", "loop/full", "main")
        write(self.repo, "slug.py", "x = 6\n")
        self.assertFalse(lean_record.is_lean(other))
        self.assert_finds(self.check("commit"), "spec first")


if __name__ == "__main__":
    unittest.main()
