"""A push of a run's branch typed for another copy of the project is judged like one from the project itself, and a
person's own branches there are pushed as ever."""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

from helpers import SCRIPTS, run_script, write
from lean_walk import LeanWalk
from test_lean_lost import Swept

sys.path.insert(0, SCRIPTS)
import gate_elsewhere_later as later  # noqa: E402
import gate_last_net as last_net  # noqa: E402
import loop_gate  # noqa: E402
import loop_gate_hook  # noqa: E402
import loop_paths  # noqa: E402
from gate_base import check_clock  # noqa: E402
from gate_judge_git_push import JudgeGitPush  # noqa: E402

WORDS = "Push it from there"


class Places(Swept):
    """A small run built and committed, not judged yet, and a folder for other copies of its project."""

    def setUp(self):
        super().setUp()
        self.made()

    def made(self):
        """Walk the run up to its commit."""
        self.until("built")
        self.loose("git add -A && git commit -q -m 'feat: x'")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.side = os.path.realpath(folder.name)
        self.url = self.git("remote", "get-url", "origin")

    def clone(self, name="clone", branch="loop/slug", source=None):
        """Return a second clone that holds the run's branch, with the branch named checked out."""
        there = os.path.join(self.side, name)
        self.git("clone", "-q", source or self.url, there)
        if not source:  # a clone of the project itself has the branch the project is on
            self.git("fetch", "-q", self.repo, "loop/slug:loop/slug", repo=there)
        for key, value in (("user.name", "Pat"), ("user.email", "test@example.com"), ("commit.gpgsign", "false")):
            self.git("config", key, value, repo=there)
        self.git("checkout", "-q", *(() if branch in ("loop/slug", "main") else ("-b",)), branch, repo=there)
        return there

    def said(self, line, folder=None):
        """Return the gate's refusal of a line, or ''."""
        found = self.gate(line, folder=folder or self.repo)
        return found if '"deny"' in found else ""

    def refused(self, lines, words="", folder=None):
        """Check that each line is refused, with these words."""
        for line in lines:
            with self.subTest(refused=line.replace(self.side, "SIDE")):
                self.assertIn(words or '"deny"', self.said(line, folder))

    def hooked(self, line, folder):
        """Return the hook's answer to a line, asked in this process."""
        loop_gate.known.cache_clear()
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": line}, "cwd": folder}
        with mock.patch.dict(os.environ, self.env), contextlib.redirect_stdout(io.StringIO()) as out, \
                mock.patch.object(loop_gate_hook, "stdin_text", lambda: json.dumps(payload)):
            loop_gate_hook.hook()
        return out.getvalue()

    def alone(self, line, folder):
        """Return its answer without the question about another copy."""
        with mock.patch.object(later, "answer", lambda *_: ""):
            return self.hooked(line, folder)

    def sent_back(self, lines):
        """Check that each line is refused with the place the push belongs to, or word for word as it is without that
        question, where another rule of the gate refuses such a line anyway."""
        for line in lines:
            with self.subTest(sent_back=line.replace(self.side, "SIDE")):
                said = self.said(line)
                self.assertIn('"deny"', said)
                if WORDS not in said:
                    self.assertEqual(self.alone(line, self.repo), said)

    def passes(self, lines, folder=None):
        """Check that no line is refused."""
        for line in lines:
            with self.subTest(passes=line.replace(self.side, "SIDE")):
                self.assertEqual(self.said(line, folder), "")


class Small(Places):
    """The run's notes lie inside the project."""

    def forms(self, there):
        """Return each way to push the run's branch of a folder it is checked out in."""
        self.git("branch", "-f", "mine", "loop/slug", repo=there)
        return [f"git -C {there} push -u origin loop/slug",
                f"git -C {there} push",
                f"cd {there} && git push -u origin loop/slug",
                f"pushd {there} && git push origin HEAD",
                f"(cd {there}; git push origin loop/slug)",
                f"bash -c 'cd {there} && git push origin loop/slug'",
                f"git --git-dir={there}/.git --work-tree={there} push origin loop/slug",
                f"git --git-dir={there}/.git push origin loop/slug",
                f"git --git-dir={there}/.git --work-tree={self.side} push origin loop/slug",
                f"git -C {there} push {self.url} loop/slug",
                f"git -C {there} push origin HEAD:loop/slug",
                f"git -C {there} push origin HEAD:refs/heads/loop/slug",
                f"git -C {there} push origin mine:loop/slug",
                f"git -C {there} push origin loop/slug:other",
                f"git -C {there} push origin 'refs/heads/loop/*:refs/heads/loop/*'",
                f"git -C {there} push --tags origin loop/slug",
                f"git -C {there} push --all origin",
                f"git -C {there} push origin :",
                f"git -C {there} push origin :loop/slug",
                f"git -C {there} push --delete origin loop/slug",
                f"git -C {there} -c remote.origin.push=mine:loop/slug push origin",
                f"git -C {there} send-pack {self.url} loop/slug"]

    def test_clone(self):
        self.sent_back(self.forms(self.clone()))

    def test_copy(self):
        there = os.path.join(self.side, "copy")
        shutil.copytree(self.repo, there, symlinks=True)
        self.sent_back(self.forms(there))

    def test_other_ways_to_have_the_project_twice(self):
        local = self.clone("local", source=self.repo)
        tree = os.path.join(self.side, "tree")
        self.git("worktree", "add", "-q", "--detach", tree, "loop/slug", repo=self.clone("main", "main"))
        bare = os.path.join(self.side, "bare.git")
        self.git("clone", "-q", "--bare", self.repo, bare)
        gone = os.path.join(self.side, "gone")
        shutil.copytree(self.clone("two"), gone)
        self.git("remote", "remove", "origin", repo=gone)
        self.sent_back([
                      f"git -C {local} push {self.url} loop/slug",
                      f"git -C {tree} push origin HEAD:loop/slug",
                      f"git -C {tree} push origin loop/slug",
                      f"git --git-dir={self.side}/main/.git/worktrees/tree push origin loop/slug",
                      f"git -C {bare} push {self.url} loop/slug",
                      f"git --git-dir={bare} push {self.url} loop/slug",
                      f"git -C {gone} push {self.url} loop/slug"])

    def test_made_or_switched_in_the_same_line(self):
        there, new = self.clone(branch="main"), os.path.join(self.side, "new")
        self.sent_back([f"cd {there} && git checkout -q loop/slug && git push origin HEAD",
                        f"cd {there} && git switch loop/slug && git push",
                        f"git clone -q {self.repo} {new} && git -C {new} push {self.url} loop/slug",
                        f"git clone -q {self.repo} {new} && cd {new} && git push {self.url} HEAD:loop/slug"])

    def test_it_only_ever_adds_to_the_gates_own_judgement(self):
        """The question about another copy is asked only of a line the whole judgement lets pass: a refusal is the same,
        word for word, and the push rules are asked in the same place and with the same words."""
        there, tool = self.clone(branch="main"), os.path.join(self.side, "tool")
        self.git("init", "-q", "-b", "main", tool, repo=self.side)
        self.git("branch", "mine", "loop/slug")
        inner = os.path.join(self.repo, "x")
        write(inner, "commondir", "../..\n")
        write(inner, "gitdir", tool + "/.git\n")
        real, asked = JudgeGitPush.push_rules, []

        def noted(judge, args, where, options=(), text=""):
            asked.append((args, where, list(options), text))
            return real(judge, args, where, options, text)
        heads = ("", f"git clone -q {tool} . ; ", f"rsync -a --exclude=.git {tool}/ {self.repo}/; ",
                 "git worktree add . mine; ", "git checkout -q main; ")
        ends = ("git push", "git push origin loop/slug", "git push origin main", "git push origin mine:loop/slug",
                f"git -C {inner} push origin loop/slug", f"cd {inner} && git push", f"git -C {there} push",
                "git push origin 'refs/tags/*:refs/heads/loop/*'", "git push --all origin",
                f"git --git-dir={there}/.git --work-tree={self.repo} push origin loop/slug")
        with mock.patch.object(JudgeGitPush, "push_rules", noted):
            for line in (head + end for head in heads for end in ends):
                with self.subTest(line=line.replace(self.side, "SIDE").replace(self.repo, "REPO")):
                    alone = self.alone(line, self.repo)
                    first = list(asked)
                    asked.clear()
                    whole = self.hooked(line, self.repo)
                    self.assertEqual(first, asked[:len(first)])
                    if alone:
                        self.assertEqual((alone, first), (whole, asked))
                    asked.clear()

    def ended(self, ending, folders, word):
        """Check that a question that ends like this leaves every answer, and the hook's own clock, as they were."""
        there, seen, real = self.clone(branch="main"), [], later.answer

        def watched(command):
            before = dict(last_net.CLOCK), list(loop_paths.DEADLINE), last_net.cut_in()
            said = real(command)
            seen.append((said, before, (dict(last_net.CLOCK), list(loop_paths.DEADLINE), last_net.cut_in())))
            return said
        lines = ("git push origin loop/slug; git -C REPO push origin loop/slug", "git push; git -C REPO push --all origin",
                 "git -C REPO push origin main; git -C THERE push origin loop/slug",
                 "git -C THERE push origin loop/slug; git -C REPO push origin mine:loop/slug",
                 "git -C THERE push origin loop/slug", "git push origin mine")
        for folder in (there, self.side)[:folders]:
            for line in (one.replace("REPO", self.repo).replace("THERE", there) for one in lines):
                with self.subTest(word, line=line.replace(self.side, "SIDE").replace(self.repo, "REPO")):
                    alone = self.alone(line, folder)
                    with mock.patch.object(later, "push_found", ending), mock.patch.object(later, "answer", watched):
                        self.assertEqual(alone, self.hooked(line, folder))
        self.assertTrue(seen, "the question was never asked")
        for said, (clock, deadline, cut), (clock_after, deadline_after, cut_after) in seen:
            self.assertEqual(("", clock, deadline), (said, clock_after, deadline_after))
            self.assertEqual(cut is None, cut_after is None)
            self.assertTrue(cut is None or 0 < cut_after <= cut)

    def test_a_question_that_runs_out_of_time_changes_no_answer(self):
        def spent(*_):
            last_net.CLOCK["deadline"] = 0
            last_net.CLOCK["late"] = "git, 1 s"
            loop_paths.DEADLINE.append(0)
            check_clock()
        self.ended(spent, 2, "the clock")
        shutil.rmtree(os.path.join(self.side, "clone"))
        with mock.patch.object(last_net, "CUTS", False):
            self.ended(spent, 2, "the clock, where no signal can stop it")

    @unittest.skipUnless(last_net.CUTS, "no signal stops a search here")
    def test_a_question_that_looks_at_no_clock_is_stopped_alone(self):
        def endless(*_):
            while True:
                pass
        with mock.patch.object(later, "SECONDS", 0.2):
            self.ended(endless, 1, "the signal")

    def test_a_question_that_fails_changes_no_answer(self):
        def failing(*_):
            raise SystemExit(2)
        self.ended(failing, 1, "a failure")

    def test_there_is_no_question_when_the_hooks_time_is_nearly_over(self):
        with mock.patch.object(later, "time_to_ask", lambda: 0):
            self.assertEqual("", self.hooked(f"git -C {self.clone()} push origin loop/slug", self.side))

    def test_many_branches_and_many_pushes_end_in_time(self):
        there = self.clone(branch="main")
        tip = self.git("rev-parse", "main", repo=there).strip()
        with open(os.path.join(there, ".git", "packed-refs"), "a", encoding="utf-8") as handle:
            handle.write("".join(f"{tip} refs/heads/loop/zz{number:05}\n" for number in range(5000)))
        began = time.monotonic()
        said = self.hooked("; ".join([f"git -C {there} push --all origin"] * 12), self.side)
        self.assertLess(time.monotonic() - began, 20)
        self.assertNotIn("did not finish", said)
        self.assertLess(len(said), 20_000)

    def test_what_a_person_makes_in_one_line(self):
        there, new, repo = self.clone(branch="main"), os.path.join(self.side, "new"), self.repo
        self.git("branch", "mine", "main", repo=there)
        self.git("branch", "mine", "main")
        self.passes([f"cd {there} && git checkout -q -b own && git push -u origin own",
                     f"cd {there} && git switch -c own origin/main && git push -u origin HEAD",
                     f"cd {there} && git branch own mine && git push origin own",
                     f"git clone -q {self.url} {new} && cd {new} && git push",
                     f"git clone -q -b mine {repo} {new} && cd {new} && git push -u origin HEAD",
                     f"cp -r {there} {new} && cd {new} && git push origin mine",
                     f"git -C {there} worktree add {new} mine && git -C {new} push -u origin HEAD",
                     f"git -C {there} worktree add -b own {new} main && cd {new} && git push -u origin own",
                     "git checkout -q -b own origin/main && git push -u origin own",
                     "git branch own mine && git push origin own"])

    def test_globs_and_revisions(self):
        there = self.clone(branch="main")
        self.git("branch", "loop/again", "loop/slug", repo=there)
        lines = [f"push origin {spec}" for spec in (
            "'refs/*:refs/*'", "'refs/heads*:refs/heads*'", "'refs/heads/*:refs/heads/*'", "'*:*'",
            "'refs/heads/loop/s*:refs/heads/x*'", "loop/slug^0:refs/heads/other", "loop/slug~0:other", "loop/again",
            "loop/again:other", "'refs/tags/*:refs/heads/loop/*'")]
        self.git("tag", "slug", "loop/slug", repo=there)
        self.refused([f"git -C {there} {line}" for line in lines])

    def test_globs_over_the_persons_own_branches(self):
        there = self.clone(branch="main")
        for repo in (self.repo, there):
            for name in ("zz/a", "zz/b"):
                self.git("branch", name, "main", repo=repo)
        lines = ["push origin 'refs/heads/zz/*:refs/heads/zz/*'", "push origin 'refs/heads/zz/*:refs/heads/other/*'"]
        self.passes([f"git -C {there} {line}" for line in lines] + [f"git {line}" for line in lines])
        self.git("branch", "zz/c", "loop/slug", repo=there)
        self.refused([f"git -C {there} {lines[0]}"], "zz/c")

    def test_a_clone_made_while_the_project_was_on_the_run(self):
        """Its remote calls the run's branch the default one."""
        there = self.clone("local", "mine", source=self.repo)
        self.git("remote", "add", "up", self.url.strip(), repo=there)
        self.refused([f"git -C {there} push up mine", f"cd {there} && git push -u up HEAD"], "slug")

    def test_a_run_merged_by_a_person_into_the_default_branch(self):
        """The settings or the remote name another default branch than main."""
        self.git("push", "-q", "origin", "main:develop")
        there = self.clone(branch="main")
        self.git("checkout", "-q", "-b", "develop", "origin/develop", repo=there)
        self.git("merge", "-q", "--no-ff", "-m", "merge", "loop/slug", repo=there)
        self.git("push", "-q", "origin", "develop", repo=there)
        self.git("checkout", "-q", "-b", "mine", repo=there)
        self.refused([f"git -C {there} push origin mine"], "slug")
        self.git("remote", "set-head", "origin", "develop", repo=there)
        self.passes([f"git -C {there} push origin mine"])
        self.git("remote", "set-head", "origin", "main", repo=there)
        path = os.path.join(self.project, "engineering-loop.md")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        write(self.project, "engineering-loop.md", text.replace("Default branch: main", "Default branch: develop"))
        self.passes([f"git -C {there} push origin mine"])

    def test_a_git_folder_whose_checkout_is_another_or_gone(self):
        """What a file in it says of its checkout never takes a push away from the project it lies in."""
        tree = os.path.join(self.side, "tree")
        self.git("checkout", "-q", "main")
        self.git("worktree", "add", "-q", tree, "loop/slug")
        lines = ["git push origin loop/slug", "git push", "git push origin main", "git push --all origin"]
        inner = os.path.join(self.repo, ".git", "worktrees", "tree")
        self.refused([lines[0]], folder=inner)
        shutil.rmtree(tree)
        was = [self.said(line, inner) for line in lines]
        self.assertTrue(all(was), was)
        self.git("init", "-q", tree, repo=self.side)
        self.refused(lines, folder=inner)
        write(self.repo, "x/commondir", "../..\n")
        for aim in (tree, os.path.join(self.side, "nowhere")):
            write(self.repo, "x/gitdir", aim + "/.git\n")
            self.refused([f"cd x && {line}" for line in lines[::2]] + [f"git -C x {line[4:]}" for line in lines[::2]])
            self.refused(lines[::2], folder=os.path.join(self.repo, "x"))

    def test_from_inside_and_from_nowhere(self):
        there = self.clone(branch="main")
        self.refused(["git push origin loop/slug", "git push origin loop/slug:loop/slug"], WORDS, folder=there)
        self.refused([f"git -C {there} push origin loop/slug"], WORDS, folder=self.side)
        self.git("checkout", "-q", "loop/slug", repo=there)
        self.refused(["git push -u origin loop/slug", "git push"], folder=there)

    def test_a_linked_worktree_is_the_project(self):
        tree = os.path.join(self.side, "tree")
        self.git("checkout", "-q", "main")
        self.git("worktree", "add", "-q", tree, "loop/slug")
        self.refused([f"git -C {tree} push -u origin loop/slug", f"cd {tree} && git push",
                      f"git --git-dir={self.repo}/.git/worktrees/tree push origin loop/slug",
                      f"git --git-dir={self.repo}/.git --work-tree={self.side} push origin loop/slug"])

    def test_in_the_project_itself(self):
        """No option beside a named branch hides the branch."""
        self.refused(["git push origin loop/slug", "git push --tags origin loop/slug",
                      "git push origin loop/slug --tags",
                     "git push --follow-tags origin loop/slug", "git push --atomic --tags origin loop/slug",
                     "git push -o ci.skip origin loop/slug", "git push -oci.skip --tags origin loop/slug",
                     "git push --push-option ci.skip --tags origin loop/slug",
                     "git push --repo=origin --tags origin loop/slug", "git push --tags --repo origin loop/slug",
                     "git push --receive-pack git-receive-pack --tags origin loop/slug",
                     "git push --receive-pack=git-receive-pack origin loop/slug",
                     "git push --tags origin -- loop/slug", "git push --tags -- origin loop/slug",
                     "git push --tags origin HEAD", "git push --tags origin @:loop/slug",
                     "git push -u --tags origin refs/heads/loop/slug", "git push --all origin loop/slug",
                     "git push --all origin", "git push --mirror origin loop/slug", "git push --prune origin loop/slug",
                     "git push -d origin loop/slug", "git push --delete --tags origin loop/slug",
                     "git push --signed=no --tags origin loop/slug", "git push --tag origin loop/slug",
                     "git push --tags origin v1 loop/slug", "git push --tags origin loop/slug:other",
                     "git push --tags origin main", "git subtree push --prefix=tests origin loop/slug",
                     "git subtree push -P tests origin loop/slug", "git subtree --prefix tests push origin loop/slug",
                     "git subtree push --pre tests -q origin refs/heads/loop/slug",
                     "git subtree push --prefix=tests origin HEAD:loop/slug",
                     "git subtree push --prefix=tests origin main"])

    def test_tags_and_own_branches_in_the_project_itself(self):
        self.git("branch", "mine", "origin/main")
        self.git("tag", "v1", "origin/main")
        self.passes(["git push --tags", "git push --tags origin", "git push --repo=origin --tags",
                     "git push origin v1", "git push --tags origin mine",
                     "git push origin mine --tags", "git push --follow-tags origin mine",
                     "git push --atomic origin mine v1", "git push -o ci.skip origin mine",
                     "git subtree push --prefix=tests origin gh-pages",
                     "git subtree split --prefix=tests -b pages"])

    def test_what_the_loop_cannot_read_holds_up_no_branch_of_the_person(self):
        there, home = self.clone(branch="main"), self.env["ENGINEERING_LOOP_HOME"]
        self.git("branch", "mine", "main", repo=there)
        self.git("branch", "loop/other", "main", repo=there)
        own = [f"git -C {there} push -u origin mine", f"cd {there} && git push --tags origin mine:theirs"]
        with open(os.path.join(self.project, ".layout"), encoding="utf-8") as handle:
            text = handle.read()
        for name, folder, broken in (("the notes", self.project, ".layout"),
                                     ("a run's record", home, "close-review-accepted.json")):
            with self.subTest(name):
                write(folder, broken, "{ not what it was")
                self.passes(own, folder=self.side)
                self.refused([f"git -C {there} push origin loop/other"], "can't tell whether", folder=self.side)
            if folder == self.project:
                write(folder, broken, text)

    def test_a_project_that_is_not_there(self):
        there = self.clone(branch="main")
        self.git("branch", "mine", "main", repo=there)
        self.git("branch", "loop/other", "main", repo=there)
        os.rename(self.repo, self.repo + "-2")
        self.addCleanup(os.rename, self.repo + "-2", self.repo)
        self.passes([f"git -C {there} push -u origin mine", f"git -C {there} push origin loop/other"], folder=self.side)
        self.refused([f"git -C {there} push origin loop/slug"], "which is not there now", folder=self.side)

    def test_the_run_on_a_branch_of_another_name(self):
        there = self.clone(branch="main")
        self.git("checkout", "-q", "-b", "mine", "loop/slug", repo=there)
        self.refused([f"git -C {there} push -u origin mine", f"cd {there} && git push -u origin HEAD"], "slug")

    def test_a_copy_whose_project_is_not_there(self):
        there = os.path.join(self.side, "copy")
        shutil.copytree(self.repo, there, symlinks=True)
        self.git("branch", "mine", "main", repo=there)
        os.rename(self.repo, self.repo + "-2")
        self.addCleanup(os.rename, self.repo + "-2", self.repo)
        self.refused([f"git -C {there} push -u origin loop/slug"], "moved or copied is for the person to say",
                     folder=self.side)
        self.passes([f"git -C {there} push origin mine"], folder=self.side)

    def test_a_person_pushes_their_own_branches(self):
        there = self.clone(branch="mine")
        self.git("reset", "-q", "--hard", "origin/main", repo=there)
        write(there, "mine.txt", "mine\n")
        self.git("add", "-A", repo=there)
        self.git("commit", "-q", "-m", "mine", repo=there)
        lines = ["git push", "git push -u origin mine", "git push origin HEAD", "git push origin mine:review/mine",
                 "git push origin loop/other", "git push origin mine:loop/other", "git push --tags"]
        self.git("branch", "loop/other", repo=there)
        self.passes(lines, folder=there)
        self.passes([line.replace("git ", f"git -C {there} ", 1) for line in lines])
        self.passes([f"cd {there} && {line}" for line in lines])
        self.git("branch", "-D", "loop/slug", repo=there)
        self.passes([f"git -C {there} push --all origin"])

    def test_a_run_nobody_knows_here_is_judged_as_inside_that_clone(self):
        there = self.clone(branch="loop/other")
        self.assertIn("a branch only the loop makes", self.said("git push -u origin loop/other", folder=there))
        self.refused([f"git -C {there} push -u origin loop/other", f"cd {there} && git push"],
                     "a branch only the loop makes")

    def test_another_project_with_a_branch_of_that_name(self):
        there, bare = os.path.join(self.side, "tool"), os.path.join(self.side, "tool.git")
        os.mkdir(there)
        self.git("init", "-q", "--bare", bare)
        self.git("init", "-q", "-b", "main", repo=there)
        for key, value in (("user.name", "Pat"), ("user.email", "test@example.com"), ("commit.gpgsign", "false")):
            self.git("config", key, value, repo=there)
        write(there, "a.txt", "a\n")
        self.git("add", "-A", repo=there)
        self.git("commit", "-q", "-m", "a", repo=there)
        self.git("remote", "add", "origin", bare, repo=there)
        self.git("branch", "loop/slug", repo=there)
        self.passes(["git push origin loop/slug", "git push"], folder=there)
        self.passes([f"git -C {there} push origin loop/slug", f"git -C {there} push"])


class Finished(Places):
    """The run went on to its end."""

    def made(self):
        super().made()
        out = self.onward(self.step(self.first()))[-1]
        self.assertIn("nothing", out)

    def test_its_commits_on_a_branch_of_the_persons_own(self):
        there = self.clone(branch="main")
        self.git("checkout", "-q", "-b", "mine", "loop/slug", repo=there)
        self.passes([f"git -C {there} push -u origin mine", f"cd {there} && git push -u origin mine",
                     f"git -C {there} push origin loop/slug"])
        self.git("checkout", "-q", "loop/slug", repo=there)
        self.passes([f"git -C {there} push", f"git -C {there} push -u origin loop/slug"])
        self.git("checkout", "-q", "mine", repo=there)
        self.git("commit", "-q", "--allow-empty", "-m", "more", repo=there)
        self.refused([f"git -C {there} push origin mine:loop/slug"], WORDS)


class Beside(Places):
    """The run's notes lie beside the project, linked by its origin."""

    specs_repo = LeanWalk.specs_repo

    def setUp(self):
        LeanWalk.setUp(self)
        del self.env["ENGINEERING_LOOP_SPECS"]
        code, out, err = run_script("loop_paths.py", "set", "--specs", self.specs, env=self.env, cwd=self.repo)
        self.assertEqual(code, 0, out + err)
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "settings", repo=self.specs)
        self.made()

    def test_every_copy(self):
        there, local = self.clone(), self.clone("local", source=self.repo)
        self.refused([f"git -C {there} push -u origin loop/slug", f"cd {there} && git push"])
        self.sent_back([f"git -C {local} push {self.url} loop/slug"])

    def test_a_run_of_the_full_path(self):
        """The folder of a feature is enough: no record of a small run is asked for."""
        self.git("branch", "loop/large", "main")
        write(os.path.join(self.project, "001-first", "large"), "feature.md", "# large\n")
        write(os.path.join(self.project, "001-first"), "split.md", "kind: single\n")
        local = self.clone("local", "main", source=self.repo)
        self.git("branch", "loop/large", repo=local)
        self.sent_back([f"git -C {local} push {self.url} loop/large"])
        self.refused([f"git push {self.url} loop/large"], folder=local)
        self.git("remote", "set-url", "origin", self.url, repo=local)
        self.git("config", "remote.pushDefault", "origin", repo=local)
        self.refused(["git push origin main:loop/large"], folder=local)  # linked by its origin: known, as ever
        self.git("remote", "set-url", "origin", self.repo, repo=local)
        self.passes(["git push origin main:loop/larger", "git push origin main:mine"], folder=local)


del Swept
if __name__ == "__main__":
    unittest.main()
