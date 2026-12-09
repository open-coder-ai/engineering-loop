"""Tests that the retro skill proposes only from retro_counts.py rows, keeps the ledger, and states the bar for a refusal."""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")
RETRO = os.path.join(PLUGIN, "skills", "retro", "SKILL.md")
GATE_LAYERS = os.path.join(PLUGIN, "skills", "rules", "gate-layers.md")
README = os.path.join(PLUGIN, "README.md")
SENTENCE = ("The verifier's runs through `run_in_checkout.py` run in the verify box on Linux with Landlock (network "
            "outside the machine, writes outside the checkout and temp folder, reads of the home folder except listed "
            "tool caches, new unix sockets and, from ABI 6, signals to other processes are stopped; "
            "`/proc/<pid>/cmdline` and `status` are not, and git's config files are read-only); elsewhere the command "
            "runs without it and one line says so; the other places that run approved test commands have no box.")
RULE = "Propose a change only from a row `retro_counts.py ledger` printed"
NO_ROW = 'With no row printed, say "no row" and propose nothing'
LEDGER = ("A person sets `applied` (with the commit) or `rejected` (with the reason) by editing the ledger; you never "
          "write either, and the script refuses to.")
LOOSE = re.compile(r"even (?:with|when there is) no row|without a row|regardless of|always propose|whether or not", re.IGNORECASE)
ASKS = re.compile(r"\b(?:propos(?:e|es|ing)|suggest(?:s|ing)?|recommend(?:s|ing)?)\b", re.IGNORECASE)
NAMES_ROW = re.compile(r"\brows?\b|propos\w* nothing|never propos\w*|only where", re.IGNORECASE)


def unbound_asks(text):
    """Return each sentence that asks for a proposal, suggestion or recommendation and neither names the row it needs nor refuses."""
    return [part for part in re.split(r"[.!?;:]\s+|\n\s*\n", text) if ASKS.search(part) and not NAMES_ROW.search(part)]


def read(path):
    """Return a file's text with line breaks inside a paragraph joined."""
    with open(path, encoding="utf-8") as handle:
        return re.sub(r"\s*\n\s*", " ", handle.read())


def lines(path):
    """Return a file's lines, each continued line joined to the item it belongs to."""
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    return [re.sub(r"\s*\n\s*", " ", item) for item in re.split(r"\n(?=\d+\. |- |\n|#)", text)]


def section(text, start, end):
    """Return the text between two markers."""
    return text.split(start, 1)[1].split(end, 1)[0]


class RetroSkill(unittest.TestCase):
    """skills/retro/SKILL.md."""

    def setUp(self):
        self.text = read(RETRO)
        self.proposals = [item for item in lines(RETRO) if re.match(r"\d+\. ", item)]
        self.observations = [item for item in lines(RETRO) if item.startswith("- ")]

    def test_it_runs_the_counting_script_and_the_trace_script(self):
        self.assertRegex(self.text, r"retro_counts\.py\" ledger\s+\[project folder\]/retro-ledger\.json\s+"
                                    r"--rows \[project folder\]/\.retro/rows\.json")
        self.assertRegex(self.text, r"run_trace\.py\"? summary --item")

    def test_the_row_rule_comes_before_any_other_instruction_to_propose(self):
        body = self.text.split("---", 2)[2]
        before, rule, _ = body.partition(RULE)
        self.assertTrue(rule)
        self.assertNotRegex(before, r"\b[Pp]ropos(?:e (?!nothing)|al)")

    def test_with_no_row_the_skill_says_no_row_and_proposes_nothing(self):
        self.assertIn(NO_ROW, self.text)

    def test_every_numbered_proposal_is_tied_to_a_row(self):
        self.assertGreaterEqual(len(self.proposals), 3)
        for item in self.proposals:
            self.assertRegex(item, r"\(an? [^)]*row\)|\(a row\)", item)

    def test_an_observation_is_not_a_proposal(self):
        self.assertGreaterEqual(len(self.observations), 4)
        for item in self.observations:
            self.assertNotRegex(item, r"(?i)propos|merge|narrow|remove|should|candidate", item)

    def test_nothing_says_to_propose_without_a_row(self):
        self.assertIsNone(LOOSE.search(self.text))

    def test_every_sentence_that_asks_for_a_proposal_names_the_row_or_refuses(self):
        self.assertEqual(unbound_asks(read(RETRO)), [])

    def test_a_plain_prose_proposal_without_a_row_would_be_caught(self):
        sentences = ("Also propose merging any quiet agent.", "Propose a change to the trigger limits.",
                     "You may suggest dropping the slowest agent.", "Recommend a lower limit for the retry count.",
                     "When the table looks off, propose a new trigger.", "Suggest merging agents that found nothing.",
                     "Proposing a limit change is welcome.", "It is fine to recommend removing an agent.")
        for sentence in sentences:
            self.assertTrue(unbound_asks(sentence + " The next sentence is fine."), sentence)
        for sentence in (RULE + ": name the row.", NO_ROW + "; the table is a report.", "Never propose removing the verifier agent."):
            self.assertEqual(unbound_asks(sentence + " Next one."), [], sentence)
        text = read(RETRO)
        body = text.replace("Then, briefly.", "Then, briefly. Also propose merging any quiet agent.")
        self.assertTrue(unbound_asks(body))
        self.assertTrue(unbound_asks(text + " Propose a change to the trigger limits."))

    def test_the_loose_wordings_would_be_caught(self):
        for mutated in ("Agents that found nothing: merge them, even with no row.", "7. Always propose a change."):
            self.assertTrue(LOOSE.search(mutated))

    def test_the_ledger_is_added_to_by_the_script_and_decided_by_a_person(self):
        self.assertIn(LEDGER, self.text)
        self.assertIn("the script only adds `proposed` entries", self.text)
        self.assertIn("ledger [project folder]/retro-ledger.json", self.text)

    def test_a_script_that_cannot_count_or_report_is_reported_and_proposes_nothing(self):
        self.assertIn("Exit 2 means it could not check", self.text)
        self.assertIn("report that line, propose nothing", self.text)
        self.assertIn("Exit 2 means it could not report", self.text)
        self.assertNotIn("exit 2 means no transcript was found", self.text)

    def test_the_count_window_is_stated(self):
        self.assertIn("List every file named `run-log.jsonl` under the project folder, at any depth", self.text)
        self.assertIn("The number of recent runs above sets the table below, not this count", self.text)

    def test_a_new_refusal_must_name_the_wrong_action_and_a_correct_near_miss(self):
        self.assertIn("gate-layers.md", self.text)
        for part in ("names the wrong action it stops in one line", "near-identical correct case", "is not ready"):
            self.assertIn(part, self.text)

    def test_the_one_run_mode_stays_and_names_the_ten_line_limit(self):
        self.assertIn("retro --run", self.text)
        self.assertIn("at most ten lines", self.text)

    def test_the_description_names_what_the_skill_now_does(self):
        head = self.text.split("---", 2)[1]
        for part in ("count what repeats", "only from a repeated row", "--run or --item"):
            self.assertIn(part, head)


class GateLayers(unittest.TestCase):
    """skills/rules/gate-layers.md."""

    def setUp(self):
        self.text = read(GATE_LAYERS)

    def test_the_verify_box_sentence_is_in_it_once(self):
        self.assertEqual(self.text.count(SENTENCE), 1)

    def test_the_sentence_names_no_flag_the_verifier_cannot_pass(self):
        self.assertNotIn("--allow-unix-sockets", SENTENCE)

    def test_it_states_the_bar_for_a_new_refusal(self):
        parts = self.text.split("## The bar for a new refusal", 1)
        self.assertEqual(len(parts), 2)
        for part in ("wrong action", "near-identical correct", "tests/gate_differential", "not ready"):
            self.assertIn(part, parts[1])


class Readme(unittest.TestCase):
    """The Check scripts table of the plugin README."""

    def test_run_trace_and_retro_counts_have_a_row_that_names_the_retro_skill(self):
        text = read(README)
        for script in ("run_trace.py", "retro_counts.py"):
            row = re.search(rf"\| `{re.escape(script)}` \|[^|]+\| ([^|]+)\|", text)
            self.assertIsNotNone(row, script)
            self.assertIn("retro", row.group(1))


if __name__ == "__main__":
    unittest.main()
