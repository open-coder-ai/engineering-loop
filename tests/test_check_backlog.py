"""Tests for check_backlog.py: each fault the check lists is refused by name; approve and verify-approval."""
import json
import os
import shutil
import sys
import tempfile
import unittest
import unittest.mock

from helpers import SCRIPTS, assert_linear, can_symlink, run_script, write

sys.path.insert(0, SCRIPTS)
import check_backlog  # noqa: E402
import project_run  # noqa: E402
from helpers import person_only  # noqa: E402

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
        self.assertEqual((code, out.startswith("check_backlog: pass")), (0, True), out)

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

    def test_the_limit_comes_from_the_settings_file_when_it_has_one(self):
        folder = self.build(backlog_md=edit(BACKLOG, "about 4 tasks", "about 9 tasks"))
        write(self.root, "demo/engineering-loop.md", "- Item size limit: [6] Must lines · [10] tasks\n")
        self.assertEqual(self.check(folder)[0], 0)

    def test_a_named_subcommand_or_module_is_not_too_broad(self):
        preflight = PREFLIGHT + (f"- Agent tool: claude 2 · {ALLOWED}"
                                "`git add`, `git commit`, `git push`, `gh pr view`, `python3 -m unittest`, "
                                "`python3 scripts/x.py`, `/usr/bin/git add`, `pytest`, `node tools/x.js`\n")
        self.assertEqual(self.check(self.build(preflight_md=preflight))[0], 0)

    def test_after_reads_the_same_in_the_check_and_the_driver(self):
        found = project_run.parse_backlog(BACKLOG)
        parsed = check_backlog.parse_items(BACKLOG)
        self.assertEqual([(item["id"], item["after"]) for item in found],
                         [(token, check_backlog.after_of(fields)) for token, _, fields, _ in parsed])

    def test_plain_command_prefixes_pass(self):
        preflight = PREFLIGHT + (f"- Agent tool: claude 2 · {ALLOWED}"
                                "`python3 -m unittest`, git status, ./run-tests.sh\n")
        self.assertEqual(self.check(self.build(preflight_md=preflight))[0], 0)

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
        self.assertEqual((code, out), (0, f"check_backlog: pass (2 item(s), the safety checks pass; the reviewers read the rest) "
                                          f"in {os.path.join(self.root, 'demo', 'project')}\n"))

    def test_a_valid_design_passes(self):
        code, out = self.check(self.design())
        self.assertEqual((code, out.startswith("check_backlog: pass")), (0, True), out)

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

    def test_wording_that_holds_a_template_placeholder_is_not_a_placeholder(self):
        text = edit(DESIGN, 'Heading "Keys"; button "Lock";', 'Heading "Hello, [name]"; button "[label]" next to [S1];')
        text = edit(text, "- Radius: 4 px", "- Radius: 4 px, as in [project] and [G1] notes")
        text = edit(text, "| Lock | locks the key |", "| Lock [label] | locks the key for [name] |")
        self.assertEqual(self.check(self.design(design_md=text))[0], 0)

    def test_design_without_design_md_is_refused(self):
        folder = self.build()
        write(folder, "design/S1-keys.html", MOCK)
        self.refused("design/ is there but design.md is not", folder)

    @person_only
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

    @person_only
    def test_approve_writes_the_hashes_and_verify_passes(self):
        folder = self.build()
        self.assertEqual(self.approve(folder)[0], 0)
        with open(os.path.join(folder, "approval.json"), encoding="utf-8") as handle:
            record = json.load(handle)
        self.assertEqual((record["approved_by"], record["phase"]), ("Dev", "single"))
        self.assertRegex(record["approved_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertEqual(sorted(record["files"]), sorted(VALID))
        self.assertTrue(all(len(value) == 64 for value in record["files"].values()))
        self.assertEqual(self.verify(folder)[0], 0)

    @person_only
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
        folder = self.build(preflight_md=PREFLIGHT + "Guard scan: enforce\n")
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

    @person_only
    def test_approve_writes_the_preflight_lines_into_the_settings_file_and_prints_them(self):
        folder = self.build(preflight_md=PREFLIGHT + "- Lint: `ruff` · Rule tests: `make rules`\n")
        write(self.root, "demo/engineering-loop.md", "- Default branch: [main]\n- Stop after: 9\n")
        code, out = self.approve(folder)
        self.assertEqual(code, 0, out)
        text = self.settings(folder)
        for line in ("- Project branch: project/demo", "- Time limit per item: 2 hours",
                     "- Stop after: 3 items failed or parked in a row"):
            self.assertIn(line, text)
            self.assertIn(line, out)
        self.assertIn("- Project budget: per item 80 agent runs", text)
        self.assertIn("- Default branch: [main]", text)
        self.assertEqual(text.count("Stop after"), 1)
        self.assertIn("- Rule tests: `make rules`", text)

    @person_only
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

    @person_only
    def test_approve_copies_a_token_cap_into_the_budget_per_run_line(self):
        folder = self.build(preflight_md=edit(PREFLIGHT, "none tokens", "50000 tokens"))
        self.assertEqual(self.approve(folder)[0], 0)
        self.assertIn("- Budget per run: [80] agent runs \u00b7 [50000] tokens", self.settings(folder))

    @person_only
    def test_approve_no_longer_copies_an_item_merges_line_into_the_settings_file(self):
        folder = self.build(preflight_md=PREFLIGHT + "- Item merges: pr-only\n")
        code, out = self.approve(folder)
        self.assertEqual(code, 0, out)
        self.assertNotIn("Item merges", self.settings(folder))
        self.assertNotIn("Item merges", out)

    @person_only
    def test_approve_copies_the_line_check_reads_not_a_label_hidden_in_another_line(self):
        folder = self.build(preflight_md=PREFLIGHT + "- Note: y\u00b7Time limit per item: 99 hours\n")
        self.assertEqual(self.approve(folder)[0], 0)
        text = self.settings(folder)
        self.assertIn("- Time limit per item: 2 hours", text)
        self.assertNotIn("99 hours", text)

    @person_only
    def test_approve_refuses_a_value_with_a_control_character_and_writes_nothing(self):
        for char in ("\x0b", "\x85", "\u2028", "\u2029", "\x1b", "\x7f", "\x00"):
            folder = self.build(preflight_md=PREFLIGHT + f"- Rule tests: `make{char}rules`\n")
            code, out = self.approve(folder)
            self.assertEqual(code, 1, repr(char))
            self.assertIn("Rule tests", out)
            self.assertFalse(os.path.exists(os.path.join(folder, "approval.json")), repr(char))
            self.assertIsNone(self.settings(folder))

    @person_only
    def test_approve_does_not_refuse_an_item_merges_line_whatever_its_value(self):
        for value in ("always", "auto", "pr-only"):
            folder = self.build(preflight_md=PREFLIGHT + f"- Item merges: {value}\n")
            code, out = self.approve(folder)
            self.assertEqual(code, 0, (value, out))
            self.assertTrue(os.path.exists(os.path.join(folder, "approval.json")))

    @person_only
    def test_a_folder_approved_before_the_setting_went_still_passes_verify_approval_and_approves_again(self):
        folder = self.build(preflight_md=PREFLIGHT + "- Item merges: auto\n")
        write(self.root, "demo/engineering-loop.md", "- Project branch: project/demo\n- Item merges: auto\n")
        self.assertEqual(self.approve(folder)[0], 0)
        self.assertEqual(check_backlog.verify(folder), 0)
        text = self.settings(folder)
        self.assertEqual((text.count("- Item merges: auto"), text.count("Project branch")), (1, 1))
        self.assertEqual(self.approve(folder)[0], 0)

    @person_only
    def test_approve_refuses_a_money_or_time_limit_that_is_not_positive_and_a_broad_command(self):
        for bad in ("project -5 sessions", "project 0 sessions", "project 2.5 sessions"):
            folder = self.build(preflight_md=edit(PREFLIGHT, "project 400 sessions", bad))
            code, out = self.approve(folder)
            self.assertEqual((code, "Budget has no positive" in out), (1, True), (bad, out))
            self.assertFalse(os.path.exists(os.path.join(folder, "approval.json")))
        folder = self.build(preflight_md=PREFLIGHT + "- Per session: -40 turns \u00b7 none usd\n")
        self.assertEqual(self.approve(folder)[0], 1)
        folder = self.build(preflight_md=PREFLIGHT + "- Commands allowed without a prompt: `git`\n")
        code, out = self.approve(folder)
        self.assertEqual((code, "too broad" in out), (1, True), out)

    def refuses_budget(self, preflight, phrase, label):
        """Approve a preflight and assert it is refused with a finding that names phrase, never a traceback."""
        folder = self.build(preflight_md=preflight)
        code, out = self.approve(folder)
        self.assertEqual((code, phrase in out, "Traceback" in out), (1, True, False), (label, out))
        self.assertFalse(os.path.exists(os.path.join(folder, "approval.json")), label)

    @person_only
    def test_approve_refuses_a_budget_number_that_is_not_a_plain_finite_decimal(self):
        googol = "9" * 400
        units = (("project 400 sessions", "{} sessions", "project ", "Budget has no positive number of sessions"),
                 ("none tokens", "{} tokens", "", "Budget has no positive number of tokens"),
                 ("none hours", "{} hours", "", "Budget has no positive number of hours"))
        for old, template, lead, phrase in units:
            for value in ("1e300", "inf", "nan", "1e3", googol):
                self.refuses_budget(edit(PREFLIGHT, old, lead + template.format(value)), phrase, (old, value[:8]))
        for value in ("1e300", "inf", "nan", "1e3", googol):
            if value != googol:  # a whole run count of any length is a plain finite number: bound is the owner's
                self.refuses_budget(edit(PREFLIGHT, "80 agent runs", f"{value} agent runs"),
                                    "positive whole number of agent runs", ("runs", value[:8]))
            self.refuses_budget(edit(PREFLIGHT, "none hours", f"none hours \u00b7 {value} usd"),
                                "Budget has a usd cap", ("usd", value[:8]))
            self.refuses_budget(PREFLIGHT + f"- Per session: {value} turns \u00b7 none usd\n",
                                "Per session has no positive whole number of turns", ("turns", value[:8]))
            self.refuses_budget(PREFLIGHT + f"- Per session: 5 turns \u00b7 {value} usd\n",
                                "Per session has no positive number of usd", ("session usd", value[:8]))

    @person_only
    def test_approve_refuses_a_number_read_as_another_than_the_one_written(self):
        sessions = "project 400 sessions"
        for bad in ("[1/2] sessions", "[1,500] sessions", "[\u22125] sessions"):
            self.refuses_budget(edit(PREFLIGHT, sessions, "project " + bad), "Budget has no positive number of sessions",
                                bad)
        for bad in ("[1,500] tokens", "[1/2] tokens"):
            self.refuses_budget(edit(PREFLIGHT, "none tokens", bad), "Budget has no positive number of tokens", bad)
        for bad in ("[1,5] hours",):
            self.refuses_budget(edit(PREFLIGHT, "none hours", bad), "Budget has no positive number of hours", bad)
        for bad in ("[1/2] usd", "[1,5] usd", "[\u22125] usd"):
            self.refuses_budget(edit(PREFLIGHT, "none hours", f"none hours \u00b7 {bad}"), "Budget has a usd cap", bad)
        for bad in ("[1,5] agent runs", "[3] agent runsx"):
            self.refuses_budget(edit(PREFLIGHT, "80 agent runs", bad), "positive whole number of agent runs", bad)
        for bad in ("[1/2] turns \u00b7 none usd", "[1,5] turns \u00b7 none usd", "5 turns \u00b7 [1/2] usd",
                    "5 turns \u00b7 [\u22125] usd"):
            self.refuses_budget(PREFLIGHT + f"- Per session: {bad}\n", "Per session has no positive", bad)

    @person_only
    def test_approve_accepts_plain_bracketed_and_unbracketed_budget_numbers(self):
        for sessions, tokens, hours, usd in (("[200000]", "[200000]", "[10.5]", "[0.50]"), ("200000", "none", "none", "1"),
                                             ("[400]", "[none]", "[none]", "[none]")):
            text = edit(PREFLIGHT, "per item 80 agent runs \u00b7 project 400 sessions \u00b7 none tokens \u00b7 none hours",
                        f"per item [80] agent runs \u00b7 project {sessions} sessions \u00b7 {tokens} tokens \u00b7 "
                        f"{hours} hours \u00b7 {usd} usd")
            code, out = self.approve(self.build(preflight_md=text + "- Per session: [20] turns \u00b7 [0.50] usd\n"))
            self.assertEqual(code, 0, (sessions, tokens, hours, usd, out))

    @person_only
    def test_approve_refuses_a_word_that_only_starts_with_a_unit(self):
        """project_run.py reads `[1000] tokens2` as 1000 tokens, so approve must not pass what it reads otherwise."""
        for old, unit in (("project 400 sessions", "sessions"), ("none tokens", "tokens"), ("none hours", "hours")):
            for word in (unit + "2", unit + "x", unit + "_"):
                self.refuses_budget(edit(PREFLIGHT, old, f"[1000] {word} \u00b7 [5] {unit}"),
                                    f"Budget has no positive number of {unit}", word)
        for word in ("usd2", "usdx"):
            self.refuses_budget(edit(PREFLIGHT, "none hours", f"none hours \u00b7 [1000] {word} \u00b7 [5] usd"),
                                "Budget has a usd cap", word)
            self.refuses_budget(PREFLIGHT + f"- Per session: 5 turns \u00b7 [1000] {word} \u00b7 [5] usd\n",
                                "Per session has no positive number of usd", word)
        self.refuses_budget(PREFLIGHT + "- Per session: [1000] turns2 \u00b7 [5] turns \u00b7 none usd\n",
                            "Per session has no positive whole number of turns", "turns2")

    @person_only
    def test_the_finding_names_the_word_or_value_it_refused(self):
        for old, text, phrase in (("none tokens", "[1000] tokens2 \u00b7 [5] tokens", "`tokens2` after a value is not the unit"),
                                  ("none tokens", "~5 tokens", "`~5` is not a plain number"),
                                  ("project 400 sessions", "project 1,500 sessions", "`1,500` is not a plain number")):
            self.refuses_budget(edit(PREFLIGHT, old, text), phrase, text)
        self.refuses_budget(edit(PREFLIGHT, "none hours", "none hours \u00b7 $10 usd"), "`$10` is not a plain number", "$")

    @person_only
    def test_prose_that_repeats_a_unit_name_and_values_glued_to_marks_are_accepted(self):
        budget = "per item [80] agent runs \u00b7 project "
        for line in ("[5] sessions \u00b7 [none] tokens \u00b7 [none] hours (sessions are counted per item)",
                     "[5] sessions \u00b7 [100000] tokens (tokens are counted per run) \u00b7 [2] hours",
                     "[5] sessions \u00b7 [none] tokens \u00b7 [none] hours \u00b7 [10] usd (no usdc)",
                     "[5] sessions \u00b7 [none] tokens \u00b7 [none] hours \u00b7 [10] usd (usd)",
                     "[5] sessions \u00b7 [none] tokens \u00b7 [none] hours \u00b7 [10] usd \u00b7 5 \u00b7usd",
                     "[5] sessions \u00b7 [none] tokens \u00b7 [none] hours \u00b7 [10] usd.  Sessions are counted per item.",
                     "5 sessions,100000 tokens,2 hours", "(5 sessions) (100000 tokens) (2 hours)"):
            folder = self.build(preflight_md=edit(PREFLIGHT, "per item 80 agent runs \u00b7 project 400 sessions \u00b7 none tokens "
                                                  "\u00b7 none hours", budget + line))
            code, out = self.approve(folder)
            self.assertEqual((code, "REFUSED" in out), (0, False), (line, out))
        for line in ("[none] turns \u00b7 [none] usd (turns and usd left uncapped)", "20 turns/1.5 usd",
                     "[20] turns \u00b7 [1.5] usd (no usdc, no turns2)"):
            folder = self.build(preflight_md=PREFLIGHT + f"- Per session: {line}\n")
            self.assertEqual(self.approve(folder)[0], 0, line)

    def with_value(self, unit, phrase):
        """Return (preflight text, finding) with phrase written where the value of unit goes."""
        if unit == "turns":
            return PREFLIGHT + f"- Per session: {phrase}\n", unit
        old = {"sessions": "project 400 sessions", "tokens": "none tokens", "hours": "none hours"}
        return edit(PREFLIGHT, old[unit], phrase if unit != "sessions" else "project " + phrase), unit

    @person_only
    def test_approve_refuses_a_bracket_that_is_not_exactly_one_value(self):
        for unit in ("sessions", "tokens", "hours", "turns"):
            for bad in (f"[5]] {unit}", f"[[5]] {unit}"):
                text, _ = self.with_value(unit, bad)
                self.refuses_budget(text, "`[5]]` is not a plain number", bad)
        for bad in ("[5]] usd", "[[5]] usd"):
            self.refuses_budget(edit(PREFLIGHT, "none hours", f"none hours \u00b7 {bad}"),
                                "`[5]]` is not a plain number", bad)
            self.refuses_budget(PREFLIGHT + f"- Per session: 5 turns \u00b7 {bad}\n", "`[5]]` is not a plain number", bad)

    @person_only
    def test_approve_accepts_none_only_as_a_whole_value(self):
        for unit in ("sessions", "tokens", "hours", "turns"):
            for bad in ("snone", "~none", "\u200bnone"):
                for gap in ("", " "):
                    text, _ = self.with_value(unit, f"{bad}{gap}{unit}")
                    self.refuses_budget(text, f"`{bad}` is not a plain number", (unit, bad, gap))
        for bad in ("snone", "~none", "\u200bnone"):
            self.refuses_budget(edit(PREFLIGHT, "none hours", f"none hours \u00b7 {bad} usd"),
                                f"`{bad}` is not a plain number", bad)

    @person_only
    def test_a_dot_mark_and_the_middle_dot_end_a_value_and_zero_runs_are_refused(self):
        self.refuses_budget(edit(PREFLIGHT, "none tokens", "1.,5 tokens"), "`1.,5` is not a plain number", "dot")
        self.refuses_budget(edit(PREFLIGHT, "80 agent runs", "[0] agent runs"), "positive whole number of agent runs", "0")
        for mark in ("\u00b7", ",", "(", "/", ";", ":"):  # a mark between a number and the unit leaves it no value
            self.refuses_budget(edit(PREFLIGHT, "none hours", f"none hours \u00b7 5{mark}usd"), "Budget has a usd cap",
                                mark)
        text = edit(PREFLIGHT, "project 400 sessions \u00b7 none tokens \u00b7 none hours",
                    "project 5 sessions\u00b7100000 tokens\u00b72 hours")
        self.assertEqual(self.approve(self.build(preflight_md=text))[0], 0)

    def test_repeated_units_in_one_unspaced_run_are_read_in_linear_time(self):
        head = "- Budget: per item [80] agent runs \u00b7 "  # no value before the repeats, so every one is looked at
        for unit, count in (("usd,", 40000), ("sessions", 20000), ("5usd", 20000), ("1,", 100000), ("]usd", 50000),
                            ("tokens", 20000), ("hoursusd", 10000), ("turns", 20000)):
            assert_linear(self, lambda n, unit=unit: check_backlog.budget_findings(
                head + unit * n + "\n- Per session: " + unit * n + "\n"), count // 4, unit)

    def test_the_growth_check_fails_a_quadratic_stand_in_and_passes_a_linear_one(self):
        def quadratic(n):  # reads every earlier unit again for each unit, as a backtracking pattern would
            return sum(1 for i in range(n) for j in range(i) if (i + j) % 7 == 0)

        with self.assertRaises(AssertionError) as caught:
            assert_linear(self, quadratic, 700, "quadratic stand-in")
        self.assertIn("quadratic stand-in", str(caught.exception))
        assert_linear(self, lambda n: sum(1 for i in range(n) if i % 7 == 0), 100000, "linear stand-in")

    def test_the_first_well_formed_value_of_a_unit_is_the_one_read_and_prose_after_it_is_not_judged(self):
        lines = ("- Budget: [3] agent runs \u00b7 [5] sessions \u00b7 [100000] tokens \u00b7 [2] hours \u00b7 note: 5 sessions max",
                 "- Budget: [3] agent runs \u00b7 [5] sessions \u00b7 [100000] tokens \u00b7 [2] hours (the 2 hours cover all runs)",
                 "- Budget: [3] agent runs \u00b7 [5] sessions \u00b7 [100000] tokens \u00b7 [2] hours \u00b7 [10] usd (about 5 sessions)",
                 "- Budget: [3] agent runs \u00b7 [5] sessions \u00b7 [none] tokens \u00b7 [5] hours [8] hours",
                 "- Budget: [3] agent runs \u00b7 [5] sessions \u00b7 [none] tokens \u00b7 none hours \u00b7 [5] usd [8] usd")
        for line in lines:
            self.assertEqual(check_backlog.budget_findings(line + "\n- Time limit per item: 1 hours\n"), [], line)
        for unit in ("sessions", "tokens", "hours", "usd", "turns"):
            text = f"[5] {unit} (about 8 {unit}) \u00b7 [8] {unit}"
            self.assertEqual((check_backlog.budget_count(text, unit), project_run.count(text, unit)), (5.0, 5.0), unit)

    @person_only
    def test_a_bracket_with_no_opening_a_mark_before_a_unit_and_any_case_of_none(self):
        for unit in ("sessions", "tokens", "hours", "turns"):
            text, _ = self.with_value(unit, f"x5] {unit}")
            self.refuses_budget(text, "is not a plain number", unit)
        for mark in ("\u00b7", ",", "(", "/", ";", ":"):
            line = f"5 {mark}usd \u00b7 [5] sessions \u00b7 [none] tokens \u00b7 [none] hours \u00b7 [10] usd"
            self.assertEqual(check_backlog.budget_findings(f"- Budget: [3] agent runs \u00b7 {line}\n"), [], mark)
        for spelling in ("None", "NONE", "[None]", "[NONE]"):
            line = f"[3] agent runs \u00b7 [5] sessions \u00b7 {spelling} tokens \u00b7 {spelling} hours \u00b7 {spelling} usd"
            self.assertEqual(check_backlog.budget_findings(f"- Budget: {line}\n- Per session: {spelling} turns \u00b7 "
                                                           f"{spelling} usd\n"), [], spelling)
        colon = "- Budget: [3] agent runs \u00b7 5 sessions:100000 tokens:2 hours\n"
        self.assertEqual(check_backlog.budget_findings(colon), [])

    def test_a_long_unbroken_word_in_a_budget_line_is_read_in_linear_time(self):
        def words(word):
            return lambda n: check_backlog.budget_findings(
                f"- Budget: per item [80] agent runs \u00b7 project {word * n} sessions \u00b7 {word * n} tokens \u00b7 none hours"
                f"\n- Per session: {word * n} turns \u00b7 {word * n} usd\n")

        for word in ("a", "9", "]", "["):
            assert_linear(self, words(word), 10000, word)
            self.assertTrue(words(word)(40000), word)
        shapes = (lambda n: "-1" + " " * n, lambda n: "-" + " " * n + "[1", lambda n: "-[ " + "1" * n, lambda n: "-" * n)
        for shape in shapes:
            def read(n, shape=shape):
                return check_backlog.budget_findings(
                    f"- Budget: per item [80] agent runs \u00b7 project 5 sessions \u00b7 {shape(n)} tokens \u00b7 none hours\n")

            assert_linear(self, read, 100000, shape(3)[:5])
            self.assertTrue(read(400000), shape(3)[:5])

    def test_a_number_approve_accepts_is_the_number_project_run_reads(self):
        for unit in ("sessions", "tokens", "hours", "usd", "turns"):
            for text in (f"[200000] {unit}", f"10.5 {unit}", f"[0.50] {unit}", f"none {unit}", f"x [7] {unit} \u00b7 y"):
                self.assertEqual(check_backlog.budget_count(text, unit), project_run.count(text, unit), text)

    def test_the_settings_file_gets_the_token_cap_as_it_was_typed(self):
        base = "- Budget: per item [80] agent runs \u00b7 project [5] sessions \u00b7 {} tokens \u00b7 none hours\n"
        for typed, written in (("[9007199254740993]", "9007199254740993"), ("[500.0]", "500"), ("[none]", "none"),
                               ("[" + "9" * 5000 + "]", "9" * 5000)):
            lines, _ = check_backlog.settings_lines(base.format(typed))
            self.assertEqual(lines[-1], ("Budget per run", f"[80] agent runs \u00b7 [{written}] tokens"), typed[:20])

    @person_only
    def test_approve_refuses_a_run_count_too_long_to_read_as_a_number(self):
        self.refuses_budget(edit(PREFLIGHT, "80 agent runs", "9" * 5000 + " agent runs"),
                            "positive whole number of agent runs", "5000 digits")

    @person_only
    def test_approve_accepts_ordinary_budget_numbers(self):
        for sessions, tokens, hours, usd in (("1", "none", "none", "none"), ("10.5", "200", "1", "none"),
                                             ("200", "200", "none", "10.5"), ("400", "none", "none", "1")):
            text = edit(PREFLIGHT, "project 400 sessions \u00b7 none tokens \u00b7 none hours",
                        f"project {sessions} sessions \u00b7 {tokens} tokens \u00b7 {hours} hours \u00b7 {usd} usd")
            if "." in sessions:
                self.refuses_budget(text, "Budget has no positive number of sessions", sessions)
                continue
            code, out = self.approve(self.build(preflight_md=text + "- Per session: 20 turns \u00b7 1 usd\n"))
            self.assertEqual(code, 0, (sessions, tokens, hours, usd, out))

    @person_only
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

    @person_only
    def test_a_marker_that_says_no_is_a_persons_shell(self):
        self.assertEqual(self.approve(self.build(), env={**PERSON, "CHOCK_AGENT_COMMIT": "0", "CLAUDECODE": "0"})[0], 0)

    @person_only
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

    @person_only
    def test_verify_refuses_a_file_removed_or_added_after_approval(self):
        folder = self.build()
        self.approve(folder)
        write(folder, "reference/screen.txt", "new\n")
        self.assertIn("- reference/screen.txt was added after approval", self.verify(folder)[1])
        os.remove(os.path.join(folder, "reference", "screen.txt"))
        shutil.rmtree(os.path.join(folder, "checks"))
        self.assertIn("- checks/model-gate.md was approved and is now missing", self.verify(folder)[1])

    @person_only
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

    @person_only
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

    @person_only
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
