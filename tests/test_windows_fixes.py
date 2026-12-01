"""Windows bugs the hosted Windows job found (W1), each simulated here so Linux checks the fix too."""
import io
import ntpath
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

from helpers import SCRIPTS, SYMLINKS

sys.path.insert(0, SCRIPTS)
import gate_trust  # noqa: E402
import loop_gate  # noqa: E402
import project_run  # noqa: E402
import verify_checkout  # noqa: E402


def windows_os():
    """Return a stand-in for the os module with Windows' path module and separator."""
    fake = types.SimpleNamespace(**{name: getattr(os, name) for name in dir(os) if not name.startswith("__")})
    fake.path, fake.sep = ntpath, "\\"
    return fake


class WindowsEnviron(dict):
    """os.environ as Windows keeps it: names stored upper case, read whatever their case."""

    def get(self, name, default=None):
        """Return a variable by its name in any case."""
        return super().get(name.upper(), default)


class DriveRoot(unittest.TestCase):
    """`awk -F / x` passed on Linux and was refused on Windows: / resolves to the drive root there, not os.sep."""

    def words(self, program, *args):
        """Return the plugin refusal for a command, read with Windows paths and an installed plugin root."""
        root = "C:\\Users\\u\\.claude\\plugins\\cache\\engineering-loop\\0.1.0"
        with mock.patch.object(gate_trust, "os", windows_os()), mock.patch.object(gate_trust, "PLUGIN_ROOT", root), \
                mock.patch.object(gate_trust, "folded", lambda path: ntpath.normcase(path)):
            return gate_trust.plugin_words(program, list(args), "C:\\work")

    def test_a_drive_root_counts_only_for_a_remover_as_slash_does(self):
        self.assertEqual(self.words("awk", "-F", "/", "{print $1}", "x"), [])
        self.assertTrue(self.words("rm", "-rf", "/"))


class VariableCase(unittest.TestCase):
    """`trap 'rm -f "$tmp"' EXIT` was refused on Windows: os.environ read $tmp as TMP, which bash leaves empty."""

    def test_a_variable_is_read_by_its_exact_case_on_windows(self):
        environ = WindowsEnviron(TMP="C:\\Users\\u\\AppData\\Local\\Temp", HOME="C:\\Users\\u")
        with mock.patch.object(loop_gate.os, "environ", environ), mock.patch.object(loop_gate.os, "name", "nt"):
            self.assertEqual(loop_gate.expand("$tmp", {}), "$tmp")
            self.assertEqual(loop_gate.expand("${TMP}/x", {}), "C:\\Users\\u\\AppData\\Local\\Temp/x")
            self.assertEqual(loop_gate.expand("$tmp", {"tmp": "/t"}), "/t")


class PipeLineEndings(unittest.TestCase):
    """The driver read a Windows child's output with \\r\\n where Popen's text mode gives \\n."""

    def test_a_text_pipe_reads_crlf_and_cr_as_newlines_and_a_byte_pipe_is_left_alone(self):
        text = io.TextIOWrapper(io.BytesIO(), encoding="utf-8", errors="replace")
        raw = io.BytesIO()
        process = types.SimpleNamespace(stdout=text, stderr=raw)
        found = project_run.texts_of(process, {text: [b"done\r\n", b"a\rb\n"], raw: [b"x\r\n"]})
        self.assertEqual(found, ("done\na\nb\n", b"x\r\n"))


@SYMLINKS
class LinkThroughALink(unittest.TestCase):
    """A link to dot/.., where dot links to ., left the checkout on Linux but passed on Windows, which resolves the
    .. of a link's target by its text: the check now refuses it under either reading."""

    def test_the_chain_is_refused_when_realpath_reads_dot_dot_by_text(self):
        with tempfile.TemporaryDirectory() as folder:
            root = os.path.join(os.path.realpath(folder), "checkout")
            os.makedirs(root)
            os.symlink(".", os.path.join(root, "dot"))
            os.symlink("dot/..", os.path.join(root, "chain"))
            os.symlink("dot/inner", os.path.join(root, "fine"))

            def by_text(path):
                """Resolve a link's target by its text, as Windows does."""
                if os.path.islink(path):
                    return os.path.normpath(os.path.join(os.path.dirname(path), os.readlink(path)))
                return os.path.abspath(path)

            with mock.patch.object(verify_checkout.os.path, "realpath", side_effect=by_text):
                self.assertEqual(by_text(os.path.join(root, "chain")), root)
                verify_checkout.refuse_escaping_links(root, ["fine"])
                with self.assertRaises(SystemExit), mock.patch("sys.stderr", io.StringIO()):
                    verify_checkout.refuse_escaping_links(root, ["chain"])


if __name__ == "__main__":
    unittest.main()
