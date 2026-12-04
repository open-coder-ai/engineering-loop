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
SEARCH = re.compile(r"\\[dwsDWS]|\[0-9\]|\[a-z|\(\?|\.\+|\.\*|\[\\")  # a regex or glob class written after loop/
REGEX_CALLS = {"compile", "match", "search", "fullmatch", "sub", "findall", "finditer", "split"}
CASE = re.compile(r"in (loop/[^)\s]*)\) return 0;; esac")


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


def shell_accepts(pattern, name):
    """Say whether a shell case pattern matches a branch name, as sh does for a pattern of * and [..] only."""
    return fnmatch.fnmatchcase(name, pattern)


def case_patterns(text):
    """Return the loop/ patterns of the `in loop/...) return 0;; esac` lines of a shell text."""
    return CASE.findall(text)


class OneDefinition(unittest.TestCase):
    """No script writes its own loop/ branch pattern; each imports the one from loop_paths."""

    def test_no_script_or_hook_defines_a_loop_branch_pattern_of_its_own(self):
        """Scan scripts/ and hooks/: the only loop/ pattern is FEATURE_BRANCH in loop_paths.py and the hook's case."""
        own = []
        for name in sorted(os.listdir(SCRIPTS)):
            if name.endswith(".py"):
                path = os.path.join(SCRIPTS, name)
                for line, text in patterns_in(path):
                    if name == "loop_paths.py" and text == loop_paths.FEATURE_BRANCH.pattern:
                        continue
                    if name == "loop_gate.py" and case_patterns(text):
                        continue  # the installed git hook's template: its case pattern is checked below
                    own.append(f"{name}:{line}: {text[:80]!r}")
        self.maxDiff = None
        self.assertEqual(own, [], "a loop/ pattern that is not loop_paths.FEATURE_BRANCH: import it instead")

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
        self.assertIs(loop_gate.BRANCH, loop_paths.FEATURE_BRANCH)
        self.assertIs(merge_policy.BRANCH, loop_paths.FEATURE_BRANCH)
        self.assertIs(verify_record.BRANCH_NAME, loop_paths.FEATURE_BRANCH)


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

    def test_each_refuses_what_is_no_loop_branch(self):
        """loop/ alone, loop/.x and loop/-x are no loop branch; nor is any other branch."""
        for where, found in self.patterns().items():
            for pattern in found:
                for name in REFUSED:
                    self.assertFalse(shell_accepts(pattern, name), f"{where}: {pattern} accepts {name}")

    def test_the_two_patterns_are_one_pattern(self):
        """The plugin hook and the git hook template do not drift apart."""
        found = self.patterns()
        self.assertEqual(set(found["claude-hooks.json"]), set(found["git hook template"]))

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
        for ref in REFUSED:
            self.assertIsNone(loop_gate.BRANCH.match(ref), ref)
            self.assertIsNone(loop_gate.LOOP_PREFIX.match(ref), ref)
            self.assertIsNone(loop_gate.LOOP_REF.match(ref), ref)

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


class NamedBranchIsJudged(RepoCase):
    """A session on a named loop branch is judged as a legacy one is: never silence."""

    def check(self, branch):
        """Return (exit code, output) of a commit check for a code change on this branch with no spec written."""
        self.git("checkout", "-q", "-b", branch)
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
            self.assertIn("in loop/[a-z0-9]*) return 0;; esac", text)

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
            old = old.replace("loop/[a-z0-9]*) return 0", "loop/[0-9]*-*) return 0")
            with open(path, "w", encoding="utf-8", newline="") as handle:
                handle.write(old)
        shown = self.status()
        reinstall = f"git-hooks install --repo {shlex.quote(os.path.abspath(self.repo))}"
        for name in loop_gate.HOOK_CHECKS:
            line = next(line for line in shown.splitlines() if line.startswith(f"{name}:"))
            self.assertIn("stale: version none", line)
            self.assertIn(reinstall, line)
        self.assertFalse(loop_gate.hooks_installed(self.repo))

    def test_a_foreign_hook_is_not_called_stale(self):
        """A hook this script did not write is reported as foreign, with no reinstall that would refuse."""
        write(self.hooks_folder(), "pre-commit", "#!/bin/sh\nexit 0\n")
        line = next(line for line in self.status().splitlines() if line.startswith("pre-commit:"))
        self.assertIn("foreign", line)
        self.assertNotIn("stale", line)


if __name__ == "__main__":
    unittest.main()
