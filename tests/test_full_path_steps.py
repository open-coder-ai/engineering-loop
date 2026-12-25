"""Steps an honest full-path run takes, each typed as the texts print it, beside what the same command still refuses."""
import json
import os
import tempfile

from helpers import RepoCase, run_script, write

SETTINGS = "- Budget per run: [none] agent runs · [none] tokens\n- Unit tests: `{tests}`\n"
EVIDENCE = ".run/handoff/branch/findings-evidence.md"  # as verify's step 5a writes it on the RUN-LOG line
KEEP = "non-blocking: top.py:4 evidence 1: keep: R1 asks for this option\nfindings: 0 blocking, 1 non-blocking\n"


class Step(RepoCase):
    """A production repo and a spec folder of its specs repo; every command runs from the production repo."""

    def setUp(self):
        super().setUp()
        _, self.project = self.specs_repo()
        self.spec = os.path.join(self.project, "001-top")
        write(self.spec, "spec.md", "# Spec\n")
        write(self.project, "engineering-loop.md", SETTINGS.format(tests="python3 -m unittest discover -s tests"))

    def script(self, name, *words, code=0, env=None):
        """Run a plugin script in the production repo; return what it said."""
        found, out, err = run_script(name, *words, cwd=self.repo, env=env)
        self.assertEqual(found, code, out + err)
        return out + err

    def agent(self, name, stage, reply, findings=None, task=None, prompt=""):
        """Stand in for one Agent call: the hook before it, its reply, the hook after it; return what they said."""
        words = [f"spec={self.spec}", f"stage={stage}", f"agent={name}"] + [
            f"{key}={value}" for key, value in (("task", task), ("findings", findings)) if value]
        call = {"tool_name": "Agent", "cwd": self.repo, "tool_input": {
            "prompt": prompt or "RUN-LOG: " + " ".join(words), "model": "opus",
            "subagent_type": f"engineering-loop:{name}"}}
        said = []
        for when, extra in (("pre", {}), ("post", {"tool_response": {"content": [{"type": "text", "text": reply}]}})):
            code, out, err = run_script("run_log_hook.py", when, cwd=self.repo, stdin=json.dumps({**call, **extra}))
            self.assertEqual(code, 0, out + err)
            said.append(out)
        return said


class EvidenceAnswers(Step):
    """The evidence reviewer's answers are saved under the name the verify stage prints."""

    def save(self, rows, name=EVIDENCE, code=0):
        """Save a reply as the texts say: the Write tool's file in .run, then the findings file's own path."""
        reply = write(self.spec, ".run/reply-findings-evidence.md", rows)
        return self.script("collect_run_summary.py", "save-findings", self.spec, name, "--file", reply, code=code)

    def test_the_printed_name_is_recorded_from_the_production_repo_and_the_answers_are_saved(self):
        self.assertIn("reviewer started", self.agent("reviewer-agent", "verify", KEEP, EVIDENCE)[0])
        out = self.save(KEEP)
        self.assertIn("saved", out)
        self.assertIn("closed by the save", out)
        self.assertTrue(os.path.isfile(os.path.join(self.spec, EVIDENCE)))
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".run")))

    def test_the_whole_path_saves_the_same_file(self):
        self.agent("reviewer-agent", "verify", KEEP, EVIDENCE)
        self.save(KEEP, os.path.join(self.spec, EVIDENCE))

    def test_a_file_saved_by_hand_is_ended_by_the_printed_name(self):
        self.agent("reviewer-agent", "verify", KEEP, EVIDENCE)
        write(self.spec, EVIDENCE, KEEP)
        self.script("collect_run_summary.py", "end", self.spec, "--stage", "verify", "--agent", "reviewer-agent",
                    "--findings-file", EVIDENCE)

    def test_no_other_place_is_reached_by_a_name_from_the_spec_folder(self):
        for name in (".run/handoff/../../findings-evidence.md", ".run/handoff/branch/../../../../../findings-x.md",
                     ".run/findings-evidence.md", ".run/handoff/branch/plan.md"):
            said = self.agent("reviewer-agent", "verify", KEEP, name)[0]
            self.assertIn("not recorded", said, name)
            self.save(KEEP, name, code=2)

    def test_a_link_in_the_working_folder_is_not_followed(self):
        outside = self.enterContext(tempfile.TemporaryDirectory())
        os.makedirs(os.path.join(self.spec, ".run", "handoff"))
        try:
            os.symlink(outside, os.path.join(self.spec, ".run", "handoff", "branch"))
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are not allowed here")
        self.assertIn("not recorded", self.agent("reviewer-agent", "verify", KEEP, EVIDENCE)[0])
        self.save(KEEP, code=2)
        self.assertEqual(os.listdir(outside), [])

    def test_a_name_begin_never_gave_is_still_refused(self):
        self.agent("reviewer-agent", "verify", KEEP, EVIDENCE)
        self.save(KEEP, EVIDENCE.replace(".md", "-round2.md"), code=1)
