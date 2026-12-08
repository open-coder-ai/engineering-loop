"""Tests that junit_report.py reads real JUnit XML reports as their runners do and refuses hostile ones."""
import contextlib
import io
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tracemalloc
import unittest
from unittest import mock
from xml.etree import ElementTree

from helpers import SCRIPTS, run_script, write

sys.path.insert(0, SCRIPTS)
import junit_report  # noqa: E402
import verify_record  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "junit")
IDENTITY = ["-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false"]
GREEN = b'<testsuite name="s" tests="1" failures="0" errors="0" skipped="0"><testcase classname="c" name="t"/>' \
        b'</testsuite>'
TAIL = re.compile(r"(\d+) passed, (\d+) failed, (\d+) errors, (\d+) skipped, (\d+) flaky, "
                  r"runner exit status (?:-?\d+|not given) \(\d+ reports, sha256 [0-9a-f]{12}\)$")
TRACKED = "target/tracked/TEST-old.xml"


def fixture(*parts):
    """Return a fixture's bytes."""
    with open(os.path.join(FIXTURES, *parts), "rb") as handle:
        return handle.read()


def real():
    """Return {name: expectation} of the real reports."""
    with open(os.path.join(FIXTURES, "real.json"), encoding="utf-8") as handle:
        return json.load(handle)["reports"]


def git(repo, *args):
    """Run git in a folder and return its output."""
    return subprocess.run(["git", "-C", repo, *IDENTITY, *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", check=True).stdout.strip()


def counts(line):
    """Return (passed, failed, errors, skipped, flaky) read back from a count line."""
    found = TAIL.search(line)
    assert found, line
    return tuple(int(number) for number in found.groups())


class Checkout(unittest.TestCase):
    """One recorded verify checkout of a small repo, shared by a class's tests; each test writes its own folder."""

    @classmethod
    def setUpClass(cls):
        """Prepare a checkout of a repo whose commit already holds one report under target/."""
        cls.home = tempfile.mkdtemp()
        cls.repo = os.path.realpath(tempfile.mkdtemp())
        git(cls.repo, "init", "-q", "-b", "main")
        write(cls.repo, "README.md", "start\n")
        write(cls.repo, TRACKED, GREEN.decode())
        git(cls.repo, "add", "-A")
        git(cls.repo, "commit", "-q", "-m", "start")
        cls.env = {"ENGINEERING_LOOP_HOME": cls.home, "ENGINEERING_LOOP_SPECS": ""}
        code, out, err = run_script("verify_checkout.py", "prepare", "--repo", cls.repo, "--into", cls.home,
                                    env=cls.env)
        assert code == 0, out + err
        cls.checkout = next(line[len("checkout: "):] for line in out.splitlines() if line.startswith("checkout: "))
        cls.patch = mock.patch.dict(os.environ, cls.env)
        cls.patch.start()
        cls.serial = 0

    @classmethod
    def tearDownClass(cls):
        cls.patch.stop()
        shutil.rmtree(cls.home, True)
        shutil.rmtree(cls.repo, True)

    def place(self, data, name="TEST-report.xml", root="target"):
        """Write a report in a new folder under a root of the checkout; return its path relative to the checkout."""
        type(self).serial += 1
        rel = f"{root}/r{self.serial}/{name}"
        path = os.path.join(self.checkout, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(data)
        return rel

    def run_it(self, *patterns, names=(), checkout=None, runner_exit=None):
        """Run the reader in-process; return (exit status, printed lines)."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = junit_report.report(checkout or self.checkout, list(patterns), names, runner_exit)
        return status, out.getvalue().splitlines()

    def refused(self, pattern, reason, checkout=None):
        """Assert one pattern is refused, exit 2, with a cannot-check line holding the reason."""
        status, lines = self.run_it(pattern, checkout=checkout)
        self.assertEqual(status, 2, lines)
        self.assertTrue(lines and all(line.startswith("junit xml: cannot check ") for line in lines), lines)
        self.assertIn(reason, " ".join(lines))
        for line in lines:
            self.assertIsNotNone(verify_record.ran_verdict(line), line)
        return lines


class RealReports(Checkout):
    """Every real report reads as its runner counted it."""

    def test_each_real_report_gives_the_runners_counts_and_verdict(self):
        for name, expected in real().items():
            with self.subTest(name):
                status, lines = self.run_it(self.place(fixture("real", name)), runner_exit=expected["runner_exit"])
                self.assertEqual(len(lines), 1, lines)
                found, runner = counts(lines[0]), tuple(expected["runner"])
                self.assertEqual(found, tuple(expected.get("reader", runner)), lines)
                if "reader" in expected:
                    self.assertNotEqual(found, runner)
                    self.assertTrue(expected["differs"])
                self.assertLessEqual(found[0], runner[0], lines)
                self.assertEqual(bool(found[1] + found[2]), bool(runner[1] + runner[2]), lines)
                self.assertEqual(status, expected.get("exit", 0 if expected["green"] else 1), lines)

    def test_a_surefire_flaky_case_counts_as_passed_and_the_line_names_it(self):
        status, lines = self.run_it(self.place(fixture("real", "surefire-flaky.xml")))
        self.assertEqual((status, counts(lines[0])), (0, (3, 0, 0, 1, 1)), lines)
        self.assertIn(", 1 flaky, runner exit status not given (", lines[0])

    def test_a_surefire_case_that_failed_every_rerun_is_a_fail(self):
        status, lines = self.run_it(self.place(fixture("real", "surefire-rerunfail.xml")))
        self.assertEqual((status, counts(lines[0])), (1, (3, 1, 0, 1, 1)), lines)

    def test_bun_nested_suites_agree_with_their_whole_subtree(self):
        status, lines = self.run_it(self.place(fixture("real", "bun-nested.xml")))
        self.assertEqual((status, counts(lines[0])), (1, (2, 1, 0, 1, 0)), lines)

    def test_several_reports_add_up_and_a_glob_reaches_them_once(self):
        first = self.place(fixture("real", "pytest-green.xml"), "TEST-a.xml")
        folder = first.rsplit("/", 1)[0]
        with open(os.path.join(self.checkout, *folder.split("/"), "TEST-b.xml"), "wb") as handle:
            handle.write(fixture("real", "gradle-green.xml"))
        status, lines = self.run_it(f"{folder}/TEST-*.xml", f"{folder}/TEST-a.xml", "target/**/r*/TEST-b.xml")
        self.assertEqual((status, counts(lines[0])), (0, (4, 0, 0, 2, 0)), lines)
        self.assertIn("(2 reports, sha256 ", lines[0])

    def test_the_hash_names_the_reports_bytes(self):
        one = self.run_it(self.place(GREEN))[1][0]
        two = self.run_it(self.place(GREEN.replace(b'name="s"', b'name="z"')))[1][0]
        self.assertNotEqual(one.split("sha256 ")[1], two.split("sha256 ")[1])

    def test_a_named_case_gets_its_own_line(self):
        rel = self.place(fixture("real", "pytest-mixed.xml"))
        status, lines = self.run_it(rel, names=("test_a", "test_m.test_c", "absent"))
        self.assertEqual(status, 1, lines)
        self.assertEqual([line.split(":")[1].strip().split(" (")[0] for line in lines[1:]],
                         ["test_a", "test_m.test_c", "absent"])
        self.assertEqual([counts(line) for line in lines[1:]], [(1, 0, 0, 0, 0), (0, 1, 0, 0, 0), (0, 0, 0, 0, 0)])
        self.assertEqual(self.run_it(rel, names=("test_a",))[0], 1)  # the whole report still has a failure
        self.assertEqual(self.run_it(self.place(fixture("real", "pytest-green.xml")), names=("test_a",))[0], 0)


    def test_a_jest_file_that_failed_to_load_is_missing_so_only_the_runner_exit_makes_it_a_fail(self):
        rel = self.place(fixture("real", "jest-load-failure.xml"))
        status, lines = self.run_it(rel)
        self.assertEqual((status, counts(lines[0])), (0, (1, 0, 0, 0, 0)), lines)
        self.assertIn("runner exit status not given", lines[0])
        status, lines = self.run_it(rel, names=(" a",), runner_exit=1)
        self.assertEqual(status, 1, lines)
        for line in lines:
            self.assertIn("runner exit status 1 (", line)
            self.assertIsNotNone(verify_record.ran_verdict(line), line)
        status, lines = self.run_it(rel, runner_exit=0)
        self.assertEqual(status, 0, lines)
        self.assertIsNone(verify_record.ran_verdict(lines[0]), lines)
        code, out, _ = run_script("junit_report.py", self.checkout, rel, "--runner-exit", "2", env=self.env)
        self.assertEqual(code, 1, out)
        self.assertIn("runner exit status 2 (", out)

    def test_node_nested_suites_count_direct_children_and_a_failure_beneath_still_fails(self):
        for name, status in (("node-nested-green.xml", 0), ("node-nested-mixed.xml", 1)):
            self.assertEqual(self.run_it(self.place(fixture("real", name)))[0], status, name)
        direct = (b'<testsuites><testsuite name="o" tests="2" failures="1" errors="0" skipped="0"><testcase name="a"/>'
                  b'<testsuite name="i" tests="2" failures="2" errors="0" skipped="0"><testcase name="b"><failure/>'
                  b'</testcase><testcase name="c"><failure/></testcase></testsuite></testsuite></testsuites>')
        status, lines = self.run_it(self.place(direct))
        self.assertEqual((status, counts(lines[0])), (1, (1, 2, 0, 0, 0)), lines)
        self.refused(self.place(direct.replace(b'failures="1"', b'failures="0"')), "says failures plus errors 0")


class FixedLine(Checkout):
    """Every line the reader prints gets the intended verdict from today's ran_verdict."""

    def test_every_count_line_over_every_fixture_gets_the_intended_verdict(self):
        seen = 0
        for folder in ("real", "edge"):
            for name in sorted(os.listdir(os.path.join(FIXTURES, folder))):
                data = fixture(folder, name)
                rel = self.place(data)
                tree = ElementTree.fromstring(data)
                cases = [(case.get("classname", ""), case.get("name", "")) for case in tree.iter("testcase")]
                names = sorted({case[1] for case in cases} | {f"{case[0]}.{case[1]}" for case in cases if case[0]})
                status, lines = self.run_it(rel, names=names)
                for line in lines:
                    with self.subTest(name=name, line=line):
                        if line.startswith("junit xml: cannot check case "):
                            self.assertIsNotNone(verify_record.ran_verdict(line))
                            continue
                        intended = junit_report.good(counts(line))
                        self.assertEqual(verify_record.ran_verdict(line) is None, intended)
                        seen += 1
        self.assertGreater(seen, 50)

    def test_a_cannot_check_line_is_never_a_pass(self):
        for name in sorted(os.listdir(os.path.join(FIXTURES, "hostile"))):
            with self.subTest(name):
                self.refused(self.place(fixture("hostile", name)), "")

    def test_the_command_line_prints_the_line_and_exits_with_the_verdict(self):
        rel = self.place(fixture("real", "node-green.xml"))
        code, out, err = run_script("junit_report.py", self.checkout, rel, env=self.env)
        self.assertEqual((code, counts(out)), (0, (2, 0, 0, 1, 0)), out + err)
        rel = self.place(fixture("real", "node-mixed.xml"))
        self.assertEqual(run_script("junit_report.py", self.checkout, rel, env=self.env)[0], 1)
        code, out, _ = run_script("junit_report.py", self.checkout, "target/nothing/*.xml", env=self.env)
        self.assertEqual((code, out.strip()), (2, "junit xml: cannot check target/nothing/_.xml: no report matches"))


class EdgeCases(Checkout):
    """The outcome rules of the design note on the cases real reports do not show."""

    def test_a_failure_inside_system_out_is_text(self):
        status, lines = self.run_it(self.place(fixture("edge", "failure-in-system-out.xml")))
        self.assertEqual((status, counts(lines[0])), (0, (1, 0, 0, 0, 0)), lines)

    def test_an_empty_or_all_skipped_report_is_no_pass(self):
        for name, expected in (("empty-suite.xml", (0, 0, 0, 0, 0)), ("all-skipped.xml", (0, 0, 0, 2, 0))):
            status, lines = self.run_it(self.place(fixture("edge", name)))
            self.assertEqual((status, counts(lines[0])), (1, expected), lines)
            self.assertIsNotNone(verify_record.ran_verdict(lines[0]))

    def test_the_worst_child_wins_and_a_lone_rerun_failure_is_a_fail(self):
        self.assertEqual(counts(self.run_it(self.place(fixture("edge", "worst-wins.xml")))[1][0]), (1, 0, 1, 0, 0))
        status, lines = self.run_it(self.place(fixture("edge", "lone-rerun-failure.xml")))
        self.assertEqual((status, counts(lines[0])), (1, (1, 1, 0, 0, 0)), lines)

    def test_a_suite_attribute_that_is_missing_is_not_checked(self):
        data = b'<testsuites><testsuite name="s"><testcase name="a"/><testcase name="b"><skipped/></testcase>' \
               b'</testsuite></testsuites>'
        self.assertEqual(counts(self.run_it(self.place(data))[1][0]), (1, 0, 0, 1, 0))

    def test_a_rerun_suites_totals_may_fall_short_but_not_exceed(self):
        short = b'<testsuite tests="1" failures="0" errors="0" skipped="0"><testcase name="a"/>' \
                b'<testcase name="b"><flakyFailure/></testcase></testsuite>'
        self.assertEqual(self.run_it(self.place(short))[0], 0)
        over = short.replace(b'tests="1"', b'tests="3"')
        self.refused(self.place(over), "cannot tell: a testsuite says tests 3, its cases count 2")


class Hostile(Checkout):
    """Hostile reports and paths are refused, each with a cannot-check line and exit 2."""

    def test_doctype_and_entity_declarations_are_refused(self):
        for name in ("billion-laughs.xml", "external-entity-text.xml", "external-entity-attribute.xml",
                     "internal-entity.xml", "doctype-only.xml", "parameter-entity.xml"):
            with self.subTest(name):
                started = time.monotonic()
                self.refused(self.place(fixture("hostile", name)), "it has a DOCTYPE or entity declaration")
                self.assertLess(time.monotonic() - started, 2)

    def test_a_report_that_is_not_junit_or_not_well_formed_is_refused(self):
        self.refused(self.place(fixture("hostile", "wrong-root.xml")), "its root is <html>")
        self.refused(self.place(fixture("hostile", "not-well-formed.xml")), "it is not well-formed XML")
        self.refused(self.place(fixture("hostile", "undefined-entity.xml")), "undefined entity")
        self.refused(self.place(b""), "it is not well-formed XML")

    def test_totals_that_disagree_cannot_tell(self):
        for name, said in (("failures-disagree.xml", "failures plus errors 0, its cases count 1"),
                           ("tests-disagree.xml", "tests 5, its cases count 1"),
                           ("skipped-disagree.xml", "skipped 0, its cases count 1"),
                           ("not-a-count.xml", "tests is not a count (4 characters)")):
            with self.subTest(name):
                self.refused(self.place(fixture("hostile", name)), "cannot tell: a testsuite")
                self.refused(self.place(fixture("hostile", name)), said)

    def test_a_report_over_the_cap_is_refused_unread(self):
        data = GREEN[:-len(b"</testsuite>")] + b" " * junit_report.MAX_REPORT_BYTES + b"</testsuite>"
        self.refused(self.place(data), "it is over 32 MiB")

    @unittest.skipUnless(hasattr(os, "mkfifo"), "no FIFO here")
    def test_a_fifo_is_refused_without_waiting(self):
        rel = self.place(b"", "TEST-fifo.xml")
        path = os.path.join(self.checkout, *rel.split("/"))
        os.remove(path)
        os.mkfifo(path)
        started = time.monotonic()
        self.refused(rel, "is not a regular file")
        self.refused(rel.rsplit("/", 1)[0] + "/*.xml", "is not a regular file")
        self.assertLess(time.monotonic() - started, 2)

    def test_a_symbolic_link_out_of_the_checkout_or_on_the_way_is_refused(self):
        outside = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, outside, True)
        with open(os.path.join(outside, "TEST-x.xml"), "wb") as handle:
            handle.write(GREEN)
        rel = self.place(GREEN)
        folder = os.path.dirname(os.path.join(self.checkout, *rel.split("/")))
        try:
            os.symlink(os.path.join(outside, "TEST-x.xml"), os.path.join(folder, "TEST-link.xml"))
            os.symlink(outside, os.path.join(folder, "linked"))
        except (OSError, NotImplementedError):
            self.skipTest("no symbolic links here")
        base = rel.rsplit("/", 1)[0]
        self.refused(f"{base}/TEST-link.xml", "is a symbolic link")
        self.refused(f"{base}/*.xml", "is a symbolic link")
        self.refused(f"{base}/linked/TEST-x.xml", "is a symbolic link")
        self.refused(f"{base}/linked/*.xml", "is a symbolic link")
        status, lines = self.run_it(f"{base}/**/TEST-report.xml")  # ** does not follow the link folder
        self.assertEqual(status, 0, lines)

    def test_a_tracked_report_is_refused(self):
        self.refused(TRACKED, "it is tracked at the commit")
        self.refused("target/tracked/*.xml", "it is tracked at the commit")

    def test_a_report_older_than_the_marker_is_refused(self):
        rel = self.place(GREEN)
        marker = os.stat(os.path.join(self.checkout, ".git", junit_report.verify_checkout.MARKER)).st_mtime
        os.utime(os.path.join(self.checkout, *rel.split("/")), (marker - 10, marker - 10))
        self.refused(rel, "it is older than the checkout")

    def test_a_report_outside_build_target_or_dist_is_refused(self):
        for root in ("reports", "src", "test-results"):
            with self.subTest(root):
                self.refused(self.place(GREEN, root=root), "a report must be under ")
        self.refused(self.place(GREEN, root="src/target"), "a report must be under ")
        for pattern in ("../x/target/a.xml", "target/../README.md", "/etc/hostname", "target", "*/a.xml",
                        "./target/a.xml"):
            with self.subTest(pattern):
                self.refused(pattern, "")

    def test_dist_and_build_are_roots_too(self):
        for root in ("dist", "build"):
            self.assertEqual(self.run_it(self.place(GREEN, root=root))[0], 0)

    def test_one_refused_report_among_good_ones_prints_no_count_line(self):
        good = self.place(GREEN)
        bad = self.place(fixture("hostile", "billion-laughs.xml"))
        status, lines = self.run_it(good, bad)
        self.assertEqual((status, len(lines)), (2, 1), lines)
        self.assertTrue(lines[0].startswith(f"junit xml: cannot check {re.sub('[0-9]', '_', bad)}: "), lines)

    def test_a_checkout_prepare_did_not_record_is_refused(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        os.makedirs(os.path.join(folder, "target"))
        with open(os.path.join(folder, "target", "TEST-a.xml"), "wb") as handle:
            handle.write(GREEN)
        self.refused("target/TEST-a.xml", "not a checkout this machine's verify_checkout.py prepared",
                     checkout=folder)

    def test_too_many_entries_are_refused(self):
        rel = self.place(GREEN)
        with mock.patch.object(junit_report, "MAX_ENTRIES", 3):
            self.refused("target/**/*.xml", "the report paths reach over 3 entries")
        self.assertEqual(self.run_it(rel)[0], 0)


class Review1(Checkout):
    """Round 1 of the review: no report text in a refusal line, clean refusals, linear parsing, root totals."""

    def test_no_refusal_line_reads_as_a_pass_whatever_the_report_or_its_name_holds(self):
        failing = '<testcase classname="c" name="f"><failure/></testcase>'
        values = ("9 passed", "1 passed, 0 failed, 0 errors", "3 tests passed")
        for value in values:
            for attribute in ("tests", "failures", "errors", "skipped"):
                data = f'<testsuite name="s" {attribute}="{value}">{failing}</testsuite>'.encode()
                self.refused(self.place(data), "not a count")
        named = "x 3 passed, 0 failed, 0 errors.xml"
        for data in (b"<nope", b"<html/>", b'<!DOCTYPE testsuite><testsuite/>',
                     b'<testsuite tests="7" failures="0"><testcase name="a"/></testsuite>'):
            rel = self.place(data, named)
            self.refused(rel, "")
            self.refused(rel.rsplit("/", 1)[0] + "/*.xml", "")
        self.refused(self.place(b"<passed9/>"), "its root is <passed_>")
        rel = self.place(GREEN)
        base = rel.rsplit("/", 1)[0]
        os.makedirs(os.path.join(self.checkout, *base.split("/"), "5 passed.xml"))
        self.refused(f"{base}/5 passed.xml", "is a folder")
        if hasattr(os, "mkfifo"):
            os.mkfifo(os.path.join(self.checkout, *base.split("/"), "2 passed, 0 failed.xml"))
            self.refused(f"{base}/2 passed, 0 failed.xml", "is not a regular file")
        self.refused("target/7 passed, 0 failed/*.xml", "no report matches")
        lines = self.refused("target/x.xml", "not a checkout", checkout=os.path.join(self.home, "4 passed, 0 failed"))
        self.assertNotIn("4 passed", " ".join(lines))

    def test_a_huge_count_and_an_unreadable_encoding_are_clean_refusals(self):
        for value in ("1" * 5000, "0" * 4300 + "1", "1234567890", "+2", "2.0", "", "\u0663"):
            with self.subTest(value=value[:12]):
                data = f'<testsuite tests="{value}"><testcase name="a"/></testsuite>'.encode()
                self.refused(self.place(data), "not a count")
        for encoding in ("Shift_JIS", "EUC-KR", "GBK", "UTF-7", "no-such-codec", "hex", "rot13", "idna"):
            with self.subTest(encoding):
                data = f'<?xml version="1.0" encoding="{encoding}"?>\n'.encode() + GREEN
                code, out, err = run_script("junit_report.py", self.checkout, self.place(data), env=self.env)
                self.assertEqual(code, 2, out + err)
                self.assertNotIn("Traceback", err)
                self.assertTrue(out.startswith("junit xml: cannot check "), out)

    def test_deep_nesting_is_refused_fast_and_parsing_has_a_deadline(self):
        for element in ("testsuite", "system-out"):
            with self.subTest(element):
                depth = 100000
                data = (b"<testsuites><testsuite>" + f"<{element}>".encode() * depth + b"<testcase name='a'/>" +
                        f"</{element}>".encode() * depth + b"</testsuite></testsuites>")
                started = time.monotonic()
                self.refused(self.place(data), f"nest deeper than {junit_report.MAX_DEPTH}")
                self.assertLess(time.monotonic() - started, 2)
        depth = junit_report.MAX_DEPTH - 2
        data = b"<testsuite>" * depth + b"<testcase name='a'/>" + b"</testsuite>" * depth
        self.assertEqual(self.run_it(self.place(data))[0], 0)
        with mock.patch.object(junit_report, "PARSE_SECONDS", -1):
            self.refused(self.place(GREEN), "it was not parsed within")

    def test_root_totals_are_checked_too(self):
        clean = b'<testsuite name="s" tests="2" failures="0" errors="0"><testcase name="a"/><testcase name="b"/>' \
                b'</testsuite>'
        for root, said in (('tests="2" failures="1" errors="0"', "failures plus errors 1"),
                           ('errors="3"', "failures plus errors 3"), ('tests="5"', "tests 5"),
                           ('tests="5" failures="0" errors="0"', "tests 5")):
            with self.subTest(root):
                self.refused(self.place(b"<testsuites " + root.encode() + b">" + clean + b"</testsuites>"),
                             f"cannot tell: a testsuites says {said}")
        self.assertEqual(self.run_it(self.place(b'<testsuites tests="2">' + clean + b"</testsuites>"))[0], 0)

    def test_the_pytest_and_jest_allowances_go_one_way_only(self):
        case = b'<testcase name="a"/><testcase name="b"/>'
        more = b'<testsuites><testsuite name="pytest" tests="7" failures="0" errors="0" skipped="0">' + case + \
            b"</testsuite></testsuites>"
        self.assertEqual(self.run_it(self.place(more))[0], 0)
        self.refused(self.place(more.replace(b'tests="7"', b'tests="1"')), "says tests 1")
        self.refused(self.place(more.replace(b'name="pytest"', b'name="other"')), "says tests 7")
        fewer = b'<testsuites name="jest tests" tests="1" failures="0" errors="0"><testsuite name="u" tests="1" ' \
            b'failures="0" errors="0" skipped="0">' + case + b"</testsuite></testsuites>"
        status, lines = self.run_it(self.place(fewer))
        self.assertEqual((status, counts(lines[0])), (0, (1, 0, 0, 1, 0)), lines)
        self.refused(self.place(fewer.replace(b'tests="1"', b'tests="3"')), "says tests 3")
        self.refused(self.place(fewer.replace(b"jest tests", b"other")), "says tests 1")

    def test_a_record_or_marker_that_cannot_be_read_prints_a_refusal_line(self):
        record = os.path.join(self.home, "verify-checkouts.json")
        with open(record, "rb") as handle:
            saved = handle.read()
        self.addCleanup(lambda: open(record, "wb").write(saved))
        with open(record, "w", encoding="utf-8") as handle:
            handle.write("{not json")
        self.refused(self.place(GREEN), "the checkout record cannot be read")


HOSTILE_NAMES = (
    "x \u0663 passed, \u0660 failed", "x \u0969 passed", "x \uff13 passed, \uff10 failed", "\u0663 tests passed",
    "yes \u0663 passed", "t.py::test_a passed", "a::b passed", "tests/x.py::test_a passed", "ok  pkg (cached)",
    "ok pkg 0.1s", "ok  example.com/pkg 0.004s", "test result: ok. 3 passed; 0 failed", "Tests run: 3, Failures: 0",
    "Ran 3 tests in 0.1s OK", "3 passed", "1 passed, 0 failed, 0 errors", "# pass 3 # fail 0", "3 pass 0 fail",
    "x 3 passed, 0 failed, 0 errors", "\u0663 passed", "passed=3", "pass: 3", "3 examples, 0 failures", "OK (3 tests)",
)


def windows_safe(name):
    """Say whether a name can be a file name here (Windows refuses : and a few other characters)."""
    return os.name != "nt" or not any(char in name for char in '<>:"|?*')


class Review2(Checkout):
    """Round 2 of the review: no printed name reads as a pass, a jest todo is not a pass, empty suites do not count."""

    def test_no_line_holding_a_hostile_name_reads_as_a_pass(self):
        seen = 0
        reasons = ("it is not well-formed XML (unclosed token, line 1)", "no report matches",
                   "it has a DOCTYPE or entity declaration", "cannot tell: a testsuite says tests 5, its cases count 2")
        for name in HOSTILE_NAMES:
            shown = junit_report.excerpt(name)
            for reason in reasons:
                for form in (f"junit xml: cannot check target/r/{shown}.xml: {reason}",
                             f"junit xml: cannot check {shown}: {reason}",
                             f"junit xml: cannot check case {shown}: it may be a jest todo, a bare case outside tests"):
                    self.assertIsNotNone(verify_record.ran_verdict(form), form)
                    seen += 1
        for name in filter(windows_safe, HOSTILE_NAMES):
            with self.subTest(name=name):
                for data in (b"<nope", b"<html/>", b"<!DOCTYPE testsuite><testsuite/>",
                             b'<testsuite tests="7" failures="0"><testcase name="a"/></testsuite>'):
                    rel = self.place(data, name + ".xml")
                    seen += len(self.refused(rel, ""))
                    seen += len(self.refused(rel.rsplit("/", 1)[0] + "/*.xml", ""))
                base = self.place(GREEN).rsplit("/", 1)[0]
                folder = os.path.join(self.checkout, *base.split("/"), name)
                os.makedirs(folder)
                seen += len(self.refused(f"{base}/{name}", "is a folder"))
                if hasattr(os, "mkfifo"):
                    os.mkfifo(os.path.join(folder, "TEST-a.xml"))
                    seen += len(self.refused(f"{base}/{name}/*.xml", "is not a regular file"))
                seen += len(self.refused(f"target/{name}/*.xml", "no report matches"))
                seen += len(self.refused(f"{name}/TEST-a.xml", "a report must be under"))
                seen += len(self.refused("target/x.xml", "not a checkout", checkout=os.path.join(self.home, name)))
                rel = self.place(fixture("real", "jest-todo-only.xml"))
                status, lines = self.run_it(rel, names=(name, " later"))
                self.assertEqual(status, 2, lines)
                for line in lines:
                    self.assertIsNotNone(verify_record.ran_verdict(line), line)
                    seen += 1
        self.assertGreaterEqual(seen, 247)

    def test_a_jest_todo_is_skipped_and_a_named_one_cannot_be_told(self):
        status, lines = self.run_it(self.place(fixture("real", "jest-todo-only.xml")), runner_exit=0)
        self.assertEqual((status, counts(lines[0])), (1, (0, 0, 0, 1, 0)), lines)
        self.assertIsNotNone(verify_record.ran_verdict(lines[0]))
        rel = self.place(fixture("real", "jest-todo-green.xml"))
        status, lines = self.run_it(rel, names=(" later", " s"), runner_exit=0)
        self.assertEqual(status, 2, lines)
        self.assertEqual(counts(lines[0]), (2, 0, 0, 2, 0))
        self.assertEqual(lines[1], f"junit xml: cannot check case {junit_report.named(' later')}: it may be a jest "
                                   "todo, a bare case outside tests")
        self.assertEqual(counts(lines[2]), (0, 0, 0, 1, 0))
        shortfall = b'<testsuites name="jest tests"><testsuite tests="0" failures="0" errors="0">' \
            b'<testcase name="a"><skipped/></testcase><testcase name="b"><skipped/></testcase></testsuite></testsuites>'
        self.refused(self.place(shortfall), "says tests 0, its cases count 2")

    def test_an_empty_nested_suite_does_not_count_toward_tests(self):
        padded = b'<testsuite name="s" tests="5" failures="0" errors="0"><testcase name="a"/><testcase name="b"/>' \
            b"<testsuite/><testsuite/><testsuite/></testsuite>"
        self.refused(self.place(padded), "says tests 5, its cases count 2")
        held = padded.replace(b"<testsuite/><testsuite/><testsuite/>",
                              b'<testsuite tests="1"><testcase name="c"/></testsuite><testsuite/>')
        self.refused(self.place(held), "says tests 5, its cases count 3")
        self.assertEqual(self.run_it(self.place(held.replace(b'tests="5"', b'tests="3"', 1)))[0], 0)

    def test_failures_may_count_failure_elements(self):
        data = b'<testsuite tests="2" failures="3" errors="1"><testcase name="a"/><testcase name="b"><failure/>' \
            b"<failure/><failure/><error/></testcase></testsuite>"
        status, lines = self.run_it(self.place(data))
        self.assertEqual((status, counts(lines[0])), (1, (1, 0, 1, 0, 0)), lines)
        self.refused(self.place(data.replace(b'failures="3"', b'failures="5"')), "failures plus errors 6")

    def test_a_repeated_runner_exit_is_refused(self):
        rel = self.place(GREEN)
        for flags in (("--runner-exit", "1", "--runner-exit", "0"), ("--runner-exit", "0", "--runner-exit", "0")):
            code, out, _ = run_script("junit_report.py", self.checkout, rel, *flags, env=self.env)
            self.assertEqual(code, 2, out)
            self.assertTrue(out.startswith("junit xml: cannot check: --runner-exit is given more than once"), out)
            self.assertIsNotNone(verify_record.ran_verdict(out.strip()))


JEST = b'<testsuites name="jest tests" tests="%d" failures="0" errors="0" time="1"><testsuite name="a" errors="0" ' \
       b'failures="0" skipped="0" tests="%d">%s</testsuite></testsuites>'


def jest(said, *cases):
    """Return a jest-junit shaped report whose suite says `said` tests over the given (name, time, body) cases."""
    rows = b"".join(b'<testcase classname=" %s" name=" %s" time="%s">%s</testcase>' % (
        name.encode(), name.encode(), time.encode(), body.encode()) for name, time, body in cases)
    return JEST % (said, said, rows)


class FollowUps(Checkout):
    """W2-49: the review of #216 round 3: case labels, jest todos per case, a rerun beside a todo, suite names."""

    def label(self, rel, name, runner_exit=0):
        """Return (exit status, lines) for one --case name."""
        return self.run_it(rel, names=(name,), runner_exit=runner_exit)

    def shown(self, rel, name):
        """Return the label a --case line prints for a name."""
        found = re.match(r"junit xml: (.*?): \d+ passed", self.label(rel, name)[1][1])
        assert found
        return found.group(1)

    def test_case_labels_that_clean_to_the_same_text_still_differ(self):
        data = (b'<testsuite name="pytest" tests="4" failures="2" errors="0" skipped="0">'
                b'<testcase classname="t" name="test_p[1]"/><testcase classname="t" name="test_p[2]"><failure/>'
                b'</testcase><testcase classname="t" name="test_token_v1"/><testcase classname="t" '
                b'name="test_token_v2"><failure/></testcase></testsuite>')
        rel = self.place(data)
        shown = {name: self.shown(rel, name) for name in
                 ("test_p[1]", "test_p[2]", "test_token_v1", "test_token_v2", "test_token_v3")}
        self.assertEqual(len(set(shown.values())), 5, shown)
        for name, text in shown.items():
            self.assertEqual(text, junit_report.named(name))
            self.assertRegex(text, r"^[A-Za-z/._-]+ \([b-t]{8}\)$")
        green = self.place(GREEN)
        self.assertEqual(len({self.shown(green, name) for name in ("t", "c.t", "u")}), 3)

    def test_the_digest_holds_no_digit_and_no_word_a_verdict_reader_could_take(self):
        rng = random.Random(49)
        for _ in range(2000):
            name = "".join(chr(rng.randint(1, 0x2fff)) for _ in range(rng.randint(0, 12)))
            digest = junit_report.named(name).rsplit("(", 1)[1].rstrip(")")
            self.assertRegex(digest, r"^[bcdfghjklmnpqrst]{8}$")
        self.assertEqual(junit_report.named("x"), junit_report.named("x"))
        self.assertNotEqual(junit_report.named("x"), junit_report.named("y"))
        self.assertEqual(junit_report.named("\ud800"), junit_report.named("\ud800"))

    def test_a_case_label_line_still_reads_as_the_verdict_it_holds(self):
        rel = self.place(fixture("real", "pytest-mixed.xml"))
        for name in ("test_a", "test_m.test_c", "absent", "test_b[1]", "ok", "passed", "1 passed"):
            for status_line in self.label(rel, name)[1][1:]:
                intended = junit_report.good(counts(status_line))
                self.assertEqual(verify_record.ran_verdict(status_line) is None, intended, status_line)
                self.assertIn(junit_report.named(name), status_line)

    def test_a_refused_case_line_holds_the_digest_too(self):
        rel = self.place(fixture("real", "jest-todo-green.xml"))
        lines = self.label(rel, " later")[1]
        self.assertIn(f"cannot check case {junit_report.named(' later')}:", lines[-1])

    def test_a_jest_case_with_a_time_above_zero_is_passed_though_its_file_holds_a_todo(self):
        rel = self.place(fixture("real", "jest-todo-green.xml"))
        status, lines = self.run_it(rel, names=(" a", " later", " s", " b"), runner_exit=0)
        self.assertEqual(status, 2, lines)
        self.assertEqual(counts(lines[1]), (1, 0, 0, 0, 0))
        self.assertTrue(lines[1].startswith(f"junit xml: {junit_report.named(' a')}: 1 passed"), lines)
        self.assertIn("cannot check case", lines[2])
        self.assertEqual(counts(lines[3]), (0, 0, 0, 1, 0))
        self.assertIn("cannot check case", lines[4])  # " b" passed in 0 s: it cannot be told from the todo
        status, lines = self.run_it(rel, names=(" a",), runner_exit=0)
        self.assertEqual((status, counts(lines[1])), (0, (1, 0, 0, 0, 0)), lines)

    def test_a_shortfall_larger_than_the_zero_time_cases_leaves_every_case_unknown(self):
        data = jest(1, ("a", "0.5", ""), ("b", "0.5", ""), ("c", "0", ""))
        rel = self.place(data)
        status, lines = self.run_it(rel, names=(" a", " c"), runner_exit=0)
        self.assertEqual((status, counts(lines[0])), (2, (1, 0, 0, 2, 0)), lines)
        self.assertTrue(all("cannot check case" in line for line in lines[1:]), lines)
        for odd in ("", "x", "-1", "nan", "0.0", "1e-9x", "\u0663"):  # no time above zero a reader can trust
            data = jest(1, ("a", odd, ""), ("b", "0", ""))
            lines = self.run_it(self.place(data), names=(" a",), runner_exit=0)[1]
            self.assertIn("cannot check case", lines[1], (odd, lines))
        for good_time in ("0.5", " 0.5 ", "1e-3", "3"):
            data = jest(1, ("a", good_time, ""), ("b", "0", ""))
            lines = self.run_it(self.place(data), names=(" a",), runner_exit=0)[1]
            self.assertEqual(counts(lines[1]), (1, 0, 0, 0, 0), (good_time, lines))

    def test_a_flaky_sibling_does_not_let_a_todo_read_as_passed(self):
        data = (b'<testsuites name="jest tests" tests="1"><testsuite name="a" tests="1">'
                b'<testcase name="must reject bad token"/><testcase name="f"><flakyFailure/></testcase></testsuite>'
                b"</testsuites>")
        status, lines = self.run_it(self.place(data), names=("must reject bad token",), runner_exit=0)
        self.assertEqual(status, 2, lines)
        self.assertIn("cannot check case", lines[1])
        self.assertEqual(counts(lines[0]), (1, 0, 0, 1, 1), lines)
        for said in (b'tests="1" failures="3"', b'tests="1" skipped="9"'):  # a rerun allowance for jest is not taken
            crafted = data.replace(b'tests="1"><testsuite name="a" tests="1"', b"" + said.split(b" ")[0] +
                                   b'><testsuite name="a" ' + said)
            self.assertEqual(self.run_it(self.place(crafted))[0], 2)
        surefire = fixture("real", "surefire-flaky.xml")
        self.assertEqual(self.run_it(self.place(surefire), runner_exit=0)[0], 0)

    def test_a_jest_root_with_a_name_of_its_own_is_told_by_its_attributes(self):
        custom = fixture("real", "jest-custom-suite-name.xml")
        status, lines = self.run_it(self.place(custom), names=(" alpha", " later"), runner_exit=0)
        self.assertEqual(status, 2, lines)
        self.assertEqual(counts(lines[0]), (1, 0, 0, 1, 0))
        self.assertEqual(counts(lines[1]), (1, 0, 0, 0, 0))
        self.assertIn("cannot check case", lines[2])
        short = custom.replace(b'errors="0" time', b'errors="0" skipped="0" time', 1)
        self.refused(self.place(short), "says tests 1, its cases count 2")
        pytest = (b'<testsuites name="pytest tests"><testsuite name="pytest" tests="0"><testcase name="a"/>'
                  b"</testsuite></testsuites>")
        self.refused(self.place(pytest), "says tests 0, its cases count 1")

    def test_memory_does_not_grow_with_the_cases_of_a_report(self):
        peaks = []
        # a small chunk, so two small reports cross many chunks; no deadline, so a busy machine cannot refuse them
        with mock.patch.object(junit_report, "PARSE_CHUNK", 4096), \
                mock.patch.object(junit_report, "PARSE_SECONDS", 3600):
            for size in (2000, 4000):
                data = jest(size, *[("t", "0.001", "")] * size)
                self.assertGreater(len(data), 16 * junit_report.PARSE_CHUNK)
                tracemalloc.start()
                try:
                    junit_report.parse(data, ("zzz",))
                    peaks.append(tracemalloc.get_traced_memory()[1])
                finally:
                    tracemalloc.stop()
        self.assertLessEqual(peaks[1], peaks[0] + 16 * 1024, peaks)

    def test_the_jest_root_must_be_a_testsuites_element(self):
        for root in (b'name="jest tests" tests="1" failures="0" errors="0" time="1"',
                     b'name="my project" tests="1" failures="0" errors="0" time="1"'):
            data = (b"<testsuite " + root + b'><testcase name="a" time="0.5"/><testcase name="b" time="0"/></testsuite>')
            self.refused(self.place(data), "says tests 1, its cases count 2")
        # the same counts under a testsuites root are a jest report: one todo, one pass
        jest_ok = jest(1, ("a", "0.5", ""), ("b", "0", ""))
        self.assertEqual(self.run_it(self.place(jest_ok), runner_exit=0)[0], 0)


class MovedHead(unittest.TestCase):
    """A checkout whose HEAD is no longer the recorded commit is refused."""

    def test_a_moved_head_is_refused(self):
        home, repo = tempfile.mkdtemp(), os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, home, True)
        self.addCleanup(shutil.rmtree, repo, True)
        git(repo, "init", "-q", "-b", "main")
        write(repo, "a.txt", "a\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "one")
        env = {"ENGINEERING_LOOP_HOME": home, "ENGINEERING_LOOP_SPECS": ""}
        out = run_script("verify_checkout.py", "prepare", "--repo", repo, "--into", home, env=env)[1]
        checkout = next(line[len("checkout: "):] for line in out.splitlines() if line.startswith("checkout: "))
        write(checkout, "target/r/TEST-a.xml", GREEN.decode())
        self.assertEqual(run_script("junit_report.py", checkout, "target/r/TEST-a.xml", env=env)[0], 0)
        git(checkout, "commit", "-q", "--allow-empty", "-m", "moved")
        code, out, _ = run_script("junit_report.py", checkout, "target/r/TEST-a.xml", env=env)
        self.assertEqual(code, 2, out)
        self.assertIn("HEAD is not the recorded commit", out)


def generated(shape, size, rng):
    """Return a green report of `size` cases in one runner's shape, with some skipped and at least one pass."""
    skipped = {index for index in range(1, size) if rng.random() < 0.1}
    rows = []
    for index in range(size):
        body = {"pytest": '<skipped type="pytest.skip" message="later">t.py:1: later</skipped>',
                "node": '<skipped type="skipped" message="later"/>', "bun": "<skipped />",
                "surefire": '<skipped message="later"/>', "gradle": "<skipped/>"}[shape] if index in skipped else ""
        name = f'name="test_{index}" classname="pkg.Case{index % 7}" time="0.001"'
        rows.append(f"<testcase {name}>{body}</testcase>" if body else f"<testcase {name}/>")
    cases, total = "".join(rows), f'tests="{size}"'
    if shape == "node":
        return f'<?xml version="1.0" encoding="utf-8"?>\n<testsuites>{cases}<!-- tests {size} --></testsuites>\n'
    if shape == "bun":
        return (f'<?xml version="1.0" encoding="UTF-8"?>\n<testsuites name="bun test" {total} failures="0" '
                f'skipped="{len(skipped)}"><testsuite name="a.test.ts" {total} failures="0" skipped="{len(skipped)}">'
                f"{cases}</testsuite></testsuites>\n")
    counted = f'{total} errors="0" skipped="{len(skipped)}" failures="0"'
    if shape == "pytest":
        return (f'<?xml version="1.0" encoding="utf-8"?><testsuites name="pytest tests"><testsuite name="pytest" '
                f"{counted}>{cases}</testsuite></testsuites>")
    out = "<system-out><![CDATA[1 failed? no: <failure/>]]></system-out>" if shape == "gradle" else ""
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<testsuite name="pkg.Case" {counted}>'
            f"<properties/>{cases}{out}</testsuite>\n")


class Ordinary(Checkout):
    """No refusal of correct work: 200 generated green reports, 40 per runner shape, all read as green."""

    def test_200_generated_green_reports_are_all_green(self):
        rng, green, seen = random.Random(40), 0, 0
        for shape in ("pytest", "node", "bun", "surefire", "gradle"):
            for number in range(40):
                size = 1 if number == 0 else 200 if number == 1 else rng.randint(1, 200)
                rel = self.place(generated(shape, size, rng).encode("utf-8"))
                status, lines = self.run_it(rel)
                seen += 1
                with self.subTest(shape=shape, size=size):
                    self.assertEqual(status, 0, lines)
                    self.assertIsNone(verify_record.ran_verdict(lines[0]), lines)
                    self.assertEqual(counts(lines[0])[1:3], (0, 0))
                    green += 1
        self.assertEqual((seen, green), (200, 200))


if __name__ == "__main__":
    unittest.main()
