"""W2-33: an optional design.tokens.json beside design.md is checked for shape only and handed to the item run."""
import contextlib
import hashlib
import io
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from helpers import SCRIPTS, can_symlink, run_script, write
from test_check_backlog import DESIGN, MOCK, PERSON, UI_BACKLOG, Folder, edit

sys.path.insert(0, SCRIPTS)
import check_backlog  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "design_tokens")
TYPES = ("color", "dimension", "fontFamily", "fontWeight", "duration", "cubicBezier", "number", "strokeStyle",
         "border", "transition", "shadow", "gradient", "typography")  # every $type the format page lists
VALUES = {
    "color": lambda rng: {"colorSpace": "srgb", "components": [rng.random() for _ in range(3)], "hex": "#336699"},
    "dimension": lambda rng: {"value": rng.choice((0, 4, 1.5, 16)), "unit": rng.choice(("px", "rem"))},
    "fontFamily": lambda rng: rng.choice(("Inter", ["Inter", "sans-serif"])),
    "fontWeight": lambda rng: rng.choice((400, 700, "bold")),
    "duration": lambda rng: {"value": rng.choice((100, 0.2)), "unit": rng.choice(("ms", "s"))},
    "cubicBezier": lambda rng: [0.4, 0, 0.2, 1],
    "number": lambda rng: rng.choice((1, -2, 0.5)),
    "strokeStyle": lambda rng: rng.choice(("solid", "dashed")),
    "border": lambda rng: {"color": "#000000", "width": {"value": 1, "unit": "px"}, "style": "solid"},
    "transition": lambda rng: {"duration": {"value": 1, "unit": "s"}, "delay": {"value": 0, "unit": "ms"}},
    "shadow": lambda rng: {"color": "#000000", "offsetX": {"value": 1, "unit": "px"}},
    "gradient": lambda rng: [{"color": "#000000", "position": 0}, {"color": "#ffffff", "position": 1}],
    "typography": lambda rng: {"fontFamily": "Inter", "fontSize": {"value": 16, "unit": "px"}},
}
WORDS = ("ink", "paper", "brand", "muted", "base", "wide", "card", "Heading 1", "été", "a-b", "x_y", "9", "über")
ORDINARY = 240  # generated ordinary token files; the count of refusals among them must be 0
CAP = 2 * 2 ** 20  # check_backlog.TOKEN_CAP: a token file is parsed whole, so past this the check cannot run
LINKS = unittest.skipUnless(can_symlink(), "needs symbolic links")
FIFO = unittest.skipUnless(hasattr(os, "mkfifo"), "needs named pipes")


def ordinary(rng):
    """Return one generated ordinary token file as an object: nested groups, every $type, aliases, extras."""
    tokens, root = [], {}
    if rng.random() < 0.5:
        root["$description"] = "generated"
    if rng.random() < 0.3:
        root["$extensions"] = {"org.example": {"n": rng.randint(0, 9), "list": [1, 2]}}
    for index in range(rng.randint(1, 14)):
        node, path = root, []
        for depth in range(rng.randint(1, 4)):
            name = rng.choice(WORDS) + str(depth)
            path.append(name)
            node = node.setdefault(name, {})
            if rng.random() < 0.2:
                node.setdefault("$type", rng.choice(TYPES))
            if rng.random() < 0.2:
                node.setdefault("$description", "a group")
        kind = rng.choice(TYPES)
        leaf = "t" + str(index)
        token = {"$value": VALUES[kind](rng)}
        if rng.random() < 0.7 or "$type" not in node:
            token["$type"] = kind
        else:
            token["$value"] = VALUES[node["$type"]](rng)
        if tokens and rng.random() < 0.35:  # an alias to a token already made, whole string or inside a value
            target = rng.choice(tokens)
            token["$value"] = "{" + ".".join(target) + "}"
            if rng.random() < 0.5:
                token["$value"] = {"fontFamily": "{" + ".".join(target) + "}", "n": [1, "{" + ".".join(target) + "}"]}
        for extra in rng.sample(("$description", "$extensions", "$deprecated"), rng.randint(0, 3)):
            token[extra] = {"$description": "text", "$extensions": {"a": 1}, "$deprecated": True}[extra] \
                if extra != "$description" else "text"
        if "$value" in node and "$type" in node:  # the group is already a token: take another place
            continue
        node[leaf] = token
        tokens.append(tuple(path) + (leaf,))
        if rng.random() < 0.15:  # a root token in the group
            node["$root"] = {"$value": VALUES[kind](rng), "$type": kind}
            tokens.append(tuple(path) + ("$root",))
    return root


def dumped(rng, value):
    """Return the JSON text of a value, spaced or not, with an optional byte order mark and CRLF line ends."""
    text = json.dumps(value, indent=rng.choice((None, 1, 2, 4)), ensure_ascii=rng.random() < 0.5)
    text = text.replace("\n", "\r\n") if rng.random() < 0.2 else text
    return (b"\xef\xbb\xbf" if rng.random() < 0.1 else b"") + text.encode("utf-8")


class Shape(unittest.TestCase):
    """The shape check, on the object and on the bytes: ordinary files pass, each wrong shape is named."""

    def test_the_fixture_file_is_ordinary_and_passes(self):
        with open(os.path.join(FIXTURES, "ordinary.tokens.json"), "rb") as handle:
            self.assertEqual(check_backlog.token_file_problems(handle.read()), [])

    def test_ordinary_generated_files_are_never_refused(self):
        rng, refused, types_seen = random.Random(33), [], set()
        for number in range(ORDINARY):
            value = ordinary(rng)
            stack = [value]
            while stack:
                node = stack.pop()
                types_seen.update(t for t in (node.get("$type"),) if t)
                stack += [child for child in node.values() if isinstance(child, dict)]
            problems = check_backlog.token_file_problems(dumped(rng, value))
            if problems:
                refused.append((number, problems))
        self.assertEqual(refused, [])
        self.assertEqual(types_seen, set(TYPES))  # the generator used every type the page lists

    def test_every_type_alone_and_by_group_inheritance_is_ordinary(self):
        rng = random.Random(1)
        for kind in TYPES:
            own = {"a": {"$type": kind, "$value": VALUES[kind](rng)}}
            inherited = {"g": {"$type": kind, "a": {"$value": VALUES[kind](rng)}}}
            self.assertEqual(check_backlog.token_file_problems(json.dumps(own).encode()), [], kind)
            self.assertEqual(check_backlog.token_file_problems(json.dumps(inherited).encode()), [], kind)

    def test_wrong_inputs_are_each_named(self):
        cases = {
            "not UTF-8": (b"\xff\xfe{}", "is not UTF-8 text"),
            "not JSON": (b'{"a": ', "is not valid JSON"),
            "NaN": (b'{"a": {"$value": NaN}}', "is not valid JSON"),
            "top level array": (b"[]", "is not a JSON object at the top level"),
            "top level string": (b'"x"', "is not a JSON object at the top level"),
            "empty file": (b"", "is not valid JSON"),
            "type number": (b'{"a": {"$value": 1, "$type": 5}}', "token a has a $type that is not a string"),
            "type null": (b'{"g": {"a": {"$value": 1, "$type": null}}}', "token g.a has a $type that is not a string"),
            "type list": (b'{"a": {"$value": 1, "$type": ["number"]}}', "token a has a $type that is not a string"),
            "dangling alias": (b'{"a": {"$value": "{b.c}"}}', "token a names the alias {b.c}, which is no token"),
            "alias to a group": (b'{"g": {"x": {"$value": 1}}, "a": {"$value": "{g}"}}', "which is no token"),
            "alias inside a value": (b'{"a": {"$value": {"n": ["{zz}"]}}}', "token a names the alias {zz}"),
            "deep nesting": (b"[" * 100_000 + b"]" * 100_000, "is nested too deeply to read"),
        }
        caught = 0
        for label, (data, line) in cases.items():
            problems = check_backlog.token_file_problems(data)
            self.assertTrue(any(line in each for each in problems), (label, problems))
            caught += 1
        self.assertEqual(caught, len(cases))

    def test_an_alias_is_looked_up_by_its_path_alone(self):
        value = {"a": {"b": {"$value": 1, "$type": "number"}}, "c": {"$value": "{a.b}"}, "d": {"$value": "{a.b.$value}"}}
        problems = check_backlog.token_file_problems(json.dumps(value).encode())
        self.assertEqual(problems, ["token d names the alias {a.b.$value}, which is no token"])

    def test_a_group_that_extends_another_leaves_aliases_unresolved_not_refused(self):
        value = {"base": {"x": {"$value": 1, "$type": "number"}}, "g": {"$extends": "{base}", "y": {"$value": "{g.x}"}}}
        self.assertEqual(check_backlog.token_file_problems(json.dumps(value).encode()), [])

    def test_text_that_is_not_a_whole_alias_is_a_value_not_an_alias(self):
        for text in ("{a.b} px", "x{a.b}", "{}", "{{a}}", "{a", "a}"):
            data = json.dumps({"t": {"$value": text, "$type": "fontFamily"}}).encode()
            self.assertEqual(check_backlog.token_file_problems(data), [], text)

    def test_the_fixtures_of_wrong_files_are_each_refused(self):
        for name, line in (("wrong_not_json", "is not valid JSON"), ("wrong_array", "not a JSON object"),
                           ("wrong_type_number", "$type that is not a string"), ("wrong_dangling_alias", "no token")):
            with open(os.path.join(FIXTURES, name + ".tokens.json"), "rb") as handle:
                problems = check_backlog.token_file_problems(handle.read())
            self.assertTrue(any(line in each for each in problems), (name, problems))


class Base(Folder):
    """A valid design folder, a token file beside design.md on request, and the commands run in this process."""

    def design(self, tokens=None, **changes):
        """Build the valid design folder, with a token file (bytes or text) beside design.md when given."""
        folder = self.build(**{"design_md": DESIGN, "backlog_md": UI_BACKLOG, **changes})
        write(folder, "design/S1-keys.html", MOCK)
        if tokens is not None:
            with open(os.path.join(folder, "design.tokens.json"), "wb") as handle:
                handle.write(tokens if isinstance(tokens, bytes) else tokens.encode("utf-8"))
        return folder

    def fixture(self, name):
        with open(os.path.join(FIXTURES, name + ".tokens.json"), "rb") as handle:
            return handle.read()

    def refused(self, folder, line):
        code, out = self.check(folder)
        self.assertEqual(code, 1, out)
        self.assertTrue(any(line in each and "design.tokens.json" in each for each in out.splitlines()), out)
        return out

    def design_output(self, folder, item="W002"):
        code, out, err = run_script("check_backlog.py", "design", folder, "--item", item, env=PERSON)
        return code, out, err

    def in_process(self, argv):
        """Run main in this process; return (exit code, stdout)."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            try:
                code = check_backlog.main(argv)
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue()


class Check(Base):
    """check on a folder with a design.tokens.json beside design.md."""

    def test_an_ordinary_token_file_beside_design_md_passes(self):
        code, out = self.check(self.design(self.fixture("ordinary")))
        self.assertEqual((code, out.startswith("check_backlog: ok")), (0, True), out)

    def test_ordinary_generated_files_pass_through_the_command(self):
        rng = random.Random(7)
        for _ in range(12):
            code, out = self.check(self.design(dumped(rng, ordinary(rng))))
            self.assertEqual(code, 0, out)

    def test_each_wrong_shape_is_refused_by_name_and_says_shape_check_only(self):
        for name, line in (("wrong_not_json", "is not valid JSON"), ("wrong_array", "not a JSON object"),
                           ("wrong_type_number", "token a has a $type that is not a string"),
                           ("wrong_dangling_alias", "token b names the alias {a.missing}, which is no token")):
            out = self.refused(self.design(self.fixture(name)), line)
            self.assertIn("(shape check only)", out)

    def test_a_token_file_with_no_design_md_is_refused(self):
        folder = self.build()
        with open(os.path.join(folder, "design.tokens.json"), "w", encoding="utf-8") as handle:
            handle.write("{}")
        code, out = self.check(folder)
        self.assertEqual(code, 1, out)
        self.assertIn("design.tokens.json is there but design.md is not: write design.md or remove the file", out)

    def test_a_token_file_under_design_is_still_refused_as_it_was(self):
        folder = self.design()
        write(folder, "design/tokens.tokens.json", "{}")
        code, out = self.check(folder)
        self.assertEqual(code, 1, out)
        self.assertIn("design/tokens.tokens.json: named by the Mock of no screen", out)

    def test_a_long_run_of_findings_is_cut_and_counted(self):
        value = {f"t{number}": {"$value": "{nothing}"} for number in range(check_backlog.TOKEN_SHOWN + 5)}
        out = self.refused(self.design(json.dumps(value)), "names the alias {nothing}")
        self.assertEqual(out.count("names the alias"), check_backlog.TOKEN_SHOWN)
        self.assertIn("design.tokens.json: and 5 more (shape check only)", out)

    def test_a_file_name_cannot_forge_a_line(self):
        value = {"a\nFAKE: ok": {"$value": "{x‮y}"}}
        out = self.refused(self.design(json.dumps(value)), "names the alias")
        self.assertNotIn("\nFAKE: ok", out)
        self.assertNotIn("‮", out)

    @LINKS
    def test_a_link_is_never_followed_or_read(self):
        folder = self.design()
        outside = os.path.join(self.root, "outside.json")
        with open(outside, "w", encoding="utf-8") as handle:
            handle.write("[]")  # the target would be refused if it were read
        os.symlink(outside, os.path.join(folder, "design.tokens.json"))
        code, out, err = run_script("check_backlog.py", "check", folder, env=PERSON)
        self.assertEqual(code, 1, out)
        self.assertIn("design.tokens.json: symbolic links are not allowed in the project folder", out)
        self.assertNotIn("not a JSON object", out)
        self.assertIn("not read: design.tokens.json: a symbolic link", err)

    @FIFO
    def test_a_pipe_stops_with_cannot_check_and_never_waits(self):
        folder = self.design()
        os.mkfifo(os.path.join(folder, "design.tokens.json"))
        try:
            result = subprocess.run([sys.executable, os.path.join(SCRIPTS, "check_backlog.py"), "check", folder],
                                    capture_output=True, text=True, env={**os.environ, **PERSON}, timeout=60)
        except subprocess.TimeoutExpired:
            self.fail("check waited on a pipe")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("cannot check", result.stderr + result.stdout)
        self.assertIn("design.tokens.json: not a regular file", result.stderr + result.stdout)

    def test_a_folder_named_as_the_token_file_stops_with_cannot_check(self):
        folder = self.design()
        os.mkdir(os.path.join(folder, "design.tokens.json"))
        code, out, err = run_script("check_backlog.py", "check", folder, env=PERSON)
        self.assertEqual(code, 2, out + err)
        self.assertIn("cannot check", out + err)

    def test_a_file_over_the_cap_stops_with_cannot_check_naming_the_path_and_the_cap(self):
        folder = self.design()
        with open(os.path.join(folder, "design.tokens.json"), "wb") as handle:
            handle.write(b" " * (CAP + 1))
        code, out, err = run_script("check_backlog.py", "check", folder, env=PERSON)
        self.assertEqual(code, 2, out + err)
        self.assertIn(f"cannot check {os.path.join(folder, 'design.tokens.json')}: a token file is parsed whole, "
                      "and this one is over 2 MB", out + err)

    def test_a_file_at_the_cap_is_read(self):
        folder = self.design()
        with open(os.path.join(folder, "design.tokens.json"), "wb") as handle:
            handle.write(b"{" + b" " * (CAP - 2) + b"}")
        self.assertEqual(self.check(folder)[0], 0)

    def test_the_mock_cap_message_is_unchanged(self):
        self.assertEqual(check_backlog.MOCK_CAP, 8 * 2 ** 20)
        path = os.path.join(self.design(), "design", "S1-keys.html")
        with open(path, "wb") as handle:
            handle.write(b" " * (check_backlog.MOCK_CAP + 1))
        code, out, err = run_script("check_backlog.py", "check", os.path.dirname(os.path.dirname(path)), env=PERSON)
        self.assertEqual(code, 2, out + err)
        self.assertIn("a mock is parsed whole, and this one is over 8 MB; cut it down or split it", out + err)

    def test_the_token_file_is_hashed_with_the_folder_and_an_edit_after_approval_is_refused(self):
        folder = self.design(self.fixture("ordinary"))
        code, out, err = run_script("check_backlog.py", "approve", folder, "--by", "Dev", env=PERSON)
        self.assertEqual(code, 0, out + err)
        with open(os.path.join(folder, "approval.json"), encoding="utf-8") as handle:
            self.assertIn("design.tokens.json", json.load(handle)["files"])
        self.assertEqual(run_script("check_backlog.py", "verify-approval", folder, env=PERSON)[0], 0)
        write(folder, "design.tokens.json", "{}")
        self.assertEqual(run_script("check_backlog.py", "verify-approval", folder, env=PERSON)[0], 1)


class Handed(Base):
    """design --item prints '## Tokens' when the file is there, and nothing new when it is not."""

    def test_the_valid_fixture_with_a_token_file_prints_tokens_with_the_path(self):
        folder = self.design(self.fixture("ordinary"))
        code, out, _ = self.design_output(folder)
        self.assertEqual(code, 0, out)
        self.assertIn("## Tokens\n" + os.path.join(folder, "design.tokens.json"), out)
        self.assertLess(out.index("## Visual language"), out.index("## Tokens"))
        self.assertLess(out.index("## Tokens"), out.index("## Components used"))

    def test_the_tokens_the_visual_language_names_are_printed_with_type_and_value(self):
        text = edit(DESIGN, "- Colour: ink #111111, paper #ffffff", "- Colour: tokens in design.tokens.json "
                    "(color.ink, color.accent.$root and space.gap), not color.inkwell")
        out = self.design_output(self.design(self.fixture("ordinary"), design_md=text))[1]
        block = out.split("## Tokens\n")[1].split("\n\n")[0]
        self.assertIn('- color.ink: color {"colorSpace":"srgb","components":[0.067,0.067,0.067],"hex":"#111111"}', block)
        self.assertIn("- color.accent.$root: color {", block)
        self.assertIn("- space.gap: dimension \"{space.base}\"", block)
        self.assertNotIn("color.inkwell", block)
        self.assertNotIn("color.paper", block)

    def test_a_long_value_is_cut(self):
        value = {"big": {"$type": "fontFamily", "$value": ["x" * 40] * 20}}
        text = edit(DESIGN, "- Type: system sans, 16 px", "- Type: big")
        out = self.design_output(self.design(json.dumps(value), design_md=text))[1]
        line = next(each for each in out.splitlines() if each.startswith("- big:"))
        self.assertTrue(line.endswith("..."), line)

    def test_a_file_that_does_not_parse_lists_the_path_alone_and_check_is_what_refuses_it(self):
        folder = self.design("{")
        code, out, _ = self.design_output(folder)
        self.assertEqual(code, 0, out)
        self.assertIn("## Tokens\n" + os.path.join(folder, "design.tokens.json"), out)
        self.assertEqual(self.check(folder)[0], 1)

    def test_without_the_file_the_output_has_no_tokens_line_and_is_what_it_was(self):
        folder = self.design()
        out = self.design_output(folder)[1]
        self.assertNotIn("Tokens", out)
        with mock.patch.object(check_backlog.backlog_design, "token_lines", return_value=[]):
            self.assertEqual(self.in_process(["design", folder, "--item", "W002"])[1], out)

    def names_in(self, visual_line, tokens):
        """Return the token names `design` prints under '## Tokens' for a Colour line and a token file's text."""
        text = edit(DESIGN, "- Colour: ink #111111, paper #ffffff", "- Colour: " + visual_line)
        out = self.design_output(self.design(tokens, design_md=text))[1]
        block = out.split("## Tokens\n")[1].split("\n\n")[0].splitlines()[1:]
        return [line.split(":")[0][2:] for line in block]

    def test_a_name_is_found_as_a_whole_word_only(self):
        tokens = json.dumps({"color": {"ink": {"$value": 1, "$type": "number"}, "inkwell": {"$value": 2, "$type": "number"},
                                       "sub": {"ink": {"$value": 3, "$type": "number"}}}})
        for line, want in (("color.ink", ["color.ink"]), ("color.ink.", ["color.ink"]), ("(color.ink)", ["color.ink"]),
                           ("color.ink, color.sub.ink", ["color.ink", "color.sub.ink"]), ("color.inkwell", ["color.inkwell"]),
                           ("color.ink-x", []), ("color.ink.x", []), ("color.inks", []), ("x.color.ink", []),
                           ("-color.ink", []), ("_color.ink", []), ("color.sub", [])):
            self.assertEqual(self.names_in(line, tokens), want, line)

    def test_a_name_with_a_control_or_bidi_character_is_never_found_so_never_printed(self):
        name = "k\u202ee\x1by"
        out = self.design_output(self.design(json.dumps({name: {"$value": 1, "$type": "number"}}),
                                             design_md=edit(DESIGN, "- Radius: 4 px", "- Radius: " + name)))[1]
        block = out.split("## Tokens\n")[1].split("\n\n")[0]
        self.assertEqual(len(block.splitlines()), 1)  # the path alone
        self.assertNotIn("\u202e", block)
        self.assertNotIn("\x1b", block)

    def test_a_value_with_a_control_or_bidi_character_is_written_as_an_escape(self):
        value = {"t": {"$type": "fontFamily", "$value": "a\u202eb\u200bc"}}
        out = self.design_output(self.design(json.dumps(value, ensure_ascii=False),
                                             design_md=edit(DESIGN, "- Radius: 4 px", "- Radius: t")))[1]
        block = out.split("## Tokens\n")[1].split("\n\n")[0]
        self.assertNotIn("\u202e", block)
        self.assertNotIn("\u200b", block)
        self.assertIn('- t: fontFamily "a\\u202eb\\u200bc"', block)

    def test_a_value_is_cut_at_exactly_200_characters(self):
        for size, cut in ((198, False), (199, True)):  # json adds two quotes: the printed value is size + 2
            value = {"t": {"$type": "fontFamily", "$value": "y" * size}}
            out = self.design_output(self.design(json.dumps(value), design_md=edit(DESIGN, "- Radius: 4 px", "- Radius: t")))[1]
            line = next(each for each in out.splitlines() if each.startswith("- t:"))
            self.assertEqual(line.endswith("..."), cut, size)
            self.assertEqual(len(line) - len("- t: fontFamily "), 203 if cut else size + 2, size)

    def test_two_tokens_with_one_dotted_name_are_refused_by_check_and_do_not_crash_design(self):
        tokens = json.dumps({"a.b": {"$value": 1, "$type": "number"}, "a": {"b": {"$value": 2, "$type": "number"}}})
        folder = self.design(tokens, design_md=edit(DESIGN, "- Radius: 4 px", "- Radius: a.b"))
        code, out = self.check(folder)
        self.assertEqual(code, 1, out)
        self.assertIn("design.tokens.json: tokens a.b are written two ways", out)
        code, out, err = self.design_output(folder)
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("## Tokens", out)

    def test_a_name_written_twice_in_one_object_is_refused_not_last_wins_and_not_called_invalid_json(self):
        for text, name in (('{"a": {"$value": 1, "$type": "number"}, "a": {"$value": 2, "$type": "number"}}', "a"),
                           ('{"a": {"$value": 1, "$value": 2, "$type": "number"}}', "$value")):
            problems = check_backlog.token_file_problems(text.encode())
            self.assertEqual(problems, [f"the name '{name}' is written twice in one object, so one value is lost"])
            self.assertNotIn("not valid JSON", problems[0])

    def test_a_word_ends_at_any_character_that_is_not_part_of_a_name(self):
        tokens = json.dumps({"color": {"ink": {"$value": 1, "$type": "number"}, "paper": {"$value": 2, "$type": "number"}}})
        for glue in ("/", "\u2014", "\u201c", "\u201d", "\u2018", "\u2019", "~", "+", "@", "%", "^", "\\", "\u2192", "\u00b7",
                     "\u2026", "\u200b", " ", ", ", "; ", "|", "<", ">", "="):
            self.assertEqual(self.names_in("color.ink" + glue + "color.paper", tokens), ["color.ink", "color.paper"],
                             repr(glue))

    def cpu(self, count, size):
        """Return the best of three CPU times of token_lines for a file of `count` tokens and a text of `size` bytes."""
        names = [f"group{number % 50}.token{number}" for number in range(count)]
        tokens = {}
        for name in names:
            group, leaf = name.split(".")
            tokens.setdefault(group, {})[leaf] = {"$type": "number", "$value": 1}
        visual = " ".join(names[number % count] for number in range(size // 16))
        folder = self.design(json.dumps(tokens))
        best = None
        for _ in range(3):
            start = time.process_time()
            lines = check_backlog.backlog_design.token_lines(check_backlog, folder, visual)
            best = min(best or 1e9, time.process_time() - start)
        self.assertGreater(len(lines), min(count, size // 16) // 2)  # the names were found, so the work was done
        return best

    def test_the_time_to_hand_over_tokens_grows_with_the_input_not_with_its_square(self):
        """A growth bound, never a wall-clock limit: 4x the tokens and 4x the text takes under 8x the CPU time."""
        small, large = self.cpu(1500, 60_000), self.cpu(6000, 240_000)
        self.assertLess(large, 8 * max(small, 0.005), (small, large))

    @LINKS
    def test_a_link_in_place_of_the_file_hands_over_nothing(self):
        folder = self.design()
        outside = os.path.join(self.root, "outside.json")
        with open(outside, "w", encoding="utf-8") as handle:
            handle.write("{}")
        os.symlink(outside, os.path.join(folder, "design.tokens.json"))
        self.assertNotIn("Tokens", self.design_output(folder)[1])

VARIANTS = {  # name: (changes to the valid folder, files written after); the pinned outputs are keyed by name
    "no_design": ({}, {}),
    "valid_design": ({"design_md": DESIGN, "backlog_md": UI_BACKLOG}, {"design/S1-keys.html": MOCK}),
    "section_missing": ({"design_md": edit(DESIGN, "## Flows", "## Other"), "backlog_md": UI_BACKLOG},
                        {"design/S1-keys.html": MOCK}),
    "placeholder": ({"design_md": edit(DESIGN, "- Colour: ink #111111, paper #ffffff", "- Colour: [token name and value]"),
                     "backlog_md": UI_BACKLOG}, {"design/S1-keys.html": MOCK}),
    "bad_screen_id": ({"design_md": edit(DESIGN, "| S2 |", "| S-3 |"), "backlog_md": UI_BACKLOG},
                      {"design/S1-keys.html": MOCK}),
    "no_mock": ({"design_md": DESIGN, "backlog_md": UI_BACKLOG}, {}),
    "extra_design_file": ({"design_md": DESIGN, "backlog_md": UI_BACKLOG},
                          {"design/S1-keys.html": MOCK, "design/extra.txt": "x"}),
    "bad_after": ({"design_md": DESIGN, "backlog_md": edit(UI_BACKLOG, "- After: W001\n", "- After: W009\n")},
                  {"design/S1-keys.html": MOCK}),
    "extra_pack": ({"design_md": DESIGN, "backlog_md": UI_BACKLOG},
                   {"design/S1-keys.html": MOCK, "checks/extra.md": "# extra\n"}),
    "no_design_extra_pack": ({}, {"checks/extra.md": "# extra\n"}),
}
PINNED = os.path.join(FIXTURES, "main_outputs.json")  # what main's scripts print for each variant, recorded once


def approved(record):
    """Return what approval.json holds as plain data: a short digest of every hash, then the file names.

    The digest is 16 hex characters of the sha256 of the hashes, so no 64-character hash is ever written to a fixture
    (a long hex string beside a name that holds 'key' reads as a secret to a scanner).
    """
    if not os.path.isfile(record):
        return ["approved", None, None]
    with open(record, encoding="utf-8") as handle:
        files = json.load(handle)["files"]
    return ["approved", hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()[:16], sorted(files)]


def commands(target):
    """Return the five commands (as argument lists) whose output is compared."""
    return [["check", target], ["design", target, "--item", "W001"], ["design", target, "--item", "W002"],
            ["approve", target, "--by", "Dev"], ["verify-approval", target]]


class Differential(Base):
    """With no token file nothing changes: first against main's recorded output, then against the feature off."""

    def test_no_token_file_prints_what_main_printed(self):
        """Each variant, run through the real commands, equals the output main's scripts gave (pinned in a fixture)."""
        with open(PINNED, encoding="utf-8") as handle:
            pinned = json.load(handle)
        self.assertEqual(sorted(pinned), sorted(VARIANTS))
        for name, (changes, files) in VARIANTS.items():
            folder = self.build(**changes)
            for rel, text in files.items():
                write(folder, rel, text)
            copy = tempfile.mkdtemp()
            self.addCleanup(shutil.rmtree, copy, ignore_errors=True)
            target = os.path.join(copy, "project")
            shutil.copytree(folder, target)
            got = []
            for argv in commands(target):
                code, out, err = run_script("check_backlog.py", *argv, env=PERSON)
                got.append([argv[0], code, out.replace(copy, "<c>"), err.replace(copy, "<c>")])
            record = os.path.join(target, "approval.json")
            got.append(approved(record))
            self.assertEqual(got, pinned[name], name)

    FOLDERS = 220  # generated project folders, besides the repo's own fixtures

    def variants(self, rng):
        """Return the keyword changes for one generated folder: design or not, faults or not, extra files."""
        changes = {}
        if rng.random() < 0.8:
            changes.update(design_md=DESIGN, backlog_md=UI_BACKLOG)
        fault = rng.choice((None, None, "section", "placeholder", "screen", "mock", "extra", "items"))
        if fault == "section" and "design_md" in changes:
            changes["design_md"] = edit(DESIGN, "## Flows", "## Other")
        elif fault == "placeholder" and "design_md" in changes:
            changes["design_md"] = edit(DESIGN, "- Colour: ink #111111, paper #ffffff", "- Colour: [token name and value]")
        elif fault == "screen" and "design_md" in changes:
            changes["design_md"] = edit(DESIGN, "| S2 |", "| S-3 |")
        elif fault == "items":
            changes["backlog_md"] = edit(changes.get("backlog_md", UI_BACKLOG), "- After: W001\n", "- After: W009\n")
        return changes, fault

    def build_variant(self, rng):
        changes, fault = self.variants(rng)
        folder = self.build(**changes)
        if "design_md" in changes and fault != "mock":
            write(folder, "design/S1-keys.html", MOCK)
        if fault == "extra":
            write(folder, "design/extra.txt", "x")
        if rng.random() < 0.3:
            write(folder, "checks/extra.md", "# extra\n")
        return folder

    def outputs(self, folder, enabled):
        """Return everything the four commands give for a copy of the folder: stdout, exit code, approval files."""
        copy = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, copy, ignore_errors=True)
        target = os.path.join(copy, "project")
        shutil.copytree(folder, target, symlinks=True)
        gone = [] if enabled else [mock.patch.object(check_backlog, "token_findings", return_value=[]),
                                   mock.patch.object(check_backlog.backlog_design, "token_lines", return_value=[])]
        result = []
        with contextlib.ExitStack() as stack, mock.patch.object(check_backlog, "agent_signal", return_value=None):
            for each in gone:
                stack.enter_context(each)
            for argv in (["check", target], ["design", target, "--item", "W001"], ["design", target, "--item", "W002"],
                         ["approve", target, "--by", "Dev"], ["verify-approval", target]):
                code, out = self.in_process(argv)
                result.append((argv[0], code, out.replace(copy, "<copy>")))
        record = os.path.join(target, "approval.json")
        if os.path.isfile(record):
            with open(record, encoding="utf-8") as handle:
                result.append(("hashes", json.load(handle)["files"]))
        return result

    def test_no_token_file_equals_the_feature_switched_off_over_generated_folders(self):
        rng, differences, count = random.Random(2033), [], 0
        folders = [self.build(), self.build(design_md=DESIGN, backlog_md=UI_BACKLOG)]
        write(folders[1], "design/S1-keys.html", MOCK)
        folders += [self.build_variant(rng) for _ in range(self.FOLDERS)]
        for folder in folders:
            count += 1
            if self.outputs(folder, True) != self.outputs(folder, False):
                differences.append(folder)
        self.assertEqual((count, differences), (self.FOLDERS + 2, []))

    def test_a_folder_with_a_token_file_differs_only_in_the_token_findings(self):
        folder = self.design(self.fixture("ordinary"))
        write(folder, "design.tokens.json", "[]")
        on, off = self.outputs(folder, True), self.outputs(folder, False)
        self.assertNotEqual(on, off)
        self.assertIn("not a JSON object", on[0][2])
        self.assertEqual(on[0][1], 1)
        self.assertEqual(off[0][1], 0)


if __name__ == "__main__":
    unittest.main()
