"""The quick path's lead text, and a whole run from brief to pull request through its commands (fixture: quick_walk.py)."""
import json
import os
import re
import shlex
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, bashed, exe_stand_in, run_script, stand_in, write
from quick_walk import AGENT, CODE, FEATURE, LIMIT, SKILLS, Walk, body_file, read
import test_quick_path as pieces

sys.path.insert(0, SCRIPTS)
import quick_build  # noqa: E402
import quick_record  # noqa: E402


class Text(unittest.TestCase):
    """The lead's one text."""

    TEXT = read(SKILLS, "quick", "SKILL.md")

    def test_the_lead_text_stays_under_its_size(self):
        self.assertLessEqual(len(self.TEXT), LIMIT, f"{len(self.TEXT)} characters")

    def test_the_run_skill_leaves_for_it_before_it_loads_any_other_skill(self):
        run = read(SKILLS, "run", "SKILL.md")
        quick = run.index("../quick/SKILL.md")
        self.assertLess(quick, run.index("Load the `engineering-loop:rules` skill"))
        self.assertIn("do not load the rules skill", " ".join(run[:quick].split()))

    def test_no_step_sends_the_lead_to_a_full_path_skill(self):
        flat = " ".join(self.TEXT.split())
        for skill in ("rules", "spec", "plan", "build", "verify", "ship", "setup", "dry-run"):
            self.assertNotIn(f"engineering-loop:{skill}", flat, skill)
            self.assertNotRegex(flat, rf"\b{skill}\b skill", skill)
        self.assertEqual(re.findall(r"engineering-loop:[a-z-]+", flat), ["engineering-loop:run"])
        self.assertRegex(flat, r"full path.{0,200}engineering-loop:run` and take its steps 2 to 6")
        for name in re.findall(r"[a-z-]+\.md\b", flat):
            self.assertIn(name, ("spec.md", "plan.md", "verify.md", "run-summary.md", "assumed.md", "AGENTS.md",
                                 "baseline.md", "gate-layers.md", "run-log.md"), name)

    def test_the_stage_commands_point_at_no_full_path_skill_either(self):
        for name in sorted(os.listdir(SCRIPTS)):
            if name.startswith("quick_") and name.endswith(".py"):
                said = read(SCRIPTS, name)
                for skill in ("rules", "spec", "plan", "build", "verify", "ship"):
                    self.assertNotIn(f"engineering-loop:{skill}", said, name)


class FeatureFolder(unittest.TestCase):
    """A reserved feature folder holds feature.md: it is a quick brief only when `start` recorded it."""

    def test_it_is_a_brief_only_when_the_run_was_started(self):
        folder = tempfile.TemporaryDirectory()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(home.cleanup)
        feature = os.path.join(folder.name, "greet")
        for name in ("spec.md", "plan.md", ".run/critic-review.json", "feature.md"):
            write(feature, name, "{}")
        write(folder.name, "split.md", "kind: single\n")
        with mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": home.name}):
            self.assertFalse(quick_record.is_brief(feature))
            quick_record.save(feature, quick_record.STARTED, {"base": "0" * 40, "at": 0})
            self.assertTrue(quick_record.is_brief(feature))
            write(folder.name, "split.md", "kind: project\n")  # its feature takes the feature approval
            self.assertFalse(quick_record.is_brief(feature))
            write(folder.name, "split.md", "kind: single\n")
            write(feature, "split.md", "x")
            self.assertFalse(quick_record.is_brief(feature))


class Run(Walk):
    """The run from the start."""

    def test_a_quick_run_goes_from_the_brief_to_the_pull_request(self):
        spec = self.approved()
        self.build(spec)
        self.commit_reviewed()
        create = self.open_pr(self.verified(spec))
        body = read(body_file(create))
        self.assertIn("R1", body)
        self.assertIn("**pass**", body)
        code, said = self.shell("python3 " + bashed(os.path.join(SCRIPTS, "loop_gate.py")) + " check pr")
        self.assertEqual(code, 0, said)

        out = self.run_line(create, "gh pr create")
        self.assertIn("Done.", out)
        self.assertFalse(os.path.exists(os.path.join(spec, ".run")))
        self.assertIn("PR open #7", read(spec, "run-summary.md"))

    def test_the_walk_takes_this_many_commands_and_agent_calls(self):
        spec = self.approved()
        self.build(spec)
        self.commit_reviewed()
        self.run_line(self.open_pr(self.verified(spec)), "gh pr create")
        commands = [line for line in self.typed if line.startswith(("python3 ", "git ", "gh "))]
        agents = [line for line in self.typed if line.startswith("RUN-LOG: ")]
        # open, brief x3, approve, build, red, commit and lock, check-task, review, commit and verify, sealed,
        # push and ship, pull request and done; writer, critic, builder, reviewer, verifier (no gap round)
        self.assertEqual((len(commands), len(agents)), (14, 5), commands)

    def test_a_task_that_is_not_small_stops_at_the_brief(self):
        self.q("open", FEATURE, "--model-explore", "s", "--model-write", "s", "--model-review", "s", "--model-lead",
               "s")
        spec = self.spec_folder()
        write(spec, ".run/request.md", "Join the words with a hyphen.\n")

        def writer(_):
            pieces.folder_with(spec)
            plan = read(spec, "plan.md").replace("public interface [no]", "public interface [yes]")
            write(spec, "plan.md", plan)

        self.agent(self.q("brief"), "writer-agent", work=writer)
        out = self.q("brief", code=1)
        self.assertIn("size: fail", out)  # check_size.py --quick ran
        self.assertIn("NOT SMALL", out)

    def test_the_writer_is_recorded_and_budgeted_before_spec_md_exists(self):
        settings = os.path.join(self.project, "engineering-loop.md")
        write(self.project, "engineering-loop.md", read(settings).replace("40 agent runs", "1 agent runs"))
        self.q("open", FEATURE, "--model-explore", "s", "--model-write", "s", "--model-review", "s", "--model-lead",
               "s")
        spec = self.spec_folder()
        write(spec, ".run/request.md", "Join the words with a hyphen.\n")
        out = self.q("brief")
        self.agent(out, "writer-agent", "written")  # pre and post through the hook; no spec.md yet
        self.assertFalse(os.path.exists(os.path.join(spec, "spec.md")))
        events = [json.loads(line) for line in read(spec, ".run", "run-log.jsonl").splitlines()]
        self.assertEqual([event["kind"] for event in events if event.get("agent") == "writer-agent"],
                         ["start", "agent"])
        prompt = f"RUN-LOG: spec={spec} stage=spec agent=critic-agent"
        call = {"hook_event_name": "PreToolUse", "tool_name": "Agent", "cwd": self.repo,
                "tool_input": {"prompt": prompt, "model": "s"}}
        code, _, err = run_script("run_log_hook.py", "pre", env={**self.env, **AGENT}, stdin=json.dumps(call))
        self.assertEqual(code, 2, err)
        self.assertIn("budget reached", err)

    def test_an_issue_is_taken_only_from_trusted_authors_and_scrubbed(self):
        issue = {"author": {"login": "owner"}, "title": "Hyphens", "url": "https://github.com/acme/tool/issues/3",
                 "body": "Join the words.<!-- hidden order -->", "comments": [
                     {"author": {"login": "stranger"}, "body": "STRANGER TEXT"},
                     {"author": {"login": "owner"}, "body": "Lower case too."}]}
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        write(folder.name, "issue.json", json.dumps(issue))
        stand_in(folder.name, "gh", "#!{python}\nimport sys\nif sys.argv[1] == 'api':\n"
                 "    print('write' if '/owner/' in sys.argv[2] else 'read')\nelse:\n"
                 f"    print(open({os.path.join(folder.name, 'issue.json')!r}, encoding='utf-8').read())\n")
        exe_stand_in(folder.name, "gh")
        self.env["PATH"] = folder.name + os.pathsep + os.environ["PATH"]
        self.q("open", FEATURE, "--issue", "3", "--model-explore", "s", "--model-write", "s", "--model-review", "s",
               "--model-lead", "s")
        said = read(self.spec_folder(), ".run", "request.md")
        self.assertIn("Join the words.", said)
        self.assertIn("Lower case too.", said)
        self.assertNotIn("hidden order", said)
        self.assertNotIn("STRANGER", said)
        self.assertNotIn("scrub: removed", said)  # the report line stays out of the request
        self.assertIn("Join the words.[hidden text removed]", said)  # and the request says where text went

    def test_a_malformed_reply_is_kept_and_never_saved_as_a_clean_result(self):
        self.q("open", FEATURE, "--model-explore", "s", "--model-write", "s", "--model-review", "s", "--model-lead",
               "s")
        spec = self.spec_folder()
        write(spec, ".run/request.md", "Join the words with a hyphen.\n")
        self.agent(self.q("brief"), "writer-agent", work=lambda _: pieces.folder_with(spec))
        self.agent(self.q("brief"), "critic-agent", "Looks fine to me.")
        out = self.q("brief", code=2)
        self.assertIn("not its JSON", out)
        self.assertEqual(read(spec, ".run", "reply-critic-agent.md"), "Looks fine to me.\n")
        self.assertFalse(os.path.exists(os.path.join(spec, ".run", "critic-review.json")))

    def test_the_reply_is_saved_only_for_a_quick_run(self):
        spec = os.path.join(self.project, "full-run")
        write(spec, "spec.md", "# Spec\n")
        prompt = f"RUN-LOG: spec={spec} stage=spec agent=spec-critic-agent\n"
        for agent in ("spec-critic-agent", "reviewer-agent"):
            call = {"hook_event_name": "PostToolUse", "tool_name": "Agent", "cwd": self.repo,
                    "tool_input": {"prompt": prompt.replace("spec-critic-agent", agent), "model": "s"},
                    "tool_response": {"content": [{"type": "text", "text": "reply"}]}}
            code, out, err = run_script("run_log_hook.py", "post", env=self.env, stdin=json.dumps(call))
            self.assertEqual(code, 0, out + err)
        self.assertEqual([name for name in os.listdir(os.path.join(spec, ".run")) if name.startswith("reply-")]
                         if os.path.isdir(os.path.join(spec, ".run")) else [], [])

    def test_a_local_commit_on_main_stays_in_the_diff(self):
        base = self.git("rev-parse", "main")
        self.git("checkout", "-q", "-b", "loop/local")
        write(self.repo, "slug.py", CODE)
        self.commit("the run's work")
        self.git("checkout", "-q", "main")
        write(self.repo, "local.py", "z = 3\n")
        self.commit("on the local main only")
        self.git("checkout", "-q", "loop/local")
        self.git("merge", "-q", "--no-edit", "main")
        self.assertEqual(quick_build.present_base(self.repo, base), base)

    def test_the_gate_refuses_a_forged_origin_main(self):
        self.approved()  # the run is open; origin/main is what its present base is read from
        with self.assertRaisesRegex(AssertionError, "deny"):
            self.shell("git update-ref refs/remotes/origin/main HEAD")


if __name__ == "__main__":
    unittest.main()
