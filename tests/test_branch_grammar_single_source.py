"""The loop-branch grammar has one Python definition, and every site that reads a branch name follows it."""
import ast
import fnmatch
import json
import os
import re
import shlex
import sys
import tempfile
import unittest

from helpers import SCRIPTS, RepoCase, run_script, write

sys.path.insert(0, SCRIPTS)
import gate_trust  # noqa: E402
import loop_gate  # noqa: E402
import loop_paths  # noqa: E402
import merge_policy  # noqa: E402
import verify_record  # noqa: E402

HOOKS = os.path.join(os.path.dirname(SCRIPTS), "hooks")
VALID = ("csv-export", "a1", "x", "7", "payments", "release-2-fixes", "a" * 48, "export-v2")
LEGACY = ("003-csv-export", "001-a", "000-preflight-probe", "120-long-slug-with-many-parts")
REFUSED = ("loop/", "loop/.x", "loop/-x", "main", "project/csv-export", "loop")
NOT_LOOP = ("main", "project/csv-export", "loop", "xloop/a", "feature/loop/a")
# under loop/ but not a valid name: judged fail-closed, never taken for a non-loop branch
ODD = ("loop/", "loop/.x", "loop/-x", "loop/X", "loop/003-Foo_bar", "loop/Csv-Export", "loop/１-x", "loop/١-x")
SEARCH = re.compile(r"\\[dwsDWS]|\[0-9\]|\[a-z|\(\?|\.\+|\.\*|\[\\")  # a regex or glob class written after loop/
REGEX_CALLS = {"compile", "match", "search", "fullmatch", "sub", "findall", "finditer", "split"}
CASE = re.compile(r"in ((?:refs/heads/)?loop/[^)\s]*)\) return 0;; esac")


def strings(node):
    """Return every constant string in an AST node, with the text of an f-string's fixed parts joined."""
    return [part.value for part in ast.walk(node) if isinstance(part, ast.Constant) and isinstance(part.value, str)]


def regex_arguments(tree):
    """Return the strings in the first argument of each re.compile, re.match and like call of a parsed script."""
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in REGEX_CALLS \
                and isinstance(node.func.value, ast.Name) and node.func.value.id == "re" and node.args:
            found |= set(strings(node.args[0]))
    return found


def patterns_in(path):
    """Return [(line, text)] for each string in a script that is a loop/ branch pattern: a regex or a case pattern."""
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read(), path)
    regex = regex_arguments(tree)
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and "loop/" in node.value:
            text = node.value
            after = text.split("loop/", 1)[1]
            if text in regex or SEARCH.search(after) or "case " in text:
                found.add((node.lineno, text))
    return sorted(found)


def script_files():
    """Return every .py under scripts/, in sub-folders too (guard_checks/), as paths relative to it."""
    found = []
    for folder, names, files in os.walk(SCRIPTS):
        names[:] = sorted(name for name in names if name != "__pycache__")
        found += [os.path.relpath(os.path.join(folder, name), SCRIPTS) for name in sorted(files) if name.endswith(".py")]
    return found


def prefix_tests(path):
    """Return the source of each str.startswith call in a script whose argument names loop/."""
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    found = []
    for node in ast.walk(ast.parse(text, path)):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "startswith" \
                and node.args and any("loop/" in part for part in strings(node.args[0])):
            found.append(ast.get_source_segment(text, node))
    return sorted(found)


# every place a script tests a loop/ prefix by hand, instead of through the one grammar; a new one fails the test
PREFIX_TESTS = {
    "gate_trust.py": ['name.startswith(("loop/", "project/"))'],
    "loop_gate.py": ['HEADS.sub("", target).startswith("loop/")', 'ref.startswith("refs/heads/loop/")',
                     'rest.startswith("loop/")'],
    "dry_run.py": ['name.startswith("loop/")'],
}


def shell_accepts(pattern, name):
    """Say whether a shell case pattern matches a branch name, as sh does for a pattern of * and [..] only."""
    full = name if not pattern.startswith("refs/heads/") else f"refs/heads/{name}"  # the template reads the full ref
    return fnmatch.fnmatchcase(full, pattern)


def case_patterns(text):
    """Return the loop/ patterns of the `in loop/...) return 0;; esac` lines of a shell text."""
    return CASE.findall(text)


class OneDefinition(unittest.TestCase):
    """No script writes its own loop/ branch pattern; each imports the one from loop_paths."""

    def test_no_script_or_hook_defines_a_loop_branch_pattern_of_its_own(self):
        """Scan scripts/ and hooks/: the only loop/ pattern is FEATURE_BRANCH in loop_paths.py and the hook's case."""
        own = []
        for name in script_files():
            path = os.path.join(SCRIPTS, name)
            for line, text in patterns_in(path):
                if name == "loop_paths.py" and text == loop_paths.FEATURE_BRANCH.pattern:
                    continue
                if name == "loop_gate.py" and case_patterns(text):
                    continue  # the installed git hook's template: its case pattern is checked below
                own.append(f"{name}:{line}: {text[:80]!r}")
        self.maxDiff = None
        self.assertEqual(own, [], "a loop/ pattern that is not loop_paths.FEATURE_BRANCH: import it instead")

    def test_a_hand_written_loop_prefix_test_is_listed(self):
        """Each startswith("loop/") is in PREFIX_TESTS, so a new one fails here; the scan reads sub-folders too."""
        found = {name: prefix_tests(os.path.join(SCRIPTS, name)) for name in script_files()}
        self.assertEqual({name: tests for name, tests in found.items() if tests},
                         {name: sorted(tests) for name, tests in PREFIX_TESTS.items()})
        self.assertIn(os.path.join("guard_checks", "base.py"), script_files())

    def test_the_scan_finds_a_pattern_written_out(self):
        """The scan is not blind: it names a regex, a prefix test and a case pattern written beside the constant."""
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "site.py")
            write(folder, "site.py", 'import re\nA = re.compile(r"^loop/(\\d+)-")\nB = re.compile(r"^loop/[a-z]+")\n'
                  'C = "case x in loop/[0-9]*-*) return 0;; esac"\nD = "refs/heads/loop/"\nE = f"loop/{1}"\n')
            lines = [line for line, _ in patterns_in(path)]
        self.assertEqual(lines, [2, 3, 4])

    def test_every_site_uses_the_one_constant(self):
        """The sites the design lists hold loop_paths.FEATURE_BRANCH itself, not a copy."""
        self.assertIs(merge_policy.BRANCH, loop_gate.BRANCH)
        self.assertIs(verify_record.BRANCH_NAME, loop_paths.FEATURE_BRANCH)
        for name in VALID + LEGACY:  # the gate takes the grammar's name for every name the grammar takes
            self.assertEqual(loop_gate.BRANCH.match(f"loop/{name}").group(1),
                             loop_paths.FEATURE_BRANCH.match(f"loop/{name}").group(1))


class ShellPatterns(unittest.TestCase):
    """The two shell case patterns (the plugin hook and the git hook template) take the same names."""

    def patterns(self):
        """Return {where: [case patterns]} for claude-hooks.json and the git hook template."""
        with open(os.path.join(HOOKS, "claude-hooks.json"), encoding="utf-8") as handle:
            commands = [hook["command"] for group in json.load(handle)["hooks"]["PreToolUse"] for hook in group["hooks"]]
        return {"claude-hooks.json": [p for command in commands for p in case_patterns(command)],
                "git hook template": case_patterns(loop_gate.HOOK_SCRIPT)}

    def test_each_pattern_is_found(self):
        """Both files hold a case pattern, so the checks below cannot pass by finding nothing."""
        for where, found in self.patterns().items():
            self.assertTrue(found, where)

    def test_each_accepts_every_feature_name_and_legacy_name(self):
        """loop/csv-export and loop/003-csv-export are loop branches to the shell too."""
        for where, found in self.patterns().items():
            for pattern in found:
                for name in VALID + LEGACY:
                    self.assertTrue(shell_accepts(pattern, f"loop/{name}"), f"{where}: {pattern} refuses loop/{name}")

    def test_the_plugin_hook_refuses_what_is_no_loop_branch(self):
        """claude-hooks.json: loop/ alone, loop/.x and loop/-x are no loop branch; nor is any other branch."""
        for pattern in self.patterns()["claude-hooks.json"]:
            for name in REFUSED:
                self.assertFalse(shell_accepts(pattern, name), f"{pattern} accepts {name}")

    def test_the_git_hook_template_takes_everything_under_loop(self):
        """The template is fail-closed: with no python, any name under loop/ is a loop branch; nothing else is."""
        for pattern in self.patterns()["git hook template"]:
            for name in ODD:
                self.assertTrue(shell_accepts(pattern, name), f"{pattern} refuses {name}")
            for name in NOT_LOOP:
                self.assertFalse(shell_accepts(pattern, name), f"{pattern} accepts {name}")

    def test_the_template_takes_every_name_the_plugin_hook_takes(self):
        """The git hook template is never narrower than the plugin hook."""
        found = self.patterns()
        names = [f"loop/{name}" for name in VALID + LEGACY] + list(ODD)
        for narrow in found["claude-hooks.json"]:
            for wide in found["git hook template"]:
                for name in names:
                    if shell_accepts(narrow, name):
                        self.assertTrue(shell_accepts(wide, name), name)

    def test_python_and_shell_agree_on_the_valid_names(self):
        """Every name the Python grammar takes is also taken by the shell pattern (the shell may take more)."""
        for pattern in self.patterns()["git hook template"]:
            for name in VALID + LEGACY:
                self.assertTrue(loop_paths.FEATURE_BRANCH.match(f"loop/{name}"), name)
                self.assertTrue(shell_accepts(pattern, f"loop/{name}"), name)
            for name in REFUSED:
                self.assertIsNone(loop_paths.FEATURE_BRANCH.match(name), name)


class SitesAcceptNamedBranches(unittest.TestCase):
    """Each Python site reads loop/csv-export as it reads loop/003-csv-export."""

    def test_the_gate_reads_both(self):
        """BRANCH, LOOP_PREFIX and LOOP_REF match a named branch and a legacy one, and refuse the others."""
        for name in VALID + LEGACY:
            ref = f"loop/{name}"
            self.assertEqual(loop_gate.BRANCH.match(ref).group(1), name)
            self.assertTrue(loop_gate.LOOP_PREFIX.match(ref), ref)
            self.assertTrue(loop_gate.LOOP_PREFIX.match(f"refs/heads/{ref}"), ref)
            self.assertTrue(loop_gate.LOOP_PREFIX.match(f"heads/{ref}"), ref)
            self.assertEqual(loop_gate.LOOP_REF.match(ref).group(1), ref)
            self.assertEqual(loop_gate.LOOP_REF.match(f"origin:{ref}").group(1), ref)
        for ref in NOT_LOOP:
            self.assertIsNone(loop_gate.BRANCH.match(ref), ref)
            self.assertIsNone(loop_gate.LOOP_PREFIX.match(ref), ref)
            self.assertIsNone(loop_gate.LOOP_REF.match(ref), ref)

    def test_a_name_under_loop_that_is_no_valid_name_is_still_a_loop_branch(self):
        """loop/X, loop/003-Foo_bar, loop/-x, loop/.x and loop/ alone are judged, never taken for non-loop."""
        for ref in ODD:
            self.assertIsNotNone(loop_gate.BRANCH.match(ref), ref)
            self.assertEqual(loop_gate.BRANCH.match(ref).group(1), ref[len("loop/"):])
            self.assertIsNotNone(loop_gate.LOOP_PREFIX.match(ref), ref)
            self.assertIsNotNone(loop_gate.LOOP_PREFIX.match(f"refs/heads/{ref}"), ref)
            self.assertEqual(loop_gate.LOOP_REF.match(f"origin:{ref}").group(1), ref)
            self.assertIsNotNone(merge_policy.BRANCH.match(ref), ref)

    def test_a_loop_name_that_is_no_valid_name_has_no_folder_so_a_change_is_refused(self):
        """No folder is found for it (layout 1 with no such number, or layout 2), so spec first refuses code."""
        with tempfile.TemporaryDirectory() as folder:
            for name in ("X", "-x", "Csv-Export", ""):
                self.assertIsNone(loop_gate.spec_folder({"folder": folder}, name), name)
        with self.assertRaises(loop_gate.CannotCheck):
            loop_gate.item_number("X")

    def test_a_legacy_branch_still_has_its_number(self):
        """A layout-1 run on loop/003-slug finds the spec folder numbered 3, as before."""
        with tempfile.TemporaryDirectory() as folder:
            os.makedirs(os.path.join(folder, "003-csv-export"))
            self.assertEqual(loop_gate.spec_folder({"folder": folder}, "003-csv-export"),
                             os.path.join(folder, "003-csv-export"))
            self.assertIsNone(loop_gate.spec_folder({"folder": folder}, "csv-export"))

    def test_a_layout_2_feature_has_its_folder_by_name(self):
        """A run on loop/csv-export in a layout-2 project folder finds [split]/csv-export."""
        with tempfile.TemporaryDirectory() as folder:
            write(folder, ".layout", loop_paths.LAYOUT_LINE + "\n")
            write(folder, "release-1/split.md", "kind: project\n")
            write(folder, "release-1/csv-export/feature.md", "Goal: x\n")
            self.assertEqual(loop_gate.spec_folder({"folder": folder}, "csv-export"),
                             os.path.join(folder, "release-1", "csv-export"))
            self.assertIsNone(loop_gate.spec_folder({"folder": folder}, "other-thing"))

    def test_a_duplicate_feature_name_cannot_be_checked(self):
        """Two folders with one name refuse the check, never pick one."""
        with tempfile.TemporaryDirectory() as folder:
            write(folder, ".layout", loop_paths.LAYOUT_LINE + "\n")
            for split in ("release-1", "release-2"):
                write(folder, f"{split}/split.md", "kind: project\n")
                write(folder, f"{split}/csv-export/feature.md", "Goal: x\n")
            with self.assertRaises(loop_gate.CannotCheck):
                loop_gate.spec_folder({"folder": folder}, "csv-export")

    def test_the_other_sites_read_both(self):
        """merge_policy, verify_record and gate_trust take a named branch."""
        for name in VALID + LEGACY:
            self.assertTrue(merge_policy.BRANCH.match(f"loop/{name}"), name)
            self.assertEqual(verify_record.BRANCH_NAME.fullmatch(f"loop/{name}").group(1), name)
        self.assertTrue(gate_trust.loop_paths.FEATURE_BRANCH.match("loop/csv-export"))

    def test_verify_record_cannot_judge_a_name_under_loop_that_is_no_valid_name(self):
        """The CI judge refuses such a branch and says why, as it refuses a branch outside loop/."""
        class Args:
            branch = "loop/003-Foo_bar"
            spec_folder = None
            production_key = "key"
        with tempfile.TemporaryDirectory() as specs:
            with self.assertRaises(verify_record.CannotJudge) as raised:
                verify_record.ci_spec_folder(Args(), specs)
        self.assertIn("not a valid name", str(raised.exception))


class NamedBranchIsJudged(RepoCase):
    """A session on a named loop branch is judged as a legacy one is: never silence."""

    def check(self, branch):
        """Return (exit code, output) of a commit check for a code change on this branch with no spec written."""
        self.git("checkout", "-q", "-b", branch)
        return self.check_here()

    def check_here(self):
        """Return (exit code, output) of a commit check for a code change on the branch checked out."""
        specs, _ = self.specs_repo()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        write(self.repo, "src/export.py", "x = 1\n")
        env = {"ENGINEERING_LOOP_SPECS": specs, "ENGINEERING_LOOP_HOME": home.name}
        code, out, err = run_script("loop_gate.py", "check", "commit", "--repo", self.repo, env=env)
        return code, out + err

    def test_a_legacy_branch_with_no_spec_is_refused(self):
        """The baseline: code with no spec on loop/001-export is a finding."""
        code, out = self.check("loop/001-export")
        self.assertIn("spec first", out)
        self.assertNotEqual(code, 0)

    def test_a_named_branch_with_no_spec_is_refused_the_same_way(self):
        """Code with no spec on loop/csv-export is the same finding, not silence."""
        code, out = self.check("loop/csv-export")
        self.assertIn("spec first", out)
        self.assertNotEqual(code, 0)

    def test_a_name_under_loop_that_is_no_valid_name_is_refused_too(self):
        """Code with no spec on loop/003-Foo_bar, loop/X and loop/-x is a finding, not silence."""
        for branch in ("loop/003-Foo_bar", "loop/X", "loop/-x"):
            with self.subTest(branch=branch):
                self.setUp()
                code, out = self.check(branch)
                self.assertIn("spec first", out)
                self.assertNotEqual(code, 0)

    def test_an_arabic_indic_digit_name_is_a_loop_branch_but_no_valid_name(self):
        """loop/١-x is judged as a loop branch, and the grammar refuses it."""
        self.assertIsNotNone(loop_gate.BRANCH.match("loop/١-x"))
        self.assertIsNone(loop_paths.FEATURE_BRANCH.match("loop/١-x"))

    def test_a_name_under_loop_that_is_no_valid_name_is_a_loop_branch_to_the_policy_and_the_trust_check(self):
        """merge_policy and gate_trust read loop/X and loop/-x as loop branches."""
        for branch in ("loop/X", "loop/-x"):
            with self.subTest(branch=branch):
                self.setUp()
                self.git("checkout", "-q", "-b", branch)
                self.assertTrue(merge_policy.on_loop_branch(self.repo))
                self.assertEqual(loop_gate.loop_branch(self.repo), branch[len("loop/"):])
                self.assertTrue(gate_trust.item_branch(self.repo))

    def test_a_tag_of_the_same_name_does_not_hide_the_branch(self):
        """git symbolic-ref --short prints heads/loop/x when a tag loop/x exists: every reader uses the full ref."""
        for branch in ("loop/csv-export", "loop/001-export"):
            with self.subTest(branch=branch):
                self.setUp()
                self.git("checkout", "-q", "-b", branch)
                self.git("tag", branch)
                self.assertEqual(self.git("symbolic-ref", "--quiet", "--short", "HEAD"), f"heads/{branch}")
                self.assertEqual(loop_gate.loop_branch(self.repo), branch[len("loop/"):])
                self.assertTrue(merge_policy.on_loop_branch(self.repo))
                self.assertTrue(gate_trust.item_branch(self.repo))
                code, out = self.check_here()
                self.assertIn("spec first", out)
                full = self.git("symbolic-ref", "--quiet", "HEAD")
                for pattern in case_patterns(loop_gate.HOOK_SCRIPT):
                    self.assertTrue(fnmatch.fnmatchcase(full, pattern), f"{pattern} misses {full}")

    def test_a_named_branch_is_a_loop_branch_to_the_policy(self):
        """merge_policy treats the repo on loop/csv-export as on a loop branch."""
        self.git("checkout", "-q", "-b", "loop/csv-export")
        self.assertTrue(merge_policy.on_loop_branch(self.repo))
        self.assertEqual(loop_gate.loop_branch(self.repo), "csv-export")


class StaleHooks(RepoCase):
    """An installed git hook that predates the grammar is reported with the reinstall command."""

    def hooks_folder(self):
        """Return the production clone's hooks folder."""
        return os.path.join(self.repo, ".git", "hooks")

    def status(self):
        """Return the output of git-hooks status."""
        code, out, err = run_script("loop_gate.py", "git-hooks", "status", "--repo", self.repo)
        self.assertEqual(code, 0, err)
        return out

    def test_the_template_states_its_version(self):
        """Every hook the loop writes carries the version line, and the case pattern takes a named branch."""
        for name in loop_gate.HOOK_CHECKS:
            text = loop_gate.hook_text(name)
            self.assertEqual(loop_gate.hook_version(text), str(loop_gate.HOOK_VERSION), name)
            self.assertIn("in refs/heads/loop/*) return 0;; esac", text)

    def test_a_fresh_install_is_not_stale(self):
        """After git-hooks install, status says installed and names nothing stale."""
        code, out, err = run_script("loop_gate.py", "git-hooks", "install", "--repo", self.repo)
        self.assertEqual(code, 0, err)
        self.assertNotIn("stale", self.status())

    def test_a_hook_of_version_one_is_reported_with_the_reinstall_command(self):
        """A hook written before the version line, with the numbered pattern, is stale and says how to refresh."""
        run_script("loop_gate.py", "git-hooks", "install", "--repo", self.repo)
        for name in loop_gate.HOOK_CHECKS:
            path = os.path.join(self.hooks_folder(), name)
            with open(path, encoding="utf-8", newline="") as handle:
                text = handle.read()
            old = text.replace(f"# engineering-loop git hook version: {loop_gate.HOOK_VERSION}\n", "")
            old = old.replace("in refs/heads/loop/*) return 0", "in loop/[0-9]*-*) return 0")
            with open(path, "w", encoding="utf-8", newline="") as handle:
                handle.write(old)
        shown = self.status()
        reinstall = f"git-hooks install --repo {shlex.quote(os.path.abspath(self.repo))}"
        for name in loop_gate.HOOK_CHECKS:
            line = next(line for line in shown.splitlines() if line.startswith(f"{name}:"))
            self.assertIn("stale: version none", line)
            self.assertIn(reinstall, line)
        self.assertFalse(loop_gate.hooks_installed(self.repo))

    def test_a_hook_with_the_current_version_line_and_an_old_body_is_stale(self):
        """The version line is not trusted: only a hook byte for byte the template is current."""
        run_script("loop_gate.py", "git-hooks", "install", "--repo", self.repo)
        for name in loop_gate.HOOK_CHECKS:
            path = os.path.join(self.hooks_folder(), name)
            with open(path, encoding="utf-8", newline="") as handle:
                text = handle.read()
            with open(path, "w", encoding="utf-8", newline="") as handle:
                handle.write(text.replace("in refs/heads/loop/*) return 0", "in loop/[0-9]*-*) return 0"))
        self.assertFalse(loop_gate.hooks_installed(self.repo))
        for name in loop_gate.HOOK_CHECKS:
            line = next(line for line in self.status().splitlines() if line.startswith(f"{name}:"))
            self.assertIn("stale", line)
            self.assertIn("the version line is current but the text is not", line)
            self.assertIn("git-hooks install --repo", line)

    def test_a_foreign_hook_is_not_called_stale(self):
        """A hook this script did not write is reported as foreign, with no reinstall that would refuse."""
        write(self.hooks_folder(), "pre-commit", "#!/bin/sh\nexit 0\n")
        line = next(line for line in self.status().splitlines() if line.startswith("pre-commit:"))
        self.assertIn("foreign", line)
        self.assertNotIn("stale", line)


if __name__ == "__main__":
    unittest.main()
