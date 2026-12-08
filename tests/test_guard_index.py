"""Tests that the pack index is data: it resolves, ships in report mode, and no script, skill or test names a pack."""
import glob
import json
import os
import tempfile
import unittest

from guard_fixtures import INDEX, guard_scan
from helpers import SCRIPTS, run_script

PLUGIN = os.path.dirname(SCRIPTS)


class Index(unittest.TestCase):
    """The pack index is data: it resolves, ships in report mode, and no script, skill or test names a pack."""

    def test_the_shipped_index_resolves_and_every_pack_ships_in_report_mode(self):
        self.assertTrue(INDEX)
        for pack in INDEX.values():
            self.assertEqual(pack["mode"], "report", pack["id"])
            self.assertTrue(set(pack["checks"]) <= set(guard_scan.REGISTRY), pack["id"])
            self.assertTrue(pack["propose_when"] and pack["title"] and pack["purpose"], pack["id"])

    def test_every_check_in_the_registry_is_in_some_pack_and_every_data_file_it_reads_exists(self):
        listed = {check for pack in INDEX.values() for check in pack["checks"]}
        self.assertEqual(listed, set(guard_scan.REGISTRY))
        for name in ("secret_patterns.json", "secret_patterns_extra.json", "invisible_chars.json", "actions.json",
                     "install_scripts.json", "lockfiles.json", "test_skips.json", "fixtures.json", "checks.json",
                     "SOURCES.md"):
            self.assertTrue(os.path.exists(os.path.join(guard_scan.DATA, name)), name)
        guard_scan.compiled("secret_patterns.json")
        guard_scan.compiled("invisible_chars.json")

    def test_the_sources_file_names_the_catalog_release_and_commit_and_the_secret_file_list_has_one_copy(self):
        with open(os.path.join(guard_scan.DATA, "SOURCES.md"), encoding="utf-8") as handle:
            text = handle.read()
        for word in ("v1.2.0", "e3d71d0", "Apache-2.0", "scan-secrets", "block-invisible-unicode", "fixture"):
            self.assertIn(word, text)
        self.assertFalse(os.path.exists(os.path.join(guard_scan.DATA, "secret_files.json")))

    def test_the_sources_file_cites_npm_and_documents_the_known_limits_and_the_data_names_every_listed_script(self):
        with open(os.path.join(guard_scan.DATA, "SOURCES.md"), encoding="utf-8") as handle:
            text = " ".join(handle.read().split())
        for word in ("docs, using-npm/scripts", "prepare", "base64", "skipIf(True)", ".only", "homoglyphs", "cosmetic",
                     "fixtures.json", "scan/file-not-scanned", "physicalLocation", "--no-header", "person who merges",
                     "scan/submodule-not-scanned", "project record"):
            self.assertIn(word, text)
        self.assertEqual(guard_scan.data("install_scripts.json")["script_levels"]["prepare"], "warning")

    def test_an_index_with_an_unknown_check_a_repeated_id_or_a_bad_mode_is_refused(self):
        with open(guard_scan.INDEX, encoding="utf-8") as handle:
            good = json.load(handle)["packs"][0]
        with tempfile.TemporaryDirectory() as folder:
            for label, packs in (("unknown", [{**good, "checks": ["no-such-check"]}]), ("repeat", [good, good]),
                                 ("mode", [{**good, "mode": "off"}]), ("none", [{**good, "checks": []}])):
                path = os.path.join(folder, f"{label}.json")
                with open(path, "w", encoding="utf-8") as handle:
                    json.dump({"packs": packs}, handle)
                code, out, err = run_script("guard_scan.py", "packs", "--index", path)
                self.assertEqual((code, out), (2, "guardrails: not run\n"), label)
                self.assertIn("not a valid pack index", err, label)

    def test_check_ids_are_namespaced_kebab_case_and_the_cwe_facts_name_only_registered_checks(self):
        for name in guard_scan.REGISTRY:
            self.assertRegex(name, r"^[a-z][a-z0-9-]*/[a-z][a-z0-9-]*$")
        for pack in INDEX:
            self.assertRegex(pack, r"^[a-z][a-z0-9-]*$")
        facts = guard_scan.data("checks.json")
        for name, fact in facts.items():
            if name != "_":
                self.assertIn(name, guard_scan.REGISTRY)
                self.assertRegex(fact["cwe"], r"^CWE-\d+$")

    def test_the_packs_command_lists_each_pack_with_its_mode(self):
        code, out, _ = run_script("guard_scan.py", "packs")
        self.assertEqual(code, 0)
        for pack in INDEX.values():
            self.assertIn(f"{pack['id']} [{pack['mode']}]", out)
        listed = json.loads(run_script("guard_scan.py", "packs", "--format", "json")[1])
        self.assertEqual([pack["id"] for pack in listed], list(INDEX))

    def test_no_script_skill_or_test_text_holds_a_pack_id(self):
        files = glob.glob(os.path.join(SCRIPTS, "**", "*.py"), recursive=True)
        files += glob.glob(os.path.join(PLUGIN, "skills", "**", "*.md"), recursive=True)
        files += glob.glob(os.path.join(os.path.dirname(os.path.abspath(__file__)), "*.py"))
        self.assertGreater(len(files), 100)
        for path in files:
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
            for pack in INDEX:
                self.assertNotIn(pack, text, f"{os.path.relpath(path, PLUGIN)} names the pack {pack}")


if __name__ == "__main__":
    unittest.main()
