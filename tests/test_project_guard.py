"""Tests for project_guard.py: the preflight lines, how the scan is called, each way it fails to run, and the records."""
import hashlib
import itertools
import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

from guard_fixtures import AWS, INDEX, TEST_URL, GitCase
from helpers import SCRIPTS
from test_project_run import preflight

sys.path.insert(0, SCRIPTS)
import project_guard  # noqa: E402
import project_guard_run  # noqa: E402
import project_run  # noqa: E402

TEMPLATE = os.path.join(os.path.dirname(SCRIPTS), "skills", "rules", "templates", "project-preflight.md")


class Settings(unittest.TestCase):
    """`Guard scan: report | enforce | off` and `Guard scan required: yes | no`, read from the approved preflight."""

    def test_the_defaults_are_report_and_not_required(self):
        self.assertEqual(project_guard.read_settings(preflight()), ("report", False))
        found = project_run.read_preflight(preflight())
        self.assertEqual((found["guard_scan"], found["guard_scan_required"]), ("report", False))

    def test_each_mode_and_required_parse(self):
        for value in ("report", "[enforce]", "Enforce", "`off`"):
            self.assertEqual(project_guard.read_settings(preflight(**{"Guard scan": value}))[0],
                             value.strip("[]`").lower())
        self.assertEqual(project_guard.read_settings(preflight(**{"Guard scan required": "[yes]"})), ("report", True))
        self.assertEqual(project_guard.read_settings(preflight(**{"Guard scan": "enforce", "Guard scan required": "no"})),
                         ("enforce", False))

    def test_an_unknown_value_is_a_preflight_error_naming_it(self):
        for bad in ("on", "enforced", "", "strict", "report enforce", "[n]"):
            with self.assertRaises(project_run.Refused, msg=bad) as caught:
                project_run.read_preflight(preflight(**{"Guard scan": bad}))
            self.assertIn("Guard scan:", str(caught.exception))
        for bad in ("maybe", "", "yes no"):
            with self.assertRaises(project_run.Refused, msg=bad) as caught:
                project_run.read_preflight(preflight(**{"Guard scan required": bad}))
            self.assertIn("Guard scan required:", str(caught.exception))

    def test_off_and_required_contradict_and_two_scan_lines_are_refused(self):
        with self.assertRaises(project_run.Refused):
            project_run.read_preflight(preflight(**{"Guard scan": "off", "Guard scan required": "yes"}))
        with self.assertRaises(project_run.Refused):
            project_run.read_preflight(preflight() + "- Guard scan: report\n- Guard scan: enforce\n")

    def test_no_key_is_a_prefix_of_another_and_the_older_guardrails_line_is_a_different_key(self):
        only_required = preflight(**{"Guard scan required": "yes"})
        self.assertEqual(project_guard.values(only_required, "Guard scan"), [], "required is not the mode line")
        both = preflight(**{"Guard scan": "enforce", "Guard scan required": "yes"})
        self.assertEqual((project_guard.values(both, "Guard scan"), project_guard.values(both, "Guard scan required")),
                         (["enforce"], ["yes"]))
        for old in ("report", "enforce", "off", "repo · Policies: scan-secrets", "none · Policies: none", "wild"):
            text = preflight(Guardrails=old)
            self.assertEqual(project_guard.read_settings(text), ("report", False), old)
            self.assertEqual(project_guard.values(text, "Guardrails")[0].split(" ")[0], old.split(" ")[0])
        mixed = preflight(Guardrails="repo · Policies: x") + "- Guard scan: enforce\n"
        self.assertEqual(project_guard.read_settings(mixed)[0], "enforce")
        self.assertNotIn("enforce", project_guard.values(mixed, "Guardrails"))

    def test_the_preflight_check_reads_guardrails_as_before_whatever_the_scan_line_says(self):
        import preflight as checks
        where = tempfile.gettempdir()
        for scan in ("report", "enforce", "off"):
            ctx = {"pre": preflight(Guardrails="none · Policies: none") + f"- Guard scan: {scan}\n", "root": where,
                   "folder": where}
            self.assertEqual(checks.check_guardrails(ctx)[0], "skipped", scan)
        ctx = {"pre": preflight(Guardrails="repo · Policies: scan-secrets") + "- Guard scan: report\n", "root": where,
               "folder": where}
        self.assertEqual(checks.check_guardrails(ctx)[0], "fail", "repo still asks for a chock.lock")

    def test_the_template_documents_both_lines_once_and_they_parse(self):
        with open(TEMPLATE, encoding="utf-8") as handle:
            text = handle.read()
        self.assertEqual((text.count("- Guard scan: [report]"), text.count("- Guard scan required:")), (1, 1))
        self.assertEqual(project_guard.read_settings(text), ("report", False))


class Called(GitCase):
    """How the scan is started, and what the driver reads from it."""

    def put(self, files):
        """Return (base, head) around a commit of files."""
        base = self.git("rev-parse", "HEAD")
        return base, self.commit(files, "change")

    def test_the_scan_is_the_plugins_own_pinned_and_run_in_a_scrubbed_environment(self):
        base, head = self.put({"a.py": "x = 1\n"})
        real = project_guard_run.subprocess.run
        with mock.patch.dict(os.environ, {"GIT_DIR": "/nowhere", "PYTHONPATH": "/nowhere", "KEEP": "1"}), \
                mock.patch.object(project_guard_run.subprocess, "run", wraps=real) as run:
            record = project_guard.scan(self.repo, base, head)
        argv, options = run.call_args.args[0], run.call_args.kwargs
        self.assertEqual(record["outcome"], "pass", record)
        self.assertEqual(argv[argv.index("-E") + 1:argv.index("-E") + 3], ["-s", os.path.join(SCRIPTS, "guard_scan.py")])
        self.assertNotIn("--index", argv)
        self.assertIn("--no-header", argv)
        with open(project_guard_run.INDEX, "rb") as handle:
            digest = hashlib.sha256(handle.read()).hexdigest()
        self.assertEqual(argv[argv.index("--expect-index-sha256") + 1], digest)
        self.assertEqual(record["index_sha256"], digest)
        self.assertLessEqual(options["timeout"], project_guard_run.SCAN_SECONDS)
        self.assertEqual((options["cwd"], options["stdin"]), (SCRIPTS, project_guard_run.subprocess.DEVNULL))
        self.assertEqual(options["env"].get("KEEP"), "1")
        # no caller GIT_* name and no PYTHON*; only the two stops (W2-44b: no lazy fetch, no transport)
        self.assertEqual(sorted(name for name in options["env"] if name.startswith(("GIT_", "PYTHON"))),
                         ["GIT_ALLOW_PROTOCOL", "GIT_NO_LAZY_FETCH"])
        self.assertEqual((options["env"]["GIT_NO_LAZY_FETCH"], options["env"]["GIT_ALLOW_PROTOCOL"]), ("1", ""))
        with open(project_guard_run.MANIFEST, encoding="utf-8") as handle:
            self.assertEqual(record["plugin_version"], json.load(handle)["version"])

    def test_a_secret_is_listed_with_its_place_and_counted(self):
        base, head = self.put({"app.py": f'aws = "{AWS}"\n'})
        record = project_guard.scan(self.repo, base, head)
        self.assertEqual((record["outcome"], record["counts"]["error"]), ("fail", 1))
        self.assertEqual([(item["rule_id"], item["file"], item["line"]) for item in record["findings"]],
                         [("secrets/credential-pattern", "app.py", 1)])
        self.assertEqual(record["packs"], [{"id": name, "outcome": "fail"} for name in INDEX])
        shown = project_guard.lines({**record, "mode": "report", "required": False})
        self.assertIn("- would block in enforce mode: [secrets/credential-pattern] `app.py:1` (commit ", shown[1])
        self.assertTrue(shown[0].startswith(f"guard scan: report, fail; packs {next(iter(INDEX))} fail; commits scanned 1; plugin "), shown[0])
        self.assertIn(f"index sha256 {record['index_sha256'][:12]};", shown[0])

    def test_every_fixture_marker_used_is_listed_for_the_person_who_merges(self):
        base, head = self.put({"tests/test_a.py": f"URL = {TEST_URL}  # guard-scan: fixture\n"})
        record = project_guard.scan(self.repo, base, head)
        self.assertEqual([(m["file"], m["line"]) for m in record["fixture_markers"]], [("tests/test_a.py", 1)])
        self.assertEqual(record["outcome"], "pass")
        shown = project_guard.lines({**record, "mode": "report", "required": False})
        self.assertTrue(any(line.startswith("- fixture marker used: `tests/test_a.py:1` (commit ") for line in shown), shown)
        self.assertTrue(shown[-1].endswith("(the merge is its approval)"), shown)
        self.assertIn("approved by the merge of this pull request", "\n".join(project_guard.section_lines({"items": {"W1": {"guard_scan": {**record, "mode": "report", "required": False}}}})))

    def test_a_file_the_scan_could_not_read_is_listed(self):
        base, head = self.put({"big.bin": b"x" * 10})
        found = {"guardrails": "ran", "packs": [{"id": "p", "mode": "report", "outcome": "pass"}], "results": [],
                 "unscanned": ["big.bin"]}
        with mock.patch.object(project_guard_run, "call", return_value=(found, None)):
            record = project_guard.scan(self.repo, base, head)
        self.assertEqual(record["not_scanned"], ["big.bin"])
        self.assertIn("files not scanned 1", project_guard.lines({**record, "mode": "report", "required": False})[0])

    def test_a_secret_added_in_one_commit_and_removed_in_the_next_is_still_found_with_its_commit(self):
        base = self.git("rev-parse", "HEAD")
        added = self.commit({"app.py": f'aws = "{AWS}"\n'}, "add")
        self.commit({"app.py": "aws = None\n"}, "remove")
        head = self.commit({"README.txt": "later\n"}, "unrelated")
        record = project_guard.scan(self.repo, base, head)
        self.assertEqual((record["outcome"], record["commits"], record["counts"]["error"]), ("fail", 3, 1))
        self.assertEqual([(item["file"], item["commit"]) for item in record["findings"]], [("app.py", added[:12])])
        self.assertIn(f"(commit {added[:12]})", project_guard.lines({**record, "mode": "enforce", "required": False})[1])

    def test_an_empty_range_is_a_skipped_record_that_says_so_not_a_pass(self):
        base = self.git("rev-parse", "HEAD")
        record = project_guard.scan(self.repo, base, base)
        self.assertEqual((record["outcome"], record["reason"], record["commits"]), ("skipped", "no commits in range", 0))
        shown = project_guard.lines({**record, "mode": "enforce", "required": False})
        self.assertEqual(shown, ["guard scan: skipped (no commits in range); mode enforce, required no: no scan ran"])
        self.assertIsNone(project_guard.refusal({**record, "mode": "enforce", "required": False}))

    def test_a_submodule_is_not_scanned_and_is_listed_as_not_scanned(self):
        base = self.git("rev-parse", "HEAD")
        head = self.git_submodule("vendor/lib")
        record = project_guard.scan(self.repo, base, head)
        self.assertEqual(record["not_scanned"], ["vendor/lib"])
        report = {**record, "mode": "report", "required": False}
        self.assertIsNone(project_guard.refusal(report))
        self.assertIn("- not scanned: `vendor/lib`", project_guard.lines(report))
        self.assertIn("not scanned: `vendor/lib`", project_guard.refusal({**report, "mode": "enforce"}))

    def git_submodule(self, path):
        """Commit a gitlink (a submodule entry) at a path and return the commit."""
        self.git("update-index", "--add", "--cacheinfo", f"160000,{self.git('rev-parse', 'HEAD')},{path}")
        self.git("commit", "-q", "-m", "add a submodule")
        return self.git("rev-parse", "HEAD")

    def test_the_scan_data_is_hashed_in_one_digest_and_a_change_during_the_run_is_not_run(self):
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"a.py": "x = 1\n"})
        record = project_guard.scan(self.repo, base, head)
        self.assertEqual(record["data_sha256"], project_guard_run.data_digest())
        digests = iter(["a" * 64, "b" * 64])
        with mock.patch.object(project_guard_run, "data_digest", lambda: next(digests)):
            changed = project_guard.scan(self.repo, base, head)
        self.assertEqual((changed["outcome"], changed["reason"]), ("not_run", "the scan's data files changed during the run"))

    def test_the_same_finding_in_two_commits_is_listed_once_under_the_first(self):
        base = self.git("rev-parse", "HEAD")
        first = self.commit({"app.py": f'aws = "{AWS}"\n'}, "add")
        head = self.commit({"app.py": f'aws = "{AWS}"\n\n'}, "touch")
        record = project_guard.scan(self.repo, base, head)
        self.assertEqual([item["commit"] for item in record["findings"]], [first[:12]])

    def test_a_lockfile_edited_after_its_manifest_in_another_commit_is_not_a_finding(self):
        base = self.git("rev-parse", "HEAD")
        self.commit({"package.json": '{"name": "a", "dependencies": {"b": "1.0.0"}}\n'}, "manifest")
        head = self.commit({"package-lock.json": "{}\n"}, "lock")
        record = project_guard.scan(self.repo, base, head)
        self.assertEqual(record["counts"]["error"], 0, record)

    def test_a_lockfile_without_a_manifest_is_the_same_blocker_in_one_commit_and_in_two(self):
        rule = "supply-chain/lockfile-without-manifest"
        seen = {}
        for name, steps in (("one", [{"one/package-lock.json": "{}\n", "a.py": "x = 1\n"}]),
                            ("two", [{"a.py": "x = 1\n"}, {"two/package-lock.json": "{}\n"}])):
            base = self.git("rev-parse", "HEAD")
            head = base
            for files in steps:
                head = self.commit(files, name)
            record = project_guard.scan(self.repo, base, head)
            hit = [(item["rule_id"], item["file"]) for item in record["findings"]]
            self.assertEqual(hit, [(rule, f"{name}/package-lock.json")], (name, record))
            self.assertEqual(record["counts"]["error"], 1, (name, record))
            seen[name] = record
            self.assertIsNone(project_guard.refusal({**record, "mode": "report", "required": False}))
            self.assertIn(rule, project_guard.refusal({**record, "mode": "enforce", "required": False}))
        self.assertEqual(seen["one"]["findings"][0]["commit"], seen["two"]["findings"][0]["commit"])

    def test_a_single_commit_finding_is_listed_once_and_keeps_its_commit(self):
        base, head = self.put({"app.py": f'aws = "{AWS}"\n'})
        record = project_guard.scan(self.repo, base, head)
        self.assertEqual([(item["rule_id"], item["commit"]) for item in record["findings"]],
                         [("secrets/credential-pattern", head[:12])])
        self.assertEqual(record["counts"]["error"], 1)

    def scanned(self, base, head):
        """Return (the record, the span of each scan started) for base..head, with the real scan."""
        with mock.patch.object(project_guard_run, "call", wraps=project_guard_run.call) as call:
            record = project_guard.scan(self.repo, base, head)
        return record, [one.args[2] for one in call.call_args_list]

    def test_one_commit_and_its_range_are_one_scan_and_a_changed_file_is_scanned_again(self):
        base, head = self.put({"a.py": "x = 1\n"})
        record, spans = self.scanned(base, head)
        self.assertEqual((record["outcome"], spans), ("pass", [["--base", f"{head}^", "--head", head]]))
        self.git("reset", "-q", "--hard", base)
        changed = self.commit({"a.py": f'aws = "{AWS}"\n'}, "change")
        record, spans = self.scanned(base, changed)
        self.assertEqual((record["counts"]["error"], spans), (1, [["--base", f"{changed}^", "--head", changed]]))

    def test_two_commits_and_their_range_are_three_scans(self):
        base = self.git("rev-parse", "HEAD")
        self.commit({"a.py": "x = 1\n"}, "one")
        head = self.commit({"a.py": "x = 2\n"}, "two")
        self.assertEqual(len(self.scanned(base, head)[1]), 3)

    def test_a_replace_ref_does_not_make_a_range_look_like_its_one_commit(self):
        base = self.git("rev-parse", "HEAD")
        first = self.commit({"a.py": f'aws = "{AWS}"\n'}, "one")
        head = self.commit({"a.py": "x = 2\n"}, "two")
        self.git("replace", "--graft", head, base)
        record, spans = self.scanned(base, head)
        self.assertEqual((len(spans), [item["commit"] for item in record["findings"]]), (3, [first[:12]]))

    def test_more_commits_than_the_limit_is_not_run_and_the_reason_says_why(self):
        base = self.git("rev-parse", "HEAD")
        self.commit({"a.py": "x = 1\n"}, "one")
        head = self.commit({"a.py": "x = 2\n"}, "two")
        with mock.patch.object(project_guard_run, "MAX_COMMITS", 1), mock.patch.object(project_guard_run, "MAX_PARTS", 1):
            record = project_guard.scan(self.repo, base, head)
        self.assertEqual(record["outcome"], "not_run")
        self.assertIn("2 commits, more than the 1 the driver scans", record["reason"])

    def scan_fake_commits(self, count):
        """Scan `count` made-up commits with a stand-in for the scan itself; return (the record, each call's deadline)."""
        fake = [(f"{number:040x}", [f"{number - 1:040x}"] if number else []) for number in range(count)]
        deadlines = []
        empty = {"guardrails": "ran", "packs": [], "results": [], "unscanned": []}

        def call(prefix, tree, span, deadline, salt):
            """Record the deadline; answer with a scan that found nothing."""
            deadlines.append(deadline)
            return empty, None
        ticks = itertools.count()  # a part's deadline is the clock plus a span; Windows' clock ticks every 15.6 ms,
        clock = types.SimpleNamespace(monotonic=lambda: float(next(ticks)))  # so the parts of a fast run would tie
        with mock.patch.object(project_guard_run, "commits_of", return_value=fake), \
                mock.patch.object(project_guard_run, "call", call), mock.patch.object(project_guard_run, "time", clock):
            return project_guard.scan(self.repo, "a", "b"), deadlines

    def test_an_item_of_many_commits_is_scanned_in_parts_each_with_its_own_time(self):
        """450 commits (more than the old 200) are scanned: three parts, each given its own deadline."""
        record, deadlines = self.scan_fake_commits(450)
        self.assertNotEqual(record["outcome"], "not_run", record)
        self.assertEqual((len(deadlines), len(set(deadlines))), (451, 3))  # 450 commits and the range, in 3 parts
        self.assertEqual(record["commits"], 450)

    def test_an_item_past_the_last_part_is_still_not_run_and_the_reason_says_why(self):
        limit = project_guard_run.MAX_COMMITS * project_guard_run.MAX_PARTS
        self.assertNotEqual(self.scan_fake_commits(limit)[0]["outcome"], "not_run")  # the limit itself is scanned
        record, deadlines = self.scan_fake_commits(limit + 1)
        self.assertEqual((record["outcome"], deadlines), ("not_run", []))
        self.assertIn(f"{limit + 1} commits, more than the {limit} the driver scans", record["reason"])


if __name__ == "__main__":
    unittest.main()
