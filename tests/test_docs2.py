"""DOCS-2: the README, the docs and the videos say only what the code holds: the questions asked, the stops that wait
for a person, the way into the default branch, the separate session-verdict plugin, the split question and the one
meaning of the doctor --fix prompt."""
import json
import os
import re
import subprocess
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS
from test_onboard_fix import host, lines

sys.path.insert(0, SCRIPTS)
import onboard_doctor as doctor  # noqa: E402
import onboard_fix as fixer  # noqa: E402
import onboard_remote  # noqa: E402
import person_step_text  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")


def read(path):
    """Return a file's text, whitespace folded to single spaces."""
    with open(os.path.join(ROOT, *path.split("/")), encoding="utf-8") as handle:
        return re.sub(r"\s+", " ", handle.read())


def video(name):
    """Return a video's source scenes."""
    return json.loads(read(f"docs/videos/src/{name}.json"))["scenes"]


def card_lines(name, label):
    """Return the lines of the card with this label in a video."""
    for scene in video(name):
        if scene.get("card", {}).get("label") == label:
            return scene["card"]["lines"]
    raise AssertionError(f"{name} has no card {label!r}")


class QuestionsAreNotOneMessage(unittest.TestCase):
    """Finding 3: setup asks one message; the intake then asks in batches, so no page promises one message in all."""

    PAGES = ("README.md", "docs/videos.md", "docs/assets/bigger-work.json", "docs/videos/src/how-it-works.json",
             "docs/videos/src/start-a-project.json")

    def test_no_headline_promises_one_message_of_questions(self):
        for page in self.PAGES:
            text = read(page)
            self.assertNotRegex(text, r"one message of questions|one question message|You answer once", page)
        self.assertIn("one setup message, then the intake's", read("README.md"))

    def test_the_intake_skill_does_ask_in_batches_after_setups_one_message(self):
        text = read("plugins/engineering-loop/skills/idea-to-pr/SKILL.md")
        self.assertIn("Ask in batches", text)
        self.assertIn("exactly one message of questions before the intake's own", text)

    def test_the_readme_picture_text_is_the_picture_source_text(self):
        source = json.loads(read("docs/assets/bigger-work.json"))
        alt = read("README.md")
        for step in source["steps"]:
            self.assertIn(f'{step["name"]}. {" ".join(step["lines"])}', alt, step["name"])
        self.assertIn(" ".join("".join(span["t"] for span in line) for line in source["headline"]), alt)
        self.assertIn(source["footer"], alt)


class StopsThatWait(unittest.TestCase):
    """Finding 4: after approval the run also waits at a reached budget, failed or parked items in a row, a red
    project branch after a repair and the person's own stop; the README and the a-run video name them."""

    def test_the_readme_and_the_quick_start_name_each_stop(self):
        for page in ("README.md", "docs/quick-start.md"):
            text = read(page)
            for stop in ("a budget reached or unmeasurable", "several failed or parked items in a row",
                         "a red project branch after a repair", "a blocking security finding",
                         "a check or approval that no longer holds", "a change made outside the driver",
                         "a network outage that lasts", "your own stop"):
                self.assertIn(stop, text, f"{page}: {stop}")
            self.assertNotIn("nothing waits for you but an Allow prompt or a merge", text, page)

    def test_the_a_run_video_lists_the_budget_and_the_other_stops(self):
        shown = " ".join(card_lines("a-run", "The run stops for")).lower()
        for stop in ("allow prompt", "merge", "budget reached or unmeasurable", "failed or parked items in a row",
                     "red branch after a repair", "security finding", "check or approval that no longer holds",
                     "change outside the driver", "network outage that lasts", "own stop"):
            self.assertIn(stop, shown)

    def test_each_named_stop_is_one_the_lead_skill_and_the_code_hold(self):
        lead = read("plugins/engineering-loop/skills/project-lead/references/stops.md")
        for stop in ("budget, a stop request, a red branch after a repair", "Stop after"):
            self.assertIn(stop, lead)
        run = read("plugins/engineering-loop/scripts/project_run.py")
        self.assertIn("def budget_stop(", run)
        self.assertIn("is reached", run)

    def test_each_class_of_stop_is_a_reason_the_code_raises(self):
        """The README's classes pinned to the driver's stop reasons (best-effort: the words, not every call path)."""
        run = read("plugins/engineering-loop/scripts/project_run.py")
        net = read("plugins/engineering-loop/scripts/project_net.py")
        for words in ("so the token budget cannot be checked", "so the usd budget", "is reached",
                      "no longer passes", "no longer stands", "the approved documents changed after the run began",
                      "preflight.md does not match approval.json", "holds a result.json before the driver's first session",
                      "the project branch is red"):
            self.assertIn(words, run, words)
        self.assertIn("failed {seen['count']} times running", net)


class WayIntoTheDefaultBranch(unittest.TestCase):
    """Finding 9: a merge is the way the work arrives, but the bootstrap push is allowed at a prompt."""

    def test_the_readme_does_not_call_a_merge_the_only_way_in_and_names_the_first_commit(self):
        text = read("README.md") + read("docs/assets/bigger-work.json")
        self.assertNotIn("the only way into your default branch", text)
        self.assertIn("except the first push of commits you Allow, before any plan is approved", text)

    def test_no_page_or_picture_counts_a_persons_steps_as_three_or_calls_a_merge_the_way_in(self):
        # the phrases are built from parts so that a search of the tree for them finds only text that is wrong
        counted = "steps are " + "three"
        way_in = "merge is the " + "way in"
        listed = subprocess.run(["git", "ls-files", "-z", "--", "*.md", "*.json"], cwd=ROOT, capture_output=True,
                                text=True, check=True).stdout.split("\0")
        found = []
        for path in filter(None, listed):
            if path.startswith("tests/") or path == "CHANGELOG.md" or not os.path.isfile(os.path.join(ROOT, path)):
                continue
            text = read(path).lower()
            found += [path for phrase in (counted, way_in) if phrase in text]
        self.assertEqual(found, [])
        for path in ("README.md", "docs/assets/overview.json"):
            self.assertIn("steps are four", read(path).lower(), path)

    def test_the_reference_names_every_person_step_the_hook_sends_to_the_prompt_and_no_other(self):
        import person_step
        text = read("docs/reference.md")
        start = text.index("These commands are a person's:")
        listing = text[start:text.index("In your own terminal", start)]
        named, script = set(), None
        for token in re.findall(r"`([^`]+)`", listing):
            call = re.match(r"(\w+\.py) (\S+)", token)
            if call:
                script = call.group(1)
                named.add((script, call.group(2)))
            elif script and not token.startswith("-"):
                named.add((script, token.split()[0]))
        want = {(script, word) for script, words in person_step.STEPS.items() for word in words}
        self.assertEqual(named, want)

    def test_the_bootstrap_push_is_a_prompt_in_the_gate_and_in_the_quick_start(self):
        self.assertIn("a person may allow at the permission prompt", read("plugins/engineering-loop/scripts/gate_bootstrap.py"))
        self.assertIn("`git push origin <default branch>` (the first push, before any split is approved)",
                      read("docs/quick-start.md"))


class SessionVerdictIsAnotherPlugin(unittest.TestCase):
    """Finding 2: the check-and-merge video shows session-verdict's output; this plugin ships no such command."""

    def test_no_file_of_this_plugin_names_session_verdict(self):
        found = subprocess.run(["git", "grep", "-l", "session-verdict", "--", "plugins/engineering-loop"], cwd=ROOT,
                               capture_output=True, text=True, check=False)
        self.assertIn(found.returncode, (0, 1), found.stderr)
        self.assertEqual(found.stdout.split(), [])

    def test_the_scene_that_runs_it_says_it_is_a_separate_plugin(self):
        scenes = [s for s in video("check-and-merge") if s["kind"] == "terminal"]
        self.assertEqual(len(scenes), 1)
        self.assertIn("separate plugin", scenes[0]["title"])
        self.assertIn("separate session-verdict plugin", scenes[0]["note"])
        self.assertIn("Not this plugin", scenes[0]["note"])
        self.assertIn("separate session-verdict plugin", read("docs/videos.md"))


class SplitQuestion(unittest.TestCase):
    """Finding 8: setup lists the split question last in its one message; idea-to-pr no longer says it is first."""

    def test_neither_skill_gives_the_split_question_a_place_the_other_denies(self):
        intake = read("plugins/engineering-loop/skills/idea-to-pr/SKILL.md")
        setup = read("plugins/engineering-loop/skills/setup/SKILL.md")
        self.assertNotRegex(intake, r"first question is the split")
        self.assertIn("the split is one of its questions (setup lists it last; its place in the batch does not matter)", intake)
        self.assertRegex(setup, r"and, only when `idea-to-pr` started setup \(a project intake\), which split")
        self.assertLess(setup.index("the git hooks (recommended: yes)"), setup.index("which split this work belongs to"))


class GhStatusAndDoctor(unittest.TestCase):
    """F-8: the person is told why `gh auth status` and doctor can disagree."""

    def test_the_quick_start_says_doctor_makes_the_real_call_setup_makes(self):
        text = read("docs/quick-start.md")
        self.assertIn("`gh auth status` and `doctor` can disagree", text)
        self.assertIn("`gh api user`", text)
        with open(os.path.join(SCRIPTS, "onboard_remote.py"), encoding="utf-8") as handle:
            self.assertIn('gh("api", "user", "--jq", ".login")', handle.read())

    def test_the_setup_skill_tells_the_session_to_say_so(self):
        text = read("plugins/engineering-loop/skills/setup/SKILL.md")
        self.assertIn("gh's own sign-in report and `doctor` disagree", text)
        self.assertEqual(text.count("gh auth status"), 0)
        self.assertEqual(read("plugins/engineering-loop/skills/setup/references/current-repo.md").count("gh auth status"), 1)


class DoctorFixPromptHasOneMeaning(unittest.TestCase):
    """Finding 10: the prompt never says it installs something and that nothing is installed."""

    def reason(self, results, helper_missing):
        with mock.patch.object(fixer, "Host", return_value=host(have=("apt-get", "gh", "git"))), \
                mock.patch.object(doctor, "machine", return_value=results), \
                mock.patch.object(onboard_remote, "gh_helper_missing", return_value=helper_missing):
            return person_step_text.ask_reason("onboard.py", ["doctor", "--fix"])

    def test_only_the_helper_missing_runs_one_command_and_installs_no_package(self):
        reason = self.reason(lines(platform=True, interpreter=True, git=True), True)
        self.assertIn("gh auth setup-git", reason)
        self.assertIn("no package is installed", reason)
        self.assertNotRegex(reason, r"install what|nothing is installed")
        self.assertEqual(len(re.findall(r"install", reason)), 1)

    def test_a_missing_package_is_the_one_thing_installed(self):
        reason = self.reason(lines(platform=True, interpreter=True, git=False), False)
        self.assertIn("install git with apt-get", reason)
        self.assertNotIn("no package is installed", reason)
        self.assertNotIn("nothing is installed", reason)

    def test_the_lead_in_makes_no_claim_about_installing(self):
        self.assertNotIn("install", person_step_text.WHAT["doctor --fix"])


if __name__ == "__main__":
    unittest.main()
