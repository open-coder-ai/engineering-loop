"""The gate on a lean run: the attacks it refuses and the honest work it lets through."""
import inspect
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, allow_remote, fake_gh, run_script, write
from test_gate_source_checkout import make_source

sys.path.insert(0, SCRIPTS)
import check_backlog_scope  # noqa: E402
import gate_mcp_lean  # noqa: E402
import gate_rules  # noqa: E402
import gate_trust  # noqa: E402
import lean_record  # noqa: E402
import loop_gate  # noqa: E402
import loop_gate_push  # noqa: E402
import loop_paths  # noqa: E402
from gate_base import CannotCheck  # noqa: E402

END = "<!-- lean:end -->"
POINTS = "Request:\nslugs\nP1: make slugs\nFiles: slug.py\nTouches: {touches}\nAssumed: none\n"


def blocking(facts, tries_left=True):
    """Stand in for lean_facts.blocking, with the contract's signature."""
    left = [f"{p['id']} is not done" for p in facts["points"] if p["state"] == "not-done"] if tries_left else []
    return facts["old_tests"]["broken"] + facts["secrets"] + facts["guard"] + left


def block(facts, choice, reader):
    """Stand in for lean_end.block: the end block between two marker lines, with the tree id."""
    states = "\n".join(f"- {p['id']}: {p['state']}" for p in facts["points"])
    return f"<!-- lean:begin {facts['tree']} -->\n{states}\n{END}"


def refused(text, facts):
    """Stand in for lean_end.refused."""
    left = any(p["state"] != "shown" for p in facts["points"])
    return ["it says all is done"] if left and "all done" in text.lower() else []


class LeanBase(RepoCase):
    """A known repo with an origin, a layout-2 specs repo and a lean run that has reached the build step."""

    NAME = "slugs"

    def setUp(self):
        super().setUp()
        for module, parts in (("lean_facts", {"blocking": blocking}), ("lean_end", {"block": block, "refused": refused})):
            stand = types.ModuleType(module)
            vars(stand).update(parts)
            patch = mock.patch.dict(sys.modules, {module: stand})
            patch.start()
            self.addCleanup(patch.stop)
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
        for command in ("python3 -c \"import lean_kept\"", "python3 -c \"import lean_commands\"",
                        f"python3 -c \"exec(open('{SCRIPTS}/lean_setup.py').read())\"",
                        f"python3 -c \"exec(open('{SCRIPTS}/lean_check.py').read())\"",
                        f"python3 -c \"import sys; sys.path.insert(0, '{SCRIPTS}'); import lean_tests\""):
            self.assertIn("own steps", self.said(command), command)
        self.assertNotIn("own steps", self.said("python3 -c 'import lean_check; lean_check.main()'"))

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
        self.facts(guard=["a rule of the project at level error"])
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
        path = self.body("Slugs.\n\n" + block(found, None, None) + "\n")
        self.assertEqual(self.check("pr"), [])
        self.assertEqual(self.said(self.create(path, " --base main --draft")), "")
        self.assertEqual(self.said(f"cd {self.repo} && " + self.create(path)), "")

    def test_an_edited_moved_doubled_or_hidden_block_is_refused(self):
        found = self.built()
        good = block(found, None, None)
        old = block({**found, "tree": "1" * 40}, None, None)
        bodies = [good.replace("shown", "done"), "  " + good, "> " + good, good + "\n" + good, old + "\n" + good,
                  good + "\n" + END, "<!--\n" + good + "\n-->", "<!-- x\n" + good, "<details>\n" + good,
                  "```\n" + good + "\n```", "no block at all", block({**found, "tree": "2" * 40}, None, None)]
        for text in bodies:
            self.assertIn("end block", self.said(self.create(self.body(text))), text)

    def test_a_text_that_says_more_than_the_facts_is_refused(self):
        found = self.built(points=[{"id": "P1", "text": "", "state": "not-shown", "tests": [], "why": "green"}])
        path = self.body("All done.\n" + block(found, None, None))
        self.assertIn("says more", self.said(self.create(path)))
        path = self.body(block(found, None, None))
        self.assertIn("says more", self.said(f"gh pr create --title 'All done' -F {path}"))

    def test_every_other_way_of_opening_or_editing_it_is_refused(self):
        found = self.built()
        good = self.body(block(found, None, None))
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
        good = block(found, None, None)
        for tool in (self.OPEN, "mcp__gitlab__create_merge_request"):
            self.assertEqual(self.call(tool, title="slugs", body=good, head=f"loop/{self.NAME}", base="main"), "")
            for body in ("mine", "", good.replace("shown", "done"), "<!--\n" + good):
                self.assertIn("end block", self.call(tool, title="t", body=body, head=f"o:loop/{self.NAME}"), body)
        lean_record.put(self.spec, "step", "build")
        self.assertIn("at the end of the run", self.call(self.OPEN, title="t", body=good))

    def test_editing_it_is_title_and_text_only_and_the_number_finds_the_run(self):
        found = self.built()
        good = block(found, None, None)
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
        """Send the call to the hook's own program, with this file's stand-ins for the parts others write."""
        parts = "".join(inspect.getsource(part) for part in (blocking, block, refused))
        wrapper = (f"import runpy, sys, types\nEND = {END!r}\n{parts}\n"
                   "for name, held in (('lean_facts', (blocking,)), ('lean_end', (block, refused))):\n"
                   "    sys.modules[name] = types.ModuleType(name)\n"
                   "    vars(sys.modules[name]).update({part.__name__: part for part in held})\n"
                   f"sys.path.insert(0, {SCRIPTS!r})\nsys.argv = ['loop_gate.py', 'hook']\n"
                   f"runpy.run_path({os.path.join(SCRIPTS, 'loop_gate.py')!r}, run_name='__main__')\n")
        write(self.home, "wrapper.py", wrapper)
        payload = {"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": cwd or self.repo,
                   "tool_input": {"owner": "o", "repo": "r", **given}}
        done = subprocess.run([sys.executable, os.path.join(self.home, "wrapper.py")], input=json.dumps(payload),
                              capture_output=True, text=True, encoding="utf-8", env={**os.environ, **self.env},
                              check=False, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)["permissionDecisionReason"] if done.stdout.strip() else ""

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
        good, head = block(found, None, None), f"loop/{self.NAME}"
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
