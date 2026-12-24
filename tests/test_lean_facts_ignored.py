"""Ignored files in the clean copies: the small settings files tests read are linked; what is missing is said."""
import json
import os
import unittest
from unittest import mock

from helpers import SCRIPTS  # noqa: F401  (hermetic environment first)
from lean_samples import ADDED, BASE, CHANGE, OLD_TEST, PYTEST, UNITTEST, Project, lean_facts, write

import lean_end
import lean_facts_origin as origin

READS = ("\n    def test_reads(self):\n        with open({path!r}, encoding='utf-8') as handle:\n"
         "            self.assertIn('yes', handle.read())\n")
MARK = "SECRET_MARK_VALUE=yes\n"


def project(case, path, command=UNITTEST, ignored=None, **more):
    """Return a sample whose old test reads an ignored file of the person's."""
    base = {**BASE, ".gitignore": f"{ignored or path}\n", "tests/test_greet.py": OLD_TEST + READS.format(path=path)}
    found = Project(case, base=base, commands=command, **more)
    write(found.repo, {path: MARK})
    return found


class Unreadable(unittest.TestCase):
    """A settings file that cannot be copied is left out and counted as missing; the check goes on."""

    def test_it_is_left_out_and_counted(self):
        real, copying = open, origin.private_copy

        def meanwhile(source, target):
            with real(target, "w", encoding="utf-8"):
                pass
            done = copying(source, target)
            os.remove(target)
            return done

        def refused(path, *args, **kwargs):
            if str(path).endswith(".env") and "lean-facts-" not in str(path):
                raise PermissionError(13, "Permission denied", str(path))
            return real(path, *args, **kwargs)

        for label, played in (("cannot be read", mock.patch.object(origin, "open", refused, create=True)),
                              ("appears meanwhile", mock.patch.object(origin, "private_copy", meanwhile))):
            with self.subTest(label):
                made = project(self, ".env", command=UNITTEST)
                write(made.repo, {"keep.local": "x\n"})
                with played:
                    facts = made.take()
                self.assertEqual(facts["old_tests"]["missing"] >= 1, True, facts)
                self.assertIn("state", facts["old_tests"])


class Ignored(unittest.TestCase):
    """A test reads in the copy what it reads in the person's checkout, or the words say it could not."""

    def test_an_env_file_and_local_settings_are_there(self):
        for path in (".env", "config/.env.test", "settings.local.json", "local_settings.py"):
            with self.subTest(path):
                base = {"config/keep.txt": "tracked\n"}
                made = Project(self, base={**BASE, **base, ".gitignore": f"{path}\n",
                                           "tests/test_greet.py": OLD_TEST + READS.format(path=path)})
                write(made.repo, {path: MARK})
                facts = made.take()
                self.assertEqual((facts["old_tests"]["state"], facts["old_tests"]["red_before"]), ("pass", []), facts)
                self.assertEqual(facts["old_tests"]["missing"], 0)
                self.assertNotIn(path, json.dumps(facts))
                self.assertNotIn("SECRET_MARK", json.dumps(facts))
                with open(os.path.join(made.repo, path), encoding="utf-8") as handle:
                    self.assertEqual(handle.read(), MARK, "the person's file stays")

    def test_a_linked_module_is_the_projects_own_setting_not_installed_code(self):
        test = OLD_TEST + "\n    def test_local(self):\n        import local_settings\n" \
                          "        self.assertEqual(local_settings.MODE, 'yes')\n"
        for command in (UNITTEST, PYTEST):
            with self.subTest(command):
                made = Project(self, base={**BASE, ".gitignore": "local_settings.py\n", "tests/test_greet.py": test},
                               commands=command)
                write(made.repo, {"local_settings.py": "MODE = 'yes'\n"})
                facts = made.take()
                self.assertEqual((facts["old_tests"]["state"], facts["old_tests"]["red_before"]), ("pass", []), facts)

    def test_red_with_something_ignored_missing_is_not_called_already_failing(self):
        made = project(self, "data/store.db", ignored="store.db")
        write(made.repo, {"data/keep.txt": "x\n"})
        facts = made.take()
        self.assertEqual(len(facts["old_tests"]["red_before"]), 1, facts)
        self.assertEqual(facts["old_tests"]["missing"], 1)
        said = "\n".join(lean_end.old_lines(facts))
        self.assertIn("Red in a clean copy of the project, which lacks 1 file(s) git ignores", said)
        self.assertNotIn("Already failing", said)
        self.assertNotIn("store.db", json.dumps(facts))

    def test_red_with_nothing_missing_stays_already_failing(self):
        red = OLD_TEST + "\n    def test_red(self):\n        self.fail('already')\n"
        made = Project(self, base={**BASE, "tests/test_greet.py": red}, change=CHANGE)
        write(made.repo, {"__pycache__/a.pyc": "x"})
        facts = made.take()
        self.assertEqual(facts["old_tests"]["missing"], 0)
        self.assertIn("Already failing before this change", "\n".join(lean_end.old_lines(facts)))


if __name__ == "__main__":
    unittest.main()
