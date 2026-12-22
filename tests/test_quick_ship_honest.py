"""From `verify` to `done` honest work is not refused: caches, a person's note, a push without -u, the gate's quick
rules, and no path of this computer in any text for GitHub."""
import os
import subprocess
import sys
import types
import unittest

from helpers import SCRIPTS, write
from quick_walk import CHECKS_TEST, Walk, read

sys.path.insert(0, SCRIPTS)
import quick_ship  # noqa: E402


class NoIgnore(Walk):
    """A repo whose .gitignore does not list Python's caches."""

    def setUp(self):
        super().setUp()
        os.remove(os.path.join(self.repo, ".gitignore"))
        self.commit("no ignore file")
        self.git("push", "-q", "origin", "main")
        self.spec = self.approved()
        self.build(self.spec)
        self.commit_reviewed()
        subprocess.run([sys.executable, *CHECKS_TEST.split()[1:]], cwd=self.repo, capture_output=True, check=True)

    def test_caches_left_by_the_leads_own_tests_do_not_stop_verify(self):
        self.assertIn("__pycache__", self.git("status", "--porcelain", "--untracked-files=all"))
        self.assertIn("Start engineering-loop:verifier-agent", self.q("verify"))

    def test_a_changed_tracked_file_still_stops_verify(self):
        write(self.repo, "slug.py", "def slugify(text):\n    return text\n")
        self.assertIn("not committed", self.q("verify", code=2))
        self.git("add", "slug.py")
        self.assertIn("not committed", self.q("verify", code=2))


class Ship(Walk):
    """A verified run."""

    def setUp(self):
        super().setUp()
        self.spec = self.approved()
        self.build(self.spec)
        self.commit_reviewed()
        self.verified(self.spec)

    def context(self):
        """Return what the pull request text is scrubbed with."""
        return types.SimpleNamespace(spec=self.spec, specs=self.specs, repo=self.repo)

    def test_a_branch_pushed_without_u_is_pushed(self):
        self.git("push", "-q", "origin", "loop/slug")
        self.assertIn("gh pr create", self.q("ship"))
        self.assertFalse(os.path.exists(os.path.join(self.spec, ".run", "prompts", "checkout")))

    def test_a_commit_origin_lacks_is_still_refused(self):
        self.git("push", "-q", "origin", "loop/slug")
        self.git("commit", "-q", "--allow-empty", "-m", "later")
        self.assertIn("git push", self.q("ship"))

    def test_no_path_of_this_computer_is_left_in_a_text(self):
        notes = os.path.join(os.path.expanduser("~"), "notes")
        for leak in (notes, "/home/somebody/x", "/Users/somebody/x", "C:\\Users\\somebody\\x",
                     "me@box:/home/me/specs.git", self.spec):
            with self.subTest(leak):
                said = quick_ship.scrub_paths(self.context(), f"see {leak} now")
                for word in ("somebody", "me@box", self.spec, notes):
                    self.assertNotIn(word, said)

    def test_a_specs_remote_on_a_machine_is_not_published(self):
        for address in ("me@box:/home/me/specs.git", "ssh://me@box/home/me/specs.git", "me@box.lan:~/specs.git",
                        "me@box.lan:/home/me/specs.git", "me@box:specs.git", "/srv/specs.git"):
            with self.subTest(address):
                self.git("remote", "add", "origin", address, repo=self.specs)
                self.assertIn("not published", quick_ship.spec_link(self.context()))
                self.git("remote", "remove", "origin", repo=self.specs)
        self.git("remote", "add", "origin", "git@github.com:org/specs.git", repo=self.specs)
        self.assertIn("github.com/org/specs.git", quick_ship.spec_link(self.context()))


class Gate(Walk):
    """The gate's quick rules: the brief and the scope say what the loop-file and spec-first rules say."""

    declared = "slug.py"

    def brief_files(self, spec):
        super().brief_files(spec)
        plan = read(spec, "plan.md")
        write(spec, "plan.md", plan.replace("slug.py", self.declared))

    def check(self, event="commit"):
        """Run the gate's check as the lead does; return (exit code, output)."""
        return self.shell(f"{self.gate_script()} check {event}")

    def test_a_declared_file_in_a_spec_kit_folder_is_accepted(self):
        self.declared = "slug.py, specs/001-login/spec.md"
        spec = self.approved()
        self.build(spec)
        write(self.repo, "specs/001-login/spec.md", "# Login\n")
        code, out = self.check()
        self.assertNotIn("loop files", out)
        self.assertEqual(code, 0, out)

    def test_an_undeclared_loop_file_is_still_refused_by_the_scope_rule(self):
        spec = self.approved()
        self.build(spec)
        write(self.repo, "specs/001-login/spec.md", "# Login\n")
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("specs/001-login/spec.md", out)
        self.assertNotIn("loop files", out)
        self.commit("[001] T01: beyond the brief")
        code, out = self.check("push")
        self.assertEqual(code, 1, out)
        self.assertIn("specs/001-login/spec.md", out)

    def test_a_commit_before_the_approved_brief_is_still_refused(self):
        self.q("open", "slug", "--model-explore", "sonnet", "--model-write", "sonnet", "--model-review", "sonnet",
               "--model-lead", "sonnet")
        write(self.repo, "slug.py", "def slugify(text):\n    return '-'.join(text.split())\n")
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("has not approved this brief", out)


if __name__ == "__main__":
    unittest.main()
