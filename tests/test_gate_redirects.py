"""P5b round 6 (D): redirect targets are expanded as arguments are; a write target the gate cannot resolve is refused
where the line is in, or names, a specs repo, the loop's home or the grant folder."""
import os
import re
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS, write

sys.path.insert(0, SCRIPTS)
from test_gate_layout2 import Layout2Base, PreviousFolderAndCdpath  # noqa: E402

WRITER = re.compile(r"cp a (\S+)")


def redirect_forms(command):
    """Return the command with its `cp a TARGET` written as each kind of redirect to TARGET, [] when it has none."""
    if not WRITER.search(command) or "env -C" in command:  # a redirect is made by the shell, in its own folder, not env's
        return []
    return [WRITER.sub(lambda found: f"echo x {operator} {found.group(1)}", command)
            for operator in (">>", ">", "2>>", "&>")] + [
        WRITER.sub(lambda found: f"{{ echo x; }} >> {found.group(1)}", command),
        WRITER.sub(lambda found: f"( echo x ) >> {found.group(1)}", command),
        WRITER.sub(lambda found: f"echo x 2>{found.group(1)}", command)]


class RedirectTargets(Layout2Base):
    """A redirect's target gets the same expansion as an argument."""

    def setUp(self):
        """Make folders to move between, and forget the shell's OLDPWD."""
        super().setUp()
        for name in ("build", "src", "sub"):
            os.makedirs(os.path.join(self.mine, name), exist_ok=True)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("OLDPWD", None)

    def test_every_argument_form_of_the_previous_folder_is_refused_as_a_redirect_too(self):
        count = 0
        for command in (*PreviousFolderAndCdpath.FOLLOWED, *PreviousFolderAndCdpath.UNKNOWN):
            for form in redirect_forms(command):
                count += 1
                with self.subTest(command=form):
                    self.assertTrue(self.refusals(form, self.specs, self.mine), form)
        self.assertGreater(count, 40)

    def test_the_named_redirect_forms_are_refused(self):
        for command in ("echo x >> ~-/.git/config", "echo x > ${OLDPWD}/.git/hooks/x", "echo x 2>$OLDPWD/.git/config",
                        "{ echo x; } >> ~-/.git/config", "echo x >> ${OLDPWD:?}/.git/config",
                        "echo x >> ${OLDPWD:-/nowhere}/.git/config", "cd .. && echo x >> ${OLDPWD:?}/.git/config",
                        "cd .. && { echo x; } >> ~-/.git/hooks/pre-commit"):
            with self.subTest(command=command):
                self.assertTrue(self.refusals(command, self.specs, self.mine), command)

    def test_a_redirect_to_the_previous_folder_in_the_checkout_is_plain(self):
        for command in ("cd src && echo x > ~-/out.txt", "cd build; echo x >> $OLDPWD/log; cd -", "echo x > ${OLDPWD:-.}/y"):
            with self.subTest(command=command):
                self.assertEqual(self.refusals(command, self.mine, self.mine), [], command)


class UnresolvedTargets(Layout2Base):
    """A write target the gate cannot resolve exactly is refused near a specs repo, the home or the grants."""

    CASES = ("x=$PWD; cd /tmp; echo x >> $x/.git/config", "echo x >> `pwd`/.git/config",
             "echo x >> ${PWD%/}/.git/config", "echo x >> ${PWD:-x}/.git/config", "for d in $OLDPWD; do echo x >> $d/.git/config; done",
             "cd ..; echo x >> $(basename {specs})/.git/config", "cp a .git/hooks/p$(echo 1)",
             "x=$PWD; cd /tmp; cp a $x/.git/hooks/pre-commit", "cp a `pwd`/.git/hooks/p", "tee .git/hooks/p$(echo 1) < /dev/null",
             "x=.git; cp a $x/hooks/pre-commit", "touch .git/hooks/$(echo p)", "sed -i s/a/b/ .git/hooks/p$(echo 1)")

    def setUp(self):
        """Plant files a glob can match, and forget the shell's OLDPWD."""
        super().setUp()
        hooks = os.path.join(self.specs, ".git", "hooks")
        write(hooks, "x", "old\n")
        write(hooks, "p1", "old\n")
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("OLDPWD", None)

    def test_an_unresolvable_target_is_refused_in_the_specs_repo(self):
        for command in self.CASES:
            command = command.replace("{specs}", self.specs)
            with self.subTest(command=command):
                self.assertTrue(self.refusals(command, self.specs, self.mine), command)

    def test_an_unresolvable_target_is_refused_when_a_word_names_the_specs_repo_or_the_home(self):
        for command in (f"ls {self.specs} > /dev/null; echo x > $(echo f)", f"cd {self.specs}; cd /tmp; echo x > $(echo f)",
                        f"echo x >> $(echo {self.specs})/.git/config", f"cp {self.home}/a $(echo f)",
                        f"x=1; cp a $x; cat {self.home}/person-step-grants/y"):
            with self.subTest(command=command):
                self.assertTrue(self.refusals(command, self.mine, self.mine), command)

    def test_bracket_and_dot_star_globs_are_matched_against_the_file_system(self):
        for command in (f"cp a {self.specs}/.[g]it/hooks/x", f"cp a {self.specs}/.*/hooks/x", f"cd {self.specs}; cp a .g*/hooks/x",
                        f"echo x >> {self.specs}/.[g]it/hooks/p1", f"echo x >> {self.specs}/.*/hooks/p?",
                        f"cd {self.specs}; echo x >> .g*/hooks/x", f"cp a {self.specs}/.[g]it/hooks/",
                        f"cp a {self.specs}/.[g]it/co[n]fig"):
            with self.subTest(command=command):
                self.assertTrue(self.refusals(command, self.mine, self.mine), command)

    def test_the_same_forms_pass_in_a_feature_checkout_that_names_no_protected_place(self):
        for command in ("x=$PWD; cd /tmp; echo x >> $x/out.txt", "echo x >> `pwd`/out.txt", "echo x >> ${PWD%/}/out.txt",
                        "cp a out$(echo 1).txt", "echo x > $HOME/y", "x=build; cp a $x/out.txt", "cp a .g*/x", "cp a src/[a]b",
                        "for d in build src; do echo x >> $d/log; done"):
            with self.subTest(command=command):
                self.assertEqual(self.refusals(command, self.mine, self.mine), [], command)


if __name__ == "__main__":
    unittest.main()
