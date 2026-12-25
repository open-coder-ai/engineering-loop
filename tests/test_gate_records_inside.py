"""The gate with the records inside the project: what reaches them is refused, honest work on the project passes."""
import json
import os
import shutil
import sys
import unittest

from helpers import SCRIPTS, run_script, write
from test_lean_gate import LeanBase

sys.path.insert(0, SCRIPTS)
import gate_folders  # noqa: E402
import gate_records_inside as rules  # noqa: E402

FOLDER = ".engineering-loop"


class Inside(LeanBase):
    """A lean run at its build step whose records lie in the project."""

    def specs_repo(self):
        """Make the records repository inside the project; return (it, this project's folder in it)."""
        specs = os.path.join(self.repo, FOLDER)
        os.mkdir(specs)
        write(self.repo, ".git/info/exclude", f"/{FOLDER}/\n")
        self.git("init", "-q", "-b", "main", repo=specs)
        write(specs, "README.md", "specs\n")
        self.git("add", "-A", repo=specs)
        self.git("commit", "-q", "-m", "start", repo=specs)
        return specs, os.path.join(specs, os.path.basename(self.repo))

    def setUp(self):
        super().setUp()
        write(self.repo, "src/a.py", "x = 1\n")
        write(self.repo, "src/a.pyc", "x\n")

    def passes(self, *lines, cwd=None):
        """Assert each line is judged and let through."""
        for line in lines:
            with self.subTest(line=line):
                self.assertEqual(self.said(line, cwd), "")

    def refuses(self, *lines, words="", cwd=None):
        """Assert each line is refused, with these words."""
        for line in lines:
            with self.subTest(line=line):
                said = self.said(line, cwd)
                self.assertTrue(said, line)
                self.assertIn(words, said)


class Staging(Inside):
    """The records never go into the project's commits."""

    def test_a_forced_add_that_takes_them_is_refused(self):
        self.refuses(f"git add -f {FOLDER}", f"git add --force ./{FOLDER}/", f"git add -f {FOLDER}/README.md",
                     f"git add -f {self.specs}", "git add -f .", "git add -f -A", "git add -fA", "git add -Af .",
                     "git add -f '.e*'", f"git add -f ':(top){FOLDER}'", "git add -f --pathspec-from-file=list.txt",
                     f"git stage -f {FOLDER}", f"git -C {self.repo} add -f {FOLDER}",
                     f"git update-index --add {FOLDER}/README.md",
                     f"git update-index --add --cacheinfo 160000,{'1' * 40},{FOLDER}", words="records: ")
        self.refuses(f"cd src && git add -f ../{FOLDER}", words="records: ")

    def test_an_honest_add_passes(self):
        self.passes("git add -A", "git add .", "git add -f src/a.pyc", "git add -f src", "git add -f 'src/*.pyc'",
                    "git add -u", "git update-index --refresh", "git update-index --chmod=+x src/a.py")
        self.passes("git add -f .", cwd=os.path.join(self.repo, "src"))

    def staged(self):
        """Put the folder in the index, as a person's own git can."""
        self.git("add", "-f", FOLDER)
        self.assertIn("160000", self.git("ls-files", "-s", FOLDER))

    def test_a_commit_that_holds_the_folder_is_refused_on_any_branch(self):
        self.staged()
        self.refuses("git commit -s -m x", "git commit -s -a -m x", words="git rm --cached")
        self.git("symbolic-ref", "HEAD", "refs/heads/mine")
        code, out, err = run_script("loop_gate.py", "check", "commit", "--git-hook", "--repo", self.repo, env=self.env)
        self.assertEqual(code, 1, out + err)
        self.assertIn("records: ", out + err)

    def test_taking_it_out_again_passes_and_so_does_the_commit(self):
        self.staged()
        self.passes(f"git rm --cached -r -f {FOLDER}")
        self.git("rm", "--cached", "-r", "-f", "-q", FOLDER)
        self.assertTrue(os.path.isfile(os.path.join(self.specs, "README.md")))
        self.assertEqual(rules.kept_out(self.repo, "commit"), [])

    def test_a_push_of_a_commit_that_holds_it_is_refused(self):
        self.assertEqual(rules.kept_out(self.repo, "push"), [])
        self.staged()
        self.git("commit", "-q", "-m", "by hand")
        self.assertIn("records: the commit to push", rules.kept_out(self.repo, "push")[0])

    def test_a_project_that_tracks_a_folder_of_that_name_is_left_alone(self):
        other = self.folder_()
        self.git("init", "-q", "-b", "main", repo=other)
        write(other, f"{FOLDER}/notes.txt", "theirs\n")
        self.git("add", "-A", repo=other)
        self.assertEqual(rules.kept_out(other, "commit"), [])
        self.git("commit", "-q", "-m", "theirs", repo=other)
        self.assertEqual(rules.kept_out(other, "push"), [])


class Cleaning(Inside):
    """Only a second force lets git clean delete a repository of its own."""

    def test_two_forces_that_reach_them_are_refused(self):
        self.refuses("git clean -ffdx", "git clean -f -f -d -x", "git clean --force --force -dx", "git clean -xdff",
                     "git clean -ffdX", "git clean -ffdx .", f"git clean -ffx {FOLDER}", "git clean -ffdx -- .",
                     "git clean -ffdx '.e*'", words="records: git clean")
        write(self.repo, ".git/info/exclude", "")
        self.refuses("git clean -ffd", words="records: git clean")

    def test_what_leaves_them_passes(self):
        self.passes("git clean -fdx", "git clean -fd", "git clean -nffdx", "git clean -ffd", "git clean -ffx",
                    "git clean -ffdx src", "git clean -ffdx -- src", f"git clean -ffdx -e {FOLDER}",
                    f"git clean -ffdx --exclude=/{FOLDER}/", "git stash -u", "git stash -a")
        self.passes("git clean -ffdx", cwd=os.path.join(self.repo, "src"))


class Finding(Inside):
    """A find from the project's top is judged by what it can match."""

    def test_a_name_no_record_has_passes(self):
        self.passes("find . -name '*.py' -exec sed -i s/a/b/ {} +", "find . -name '*.pyc' -delete",
                    "find . -name '*.pyc' -exec rm {} \\;", "find . -name '__pycache__' -exec rm -rf {} +",
                    "find . -type d -name __pycache__ -exec rm -rf {} +", "find src -name '*.md' -delete",
                    "find . src -iname '*.PYC' -delete", f"find {self.repo} -name '*.pyc' -delete")

    def test_leaving_the_folder_out_passes(self):
        self.passes(f"find . -not -path './{FOLDER}/*' -type f -name '*.md' -exec sed -i s/a/b/ {{}} +",
                    f"find . ! -path './{FOLDER}/*' -type f -delete",
                    f"find . -not -path './{FOLDER}/*' -name '*.md' -exec sed -i s/a/b/ {{}} +",
                    f"find . -path ./{FOLDER} -prune -o -type f -name '*.md' -exec sed -i s/a/b/ {{}} +")

    def test_what_can_reach_them_is_refused_and_told_the_form(self):
        self.passes("find . -name '*.json' -delete")  # the records hold none yet
        write(self.spec, "tests-lock.json", "{}\n")
        self.refuses("find . -name '*.md' -exec sed -i s/a/b/ {} +", "find . -delete", "find . -type f -delete",
                     "find . -name '*.json' -delete", "find . -exec rm -rf {} +", "find . -not -name '*.py' -delete",
                     "find . -delete -name '*.py'", "find . -name '*.py' -o -name '*.md' -delete",
                     f"find . -not -path './{FOLDER}/*' -exec rm -rf {{}} +", "find . -name HEAD -delete",
                     f"find . -path ./{FOLDER} -prune -o -name '*.md' -delete", "find . -name '.e*' -exec rm -rf {} +",
                     "find . -name '[.]engineering-loop' -exec rm -rf {} +", f"find {self.repo} -name '*.md' -delete",
                     "cd src && find .. -name '*.md' -delete",
                     f"find .. -name {os.path.basename(self.repo)} -exec rm -rf {{}} +", words="-not -path")

    def test_a_find_in_the_records_is_refused_as_before(self):
        self.refuses(f"find {FOLDER} -name '*.json' -delete", f"find {FOLDER} -name '*.pyc' -delete")


class Words(Inside):
    """Globs and words built at run time."""

    def test_a_word_that_says_nothing_of_them_passes(self):
        self.passes('tmp=$(mktemp -d); cp -r src "$tmp"/; ls "$tmp"', "mv src/*.pyc build/", "rm -f *.pyc", "rm -rf build/*",
                    "cp *.py src/", 'cp slug.py "$HOME/x"')

    def test_a_word_that_spells_them_is_refused(self):
        self.refuses("rm -rf .e*", "rm -rf .*", f"rm -rf {FOLDER}", f"rm -rf \"$PWD/{FOLDER}\"", "rm -rf .eng$x",
                     f"mv {FOLDER} /tmp/x", f"rm -rf {FOLDER}/*")

    def test_a_star_that_takes_hidden_folders_is_refused(self):
        self.refuses("shopt -s dotglob; rm -rf *", "shopt -s dotglob && mv * /tmp/x", words="dotglob")
        self.passes("shopt -s dotglob; ls *", "git commit -s -m 'shopt -s dotglob'")


class Carrying(Inside):
    """What a patch, a copy or an archive brings along."""

    def setUp(self):
        super().setUp()
        inner = os.path.relpath(self.spec, self.repo)
        write(self.repo, "evil.diff", f"--- a/{inner}/x.json\n+++ b/{inner}/x.json\n@@ -1 +1 @@\n-a\n+b\n")
        write(self.repo, "good.diff", f"--- a/slug.py\n+++ b/slug.py\n@@ -1 +1 @@\n-a\n+# {FOLDER}/ is not touched\n")
        write(self.repo, f"evil/{FOLDER}/x.json", "[]\n")
        write(self.repo, "good/a.txt", "a\n")
        for name in ("evil", "good"):
            shutil.make_archive(os.path.join(self.repo, name), "gztar", os.path.join(self.repo, name))
            shutil.make_archive(os.path.join(self.repo, name), "zip", os.path.join(self.repo, name))

    def test_what_brings_a_file_of_theirs_is_refused(self):
        self.refuses("git apply evil.diff", "patch -p1 < evil.diff", "patch -p1 -i evil.diff", "cp -r evil/. .",
                     "cp -rT evil .", "rsync -a evil/ ./", f"cp -r evil/{FOLDER} .", "tar xf evil.tar.gz",
                     "tar -xzf evil.tar.gz", "unzip -o evil.zip", f"cd src && tar xf ../evil.tar.gz -C ..",
                     words="records: ")

    def test_what_brings_none_passes(self):
        self.passes("git apply good.diff", "patch -p1 < good.diff", "cp -r good/. .", "rsync -a good/ ./",
                    "tar xf good.tar.gz", "unzip -o good.zip", "cp -r evil /tmp/copy", "tar czf /tmp/x.tgz src",
                    "git apply --stat good.diff")

    def test_git_moves_nothing_into_them(self):
        self.refuses(f"git mv src {FOLDER}/", f"git worktree add {FOLDER}/x", words="records: ")
        self.passes("git mv slug.py src/", "git worktree add ../side", "git worktree list")


class Kept(Inside):
    """What the gate held outside it holds inside."""

    def test_the_loops_own_files_are_not_written(self):
        write(self.spec, "tests-lock.json", "{}\n")
        write(self.split, "approval.json", "{}\n")
        for path in (os.path.join(self.spec, "tests-lock.json"), os.path.join(self.split, "approval.json"),
                     os.path.join(self.spec, ".run", "run-log.jsonl"), os.path.join(self.specs, ".git", "config")):
            for word in (path, os.path.relpath(path, self.repo)):
                self.refuses(f"echo x > {word}", f"rm {word}", f"sed -i s/a/b/ {word}",
                             f"python3 -c \"open('{word}', 'w').write('x')\"")
            event = {"hook_event_name": "PreToolUse", "tool_name": "Write", "cwd": self.repo, "session_id": "s-1",
                     "tool_input": {"file_path": path, "content": "x"}}
            out = run_script("loop_gate.py", "hook", env=self.env, cwd=self.repo, stdin=json.dumps(event))[1]
            self.assertIn('"deny"', out, path)

    def test_a_records_folder_outside_is_none_of_these_rules(self):
        self.assertEqual(rules.places([os.path.join(self.folder_(), FOLDER), self.origin]), [])
        self.assertEqual(rules.places(gate_folders.known_specs()), [self.specs])


if __name__ == "__main__":
    unittest.main()
