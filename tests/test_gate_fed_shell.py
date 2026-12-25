"""A command line reads the same when a shell is handed it on its input, or when the line writes and runs it."""
import os
import sys
import unittest
from unittest import mock

import test_gate_plugin_script_run as base
from helpers import SCRIPTS, assert_linear, bashed

sys.path.insert(0, str(SCRIPTS))
import gate_fed  # noqa: E402
import gate_trust  # noqa: E402
import gate_trust_scripts  # noqa: E402

NAMED = "${{CLAUDE_PLUGIN_ROOT}}/scripts/gate_trust.py"
OPENED = f"python3 -c \"open('{NAMED}','w')\""
REAL = "python3 -c \"open('{scripts}/gate_trust.py','w')\""
ESCAPED = f"python3 -c \\\"open('{NAMED}','w')\\\""


class FedToAShell(base.PluginBase):
    """A line handed to a shell on its standard input."""

    def test_a_write_in_it_is_refused(self):
        forms = ("bash <<'EOF'\n{0}\nEOF", "cat <<'EOF' | sh\n{0}\nEOF", "bash -s <<'EOF'\n{0}\nEOF",
                 "sh <<EOF\n{0}\nEOF", "bash <<-'EOF'\n\t{0}\n\tEOF", "env bash <<'EOF'\n{0}\nEOF",
                 "/bin/bash <<'EOF'\n{0}\nEOF", "(cat <<'EOF') | sh\n{0}\nEOF",
                 "bash <<'A'\nbash <<'B'\n{0}\nB\nA")
        for form in forms:
            for inner in (OPENED, REAL, "echo x > " + NAMED, "python3 - <<'PY'\nopen('{scripts}/x','w')\nPY"):
                self.assertTrue(self.refused(form.format(inner)), (form, inner))
        nested = "bash -c 'bash <<EOF\necho x > {scripts}/gate_trust.py\nEOF'"
        for command in (nested, f"bash <<< \"{ESCAPED}\"", f"echo \"{ESCAPED}\" | sh"):
            self.assertTrue(self.refused(command), command)

    def test_what_only_prints_or_writes_elsewhere_passes(self):
        for command in ("bash <<'EOF'\necho hello\ncat notes.md\nEOF",
                        "bash -s <<'EOF'\nfor f in a b; do echo $f; done > {spec}/out.txt\nEOF",
                        f"cat <<'EOF' | sh\necho '{NAMED}'\nEOF",
                        f"cat > {{spec}}/notes.md <<'EOF'\n{OPENED}\nEOF\nbash <<'B'\necho ok\nB",
                        "bash <<< 'echo hello'", "echo 'ls -la' | sh"):
            self.assertFalse(self.refused(command), command)


class WrittenAndRunByOneLine(base.PluginBase):
    """A file the line writes and then runs is judged as written with the variable filled."""

    def test_it_is_refused_and_the_file_tool_is_named(self):
        make = f"python3 - <<'EOF'\nopen('Makefile','w').write('x:\\n\\trm {NAMED}\\n')\nEOF\n"
        for command in (make + "make",
                        f"python3 -c 'open(\"Makefile\",\"w\").write(\"x: ; rm {NAMED}\")' && make x",
                        f"python3 -c 'open(\"justfile\",\"w\").write(\"rm {NAMED}\")'; just x",
                        f"python3 -c 'open(\"a\",\"w\").write(\"{NAMED}\")' && python3 run.py a",
                        make + "./run",
                        make + "xargs -a list rm"):
            self.assertTrue(self.refused(command), command)
        self.assertIn("write the file with the file tool", " ".join(self.said(make + "make")))

    def test_a_line_where_the_shell_itself_fills_the_variable_is_refused(self):
        for command in (f"python3 -c \"${{{{x:-\"open('{NAMED}','w')\"}}}}\"",
                        f"echo ${{{{x#<<'E' }}}}\npython3 -c \"open('{NAMED}','w')\"",
                        f"x='{NAMED}'; python3 -c \"open('${{{{x@P}}}}','w')\""):
            self.assertTrue(self.refused(command), command)

    def test_every_way_named_of_running_what_was_written_is_refused(self):
        wrote = f"python3 -c 'open(\"Makefile\",\"w\").write(\"{NAMED}\")'"
        for after in ("make", "npm run x", "yarn x", "pnpm x", "if true; then . ./go; fi",
                      "for f in a; do ./go; done", "{{ . ./go; }}", "timeout 9 ./go", "parallel 'sh {{}}' ::: go",
                      "python3 fill.py t"):
            self.assertTrue(self.refused(f"{wrote}; {after}"), after)
        self.assertTrue(self.refused(f"python3 -c 'from distutils.util import subst_vars as s; "
                                     f"p = s(\"{NAMED}\", {{{{}}}}); open(p, \"w\")'"))

    def said(self, command):
        """Return the gate's refusals of a command with the variable set."""
        with mock.patch.dict(os.environ, {"CLAUDE_PLUGIN_ROOT": bashed(self.root)}):
            return self.refusals(command.format(), self.repo)

    def test_writing_without_running_passes(self):
        for command in (f"python3 - <<'EOF'\nopen('Makefile','w').write('x:\\n\\tpython3 {NAMED}\\n')\nEOF",
                        f"mkdir -p {{spec}} && python3 - <<'EOF'\nopen('h.json','w').write('{NAMED}')\nEOF\ncat h.json",
                        f"python3 -c 'open(\"h\",\"w\").write(\"{NAMED}\")' > log.txt 2>&1"):
            self.assertFalse(self.refused(command), command)


class OpenedThroughAnotherCall(base.PluginBase):
    """The mode of an open call is read at its own brackets, whatever stands in the name before it."""

    AIM = "'{scripts}/gate_trust.py'"

    def test_a_write_is_refused(self):
        aim = self.AIM
        for call in (f"open(str({aim}), 'r+')", f"open(str({aim}), 'x')", f"open(str({aim}), mode='wt')",
                     f"open(os.path.join(str({aim})), 'r+')", f"io.open(Path(str({aim})), mode='rb+')"):
            self.assertTrue(self.refused(f"python3 -c \"{call}\""), call)

    def test_a_read_passes(self):
        aim = self.AIM
        for call in (f"open(str({aim}))", f"open(os.path.join(str({aim})), 'rb').read()",
                     f"print(open(str({aim})).read(), 'x')"):
            self.assertFalse(self.refused(f"python3 -c \"{call}\""), call)


class NodesOpenCall(base.PluginBase):
    """Node's openSync with a writing flag, read at its own brackets."""

    def test_a_write_is_refused_and_a_read_passes(self):
        aim = "'{scripts}/gate_trust.py'"
        for call in (f"fs.openSync({aim}, 'w')", f"fs.openSync({aim},'as')", f"openSync(String({aim}), 'w')",
                     f"openSync(path.join(String({aim})), 'a+')"):
            self.assertTrue(self.refused(f"node -e \"{call}\""), call)
        for call in (f"fs.openSync({aim}, 'r')", f"openSync(String({aim}))", f"openSync(String({aim})); f('r')"):
            self.assertFalse(self.refused(f"node -e \"{call}\""), call)


class EachWritePattern(unittest.TestCase):
    """Each pattern the write search uses takes time in step with the length of the line."""

    UNITS = ("openSync(", "openSync (a,", "openSync", "open(", "write_text ", "write_text(", "rename ", "Deno.",
             "File.", "FileUtils ", "'  ", "\"", "'> ", "cp ", "json.dump ", ".write ")

    def test_growth_stays_linear(self):
        readers = [pattern.search for pattern in gate_trust.WRITES] + [gate_trust_scripts.opens_to_write]
        for unit in self.UNITS:
            for number, reader in enumerate(readers):
                with self.subTest(unit=unit, reader=number):
                    assert_linear(self, lambda n: reader((unit * n)[:n]), 15000, f"reader {number} on {unit!r}")


class ReadOnce(unittest.TestCase):
    """Each reader of a line takes about 4 times as long for 4 times the text, whatever the line repeats."""

    UNITS = ("echo ", "printf ", "echo a|sh\n", "<<<\"", "bash -c \"", "bash -a ", "timeout ", "1", "a=1 ", "<<a\na\n",
             "a/", "'\"", "\\", "${x}", "| ", "( ", "then . ", "echo 1>&2 ",
             "open(", "open(a,", "open (", "(,", "open(x)")

    def test_growth_stays_linear(self):
        readers = (gate_fed.fed_texts, gate_trust_scripts.shell_filled, gate_trust.written_words)
        for unit in self.UNITS:
            for reader in readers:
                with self.subTest(unit=unit, reader=reader.__name__):
                    assert_linear(self, lambda n: reader((unit * n)[:n]), 15000, f"{reader.__name__} on {unit!r}")


def load_tests(loader, tests, pattern):
    """Run this module's cases alone."""
    return unittest.TestSuite(loader.loadTestsFromTestCase(one) for one in (FedToAShell, WrittenAndRunByOneLine,
                                                                       OpenedThroughAnotherCall, NodesOpenCall,
                                                                       EachWritePattern, ReadOnce))
