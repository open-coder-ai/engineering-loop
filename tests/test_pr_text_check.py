"""Tests for pr_text_check.py: a pull-request body is checked for secret shapes and home-folder paths."""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from helpers import SCRIPTS, run_script, write

sys.path.insert(0, SCRIPTS)
import pr_text_check  # noqa: E402
from guard_checks import secrets  # noqa: E402
from loop_md import MAX_BYTES  # noqa: E402

SCRIPT = "pr_text_check.py"
SECRET = "secrets/credential-pattern"
HOME = "local/home-folder-path"
ATTRIBUTION = "text/agent-attribution"


def token():
    """Return a made-up GitHub-token-shaped value, built at run time so no secret shape is in the source."""
    return "gh" + "p_" + "Ab1" * 12


def cloud_key():
    """Return a made-up cloud-key-shaped value, built at run time."""
    return "AK" + "IA" + "Q" * 16


def model_trailer():
    """Return a trailer naming a model, built at run time so the whole line is not in the source."""
    return "Co-Authored" + "-By: " + "Clau" + "de Son" + "net 5 <noreply@" + "anthro" + "pic.com>"


def session_link():
    """Return a link to an agent session with an all-zero id, built at run time."""
    return "https://" + "claude" + ".ai/code/" + "session_" + "0" * 24


TRAILER = "Co-Authored" + "-By"
CLEAN = "no secret-shaped value, home-folder path or agent attribution found"
WORDS = ["Claude", "Gemini", "Opus", "Haiku", "Sonnet", "Copilot", "Codex", "GPT"]
SURNAMES = ["Monet", "Smith", "Jones", "Tanaka", "Okafor", "Lindqvist", "Reyes", "Park"]
PEOPLE = ["Claude Monet", "Gemini Smith", "Opus Jones", "Haiku Tanaka", "Ada Lovelace", "Sonnet Park", "Fable Reyes"]
CAUGHT = [
    TRAILER + ": Clau" + "de Son" + "net 5.5 <noreply@" + "anthropic.com>",
    TRAILER + ": Pat Doe <noreply@" + "ANTHROPIC.COM>",
    TRAILER + ": Pat Doe <noreply@" + "openai.com>",
    TRAILER + ": Clau" + "de",
    TRAILER + ": Clau" + "de Op" + "us 4.5 (1M context) <x@example.org>",
    TRAILER + ": GP" + "T-5 <x@example.org>",
    TRAILER + ": Gemi" + "ni Pro <x@example.org>",
    TRAILER + ": Cop" + "ilot",
    TRAILER + ": Son" + "net 5 <x@example.org>",
    "claude" + ".ai/code/" + "session_" + "0" * 24,
    "www." + "claude" + ".com/code/" + "cse_" + "0" * 24,
    "https://" + "claude" + ".ai/code/" + "0" * 24,
    "https://" + "claude" + ".ai/share/" + "0" * 24,
    "https://" + "claude" + ".ai/chat/" + "0" * 24,
    "chatgpt" + ".com/share/" + "0" * 24,
    "https://" + "chatgpt" + ".com/c/" + "0" * 24,
    TRAILER + ": GP" + "T-4o <x@example.org>",
    TRAILER + ": gp" + "t-4o-mini",
    TRAILER + ": Git" + "Hub Cop" + "ilot <x@example.org>",
    TRAILER + ": GITHUB COP" + "ILOT",
    "https://chat." + "openai" + ".com/share/" + "0" * 24,
    "https://" + "claude" + ".ai/chat/" + "0123abcd-4567-89ef-0123-456789abcdef",  # a real id is a UUID
    "https://" + "claude" + ".com/share/" + "0123abcd-4567-89ef-0123-456789abcdef",
    TRAILER + ": " + "Clau" + "de AI",  # a model named without the vendor's address
    TRAILER + ": " + "Clau" + "de Agent <x@example.org>",
    TRAILER + ": " + "Clau" + "de Code Agent",
    TRAILER + ": " + "Anthro" + "pic Clau" + "de <x@example.org>",
    TRAILER + ": " + "anthro" + "pic-code-agent[bot]",
    TRAILER + ": " + "Gemi" + "ni Assistant",
    "https://" + "claude" + ".ai/session_" + "01AbC",  # a short session id is still refused, as on base
    "https://" + "claude" + ".ai/session/" + "01AbC",
]
# A trailer folded over two lines: the value starts on an indented line after the trailer word.
FOLDED_CAUGHT = [
    TRAILER + ":\n  " + "Clau" + "de Son" + "net 5 <noreply@" + "anthropic.com>",
    TRAILER + ": " + "Clau" + "de Son" + "net 5\n\t<noreply@" + "anthropic.com>",
    TRAILER + ":\n " + "Clau" + "de AI",
    # refused on the trailer line alone; a continuation must never lift the refusal
    TRAILER + ": <Clau" + "de Son" + "net 5> <noreply@" + "anthropic.com>\n  see below",
    TRAILER + ": Clau" + "de Son" + "net 5 <noreply@" + "anthropic.com>\n  - a nested list line",
    TRAILER + ": Clau" + "de Son" + "net 5 <noreply@" + "anthropic.com>\n    * another item",
]
FOLDED_PASSING = [
    TRAILER + ":\n  Ada Lovelace <ada@example.org>",
    TRAILER + ": Ada Lovelace\n  <ada@example.org>",
    TRAILER + ":\n",  # nothing folded under it
    TRAILER + ":\nThe model of the order is a state machine.",  # next line is not indented: not a continuation
]


TRAPS = [f"{TRAILER}: {first} {last}" for first in WORDS for last in ("Monet", "Smith", "3rd", "Team", "Weber", "Park")] + [
    TRAILER + ": Claude 2 Smith", TRAILER + ": Claude Max Weber", TRAILER + ": GitHub", TRAILER + ": GitHub Smith",
    TRAILER + ": Opus 5 Jones", TRAILER + ": Sonnet", TRAILER + ": Ada Lovelace <ada@" + "claude" + ".example.org>",
    TRAILER + ": Clau" + "de Dupont <clau" + "de@example.com>", TRAILER + ": Clau" + "de Monet",
    TRAILER + ": Anthro" + "pic Smith", TRAILER + ": Agent Smith", TRAILER + ": Clau" + "de Aiello",
    TRAILER + ": Gemi" + "ni Botha"]
NOT_SESSIONS = [  # links to the product's chat page, not to a session
    "https://" + "claude" + ".com/chat/new",
    "https://" + "claude" + ".ai/chat/new?q=hello",
    "https://" + "claude" + ".ai/chat/",
    "https://" + "claude" + ".ai/share/new",
    "https://" + "claude" + ".ai/chat/recents",
]
HOSTILE = {  # name: line of 100 KB meant to make a pattern or the name parser slow
    "versions after a family word": TRAILER + ": Gemi" + "ni" + " 1.1.1." * 14300,
    "tier words after a family word": TRAILER + ": Gemi" + "ni" + " Pro" * 25000,
    "a long name": TRAILER + ": " + "x" * 100000,
    "an open angle bracket": TRAILER + ": " + "<" * 100000,
    "a long run of spaces then an address": TRAILER + ":" + " " * 100000 + "<>",
    "markers before the trailer word": ">" * 100000 + TRAILER,
    "a long id": "claude" + ".ai/code/" + "a" * 100000,
    "repeated scheme and host starts": "https://" * 12500 + "claude" + ".ai",
    "repeated www": "www." * 25000,
    "a long share id": "chatgpt" + ".com/share/" + "a" * 100000,
}
PROBE = "import sys, pr_text_check; pr_text_check.attribution_hit(sys.stdin.read())"


class PrTextCheck(unittest.TestCase):
    """The script against body files in a temporary folder."""

    def setUp(self):
        """Make a folder for the body files."""
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def check(self, text, name="body.md"):
        """Write a body file and return the script's (exit code, stdout, stderr) on it."""
        return run_script(SCRIPT, write(self.folder.name, name, text))

    def test_a_secret_shaped_value_is_named_by_line_and_rule_never_by_its_text(self):
        value = token()
        code, out, _ = self.check(f"## Summary\n\nFixed the login.\nThe token is {value} for now.\n")
        self.assertEqual(code, 1)
        self.assertIn(f"line 4: {SECRET}", out)
        self.assertNotIn(value, out)
        self.assertNotIn(value[4:12], out)

    def test_a_value_too_short_for_the_shape_passes(self):
        code, out, _ = self.check(f"## Summary\n\nThe token is {token()[:20]} for now.\n")
        self.assertEqual((code, out.strip()), (0, "no secret-shaped value, home-folder path or agent attribution found"))

    def test_a_home_folder_path_is_named_and_its_user_name_never_printed(self):
        for path in ("/home/alice/work/app/main.py", "/Users/alice/work/app", "C:\\Users\\alice\\work",
                     "C:/Users/alice/work", "/c/Users/alice/work", "/var/home/alice/.config/app",
                     "C:\\\\Users\\\\alice\\\\x"):
            with self.subTest(path=path):
                code, out, _ = self.check(f"Ran the tests.\nThe log is at `{path}`.\n")
                self.assertEqual(code, 1)
                self.assertIn(f"line 2: {HOME}", out)
                self.assertNotIn("alice", out)
                self.assertNotIn(".config", out)

    def test_a_near_identical_path_that_names_no_home_folder_passes(self):
        for path in ("~/work/app/main.py", "/usr/home/alice/x", "https://example.org/home/alice/x",
                     "fx/home/hook-seen.json", "/home/<you>/work", "/Users/$USER/work", "C:\\Users\\...\\x",
                     "/c/Users/<u>/Work", "D:\\work\\spec", "/homepage/alice", "/root", "/root/", "/rooted/x",
                     "/home/", "/var/home2/alice"):
            with self.subTest(path=path):
                code, out, _ = self.check(f"Ran the tests.\nThe log is at `{path}`.\n")
                self.assertEqual((code, out.strip()), (0, "no secret-shaped value, home-folder path or agent attribution found"))

    def test_every_hit_is_listed_in_line_order_with_both_rules_on_one_line(self):
        lines = ["intro"] * 600
        lines[0] = f"key {cloud_key()}"
        lines[299] = f"/home/alice/x and {token()}"
        lines[599] = "/Users/bob/notes"
        code, out, _ = self.check("\n".join(lines) + "\n")
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines(), [f"line 1: {SECRET}", f"line 300: {HOME}", f"line 300: {SECRET}",
                                            f"line 600: {HOME}", "4 hit(s)"])

    def test_crlf_and_cr_endings_keep_the_line_numbers(self):
        for ending in ("\r\n", "\r"):
            with self.subTest(ending=repr(ending)):
                code, out, _ = self.check(ending.join(["a", "b", "/home/alice/x", "c"]))
                self.assertEqual((code, out.splitlines()[0]), (1, f"line 3: {HOME}"))

    def test_the_secret_shapes_are_the_guards_list_and_scanner(self):
        self.assertIs(pr_text_check.secret_lines, secrets.secret_lines)
        with open(os.path.join(SCRIPTS, SCRIPT), encoding="utf-8") as handle:
            source = handle.read()
        self.assertNotIn("re.compile(", source)  # no copy of a pattern: both come from the guardrails data folder
        self.assertEqual(pr_text_check.compiled(pr_text_check.HOME_FILE).pattern,
                         "\n".join(pr_text_check.data(pr_text_check.HOME_FILE)["pattern_lines"]))
        self.assertEqual(pr_text_check.data(pr_text_check.HOME_FILE)["rule"], HOME)
        self.assertNotIn("open(", source)
        code, out, _ = self.check(f"The key is {cloud_key()}.\n")
        self.assertEqual((code, out.splitlines()[0]), (1, f"line 1: {SECRET}"))

    def test_a_file_over_the_size_cap_is_not_checked(self):
        code, out, err = self.check("a" * (MAX_BYTES + 1))
        self.assertEqual((code, out), (2, ""))
        self.assertIn("cannot check", err)
        self.assertIn("over 2 MB", err)

    def test_a_missing_file_a_directory_and_bytes_that_are_not_utf8_cannot_be_checked(self):
        bad = os.path.join(self.folder.name, "bad.md")
        with open(bad, "wb") as handle:
            handle.write(b"ok\n\xff\xfe /home/alice/x\n")
        for path in (os.path.join(self.folder.name, "missing.md"), self.folder.name, bad):
            with self.subTest(path=os.path.basename(path)):
                code, out, err = run_script(SCRIPT, path)
                self.assertEqual((code, out), (2, ""))
                self.assertIn("error:", err)

    def test_a_scan_past_its_deadline_stops_as_cannot_check(self):
        with self.assertRaises(SystemExit) as stopped, contextlib.redirect_stderr(io.StringIO()) as err:
            pr_text_check.hits("a\n" * 10, time.monotonic() - 1)
        self.assertIn("cannot check", err.getvalue())
        self.assertEqual(stopped.exception.code, 2)

    def test_hostile_input_at_the_size_cap_ends_inside_the_time_limit(self):
        seed = "api_" + "key="
        text = (seed * (MAX_BYTES // len(seed)))[:MAX_BYTES - 1]
        ticks = iter(range(0, 1000, 4))  # a clock that moves 4 s per reading: the deadline passes at the 4th piece
        scanned = mock.patch.object(pr_text_check, "secret_lines", wraps=secrets.secret_lines)
        with scanned as counted, self.assertRaises(SystemExit) as stopped, contextlib.redirect_stderr(io.StringIO()):
            pr_text_check.hits(text, pr_text_check.MAX_SECONDS, clock=lambda: next(ticks))
        self.assertEqual(stopped.exception.code, 2)
        self.assertEqual(counted.call_count, 3)  # read before each piece: never a piece after the deadline
        self.assertEqual(pr_text_check.hits(text[:65536], 0, clock=lambda: 0), [])

    def test_a_home_folder_in_an_ordinary_form_is_reported(self):
        for path in ("file:///home/alice/x", "file:///Users/alice/x", "/mnt/c/Users/alice/x", "/mnt/c/users/alice/x",
                     "\\\\wsl$\\Ubuntu\\home\\alice\\x", "\\\\wsl.localhost\\Ubuntu\\home\\alice\\x",
                     "gcc -I/home/alice/include", "ld -L/home/alice/lib", "/home/\u00e9lodie/x", "/var/home/alice/x",
                     "file:///C:/Users/alice/x", "PATH=/usr/bin:/home/alice/bin", "/home/alice", "cd /home/alice",
                     "HOME=/home/alice", "ls /Users/alice", "C:\\Users\\alice", "/home/alice/",
                     "/Users/alice smith/Documents", "x \u200b/home/alice/x", "/home/al\u200bice/x",
                     "head /home/alice/log.txt", "patch /home/alice/x.diff", "to get /home/alice/.ssh/id_rsa",
                     "delete /home/alice/.cache", "options /Users/alice/x", "logs live in /home/alice."):
            with self.subTest(path=path):
                code, out, _ = self.check(f"Built it.\n{path}\n")
                self.assertEqual((code, out.splitlines()[0]), (1, f"line 2: {HOME}"))
                self.assertNotIn("alice", out)

    def test_a_generic_account_a_bare_folder_a_route_or_root_is_not_reported(self):
        for path in ("/home/runner/work/app/app/x.py", "/Users/runner/work/a/b", "C:\\Users\\runneradmin\\AppData",
                     "WORKDIR /home/node/app", "/home/vscode/.cache/pip", "/home/linuxbrew/.linuxbrew/bin/brew",
                     "/root/app", "/root/.cache/pip", "/home/user/project", "/home/username/.config", "/home/you/bin",
                     "/home/xxx/x", "/home/USER/x", "/home/NAME", "/Users/Shared/tools", "C:\\Users\\Public\\Desktop",
                     "C:\\Users\\Default\\AppData", "GET /home/dashboard", "/home/index", "PATCH /Users/2819c223",
                     "GET /home/alice/settings", "curl -X POST /Users/alice/x", "/home/${USER}/x", "/home/{user}/x",
                     "C:\\Users\\%USERNAME%\\x", "/home/*/x", "/Users/[name]/x", "src/home/alice/x",
                     "/home/git/repos", "/home/admin/x", "/home/vagrant/x", "/home/pi/x", "/home/jovyan/work",
                     "/home/appuser/x", "/home/builder/x", "/home/ci/x", "/home/deploy/x", "/home/postgres/x",
                     "/home/www-data/x", "/Users/new/x", "logs live in /home/user."):
            with self.subTest(path=path):
                code, out, _ = self.check(f"Built it.\n{path}\n")
                self.assertEqual((code, out.strip()), (0, "no secret-shaped value, home-folder path or agent attribution found"))

    def test_a_placeholder_home_name_is_not_reported_but_a_real_name_beside_it_is(self):
        names = ("nonroot", "build", "distiller", "vsts", "agent", "dev", "guest", "nobody", "x", "u")
        paths = [f"{prefix}{name}{tail}" for name in names for prefix, tail in (
            ("/home/", ""), ("/home/", "/.aws"), ("/Users/", ""), ("C:/Users/", ""), ("C:\\Users\\", ""))]
        paths += ["C:\\Users\\First Last", "C:/Users/First Last", "C:\\Users\\First Last\\x", "/home/First Last/.aws"]
        for path in paths:
            with self.subTest(path=path):
                code, out, _ = self.check(f"Built it.\n{path}\n")
                self.assertEqual((code, out.strip()), (0, "no secret-shaped value, home-folder path or agent attribution found"))
        for name in ("builder2", "devon", "xavier", "ugo", "agents", "guesthouse", "Firstname Lastname"):
            with self.subTest(name=name):
                code, out, _ = self.check(f"Built it.\n/home/{name}/x\n")
                self.assertEqual((code, out.splitlines()[0]), (1, f"line 2: {HOME}"))

    def test_a_windows_name_with_a_capitalised_second_word_is_a_person_and_is_reported(self):
        for path in ("C:\\Users\\Dev Patel", "C:/Users/Dev Patel", "C:\\Users\\First Smith", "C:\\Users\\Agent Smith",
                     "C:\\Users\\Guest Account", "C:\\Users\\Build Admin", "C:\\Users\\Nobody Special",
                     "C:\\Users\\X Ae", "C:\\Users\\Dev Patel is here"):
            with self.subTest(path=path):
                code, out, _ = self.check(f"Built it.\n{path}\n")
                self.assertEqual((code, out.splitlines()[0]), (1, f"line 2: {HOME}"))

    def test_a_placeholder_name_followed_by_ordinary_words_is_not_a_spaced_name(self):
        for text in ("/home/runner is the default", "/home/user and /home/node", "/home/node app",
                     "/home/runner works", "see /Users/runner for logs", "C:\\Users\\Public is shared"):
            with self.subTest(text=text):
                code, out, _ = self.check(f"Built it.\n{text}\n")
                self.assertEqual((code, out.strip()), (0, "no secret-shaped value, home-folder path or agent attribution found"))

    def test_every_upper_case_method_makes_the_path_after_it_a_route_and_a_lower_case_one_does_not(self):
        for method in ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"):
            with self.subTest(method=method):
                code, out, _ = self.check(f"Called it.\n{method} /home/alice/x\n{method} /Users/alice\n")
                self.assertEqual((code, out.strip()), (0, "no secret-shaped value, home-folder path or agent attribution found"))
                code, out, _ = self.check(f"Called it.\n{method.lower()} /home/alice/x\n")
                self.assertEqual((code, out.splitlines()[0]), (1, f"line 2: {HOME}"))

    def test_a_key_name_and_a_long_run_of_spaces_ends_inside_the_time_limit(self):
        names = ("passwd", "password", "passphrase", "api_key", "secret_key", "access_token", "auth_token", "db_passwd")
        text = "".join(f"{name}:" + " " * 8000 + "\n" for name in names)
        limit = secrets.data("secret_patterns.json")["max_line"]
        got = list(pr_text_check.pieces(text.split("\n"), limit))
        self.assertEqual(len(got), 8)  # one line per piece: the shared pattern never runs on more than max_line
        self.assertTrue(all(len(piece) <= limit for _, piece in got))
        ticks = iter(range(0, 1000, 6))
        with mock.patch.object(pr_text_check, "secret_lines", return_value=[]) as counted, \
                self.assertRaises(SystemExit) as stopped, contextlib.redirect_stderr(io.StringIO()) as err:
            pr_text_check.hits(text, pr_text_check.MAX_SECONDS, clock=lambda: next(ticks))
        self.assertEqual((stopped.exception.code, counted.call_count), (2, 2))
        self.assertIn("cannot check", err.getvalue())

    def test_pieces_are_bounded_and_a_value_across_a_window_edge_of_a_long_line_is_found(self):
        limit = secrets.data("secret_patterns.json")["max_line"]
        lines = ["x" * 20000, "short", "y" * 100]
        got = list(pr_text_check.pieces(lines, limit))
        self.assertTrue(all(len(piece) <= limit for _, piece in got))
        self.assertEqual([first for first, _ in got], [1, 1, 1, 2])
        line = "a " * ((limit - 20) // 2) + token() + " b" * 3000  # across the first window's end
        code, out, _ = self.check(f"intro\n{line}\n")
        self.assertEqual((code, out.splitlines()[0]), (1, f"line 2: {SECRET}"))

    def test_what_the_guard_finds_on_a_long_line_is_found_here(self):
        value = "Qz7" + "kLm9" * 4
        for name, line in (("key, 2100 spaces, value", "pass" + "wd:" + " " * 2100 + value),
                           ("token with a 2030-character payload",
                            "ey" + "J" + "hbGciOiJIUzI1NiJ9." + "eyJzdWIiOi" + "A" * 2020 + ".sig_" + "x" * 20)):
            with self.subTest(case=name):
                self.assertTrue(secrets.secret_lines(pr_text_check.ChangedFile("b", None, line, "added")))
                self.assertEqual(pr_text_check.hits(f"intro\n{line}\n", 0, clock=lambda: 0), [(2, SECRET)])

    def test_the_deadline_is_read_once_more_after_the_last_piece(self):
        readings = iter([0, pr_text_check.MAX_SECONDS + 1])  # before the only piece, then after the loop
        with self.assertRaises(SystemExit) as stopped, contextlib.redirect_stderr(io.StringIO()):
            pr_text_check.hits("one short line\n", pr_text_check.MAX_SECONDS, clock=lambda: next(readings))
        self.assertEqual(stopped.exception.code, 2)

    def test_a_model_trailer_or_an_agent_session_link_is_named_by_line_and_rule_never_by_its_text(self):
        for name, line in (("model trailer", model_trailer()), ("lower case, quoted", "> " + model_trailer().lower()),
                           ("session link", f"Details: {session_link()}"), ("link in a list", f"- [run]({session_link()})")):
            with self.subTest(case=name):
                code, out, _ = self.check(f"## Summary\n\nFixed it.\n{line}\n")
                self.assertEqual((code, out.splitlines()[0]), (1, f"line 4: {ATTRIBUTION}"))
                self.assertNotIn("0" * 8, out)
                self.assertNotIn("Clau", out)

    def test_each_form_of_model_trailer_and_agent_link_is_refused(self):
        for line in CAUGHT:
            with self.subTest(line=line):
                self.assertEqual(pr_text_check.hits(f"intro\n{line}\n", 0, clock=lambda: 0), [(2, ATTRIBUTION)])

    def test_a_near_identical_text_that_names_no_model_and_no_session_passes(self):
        for name, line in (("human co-author", TRAILER + ": Ada Lovelace <ada@example.org>"),
                           ("home page", "See https://" + "claude" + ".ai/ for the product."),
                           ("docs link", "Docs: https://" + "docs.claude" + ".com/en/home"),
                           ("code page without an id", "Open https://" + "claude" + ".ai/code to start."),
                           ("a longer host", "See https://" + "evilclaude" + ".ai/chat/abc"),
                           ("the word model in prose", "The model of the order is a state machine; no co-author here."),
                           ("trailer word in prose", "We no longer add a Co-Authored" + "-By line for tools."),
                           ("session word in prose", "The login session expires after an hour.")):
            with self.subTest(case=name):
                code, out, _ = self.check(f"## Summary\n\n{line}\n")
                self.assertEqual((code, out.strip()), (0, CLEAN))

    def test_a_human_co_author_whose_name_or_address_holds_a_model_word_passes(self):
        lines = [f"{TRAILER}: {name} <{mail}>" for name in PEOPLE for mail in ("pat@example.org", "pat@" + "claude" + "-fans.org")]
        lines += [f"{TRAILER}: {first} {last} <{first.lower()}@example.org>" for first in WORDS for last in SURNAMES]
        lines += ["Reviewed " + "by Claude Monet", "Thanks to Gemini Smith for the review."]
        self.assertGreaterEqual(len(lines), 70)
        refused = [line for line in lines if pr_text_check.attribution_hit(line)]
        self.assertEqual(refused, [])

    def test_a_co_author_whose_first_name_alone_is_claude_and_has_an_own_address_is_a_person(self):
        name = "Clau" + "de"
        people = [f"{TRAILER}: {name} <{name.lower()}@example.com>", f"{TRAILER}:  {name}  <c.d@example.org>",
                  f"{TRAILER}: {name} <123+cdupont@users.noreply.github.com>"]
        self.assertEqual([line for line in people if pr_text_check.attribution_hit(line)], [])
        models = [f"{TRAILER}: {name}", f"{TRAILER}: {name} <>", f"{TRAILER}: {name} <noreply@" + "anthropic.com>",
                  f"{TRAILER}: {name} <" + name.lower() + "@anthropic.com>",
                  f"{TRAILER}: {name} <bot@" + "openai.com>", f"{TRAILER}: {name} (Opus 4.1) <x@example.org>",
                  f"{TRAILER}: {name}[bot] <1+x@users.noreply.github.com>",
                  f"{TRAILER}: {name} <1+{name.lower()}[bot]@users.noreply.github.com>",
                  f"{TRAILER}: {name} 4 <x@example.org>"]
        self.assertEqual([line for line in models if not pr_text_check.attribution_hit(line)], [])

    def test_a_link_to_the_chat_page_is_not_a_session_and_passes(self):
        refused = [line for line in NOT_SESSIONS if pr_text_check.attribution_hit(line)]
        self.assertEqual(refused, [])

    def test_a_model_trailer_folded_over_two_lines_is_refused_at_the_trailer_line(self):
        for folded in FOLDED_CAUGHT:
            with self.subTest(folded=folded):
                self.assertEqual(pr_text_check.hits(f"intro\n{folded}\ntail\n", 0, clock=lambda: 0), [(2, ATTRIBUTION)])
                self.assertTrue(pr_text_check.attribution_hit(folded))

    def test_a_human_trailer_folded_over_two_lines_passes(self):
        for folded in FOLDED_PASSING:
            with self.subTest(folded=folded):
                self.assertEqual(pr_text_check.hits(f"intro\n{folded}\ntail\n", 0, clock=lambda: 0), [])
                self.assertFalse(pr_text_check.attribution_hit(folded))

    def test_a_name_that_is_no_model_passes_whatever_words_it_holds(self):
        refused = [line for line in TRAPS if pr_text_check.attribution_hit(line)]
        self.assertGreaterEqual(len(TRAPS), 51)
        self.assertEqual(refused, [])

    def test_a_hostile_line_of_100_kb_is_read_in_under_a_second_by_every_pattern_and_the_name_parser(self):
        for name, line in HOSTILE.items():
            with self.subTest(case=name):
                started = time.monotonic()
                try:
                    subprocess.run([sys.executable, "-c", PROBE], input=line, text=True, cwd=SCRIPTS, timeout=10,
                                   capture_output=True, check=True)
                except subprocess.TimeoutExpired:
                    self.fail(f"{name}: still running after 10 s")
                self.assertLess(time.monotonic() - started, 1.0)

    def test_an_attribution_hit_and_a_secret_on_one_line_are_both_listed(self):
        code, out, _ = self.check(f"intro\n{session_link()} {token()}\n")
        self.assertEqual((code, out.splitlines()[:2]), (1, [f"line 2: {SECRET}", f"line 2: {ATTRIBUTION}"]))

    @unittest.skipUnless(hasattr(os, "mkfifo"), "no named pipes on this platform")
    def test_a_named_pipe_or_another_non_regular_file_is_not_checked(self):
        pipe = os.path.join(self.folder.name, "body.fifo")
        os.mkfifo(pipe)
        code, out, err = run_script(SCRIPT, pipe)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("not a regular file", err)


if __name__ == "__main__":
    unittest.main()
