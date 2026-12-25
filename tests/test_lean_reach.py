"""An old test whose import, fixture, table or golden file had to change: excused when that is what it had to do."""
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, write  # noqa: F401  (hermetic environment first)
from lean_samples import PYTEST, Project, lean_facts

SLUG = "def slugify(t):\n    return '-'.join(t.split())\n"
UNDER = SLUG.replace("'-'", "'_'")
OLD = "from slug import slugify\n\n\ndef test_words():\n    assert slugify('a b') == 'a-b'\n"
MOVED = OLD.replace("from slug", "from text_tools")
NEW_NAME = "def test_new_name():\n    from text_tools import slugify\n    assert slugify('a b') == 'a-b'\n"
CLIENT = "class Client:\n    def ping(self):\n        return 'pong'\n"
FIXTURE = ("import pytest\nimport client\n\n\n@pytest.fixture\ndef api():\n    return client.Client()\n\n\n"
           "def test_ping(api):\n    assert api.ping() == 'pong'\n")
TABLE = ("import pytest\nfrom slug import slugify\n\nCASES = [('a b', 'a-b')]\n\n\n"
         "@pytest.mark.parametrize('given,want', CASES)\ndef test_slugify(given, want):\n"
         "    assert slugify(given) == want\n")
PAGE = "def page():\n    return '<button>OK</button>'\n"
GOLDEN = ("import os\n\nfrom page import page\n\nHERE = os.path.dirname(__file__)\n\n\ndef test_page():\n"
          "    with open(os.path.join(HERE, 'fixtures', 'page.html')) as handle:\n"
          "        assert page() == handle.read()\n")
SAYS = "from page import page\n\n\ndef test_says_save():\n    assert 'Save' in page()\n"


class Reach(unittest.TestCase):
    """Each with the builder's `changes:` line, run for real."""

    def take(self, base, change, shown, **more):
        return Project(self, base=base, change=change, shown=shown, commands=PYTEST, **more).take()

    def excused(self, facts, same):
        self.assertEqual(facts["old_tests"]["broken"], [], facts)
        self.assertEqual([bool(row.get("same")) for row in facts["old_tests"]["changed"]], [same], facts)
        self.assertEqual(facts["unasked"], [])

    def renamed(self, test, extra=None):
        base = {"slug.py": SLUG, "tests/test_slug.py": OLD}
        change = {"slug.py": None, "text_tools.py": SLUG, "tests/test_slug.py": test,
                  "tests/test_name.py": NEW_NAME, **(extra or {})}
        return self.take(base, change, "P1: tests/test_name.py::test_new_name; changes: tests/test_slug.py::test_words\n")

    def test_a_renamed_module_is_the_same_expectation(self):
        self.excused(self.renamed(MOVED), same=True)

    def test_a_renamed_module_does_not_hide_a_weaker_helper(self):
        helped = ("from slug import slugify\n\n\ndef check(got):\n    assert got == 'a-b'\n\n\n"
                  "def test_words():\n    check(slugify('a b'))\n")
        weaker = helped.replace("from slug", "from text_tools").replace("got == 'a-b'", "got")
        base = {"slug.py": SLUG, "tests/test_slug.py": helped}
        change = {"slug.py": None, "text_tools.py": SLUG, "tests/test_slug.py": weaker, "tests/test_name.py": NEW_NAME}
        facts = self.take(base, change,
                          "P1: tests/test_name.py::test_new_name; changes: tests/test_slug.py::test_words\n")
        self.assertTrue(facts["old_tests"]["broken"], facts)

    def test_a_file_is_read_only_under_its_own_spelling(self):
        """Where the system finds client.py as Client.py, a class that is gone would seem to be a file that is there."""
        import lean_facts_broken
        with tempfile.TemporaryDirectory() as folder:
            write(folder, "tests/client.py", CLIENT)
            read = lean_facts_broken.reader(folder)
            with mock.patch.object(lean_facts_broken.os.path, "isfile", return_value=True):
                self.assertEqual((read("tests/Client.py"), read("Tests/client.py")), ("", ""))
            self.assertEqual((read("tests/client.py"), read("./tests/client.py")), (CLIENT, CLIENT))

    def test_a_renamed_class_in_a_fixture(self):
        new = FIXTURE.replace("client.Client()", "client.ApiClient()")
        more = new + "\n\ndef test_new_name():\n    assert client.ApiClient().ping() == 'pong'\n"
        facts = self.take({"client.py": CLIENT, "tests/test_client.py": FIXTURE},
                          {"client.py": CLIENT.replace("Client", "ApiClient"), "tests/test_client.py": more},
                          "P1: tests/test_client.py::test_new_name; changes: tests/test_client.py::test_ping\n")
        self.excused(facts, same=True)

    def test_a_stand_in_beside_the_old_name_is_no_new_way_to_it(self):
        base = {"slug.py": SLUG, "tests/test_slug.py": OLD}
        fake = {"tests/fake.py": SLUG, "tests/test_slug.py": OLD.replace("from slug", "from tests.fake")}
        facts = self.take(base, {"slug.py": UNDER, **fake},
                          "P1: no test: x; changes: tests/test_slug.py::test_words\n")
        self.assertTrue(facts["old_tests"]["broken"], facts)
        self.assertTrue(lean_facts.blocking(facts))

    def test_a_changed_row_of_a_table_is_judged_as_a_changed_test(self):
        facts = self.take({"slug.py": SLUG, "tests/test_slug.py": TABLE},
                          {"slug.py": UNDER, "tests/test_slug.py": TABLE.replace("'a-b'", "'a_b'")},
                          "P1: tests/test_slug.py::test_slugify[a b-a_b]; changes: "
                          "tests/test_slug.py::test_slugify[a b-a-b]\n")
        self.excused(facts, same=False)

    def test_a_row_taken_out_stays_broken(self):
        two = TABLE.replace("[('a b', 'a-b')]", "[('a', 'a'), ('a b', 'a-b')]")
        facts = self.take({"slug.py": SLUG, "tests/test_slug.py": two},
                          {"slug.py": UNDER, "tests/test_slug.py": two.replace(", ('a b', 'a-b')", "")},
                          "P1: no test: x; changes: tests/test_slug.py::test_slugify[a b-a-b]\n")
        self.assertTrue(facts["old_tests"]["broken"], facts)

    def test_a_golden_file_that_had_to_change(self):
        base = {"page.py": PAGE, "tests/test_page.py": GOLDEN, "tests/fixtures/page.html": "<button>OK</button>"}
        change = {"page.py": PAGE.replace("OK", "Save"), "tests/fixtures/page.html": "<button>Save</button>",
                  "tests/test_button.py": SAYS}
        facts = self.take(base, change,
                          "P1: tests/test_button.py::test_says_save; changes: tests/test_page.py::test_page\n")
        self.excused(facts, same=False)

    def test_not_named_by_the_builder_it_stays_broken(self):
        base = {"page.py": PAGE, "tests/test_page.py": GOLDEN, "tests/fixtures/page.html": "<button>OK</button>"}
        change = {"page.py": PAGE.replace("OK", "Save"), "tests/fixtures/page.html": "<button>Save</button>",
                  "tests/test_button.py": SAYS}
        facts = self.take(base, change, "P1: tests/test_button.py::test_says_save\n")
        self.assertTrue(facts["old_tests"]["broken"], facts)


if __name__ == "__main__":
    unittest.main()
