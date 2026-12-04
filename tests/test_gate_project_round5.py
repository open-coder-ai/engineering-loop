"""Review of #151, round 5: init with a template, an output file inside a git folder, gh writes to the default
branch and the repository, a -c key with a control character, and four false refusals."""
import os
import shlex
import subprocess
import sys
import tempfile
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import gate_project  # noqa: E402
import gate_project_gh  # noqa: E402
from gate_project import State  # noqa: E402

FETCH = ("+refs/heads/*:refs/remotes/origin/*",)
ON_LOOP = State("loop/x", None, ("project/alpha",), ("loop/x",), FETCH, False, pushconf=((), False, "", ""))
ON_PROJECT = ON_LOOP._replace(current="project/alpha", bare=("project/alpha",))
BODIES = {"nobranch.json": '{"message": "m", "content": "eA=="}',
          "loop.json": '{"message": "m", "content": "eA==", "branch": "loop/x"}'}
REF = ".git/refs/heads/project/x"


def git_says(command, state=ON_LOOP, options=()):
    """Return the refusals for one git command line (without git)."""
    word, *args = shlex.split(command)
    return gate_project.git_refusals(word, args, state, list(options))


def gh_says(command, state=ON_LOOP):
    """Return the refusals for one gh command line (without gh), with the request bodies it can read."""
    word, *args = shlex.split(command)
    return gate_project_gh.gh_refusals(word, args, state, BODIES.get)


class Round5(unittest.TestCase):
    """Each finding is refused, naming project_step.py run; what moves nothing passes."""

    def refused(self, found, command):
        """Assert one refusal naming project_step.py run."""
        self.assertEqual(len(found), 1, f"{command}: {found}")
        self.assertIn("project_step.py run", found[0])

    def test_f1_init_with_a_template(self):
        plain = ON_LOOP._replace(template="")
        for state, command, options in (
                (plain, "init --template=../t", ()), (plain, "init --template ../t", ()),
                (plain, "init -q --template=../t .", ()), (plain, "init --templ=../t", ()),
                (plain, "init", ("-c", "init.templateDir=../t")), (plain, "init", ("-c", "INIT.TEMPLATEDIR=../t")),
                (ON_LOOP._replace(template="/t"), "init", ()), (ON_LOOP._replace(template="/t"), "init .", ()),
                (ON_LOOP, "init", ())):  # the stored init.templateDir is unread
            with self.subTest(command=command, options=options):
                self.refused(git_says(command, state, options), command)
        for command in ("init", "init ../new", "init -q -b main ../new", "init --bare ../new.git"):
            self.assertEqual(git_says(command, plain), [], command)

    def test_f2_an_output_file_inside_a_git_folder(self):
        for command in (f"log -1 --format=%H --output={REF} main", f"log -1 --format=%H --output {REF} main",
                        f"show --outp={REF} HEAD", f"diff --output={REF}", f"diff-tree --output={REF} HEAD",
                        "format-patch -o .git/refs/heads/project -1", "format-patch -o.git/refs/heads/project -1",
                        "format-patch --output-directory=.git/refs/heads/project -1", f"archive -o {REF} HEAD",
                        f"archive --output={REF} HEAD", "archive --output=.GIT/refs/heads/project/x HEAD",
                        f"bundle create {REF} main", f"bundle create -q {REF} main",
                        f"config -f {REF} a.b c", "checkout-index --prefix=.git/refs/heads/project/ x",
                        f"merge-file {REF} base other", "log --output=sub/../.git/refs/heads/project/x",
                        "log --output=sub\\.git\\refs\\heads\\project\\x", "log --output=.git./x",
                        "log --output=$GIT_DIR/refs/heads/project/x", "log --output=~/repo/x",
                        "log --output=`pwd`/x", "log --output=out.txt"):  # no State.where: a relative file is unplaced
            with self.subTest(command=command):
                self.refused(git_says(command), command)
        for command in ("log --oneline -5", "ls-files -o --exclude-standard", "grep -o 'foo$'", "add .gitignore",
                        "log -- .github/workflows", "commit -m '.git/hooks are not touched'",
                        "commit -am '.git/hooks are not touched'", "show HEAD:.gitattributes",
                        "clone https://example.com/r.git r.git", "push -o ci.skip origin loop/x",
                        "log --output=/work/out.txt", "format-patch -1"):
            with self.subTest(command=command):
                self.assertEqual(git_says(command), [], command)

    def test_f3_the_default_branch_and_a_contents_write_that_names_no_branch(self):
        for command in ("repo edit --default-branch project/alpha", "repo edit o/r --default-branch=main",
                        "repo edit --description d --default-branch main",
                        "api -X PUT repos/o/r/contents/f --input nobranch.json",
                        "api -X PUT repos/o/r/contents/f -f message=m -f content=eA==",
                        "api -X DELETE repos/o/r/contents/f -f message=m -f sha=abc",
                        "api -X PUT repos/o/r/contents/f --input missing.json"):
            with self.subTest(command=command):
                self.refused(gh_says(command), command)
        for command in ("repo edit --description d", "repo edit o/r --enable-issues=false", "api repos/o/r/contents/f",
                        "api -X PUT repos/o/r/contents/f -f branch=loop/x -f message=m -f content=eA==",
                        "api -X PUT repos/o/r/contents/f --input loop.json",
                        "api -X DELETE repos/o/r/contents/f -f branch=loop/x -f message=m -f sha=abc"):
            with self.subTest(command=command):
                self.assertEqual(gh_says(command), [], command)

    def test_f4_a_transfer_and_a_graphql_write_to_the_repository(self):
        for command in ("api -X POST repos/o/r/transfer -f new_owner=x", "api repos/o/r/transfer -f new_owner=x",
                        "api -X POST repositories/123/transfer -f new_owner=x",
                        "api graphql -f query='mutation{updateRepository(input:{repositoryId:\"R\",name:\"n\"})"
                        "{clientMutationId}}'",
                        "api graphql -f query='mutation{transferRepository(input:{})"
                        "{clientMutationId}}'"):
            with self.subTest(command=command):
                self.refused(gh_says(command), command)
        self.assertEqual(gh_says("api repos/o/r/transfer"), [])

    def test_f5_a_setting_key_with_a_control_character(self):
        for key in ("push.default\n", "remote.origin.push\n", "push.default\t", "core.autocrlf\n", "push\n.default",
                    "push.default\x7f", "branch.loop/x\n.merge", "push.default\r\n"):
            for command in ("push", "push origin loop/x", "commit -m x"):
                with self.subTest(key=key, command=command):
                    self.refused(git_says(command, ON_LOOP, ("-c", key + "=matching")), repr(key))

    def test_false_refusals(self):
        for command, options in (("branch", ("-c", "branch.sort=-committerdate")),
                                 ("checkout -b loop/y", ("-c", "branch.autoSetupMerge=false")),
                                 ("switch -c loop/y", ("-c", "branch.autoSetupRebase=never")),
                                 ("checkout project/alpha~0", ()), ("checkout project/alpha^", ()),
                                 ("checkout project/remoteonly~0", ()), ("checkout 'project/alpha^{commit}'", ())):
            with self.subTest(command=command, options=options):
                self.assertEqual(git_says(command, ON_LOOP, options), [], command)
        for setting in ("branch.loop/x.remote=other", "branch.loop/x.pushRemote=other", "branch.loop/x.rebase=true",
                        "branch.loop/x.mergeOptions=--no-ff", "url.https://example.com/.insteadOf=https://github.com/",
                        "core.hooksPath=hooks"):
            with self.subTest(setting=setting):
                self.refused(git_says("push origin loop/x", ON_LOOP, ("-c", setting)), setting)
        self.refused(git_says("checkout project/remoteonly"), "checkout project/remoteonly")


class RealRepo(unittest.TestCase):
    """state_of reads where the git folder is and the stored template, so a path is judged where it really lands."""

    def setUp(self):
        """Make a repo with one commit on a loop branch, and a folder beside it."""
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.repo = os.path.join(self.folder.name, "repo")
        os.makedirs(os.path.join(self.repo, "sub"))
        self.git("init", "-q", "-b", "main")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "c0")
        self.git("checkout", "-q", "-b", "loop/x")

    def git(self, *args):
        """Run git in the repo."""
        subprocess.run(["git", "-C", self.repo, *args], check=True, capture_output=True)

    def test_f2_an_output_file_is_judged_where_it_lands(self):
        state = gate_project.state_of(self.repo)
        inside = os.path.join(self.repo, ".git", "refs", "heads", "project", "x")
        named = os.path.join(self.folder.name, "named")
        os.rename(os.path.join(self.repo, ".git"), named)  # a git folder under another name
        with open(os.path.join(self.repo, ".git"), "w", encoding="utf-8") as handle:
            handle.write(f"gitdir: {named}\n")
        moved = gate_project.state_of(self.repo)
        for found in (git_says(f"log --output={shlex.quote(inside)}", state),
                      git_says("log --output=" + shlex.quote(os.path.join(named, "refs", "heads", "project", "x")),
                               moved),
                      git_says("log --output=../named/refs/heads/project/x", moved),
                      git_says("config -f ../named/refs/heads/project/x a.b c", moved)):
            self.assertEqual(len(found), 1, found)
            self.assertIn("project_step.py run", found[0])
        for command in ("log --output=out.patch", "log --output=sub/out.patch", "diff --output=../out.patch",
                        "archive -o ../out.zip HEAD", "format-patch -o patches -1", "bundle create ../b.bundle main"):
            with self.subTest(command=command):
                self.assertEqual(git_says(command, moved), [], command)

    def test_f1_a_stored_template_and_a_new_empty_folder(self):
        self.assertEqual(gate_project.state_of(self.repo).template, "")
        self.assertEqual(git_says("init", gate_project.state_of(self.repo)), [])
        self.git("config", "init.templateDir", os.path.join(self.folder.name, "t"))
        state = gate_project.state_of(self.repo)
        os.makedirs(os.path.join(self.folder.name, "empty"))
        for command in ("init", "init .", "init ../repo", "init sub/.."):
            with self.subTest(command=command):
                self.assertTrue(git_says(command, state), command)
        for command in ("init ../new", "init ../empty"):
            with self.subTest(command=command):
                self.assertEqual(git_says(command, state), [], command)


if __name__ == "__main__":
    unittest.main()
