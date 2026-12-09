"""Tests for check_backlog.py: each fault the check lists is refused by name; approve and verify-approval."""
import json
import os
import shutil
import sys
import tempfile
import unittest
import unittest.mock

from helpers import SCRIPTS, can_symlink, run_script, write

sys.path.insert(0, SCRIPTS)
import check_backlog  # noqa: E402
import project_run  # noqa: E402

TEMPLATES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "plugins", "engineering-loop",
                         "skills", "rules", "templates")
NO_SESSIONS = "Budget has no positive number of sessions"
ALLOWED = "Commands allowed without a prompt: "
PERSON = {"CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""}

BRIEF = """# Brief: Demo

- Source: an idea · Date: 2026-11-22
- Production repo: acme/demo · Project branch: project/demo
- Phase: single

## Goal
A small tool.

## Users
| Who | What they do with it |
| --- | --- |
| A person | runs it |

## Goals
| ID | Goal | Milestone |
| --- | --- | --- |
| G1 | The tool starts | M1 |
| G2 | The tool locks a key | M1 |

## Not doing
- A web screen

## Milestones
| ID | Name | What it proves | After |
| --- | --- | --- | --- |
| M1 | Core | it works | none |
"""
RULES = """# Rules: Demo
| ID | Rule | Enforced by | Rule test (path) | From item |
| --- | --- | --- | --- | --- |
| P1 | Only one module calls the model | test · check pack: model-gate | tests/test_model.py | W002 |
| P2 | No secret in a log | sensitive path | | |

## Sensitive paths
src/keys/*

## Paths the loop must not change
none
"""
DECISIONS = """# Decisions: Demo
| ID | Decision | Options rejected | Why | Basis |
| --- | --- | --- | --- | --- |
| D1 | Python only | Go | one stack | owner said |

## Stack
| Part | Choice | Fixed or swappable |
| --- | --- | --- |
| language | Python | fixed |

## Allowed dependencies
none
"""
BACKLOG = """# Backlog: Demo

## M1: Core

### W001: Skeleton
- After: none
- Kind: skeleton
- Goal: A package and one passing test.
- Must:
  - The unit test command runs one test and passes.
- Not doing: the key lock (W002).
- Goals: G1 · Rules: P2 · Decisions: D1
- Areas: none
- Human checks: none
- Size: about 2 tasks

### W002: Lock a key
- After: W001
- Kind: feature
- Goal: A private key is stored locked.
- Must:
  - With the right phrase one value decrypts.
  - With a wrong phrase none does.
- Not doing: the screen.
- Goals: G2 · Rules: P1, P2 · Decisions: D1
- Areas: security, model-gate
- Human checks: H1
- Size: about 4 tasks
"""
PREFLIGHT = """# Preflight: Demo
- Production repo: acme/demo · Default branch: main
- Project branch: project/demo · Status checks required on it: yes
- Install: `pip install -e .` · Unit tests: `python -m unittest` · Integration tests: none
- CI: ci · Runs on pull requests into: main, project/**
- Budget: per item 80 agent runs · project 400 sessions · none tokens · none hours
- Time limit per item: 2 hours
- Stop after: 3 items failed or parked in a row
"""
HUMAN = """# Human checks: Demo
| ID | Check | Why only a person | Items | When |
| --- | --- | --- | --- | --- |
| H1 | Open it on a phone | needs a real phone | W002 | before the final merge |
"""
PACK = "# Checks: model-gate\n\n## Plan\n- a\n\n## Tests\n- a\n\n## Code\n- a\n\n## Review\n- a\n\n## Verify\n- a\n"
VALID = {"brief.md": BRIEF, "rules.md": RULES, "decisions.md": DECISIONS, "backlog.md": BACKLOG,
         "preflight.md": PREFLIGHT, "human-checks.md": HUMAN, "checks/model-gate.md": PACK}


class Folder(unittest.TestCase):
    """A temporary project folder (with its settings file beside it) built from VALID with changes."""

    def build(self, **changes):
        """Write the folder with each named file replaced (None removes it); return the project folder."""
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = os.path.realpath(root.name)
        named = {k.replace("__", "/").replace("_md", ".md").replace("_", "-"): v for k, v in changes.items()}
        for name, text in {**VALID, **named}.items():
            if text is not None:
                write(self.root, "demo/project/" + name, text)
        return os.path.join(self.root, "demo", "project")

    def check(self, folder):
        """Run check and return (exit code, output)."""
        code, out, err = run_script("check_backlog.py", "check", folder, env=PERSON)
        return code, out + err


def edit(text, old, new):
    """Return the text with one exact piece replaced; the piece must be there."""
    assert old in text, old
    return text.replace(old, new, 1)


class CheckFaults(Folder):
    """A valid folder passes and each fault is refused with a line that names it."""

    def refused(self, line, **changes):
        """Assert the folder is refused with exit 1 and a line holding the text."""
        code, out = self.check(self.build(**changes))
        self.assertEqual(code, 1, out)
        self.assertTrue(any(line in each for each in out.splitlines()), out)

    def test_a_valid_folder_passes(self):
        code, out = self.check(self.build())
        self.assertEqual((code, out.startswith("check_backlog: ok")), (0, True), out)

    def test_the_project_folder_above_project_is_accepted_too(self):
        self.build()
        self.assertEqual(self.check(os.path.join(self.root, "demo"))[0], 0)

    def test_the_templates_hold_every_section_and_label_the_check_requires(self):
        names = ("brief", "rules", "decisions", "backlog", "preflight", "human-checks")
        files = {f"{name}_md".replace("-", "_"): read_template(name) for name in names}
        code, out = self.check(self.build(**files))
        self.assertEqual([line for line in out.splitlines() if "missing" in line or "needs a milestone" in line], [])

    def test_a_missing_file(self):
        self.refused("human-checks.md: the file is missing", human_checks_md=None)

    def test_a_missing_section(self):
        self.refused("decisions.md: section '## Stack' is missing", decisions_md=edit(DECISIONS, "## Stack", "## Other"))

    def test_a_malformed_id(self):
        self.refused("'G-3' is not a G ID", brief_md=edit(BRIEF, "| G2 |", "| G-3 |"))
        self.refused("'W2' is not a W ID", backlog_md=edit(BACKLOG, "### W002:", "### W2:"))

    def test_a_repeated_id_of_each_kind(self):
        self.refused("brief.md: G1 is used more than once", brief_md=edit(BRIEF, "| G2 |", "| G1 |"))
        self.refused("rules.md: P1 is used more than once", rules_md=edit(RULES, "| P2 |", "| P1 |"))
        self.refused("decisions.md: D1 is used more than once", decisions_md=edit(DECISIONS, "owner said |\n", "owner said |\n| D1 | x | y | z | w |\n"))
        self.refused("backlog.md: W001 is used more than once", backlog_md=edit(BACKLOG, "### W002:", "### W001:"))
        self.refused("human-checks.md: H1 is used more than once", human_checks_md=HUMAN + "| H1 | x | y | W002 | z |\n")

    def test_an_item_lacking_a_field(self):
        self.refused("W002 lacks the field 'Not doing'", backlog_md=edit(BACKLOG, "- Not doing: the screen.\n", ""))

    def test_an_item_with_no_must_line(self):
        text = edit(BACKLOG, "  - With the right phrase one value decrypts.\n  - With a wrong phrase none does.\n", "")
        self.refused("W002 has no 'Must' line", backlog_md=text)

    def test_an_item_over_the_size_limit(self):
        musts = "".join(f"  - Line {n}.\n" for n in range(7))
        text = edit(BACKLOG, "  - With the right phrase one value decrypts.\n", musts)
        self.refused("W002 has 8 'Must' lines, over the limit of 6", backlog_md=text)
        self.refused("W002 is about 9 tasks, over the limit of 6", backlog_md=edit(BACKLOG, "about 4 tasks", "about 9 tasks"))

    def test_the_limit_comes_from_the_settings_file_when_it_has_one(self):
        folder = self.build(backlog_md=edit(BACKLOG, "about 4 tasks", "about 9 tasks"))
        write(self.root, "demo/engineering-loop.md", "- Item size limit: [6] Must lines · [10] tasks\n")
        self.assertEqual(self.check(folder)[0], 0)

    def test_an_after_naming_an_item_that_does_not_exist(self):
        self.refused("W002 comes after W009, which does not exist", backlog_md=edit(BACKLOG, "After: W001", "After: W009"))

    def test_a_dependency_cycle(self):
        text = edit(edit(BACKLOG, "After: none", "After: W002"), "After: W001", "After: W001, W002")
        self.refused("dependencies form a cycle", backlog_md=text)
        self.refused("dependencies form a cycle", backlog_md=edit(BACKLOG, "After: W001", "After: W001, W002"))

    def test_no_test_command_and_no_skeleton_first(self):
        no_tests = edit(PREFLIGHT, "Unit tests: `python -m unittest`", "Unit tests: none")
        self.refused("the repo has no working test command", preflight_md=no_tests,
                     backlog_md=edit(BACKLOG, "Kind: skeleton", "Kind: feature"))
        self.refused("the repo has no working test command", preflight_md=no_tests,
                     backlog_md=edit(edit(BACKLOG, "After: none", "After: W002"), "After: W001", "After: none"))
        code, out = self.check(self.build(preflight_md=no_tests))
        self.assertEqual(code, 0, out)

    def test_a_goal_named_by_no_item(self):
        self.refused("goal G3 is named by no item", brief_md=edit(BRIEF, "| G2 | The tool locks a key | M1 |\n",
                                                                  "| G2 | The tool locks a key | M1 |\n| G3 | x | M1 |\n"))

    def test_an_item_naming_no_goal(self):
        self.refused("W001 names no goal", backlog_md=edit(BACKLOG, "Goals: G1 ·", "Goals: none ·"))

    def test_a_rule_with_no_enforcement(self):
        self.refused("P2 names no enforcement", rules_md=edit(RULES, "| sensitive path |", "| |"))
        self.refused("P2 names 'vibes', which is not an enforcement", rules_md=edit(RULES, "| sensitive path |", "| vibes |"))

    def test_an_allowed_command_that_is_not_a_plain_command_prefix(self):
        for entry in ("Bash(*)", "Bash", "*", "WebFetch", "rm -rf /;", "git push --force $X"):
            preflight = PREFLIGHT + f"- Agent tool: claude 2 · {ALLOWED}python -m unittest, {entry}\n"
            self.refused(f"preflight.md: '{entry}' is not a plain command prefix", preflight_md=preflight)

    def test_a_bare_git_gh_shell_env_or_python_prefix_is_too_broad(self):
        for entry in ("git", "gh", "sh", "zsh", "env", "python", "python3", "python3.12", "sh -c", "env FOO",
                      "zsh run.sh", "git -c", "python3 -c", "SH"):
            preflight = PREFLIGHT + f"- Agent tool: claude 2 · {ALLOWED}python -m unittest, `{entry}`\n"
            self.refused(f"preflight.md: '{entry}' is too broad", preflight_md=preflight)

    def test_a_path_wrapper_or_scriptless_interpreter_prefix_is_too_broad(self):
        for entry in ("/usr/bin/git", "./git", "/bin/sh", "command git", "xargs git", "nice git", "sudo git", "find",
                      "perl", "node", "timeout 5 git", "exec git", "find . -exec", "ruby", "php", "awk",
                      "python3 -m", "/usr/bin/python3", "node -e", "perl -e", "git -C", "gh --repo"):
            preflight = PREFLIGHT + f"- Agent tool: claude 2 · {ALLOWED}python -m unittest, `{entry}`\n"
            self.refused(f"preflight.md: '{entry}' is too broad", preflight_md=preflight)

    def test_a_named_subcommand_or_module_is_not_too_broad(self):
        preflight = PREFLIGHT + (f"- Agent tool: claude 2 · {ALLOWED}"
                                "`git add`, `git commit`, `git push`, `gh pr view`, `python3 -m unittest`, "
                                "`python3 scripts/x.py`, `/usr/bin/git add`, `pytest`, `node tools/x.js`\n")
        self.assertEqual(self.check(self.build(preflight_md=preflight))[0], 0)

    def test_a_project_branch_the_item_sessions_refuse_is_refused_with_its_name(self):
        for branch in ("project/Demo", "project/my_app", "project/v1.2", "project/a--b", "main"):
            preflight = edit(PREFLIGHT, "Project branch: project/demo", f"Project branch: {branch}")
            self.refused(f"Project branch '{branch}' is not accepted by the loop", preflight_md=preflight)

    def test_the_project_usd_cap_is_optional_and_refused_when_malformed(self):
        budget = "- Budget: per item 80 agent runs · project 400 sessions · none tokens · none hours"
        for cap in ("", " · 12.5 usd", " · none usd", " · [3] usd"):
            code, out = self.check(self.build(preflight_md=edit(PREFLIGHT, budget, budget + cap)))
            self.assertEqual(code, 0, out)
        for cap in (" · x usd", " · 0 usd", " · -2 usd", " · usd"):
            self.refused("Budget has a usd cap that is not a positive number", preflight_md=edit(
                PREFLIGHT, budget, budget + cap))

    def test_after_reads_the_same_in_the_check_and_the_driver(self):
        found = project_run.parse_backlog(BACKLOG)
        parsed = check_backlog.parse_items(BACKLOG)
        self.assertEqual([(item["id"], item["after"]) for item in found],
                         [(token, check_backlog.after_of(fields)) for token, _, fields, _ in parsed])

    def test_a_wrapped_bash_rule_is_not_a_plain_prefix(self):
        preflight = PREFLIGHT + f"- Agent tool: claude 2 · {ALLOWED}python -m unittest, Bash(git diff *)\n"
        self.refused("preflight.md: 'Bash(git diff *)' is not a plain command prefix", preflight_md=preflight)

    def test_plain_command_prefixes_pass(self):
        preflight = PREFLIGHT + (f"- Agent tool: claude 2 · {ALLOWED}"
                                "`python3 -m unittest`, git status, ./run-tests.sh\n")
        self.assertEqual(self.check(self.build(preflight_md=preflight))[0], 0)

    def test_item_merges_accepts_pr_only_auto_and_absence_and_refuses_anything_else(self):
        for value in ("pr-only", "auto", "`auto`", "[pr-only | auto]"):
            code, out = self.check(self.build(preflight_md=PREFLIGHT + f"- Item merges: {value}\n"))
            self.assertEqual(code, 0 if value != "[pr-only | auto]" else 1, (value, out))
        self.refused("preflight.md: Item merges 'always' is not pr-only or auto",
                     preflight_md=PREFLIGHT + "- Item merges: always\n")

    def test_per_session_limits_are_optional_but_must_be_positive_numbers_or_none_when_present(self):
        self.assertEqual(self.check(self.build(preflight_md=PREFLIGHT))[0], 0)
        self.assertEqual(self.check(self.build(preflight_md=PREFLIGHT + "- Per session: 40 turns · none usd\n"))[0], 0)
        for bad in ("0 turns · none usd", "2.5 turns · none usd", "[n] turns · 3 usd", "40 turns", "none turns · 0 usd"):
            self.refused("preflight.md: Per session has no positive", preflight_md=PREFLIGHT + f"- Per session: {bad}\n")

    def test_a_per_session_value_with_hundreds_of_digits_is_a_finding_not_a_crash(self):
        self.refused("preflight.md: Per session has no positive",
                     preflight_md=PREFLIGHT + "- Per session: " + "9" * 400 + " turns · none usd\n")

    def test_negative_and_fractional_session_counts_are_refused(self):
        for new in ("project -20 sessions", "project 2.5 sessions", "project - 3 sessions", "project 0.5 sessions"):
            self.refused(NO_SESSIONS, preflight_md=edit(PREFLIGHT, "project 400 sessions", new))
        self.refused("Budget has no positive number of tokens or none",
                     preflight_md=edit(PREFLIGHT, "none tokens", "-5 tokens"))
        self.refused("Budget has no positive number of tokens or none",
                     preflight_md=edit(PREFLIGHT, "none tokens", "1.5 tokens"))
        for new in ("per item -2 agent runs", "per item 2.5 agent runs", "per item 0 agent runs", "per item agent runs"):
            self.refused("Budget has no positive whole number of agent runs per item",
                         preflight_md=edit(PREFLIGHT, "per item 80 agent runs", new))
        self.assertEqual(self.check(self.build(preflight_md=edit(PREFLIGHT, "none hours", "1.5 hours")))[0], 0)

    def test_the_budget_and_the_item_time_limit_must_be_positive_numbers(self):
        budget = "- Budget: per item 80 agent runs · project 400 sessions · none tokens · none hours"
        for old, new, line in (("project 400 sessions", "project none sessions", NO_SESSIONS),
                               ("project 400 sessions", "project [n] sessions", NO_SESSIONS),
                               ("none tokens", "0 tokens", "Budget has no positive number of tokens or none"),
                               ("none hours", "lots hours", "Budget has no positive number of hours or none")):
            self.refused(line, preflight_md=edit(PREFLIGHT, old, new))
        self.refused(NO_SESSIONS, preflight_md=edit(PREFLIGHT, budget,
                     "- Budget: per item 80 agent runs"))
        for new in ("- Time limit per item: [n] hours", "- Time limit per item: 0 hours",
                    "- Time limit per item: none"):
            self.refused("Time limit per item has no positive number of hours",
                         preflight_md=edit(PREFLIGHT, "- Time limit per item: 2 hours", new))
        self.refused("preflight.md: the line 'Time limit per item:' is missing",
                     preflight_md=edit(PREFLIGHT, "- Time limit per item: 2 hours\n", ""))
        self.assertEqual(self.check(self.build(preflight_md=edit(PREFLIGHT, "none tokens", "50000 tokens")))[0], 0)

    def test_a_test_rule_without_a_from_item_that_exists(self):
        self.refused("P1 names test but its 'From item' (W009) is not an item", rules_md=edit(RULES, "| W002 |", "| W009 |"))
        self.refused("P1 names test but its 'From item' (blank) is not an item", rules_md=edit(RULES, "| W002 |", "| |"))

    def test_an_item_naming_something_that_does_not_exist(self):
        self.refused("W001 names rule P9, which does not exist", backlog_md=edit(BACKLOG, "Rules: P2 ·", "Rules: P9 ·"))
        self.refused("W001 names decision D9, which does not exist",
                     backlog_md=edit(BACKLOG, "Decisions: D1\n- Areas: none", "Decisions: D9\n- Areas: none"))
        self.refused("W001 names goal G9, which does not exist", backlog_md=edit(BACKLOG, "Goals: G1 ·", "Goals: G9 ·"))
        self.refused("W002 names human check H9, which does not exist",
                     backlog_md=edit(BACKLOG, "Human checks: H1", "Human checks: H9"))

    def test_an_area_that_is_neither_built_in_nor_a_pack(self):
        self.refused("W002 area 'vibes' is neither a built-in area nor a pack", backlog_md=edit(BACKLOG, "model-gate", "vibes"))
        self.refused("rules.md: P1 names check pack 'model-gate', neither built in nor in checks/", checks__model_gate_md=None)

    def test_a_project_check_pack_lacking_a_section(self):
        self.refused("checks/model-gate.md: section '## Verify' is missing",
                     checks__model_gate_md=edit(PACK, "## Verify\n- a\n", ""))

    def test_an_unreadable_folder_is_exit_2(self):
        code, _, _ = run_script("check_backlog.py", "check", os.path.join(tempfile.gettempdir(), "no-such-folder-x"),
                                env=PERSON)
        self.assertEqual(code, 2)


def read_template(name):
    """Return a project template's text."""
    with open(os.path.join(TEMPLATES, f"project-{name}.md"), encoding="utf-8") as handle:
        return handle.read()


DESIGN = """# Design: Demo

## Screens
| ID | Name | Who uses it | What they do there |
| --- | --- | --- | --- |
| S1 | Keys | A person | locks and unlocks a key |
| S2 | Help | A person | reads how it works |

## Flows
### F1: Lock a key
- Goal: G2
1. S1: the person types a phrase and presses Lock
2. S2: the person reads the help

## Visual language
- Colour: ink #111111, paper #ffffff
- Type: system sans, 16 px
- Spacing: 8 px steps
- Radius: 4 px
- Smallest and largest width: 320 px to 1280 px
- Theme: light

## Components
| Name | Where used | States |
| --- | --- | --- |
| Phrase box | S1 | empty, filled, wrong |

## S1: Keys

### Purpose
Lock one key with a phrase.

### Layout
Heading, then the phrase box, then the Lock button.

### Controls
| Label | What it does |
| --- | --- |
| Lock | locks the key |

### States
| State | What the screen shows |
| --- | --- |
| Loading | does not apply: nothing is fetched |
| Empty | the phrase box with a hint |

### Wording
Heading "Keys"; button "Lock"; error "That phrase is wrong".

### Mock
design/S1-keys.html

## S2: Help

### Purpose
Say how it works.

### Layout
One column of text.

### Controls
none

### States
Does not apply: the page is static.

### Wording
Heading "Help".

### Mock
none
"""
MOCK = "<!doctype html><html><body><style>body{color:#111}</style><h1>Keys</h1><button>Lock</button></body></html>\n"
UI_BACKLOG = edit(edit(BACKLOG, "- Areas: security, model-gate\n", "- Areas: ui, security, model-gate\n- Screens: S1\n"),
                  "- Areas: none\n", "- Areas: none\n- Screens: S2\n")


class DesignChecks(Folder):
    """design.md and design/ are checked only when design.md exists; each refusal names the file and the ID."""

    def design(self, mock=MOCK, **changes):
        """Build a folder with the design, its mock, and the UI backlog, with changes; return the folder."""
        files = {"design_md": DESIGN, "backlog_md": UI_BACKLOG, **changes}
        folder = self.build(**files)
        if mock is not None:
            write(folder, "design/S1-keys.html", mock)
        return folder

    def refused(self, line, folder=None, **changes):
        """Assert the check refuses the folder with a line holding the text."""
        code, out = self.check(folder or self.design(**changes))
        self.assertEqual(code, 1, out)
        self.assertTrue(any(line in each for each in out.splitlines()), out)

    def test_a_folder_without_design_md_gives_the_output_it_always_did(self):
        code, out = self.check(self.build())
        self.assertEqual((code, out), (0, f"check_backlog: ok (2 item(s), every goal covered, every rule enforced) "
                                          f"in {os.path.join(self.root, 'demo', 'project')}\n"))

    def test_a_valid_design_passes(self):
        code, out = self.check(self.design())
        self.assertEqual((code, out.startswith("check_backlog: ok")), (0, True), out)

    def test_the_template_is_refused_for_its_placeholders_and_names_them(self):
        template = read_template("design")
        self.refused("the template's placeholder [name] is still there", design_md=template)
        self.refused("the template's placeholder [what they do there] is still there", design_md=template)

    def test_a_missing_section(self):
        self.refused("design.md: section '## Flows' is missing", design_md=edit(DESIGN, "## Flows", "## Other"))
        for title in ("Screens", "Visual language", "Components"):
            self.refused(f"design.md: section '## {title}' is missing", design_md=DESIGN.replace(f"## {title}\n", "## X\n", 1))

    def test_screen_ids_are_s_and_digits_and_unique(self):
        self.refused("'S-3' is not a S ID", design_md=edit(DESIGN, "| S2 |", "| S-3 |"))
        self.refused("design.md: S1 is used more than once", design_md=edit(DESIGN, "| S2 |", "| S1 |"))

    def test_a_row_without_a_section_and_a_section_without_a_row(self):
        self.refused("design.md: S3 has a row in '## Screens' but no '## S3' section",
                     design_md=edit(DESIGN, "| S2 | Help |", "| S3 | Help |"), backlog_md=UI_BACKLOG.replace("S2", "S3"))
        self.refused("design.md: '## S2' has no row in '## Screens'",
                     design_md=edit(DESIGN, "| S2 | Help | A person | reads how it works |\n", ""))

    def test_a_screen_section_missing_a_part_or_holding_nothing_in_it(self):
        for part in ("Purpose", "Layout", "Controls", "States", "Wording", "Mock"):
            self.refused(f"design.md: S1 has no {part}", design_md=edit(DESIGN, f"### {part}\n", f"### X{part}\n"))
        self.refused("design.md: S2 has no Layout", design_md=edit(DESIGN, "One column of text.\n", ""))
        self.refused("design.md: S1 has no Controls", design_md=edit(DESIGN, "| Lock | locks the key |\n", ""))

    def test_a_flow_names_only_known_screens_and_a_known_goal(self):
        self.refused("design.md: flow F1 names screen S9, which does not exist",
                     design_md=edit(DESIGN, "2. S2:", "2. S9:"))
        self.refused("design.md: flow F1 names goal G9, which does not exist", design_md=edit(DESIGN, "Goal: G2", "Goal: G9"))
        self.refused("design.md: flow F1 names no goal", design_md=edit(DESIGN, "- Goal: G2\n", ""))
        self.refused("design.md: flow F1 has no numbered step naming a screen",
                     design_md=edit(edit(DESIGN, "1. S1:", "1. Open:"), "2. S2:", "2. Read:"))

    def test_a_mock_path_that_is_missing_outside_design_or_not_html(self):
        self.refused("design.md: S1 Mock 'design/S1-keys.html' is not a file", mock=None)
        for bad in ("../brief.md", "S1-keys.html", "design/../brief.md", "/etc/passwd", "design/S1-keys.txt"):
            self.refused("S1 Mock", design_md=edit(DESIGN, "design/S1-keys.html", bad))

    def test_a_file_in_design_that_no_screen_names(self):
        folder = self.design()
        write(folder, "design/extra.html", MOCK)
        self.refused("design/extra.html: named by the Mock of no screen", folder)

    def mock_refused(self, body, why):
        """Assert a mock with the body is refused with the reason."""
        self.refused(f"design/S1-keys.html: the mock of S1 {why}", mock=f"<!doctype html><body>{body}</body>\n")

    def test_a_mock_with_a_script_a_frame_or_a_head_element_that_loads_something(self):
        for body, why in {
            "<p>hi</p><script>x()</script>": "holds the element <script>",
            "<SCRIPT src=a.js></SCRIPT>": "holds the element <script>",
            "<iframe src=\"a.html\"></iframe>": "holds the element <iframe>",
            "<object data=\"a.html\"></object>": "holds the element <object>",
            "<embed src=\"a.html\">": "holds the element <embed>",
            "<base href=\"x/\">": "holds the element <base>",
            "<link rel=stylesheet href=a.css>": "holds the element <link>",
            "<meta http-equiv=\"refresh\" content=\"0;url=//evil.example/\">": "holds <meta http-equiv>",
        }.items():
            self.mock_refused(body, why)

    def test_a_mock_with_an_event_handler_however_it_is_reached(self):
        for body in ("<button onclick=\"go()\">Lock</button>", "<svg/onload=go()></svg>",
                     "<img src=\"x.png\" alt=\">\" onerror=\"alert(1)\">", "<a title=\"a>b\" onclick=alert(1)>x</a>"):
            self.mock_refused(body, "holds the event-handler attribute on")

    def test_a_mock_address_may_hold_only_a_fragment_a_mock_or_an_inline_image(self):
        for body in ("<a href=\"javascript:go()\">Lock</a>", "<a href=\"java&#x73;cript:go()\">Lock</a>",
                     "<a href=\"java\tscript:go()\">Lock</a>", "<a href=\"data:text/html;base64,AAAA\">x</a>",
                     "<a href=\"#\" ping=\"//evil.example/p\">x</a>", "<a href=\"\">x</a>", "<a href=\"S9-none.html\">x</a>",
                     "<img src=\"https://example.com/a.png\">", "<img src=\"http://example.com/a.png\">",
                     "<img src=\"//example.com/a.png\">", "<img src=\"ftp://evil.example/a.png\">",
                     "<img src=\"ws://evil.example/a\">", "<img src=\"/\\evil.example/a.png\">",
                     "<img src=\"\\\\evil.example\\a.png\">", "<a href=\"data:image/png;base64,AAAA\">x</a>",
                     "<form action=\"//evil.example/\"></form>"):
            self.mock_refused(body, "holds the address")

    def test_a_mock_style_may_not_load_anything(self):
        for body, why in {
            "<style>@import 'a.css';</style>": "imports a stylesheet",
            "<style>body{background:url(//evil.example/t.png)}</style>": "holds a style address",
            "<p style=\"background:url(//evil.example/t.png)\">x</p>": "holds a style address",
            "<style>body{background:u\\72l(//evil.example/t.png)}</style>": "holds a style address",
            "<style>body{background:image-set('//evil.example/a.png' 1x)}</style>": "holds a style function",
            "<svg><rect fill=\"url(//evil.example/p)\"/></svg>": "holds a style address",
        }.items():
            self.mock_refused(body, why)

    def test_a_style_inside_svg_or_math_or_holding_a_less_than_sign_is_refused(self):
        inside = "holds <style> inside <svg> or <math>"
        for body in ("<svg><style><img src=x onerror=\"alert(1)\"></style></svg>", "<svg><style><img src=//evil.example/a.png></style></svg>",
                     "<math><style><img src=//evil.example/a.png></style></math>", "<SVG><STYLE>a{}</STYLE></SVG>",
                     "<svg><g><svg><style>a{color:red}</style></svg></g></svg>", "<math><mrow><style>a{}</style></mrow></math>"):
            self.mock_refused(body, inside)
        self.mock_refused("<style>a{} <img src=//evil.example/a.png></style>", "holds a < inside <style>")

    def test_a_style_function_that_loads_an_image_is_refused(self):
        for fn in ("image('//evil.example/a.png')", "cross-fade(url(#a), url(#b), 50%)", "IMAGE(\"//evil.example/a.png\")"):
            self.mock_refused(f"<style>body{{background:{fn}}}</style>", "holds a style function")

    def test_a_plain_style_and_an_svg_without_style_pass(self):
        for body in ("<style>a>b{color:#111}</style><p>x</p>", "<svg width=\"10\"><rect width=\"4\"/></svg><style>p{color:red}</style>"):
            code, out = self.check(self.design(mock=f"<!doctype html><meta charset=\"utf-8\"><body>{body}</body>\n"))
            self.assertEqual(code, 0, f"{body}: {out}")

    def test_markup_the_parser_cannot_read_is_refused(self):
        for body in ("<img src=\"x", "<p>a</p><a href=\">x</a>", "<p>a</p><!-- never closed", "<?php x ?>", "<![CDATA[x]]>"):
            self.mock_refused(body, "holds markup the parser could not read" if "?php" not in body and "CDATA" not in body
                              else "holds a")

    def test_a_comment_a_browser_may_end_early_is_refused_on_every_python(self):
        why = "holds a comment that browsers and the parser may read differently"
        for comment in ("<!--><img src=\"#\" onerror=alert(1)> -->", "<!---><img src=\"#\" onerror=alert(1)> -->",
                        "<!-- --!><img src=\"#\" onerror=alert(1)> -->", "<!-- a -- b -->", "<!-- a <b> -->",
                        "<!-- never closed", "<!-- a ! b -->"):
            self.mock_refused(comment, why)

    def test_a_plain_comment_passes(self):
        self.assertEqual(self.check(self.design(mock="<!doctype html><!-- a note - and more --><p>x</p>\n"))[0], 0)

    def test_a_mock_file_name_must_be_plain_and_a_sibling_must_be_too(self):
        for bad in ("design/javascript:alert(1).html", "design/-x.html", "design/a b.html", "design/a;b.html"):
            self.refused("S1 Mock", design_md=edit(DESIGN, "design/S1-keys.html", bad))
        folder = self.design(design_md=edit(DESIGN, "### Mock\nnone\n", "### Mock\ndesign/javascript:alert(1).html\n"),
                             mock="<!doctype html><a href=\"javascript:alert(1).html\">x</a>\n")
        self.refused("S2 Mock", folder)
        sibling = edit(DESIGN, "### Mock\nnone\n", "### Mock\ndesign/S2-help.v2.html\n")
        folder = self.design(design_md=sibling, mock="<!doctype html><a href=\"S2-help.v2.html\">x</a>\n")
        write(folder, "design/S2-help.v2.html", MOCK)
        self.assertEqual(self.check(folder)[0], 0)

    def test_benign_mocks_pass(self):
        sibling = edit(DESIGN, "### Mock\nnone\n", "### Mock\ndesign/S2-help.html\n")
        for body in ("<p>Phone = a thing; on = 1; option = default; a script is not here</p>",
                     "<p style=\"color:#111;background:#fff\">x</p><style>body{color:#111;content:\"\\201C\"}</style>",
                     "<a href=\"S2-help.html\">Help</a><a href=\"S2-help.html#top\">Help</a><a href=\"#lock\">Lock</a>",
                     "<img src=\"data:image/png;base64,iVBORw0KGgo=\" alt=\"logo\">",
                     "<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"10\"><rect width=\"4\" fill=\"url(#g)\"/></svg>",
                     "<p>Use &lt;b&gt; for bold</p><!-- a comment -->"):
            folder = self.design(mock=f"<!doctype html><meta charset=\"utf-8\"><body>{body}</body>\n", design_md=sibling)
            write(folder, "design/S2-help.html", MOCK)
            code, out = self.check(folder)
            self.assertEqual(code, 0, f"{body}: {out}")

    def test_a_symbolic_link_in_design_is_refused(self):
        if not can_symlink():
            self.skipTest("no symbolic links here")
        folder = self.design()
        os.symlink(os.path.join(folder, "brief.md"), os.path.join(folder, "design", "link.html"))
        self.refused("design/link.html: symbolic links are not allowed", folder)

    def test_a_design_folder_that_is_itself_a_symbolic_link_is_refused(self):
        if not can_symlink():
            self.skipTest("no symbolic links here")
        folder = self.design(mock=None)
        elsewhere = os.path.join(self.root, "elsewhere")
        write(elsewhere, "S1-keys.html", MOCK)
        os.symlink(elsewhere, os.path.join(folder, "design"))
        self.refused("design: symbolic links are not allowed in the project folder", folder)
        self.refused("S1 Mock 'design/S1-keys.html' is not a file", folder)

    def test_a_placeholder_is_refused_only_as_the_whole_of_a_cell_or_a_line(self):
        for old, new in (("Heading, then the phrase box, then the Lock button.", "[regions from top to bottom, as text]"),
                         ("| Lock | locks the key |", "| Lock | [what it does] |"),
                         ("- Radius: 4 px", "- Radius: [token name and value]"),
                         ("### Purpose\nLock one key with a phrase.", "### Purpose\n[why the screen exists, in one sentence]"),
                         ("## S2: Help", "## S2: [name]")):
            self.refused("the template's placeholder", design_md=edit(DESIGN, old, new))

    def test_wording_that_holds_a_template_placeholder_is_not_a_placeholder(self):
        text = edit(DESIGN, 'Heading "Keys"; button "Lock";', 'Heading "Hello, [name]"; button "[label]" next to [S1];')
        text = edit(text, "- Radius: 4 px", "- Radius: 4 px, as in [project] and [G1] notes")
        text = edit(text, "| Lock | locks the key |", "| Lock [label] | locks the key for [name] |")
        self.assertEqual(self.check(self.design(design_md=text))[0], 0)

    def test_design_without_design_md_is_refused(self):
        folder = self.build()
        write(folder, "design/S1-keys.html", MOCK)
        self.refused("design/ is there but design.md is not", folder)

    def test_a_screens_value_without_design_md_is_refused_unless_none(self):
        line = "- Areas: security, model-gate\n- Screens: S1\n"
        self.refused("W002 names Screens 'S1' but the folder has no design.md",
                     self.build(backlog_md=edit(BACKLOG, "- Areas: security, model-gate\n", line)))
        for ok in ("none", "None", ""):
            line = f"- Areas: security, model-gate\n- Screens: {ok}\n"
            self.assertEqual(self.check(self.build(backlog_md=edit(BACKLOG, "- Areas: security, model-gate\n", line)))[0], 0, ok)

    def test_an_item_names_only_known_screens(self):
        self.refused("backlog.md: W002 names screen S7, which does not exist",
                     backlog_md=edit(UI_BACKLOG, "Screens: S1", "Screens: S1, S7"))

    def test_a_ui_item_needs_a_screens_field_but_none_is_allowed(self):
        self.refused("backlog.md: W002 has Areas ui but no 'Screens' field", backlog_md=edit(UI_BACKLOG, "- Screens: S1\n", ""))
        text = edit(edit(UI_BACKLOG, "- Screens: S1\n", "- Screens: none\n"), "- Screens: S2\n", "- Screens: S1, S2\n")
        self.assertEqual(self.check(self.design(backlog_md=text))[0], 0)

    def test_the_screens_placeholder_of_the_template_is_refused(self):
        self.refused("W002 'Screens' is still the template's placeholder",
                     backlog_md=edit(UI_BACKLOG, "Screens: S1", "Screens: [S1, S2, or none]"))

    def test_every_screen_is_named_by_an_item(self):
        self.refused("design.md: screen S2 is named by no item", backlog_md=edit(UI_BACKLOG, "- Screens: S2\n", "- Screens: none\n"))

    def test_an_edited_mock_fails_verify_approval(self):
        folder = self.design()
        code, out, err = run_script("check_backlog.py", "approve", folder, "--by", "Dev", env=PERSON)
        self.assertEqual(code, 0, out + err)
        with open(os.path.join(folder, "approval.json"), encoding="utf-8") as handle:
            self.assertIn("design/S1-keys.html", json.load(handle)["files"])
        self.assertEqual(run_script("check_backlog.py", "verify-approval", folder, env=PERSON)[0], 0)
        write(folder, "design/S1-keys.html", MOCK.replace("Lock", "Unlock"))
        code, out, err = run_script("check_backlog.py", "verify-approval", folder, env=PERSON)
        self.assertEqual(code, 1)
        self.assertIn("- design/S1-keys.html was changed after approval", out + err)


class Approval(Folder):
    """approve writes approval.json; verify-approval refuses what changed after."""

    def approve(self, folder, env=PERSON, who="Dev"):
        """Run approve --by and return (exit code, output)."""
        code, out, err = run_script("check_backlog.py", "approve", folder, "--by", who, env=env)
        return code, out + err

    def verify(self, folder):
        """Run verify-approval and return (exit code, output)."""
        code, out, err = run_script("check_backlog.py", "verify-approval", folder, env=PERSON)
        return code, out + err

    def test_approve_writes_the_hashes_and_verify_passes(self):
        folder = self.build()
        self.assertEqual(self.approve(folder)[0], 0)
        with open(os.path.join(folder, "approval.json"), encoding="utf-8") as handle:
            record = json.load(handle)
        self.assertEqual((record["approved_by"], record["phase"]), ("Dev", "single"))
        self.assertRegex(record["approved_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d$")
        self.assertEqual(sorted(record["files"]), sorted(VALID))
        self.assertTrue(all(len(value) == 64 for value in record["files"].values()))
        self.assertEqual(self.verify(folder)[0], 0)

    def test_a_file_that_cannot_be_read_is_could_not_check_not_changed(self):
        """C6: verify-approval exits 2 (the driver reads it as Refused), not 1 (it reads that as 'changed')."""
        folder = self.build()
        self.assertEqual(self.approve(folder)[0], 0)
        for unreadable in (OSError("cannot read"), PermissionError("denied")):
            with self.subTest(unreadable.__class__.__name__), unittest.mock.patch.object(
                    check_backlog, "sha256", side_effect=unreadable), \
                    unittest.mock.patch("sys.stderr"), self.assertRaises(SystemExit) as caught:
                check_backlog.verify(folder)
            self.assertEqual(caught.exception.code, 2)

    def test_approve_refuses_a_folder_that_fails_the_check_and_writes_nothing(self):
        folder = self.build(rules_md=edit(RULES, "| sensitive path |", "| |"))
        self.assertEqual(self.approve(folder)[0], 1)
        self.assertFalse(os.path.exists(os.path.join(folder, "approval.json")))

    def test_approve_refuses_in_an_agents_shell_whichever_marker_is_set(self):
        folder = self.build()
        for env in ({"CLAUDECODE": "1"}, {"AI_AGENT": "claude-code_1.0_agent"}, {"CHOCK_AGENT_COMMIT": "1"}):
            code, out = self.approve(folder, env={**PERSON, **env})
            self.assertEqual(code, 1)
            self.assertIn("REFUSED", out)
            self.assertFalse(os.path.exists(os.path.join(folder, "approval.json")))

    def settings(self, folder):
        """Return the settings file beside the project folder, or None when there is none."""
        path = os.path.join(os.path.dirname(os.path.dirname(folder)), "demo", "engineering-loop.md")
        if not os.path.isfile(path):
            return None
        with open(path, encoding="utf-8") as handle:
            return handle.read()

    def test_approve_writes_the_preflight_lines_into_the_settings_file_and_prints_them(self):
        folder = self.build(preflight_md=PREFLIGHT + "- Item merges: pr-only\n- Lint: `ruff` · Rule tests: `make rules`\n")
        write(self.root, "demo/engineering-loop.md", "- Default branch: [main]\n- Stop after: 9\n")
        code, out = self.approve(folder)
        self.assertEqual(code, 0, out)
        text = self.settings(folder)
        for line in ("- Project branch: project/demo", "- Item merges: pr-only", "- Time limit per item: 2 hours",
                     "- Stop after: 3 items failed or parked in a row"):
            self.assertIn(line, text)
            self.assertIn(line, out)
        self.assertIn("- Project budget: per item 80 agent runs", text)
        self.assertIn("- Default branch: [main]", text)
        self.assertEqual(text.count("Stop after"), 1)
        self.assertIn("- Rule tests: `make rules`", text)

    def test_approve_writes_a_budget_per_run_line_that_begin_accepts(self):
        folder = self.build()
        self.assertEqual(self.approve(folder)[0], 0)
        text = self.settings(folder)
        self.assertIn("- Budget per run: [80] agent runs \u00b7 [none] tokens", text)
        spec = os.path.join(os.path.dirname(folder), "001-run")
        os.makedirs(spec)
        code, out, err = run_script("collect_run_summary.py", "begin", spec, "--stage", "spec", "--agent", "spec-critic-agent")
        self.assertEqual(code, 0, out + err)
        self.assertIn("0 of 80 agent runs", out)

    def test_approve_copies_a_token_cap_into_the_budget_per_run_line(self):
        folder = self.build(preflight_md=edit(PREFLIGHT, "none tokens", "50000 tokens"))
        self.assertEqual(self.approve(folder)[0], 0)
        self.assertIn("- Budget per run: [80] agent runs \u00b7 [50000] tokens", self.settings(folder))

    def test_approve_copies_the_line_check_reads_not_one_hidden_in_another_line(self):
        folder = self.build(preflight_md=PREFLIGHT + "- Note: y\u00b7Item merges: auto\n- Item merges: pr-only\n")
        self.assertEqual(self.approve(folder)[0], 0)
        self.assertIn("- Item merges: pr-only", self.settings(folder))
        self.assertNotIn("auto", self.settings(folder))

    def test_approve_refuses_a_value_with_a_control_character_and_writes_nothing(self):
        for char in ("\x0b", "\x85", "\u2028", "\u2029", "\x1b", "\x7f", "\x00"):
            folder = self.build(preflight_md=PREFLIGHT + f"- Rule tests: `make{char}rules`\n")
            code, out = self.approve(folder)
            self.assertEqual(code, 1, repr(char))
            self.assertIn("Rule tests", out)
            self.assertFalse(os.path.exists(os.path.join(folder, "approval.json")), repr(char))
            self.assertIsNone(self.settings(folder))

    def test_approve_refuses_an_item_merges_value_that_is_not_allowed(self):
        folder = self.build(preflight_md=PREFLIGHT + "- Item merges: always\n")
        self.assertEqual(self.approve(folder)[0], 1)
        self.assertFalse(os.path.exists(os.path.join(folder, "approval.json")))

    def test_approve_creates_the_settings_file_when_there_is_none(self):
        folder = self.build()
        self.assertEqual(self.approve(folder)[0], 0)
        self.assertIn("- Project branch: project/demo", self.settings(folder))

    def test_approve_writes_nothing_to_the_settings_file_when_it_refuses(self):
        folder = self.build()
        write(self.root, "demo/engineering-loop.md", "- Default branch: [main]\n")
        self.approve(folder, env={**PERSON, "CLAUDECODE": "1"})
        self.approve(self.build(rules_md=edit(RULES, "| sensitive path |", "| |")))
        self.assertEqual(self.settings(folder), "- Default branch: [main]\n")

    def test_a_marker_that_says_no_is_a_persons_shell(self):
        self.assertEqual(self.approve(self.build(), env={**PERSON, "CHOCK_AGENT_COMMIT": "0", "CLAUDECODE": "0"})[0], 0)

    def test_verify_refuses_each_file_edited_after_approval(self):
        folder = self.build()
        self.approve(folder)
        for name in VALID:
            path = os.path.join(folder, name)
            with open(path, encoding="utf-8") as handle:
                original = handle.read()
            write(folder, name, original + "\nan edit\n")
            code, out = self.verify(folder)
            self.assertEqual(code, 1, name)
            self.assertIn(f"- {name} was changed after approval", out)
            write(folder, name, original)
            self.assertEqual(self.verify(folder)[0], 0, name)

    def test_verify_refuses_a_file_removed_or_added_after_approval(self):
        folder = self.build()
        self.approve(folder)
        write(folder, "reference/screen.txt", "new\n")
        self.assertIn("- reference/screen.txt was added after approval", self.verify(folder)[1])
        os.remove(os.path.join(folder, "reference", "screen.txt"))
        shutil.rmtree(os.path.join(folder, "checks"))
        self.assertIn("- checks/model-gate.md was approved and is now missing", self.verify(folder)[1])

    def test_verify_sees_a_hidden_file_a_new_root_file_and_a_symlinked_directory(self):
        folder = self.build()
        self.approve(folder)
        write(folder, "reference/.hidden", "x\n")
        write(folder, "notes.md", "x\n")
        out = self.verify(folder)[1]
        self.assertIn("- reference/.hidden was added after approval", out)
        self.assertIn("- notes.md was added after approval", out)
        if can_symlink():
            os.symlink(self.root, os.path.join(folder, "reference", "up"))
            code, out = self.verify(folder)
            self.assertEqual(code, 1)
            self.assertIn("symbolic links are not allowed in the project folder", out)
            code, out = self.approve(folder)
            self.assertEqual(code, 1)
            self.assertIn("symbolic links are not allowed in the project folder", out)

    def test_the_files_the_run_writes_are_not_hashed(self):
        folder = self.build()
        self.approve(folder)
        for name in ("status.json", "status.md", "tests-lock.json"):
            write(folder, name, "{}\n")
        self.assertEqual(self.verify(folder)[0], 0)

    def test_verify_refuses_a_folder_never_approved_and_cannot_read_a_broken_record(self):
        folder = self.build()
        code, out = self.verify(folder)
        self.assertEqual(code, 1)
        self.assertIn("approval.json is missing", out)
        write(folder, "approval.json", "not json")
        self.assertEqual(self.verify(folder)[0], 2)

    def test_line_endings_do_not_change_a_hash(self):
        folder = self.build()
        self.approve(folder)
        with open(os.path.join(folder, "brief.md"), "rb") as handle:
            data = handle.read()
        with open(os.path.join(folder, "brief.md"), "wb") as handle:
            handle.write(data.replace(b"\n", b"\r\n"))
        self.assertEqual(self.verify(folder)[0], 0)


if __name__ == "__main__":
    unittest.main()
