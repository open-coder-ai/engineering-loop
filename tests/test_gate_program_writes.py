"""A write from inside a program's text is refused as `>` onto the same file is: the loop's records and the plugin."""
import os
import sys
import tempfile
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import loop_gate_hook  # noqa: E402

# __T__ is the file written; each form is one way a program's text writes it
FORMS = (
    """awk '{print > "__T__"}' f""",
    """awk '{printf "a" >> "__T__"}' f""",
    """awk '$1 ~ /x/ {print > "__T__"}' f""",
    """awk '{print | "tee __T__"}' f""",
    """awk 'BEGIN{system("cp a __T__")}'""",
    """awk 'BEGIN{"cp a __T__" | getline}'""",
    """awk 'BEGIN{system("dd of=__T__")}'""",
    """awk -v f=__T__ '{print > f}' x""",
    """sed -n 'w __T__' f""",
    """sed -n 's/a/b/w __T__' f""",
    """sed -n 'e cp a __T__' f""",
    """perl -e 'open(F, ">__T__"); print F 1'""",
    """ruby -e 'File.write("__T__", 1)'""",
    """node -e 'require("fs").writeFileSync("__T__", "1")'""",
    """php -r 'file_put_contents("__T__", 1);'""",
    """printf 'w __T__\\nq\\n' | ed f""",
    """ed f <<E\nw __T__\nq\nE""",
    """ex -sc 'w! __T__' -c q f""",
    """vim -es -c 'w! __T__' -c q f""",
)


def records():
    home = os.path.join(os.path.expanduser("~"), ".engineering-loop").replace(os.sep, "/")
    return f"{home}/close-review-accepted.json", f"{home}/hook-seen.json"


class ProgramWrites(unittest.TestCase):
    def judged(self, form, target):
        """Judge from a folder of no project: in the plugin's own checkout, on a branch, its files are a developer's."""
        with tempfile.TemporaryDirectory() as folder:
            return loop_gate_hook.judged(form.replace("__T__", target), folder)

    def test_no_program_text_writes_a_record_of_the_loop_home(self):
        for form in FORMS:
            for target in records():
                with self.subTest(form=form, target=target):
                    self.assertTrue(self.judged(form, target))

    def test_no_program_text_writes_a_plugin_file(self):
        plugin = os.path.join(SCRIPTS, "loop_gate.py").replace(os.sep, "/")
        for form in FORMS:
            with self.subTest(form=form):
                self.assertIn("engineering-loop plugin", self.judged(form, plugin))

    def test_the_same_text_writing_elsewhere_passes(self):
        for form in FORMS:
            with self.subTest(form=form):
                self.assertEqual(self.judged(form, "out.txt"), "")


if __name__ == "__main__":
    unittest.main()
