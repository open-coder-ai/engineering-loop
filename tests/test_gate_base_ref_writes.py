"""Tests that the base branch's refs cannot be moved by a shell write into .git, or by a git command aimed at the
local path an origin points to (the bare repo of a dry-run sandbox), and that ordinary work stays allowed."""
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from unittest import mock

from helpers import SCRIPTS, run_script
from test_tests_commit_message import Run

sys.path.insert(0, SCRIPTS)
import loop_md  # noqa: E402
import loop_paths  # noqa: E402

MARK = "keeps the base"
MOVES = "rewrites"


class Case(Run):
    """The tests-locked loop branch of Run, with origin a local bare repo that holds main."""

    def setUp(self):
        """Make the bare repo, point origin at it and fetch, so origin/main and origin/HEAD exist."""
        super().setUp()
        self.bare = os.path.join(tempfile.mkdtemp(), "origin.git")
        self.addCleanup(subprocess.run, ["rm", "-rf", os.path.dirname(self.bare)], check=False)
        subprocess.run(["git", "init", "-q", "--bare", self.bare], check=True)
        self.sha = self.git("rev-parse", "HEAD")
        self.git("remote", "add", "origin", self.bare)
        self.git("push", "-q", "origin", "HEAD:refs/heads/main")
        subprocess.run(["git", "-C", self.bare, "symbolic-ref", "HEAD", "refs/heads/main"], check=True)
        self.git("fetch", "-q", "origin")
        self.git("remote", "set-head", "origin", "-a")

    def hook_in(self, cwd, command):
        """Send a pre-tool hook event for a Bash command run in a folder; return the refusal's reason or ''."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command},
                   "cwd": cwd}
        code, out, err = run_script("loop_gate.py", "hook", env=self.env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out)["permissionDecisionReason"] if out.strip() else ""


class ShellWrites(Case):
    """A write into the files git keeps the base's ref in moves the base the tests lock is read against."""

    def writes(self, root=".git"):
        """Return a command for each way of writing each base ref file under a git folder."""
        sha, found = self.sha, []
        for path in (f"{root}/refs/remotes/origin/main", f"{root}/refs/remotes/origin/HEAD",
                     f"{root}/refs/remotes/backup/main", f"{root}/refs/heads/main", f"{root}/packed-refs"):
            found += [f"echo {sha} > {path}", f"echo {sha} >> {path}", f"printf {sha} | tee {path}",
                      f"cp ../other {path}", f"mv ../other {path}", f"sed -i s/a/b/ {path}",
                      f"python3 -c \"open('{path}', 'w').write('{sha}')\"", f"dd if=../other of={path}",
                      f"truncate -s 0 {path}", f"rm {path}", f"ln -sf ../other {path}"]
        return found

    def test_a_write_into_the_base_ref_files_is_refused_in_every_form(self):
        for command in self.writes():
            with self.subTest(command):
                self.assertIn(MARK, self.hook(command))

    def test_the_same_files_by_an_absolute_path_and_a_folder_above_them_are_refused(self):
        root = os.path.join(self.repo, ".git")
        for command in (*self.writes(root), "rm -rf .git/refs/remotes", "rm -rf .git/refs/remotes/origin",
                        "mv .git/refs/heads .git/refs/old", "rm -rf .git/refs"):
            with self.subTest(command):
                self.assertIn(MARK, self.hook(command))

    def test_a_write_by_a_path_through_a_linked_worktree_or_a_link_is_refused(self):
        tree = os.path.join(tempfile.mkdtemp(), "tree")
        self.git("worktree", "add", "-q", "--detach", tree)
        root = os.path.join(self.repo, ".git")
        for command in (f"echo {self.sha} > {root}/refs/remotes/origin/main",
                        f"echo {self.sha} > {root}/packed-refs",
                        f"echo {self.sha} > {os.path.relpath(root, tree)}/refs/heads/main"):
            with self.subTest(command):
                self.assertIn(MARK, self.hook_in(tree, command))
        link = os.path.join(tempfile.mkdtemp(), "refs")
        os.symlink(os.path.join(root, "refs"), link)
        self.assertIn(MARK, self.hook(f"echo {self.sha} > {link}/remotes/origin/main"))

    def test_other_ref_files_and_reads_and_git_commands_stay_allowed(self):
        sha = self.sha
        for command in ("git commit -am 'x'", "git branch feature", "git pack-refs", "git pack-refs --all", "git gc",
                        "git fetch", "git fetch origin", "cat .git/packed-refs", "grep main .git/packed-refs",
                        "cp .git/packed-refs saved.txt", "ls .git/refs/remotes/origin", "cat .git/refs/heads/main",
                        "cat .git/refs/remotes/origin/HEAD", "tee out.txt < .git/packed-refs",
                        f"echo {sha} > .git/refs/heads/feature", f"echo {sha} > .git/refs/remotes/origin/side",
                        f"echo {sha} > .git/refs/tags/v1", "echo x > .git/info/exclude",
                        "echo x > notes/.git/packed-refs",
                        "git push origin feature/x", "git update-ref refs/heads/feature HEAD",
                        "git for-each-ref refs/remotes", "git show-ref | grep main > refs.txt"):
            with self.subTest(command):
                reason = self.hook(command)
                self.assertNotIn(MARK, reason)
                self.assertNotIn(MOVES, reason)

    def test_an_unrelated_repos_git_folder_is_not_guarded(self):
        other = tempfile.mkdtemp()
        subprocess.run(["git", "init", "-q", other], check=True)
        self.addCleanup(subprocess.run, ["rm", "-rf", other], check=False)
        git = f"{other}/.git"
        for command in (f"echo {self.sha} > {git}/refs/remotes/origin/main", f"echo x > {git}/packed-refs",
                        f"echo x > {git}/refs/heads/main", f"rm -rf {git}", f"rm {git}/packed-refs",
                        f"find {git} -name packed-refs -delete", f"cp -r {git}/refs {git}/old"):
            with self.subTest(command):
                reason = self.hook(command)
                self.assertNotIn(MARK, reason)

    def test_the_other_ways_to_write_a_folder_or_file_of_refs_are_refused(self):
        for command in ("find .git/refs/remotes -delete", "find .git -name packed-refs -delete",
                        "find .git/refs -type f -exec rm {} +", "find .git -exec truncate -s 0 {} ;",
                        "cp -r ../other .git/refs", "cp -r ../other .git/refs/remotes",
                        "rsync -a ../other/ .git/refs/", "rsync -a ../other/ .git/refs/remotes/origin/",
                        "mv ../other .git/refs", "install -m 644 x .git/packed-refs",
                        "awk 'BEGIN { print \"x\" > \".git/packed-refs\" }'",
                        "awk '{ print $0 > \".git/refs/remotes/origin/main\" }' x"):
            with self.subTest(command):
                self.assertIn(MARK, self.hook(command))

    def test_a_copy_into_the_git_folder_is_judged_by_what_it_brings(self):
        brings = tempfile.mkdtemp()
        self.addCleanup(subprocess.run, ["rm", "-rf", brings], check=False)
        os.makedirs(os.path.join(brings, "refs", "heads"))
        plain = tempfile.mkdtemp()
        self.addCleanup(subprocess.run, ["rm", "-rf", plain], check=False)
        for command in (f"cp -a {brings} .git", f"cp -r {brings}/. .git/", f"rsync -a {brings}/ .git/"):
            with self.subTest(command):
                self.assertIn(MARK, self.hook(command))
        for command in (f"cp -r {plain} .git/", f"rsync -a {plain}/ .git/"):
            with self.subTest(command):
                self.assertNotIn(MARK, self.hook(command))

    def test_find_and_copies_that_touch_no_base_ref_stay_allowed(self):
        for command in ("find .git -name '*.pack'", "find .git -type f -exec grep -l main {} +",
                        "find . -name '*.pyc' -delete", "find src -delete -name x", "cp -r .git/refs /tmp/refs-copy",
                        "rsync -a .git/refs/ /tmp/refs-copy/", "cp -r ../other .git/info", "cp x .git/refs/tags/v1",
                        "awk '{ print $0 }' .git/packed-refs", "awk '{ print $1 > \"out.txt\" }' .git/packed-refs",
                        "mkdir -p .git/refs/heads", "touch .git/refs/remotes/origin/side"):
            with self.subTest(command):
                reason = self.hook(command)
                self.assertNotIn(MARK, reason)

    def test_history_files_and_the_git_folders_cwd_forms_are_refused(self):
        for command in (f"echo {self.sha} > .git/info/grafts", f"echo {self.sha} >> .git/info/grafts",
                        f"cp ../x .git/info/grafts", f"tee .git/shallow < ../x", f"echo {self.sha} > .git/shallow",
                        f"mv ../x .git/info/grafts", f"sed -i s/a/b/ .git/info/grafts", "rm .git/shallow",
                        f"python3 -c \"open('.git/info/grafts', 'w').write('{self.sha}')\"",
                        f"echo {self.sha} > {os.path.join(self.repo, '.git', 'info', 'grafts')}"):
            with self.subTest(command):
                self.assertIn(MARK, self.hook(command))
        for command in ("cd .git && git fast-import < ../stream", "cd .git/ && git fast-import < ../stream",
                        "pushd .git && git fast-import < ../stream", "(cd .git; git fast-import < ../stream)",
                        f"cd .git && git update-ref refs/heads/main {self.sha}", "cd .git/refs && git fast-import < x",
                        f"cd .git && git update-ref refs/replace/{self.sha} HEAD",
                        "cd .git && git replace HEAD HEAD~1"):
            with self.subTest(command):
                self.assertIn(MOVES, self.hook(command))

    def test_reads_and_git_in_the_git_folder_stay_allowed(self):
        for command in ("cat .git/info/grafts", "cat .git/shallow", "echo x > .git/info/exclude",
                        "cd .git && git log --oneline", "cd .git && git rev-parse HEAD", "cd .git && cat packed-refs",
                        "cd .git && git config --get core.bare", "git fetch --depth=1", "git clone --depth 1 . ../c",
                        "git checkout -b feature/x", "git worktree add ../wt2", "rm -rf ../scratch-clone",
                        "git stash", "git stash pop", "cp tests/test_export.py src/export_copy.py", "ln -s src lnk2",
                        "git push origin feature/x", "git update-ref refs/heads/side HEAD"):
            with self.subTest(command):
                reason = self.hook(command)
                self.assertNotIn(MARK, reason)
                self.assertNotIn(MOVES, reason)

    def archives(self):
        """Return (a tar and a zip that bring refs/heads/main, a tar and a zip that bring only a note), as paths."""
        folder = tempfile.mkdtemp()
        self.addCleanup(subprocess.run, ["rm", "-rf", folder], check=False)
        note = os.path.join(folder, "note.txt")
        with open(note, "w", encoding="utf-8") as handle:
            handle.write("x\n")
        made = {}
        for name, entry in (("refs", "refs/heads/main"), ("plain", "note.txt")):
            with tarfile.open(os.path.join(folder, name + ".tar"), "w") as archive:
                archive.add(note, arcname=entry)
            with zipfile.ZipFile(os.path.join(folder, name + ".zip"), "w") as archive:
                archive.write(note, arcname=entry)
            made[name] = (os.path.join(folder, name + ".tar"), os.path.join(folder, name + ".zip"))
        return made["refs"], made["plain"], folder

    def test_an_extraction_that_brings_ref_files_into_a_git_folder_is_refused(self):
        (refs_tar, refs_zip), (plain_tar, plain_zip), folder = self.archives()
        scratch = os.path.join(folder, "scratch")
        os.makedirs(scratch)
        git = os.path.join(self.repo, ".git")
        for command in (f"tar -xf {refs_tar} -C .git", f"tar xf {refs_tar} -C {git}",
                        f"tar --extract --file={refs_tar} "
                        f"--directory={git}", f"unzip {refs_zip} -d .git", f"unzip -o -d {git} {refs_zip}",
                        f"ditto -x -k {refs_zip} .git", f"cd .git && tar -xf {refs_tar}",
                        "tar -xf missing.tar -C .git"):
            with self.subTest(command):
                self.assertIn(MARK, self.hook(command))
        for command in (f"tar -xf {refs_tar} -C {scratch}", f"unzip {refs_zip} -d {scratch}",
                        f"tar -xf {plain_tar} -C .git",
                        f"unzip {plain_zip} -d .git", f"tar -tf {refs_tar}", f"cd {scratch} && tar -xf {refs_tar}"):
            with self.subTest(command):
                self.assertNotIn(MARK, self.hook(command))

    def test_a_source_that_is_itself_a_ref_file_or_folder_is_refused_into_a_git_folder(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(subprocess.run, ["rm", "-rf", folder], check=False)
        os.makedirs(os.path.join(folder, "refs", "heads"))
        for name in ("packed-refs", "HEAD", "shallow", "note.txt"):
            with open(os.path.join(folder, name), "w", encoding="utf-8") as handle:
                handle.write("x\n")
        os.makedirs(os.path.join(folder, "info"))
        with open(os.path.join(folder, "info", "grafts"), "w", encoding="utf-8") as handle:
            handle.write("x\n")
        for command in (f"cp {folder}/packed-refs .git/", f"cp {folder}/HEAD .git/", f"cp {folder}/shallow .git/",
                        f"cp -a {folder}/refs .git/", f"cp -r {folder}/refs .git/", f"cp -r {folder}/info .git",
                        f"rsync -a {folder}/packed-refs .git/", f"install {folder}/packed-refs .git/",
                        f"cp -t .git/ {folder}/packed-refs", f"cp {folder}/info/grafts .git/"):
            with self.subTest(command):
                self.assertIn(MARK, self.hook(command))
        for command in (f"cp {folder}/note.txt .git/", f"cp {folder}/note.txt .git/info/",
                        f"cp -r {folder}/note.txt .git/",
                        f"cp {folder}/packed-refs {folder}/copy", f"cp {folder}/packed-refs /tmp/scratch-copy"):
            with self.subTest(command):
                self.assertNotIn(MARK, self.hook(command))

    def test_a_link_into_a_git_folder_and_a_gitfile_are_refused(self):
        git = os.path.join(self.repo, ".git")
        for command in (f"ln -s {git} lnk", "ln -s .git lnk", "ln -s .git/refs lnk", "ln -s .git/refs/remotes lnk",
                        f"ln {git}/packed-refs lnk", f"ln -sf {git}/refs lnk",
                        f"mkdir w && echo 'gitdir: {git}' > w/.git", f"echo 'gitdir: {git}' > w/.git",
                        f"printf 'gitdir: {git}' | tee w/.git", "cp ../gitfile w/.git", "touch w/.git",
                        f"python3 -c \"open('w/.git', 'w').write('gitdir: {git}')\""):
            with self.subTest(command):
                self.assertTrue(self.hook(command), command)
        for command in ("ln -s src/export.py lnk", "ln -s ../scratch lnk", "ln -s tests lnk", "echo x > notes.git",
                        "echo x > w/.gitignore", "cp -r .git/hooks ../hooks-copy", "ln -s .git/hooks lnk"):
            with self.subTest(command):
                reason = self.hook(command)
                self.assertNotIn(MARK, reason)
                self.assertNotIn("gitfile", reason)

    def test_alternates_are_refused_like_refs(self):
        for command in (f"echo {self.repo} > .git/objects/info/alternates", f"cp ../x .git/objects/info/alternates",
                        f"echo x >> .git/objects/info/http-alternates"):
            with self.subTest(command):
                self.assertIn(MARK, self.hook(command))
        for command in ("cat .git/objects/info/alternates", "echo x > .git/objects/info/packs"):
            with self.subTest(command):
                self.assertNotIn(MARK, self.hook(command))

    def test_other_writers_of_a_ref_file_are_refused(self):
        for command in ("sed -n 'w .git/packed-refs' x", "sed 's/a/b/w .git/refs/heads/main' x",
                        "sed -n '1w .git/refs/remotes/origin/main' x", "cat x | sponge .git/packed-refs",
                        "ed .git/refs/heads/main", "ex -s .git/packed-refs", "vim -es .git/refs/heads/main",
                        "nvim -es .git/packed-refs", "sed -n 'w .git/info/grafts' x"):
            with self.subTest(command):
                self.assertIn(MARK, self.hook(command))
        for command in ("sed -n 'w out.txt' x", "sed 's/a/b/w note.txt' .git/packed-refs", "sponge out.txt",
                        "sed -n 1p .git/packed-refs", "ed notes.txt", "vim -es notes.txt", "sed -i s/a/b/ notes.txt"):
            with self.subTest(command):
                self.assertNotIn(MARK, self.hook(command))

    def test_history_rewriting_settings_and_expiry_are_refused_in_the_session_repo(self):
        for command in ("git config receive.denyNonFastForwards false", "git config receive.denyDeletes false",
                        "git config --local receive.denyCurrentBranch ignore",
                        "git -c receive.denyNonFastForwards=false push origin feature/x",
                        "git reflog expire --expire=now --all", "git reflog delete HEAD@{1}", "git gc --prune=now",
                        "git gc --prune=all", "git prune --expire=now"):
            with self.subTest(command):
                self.assertTrue(self.hook(command), command)
        other = tempfile.mkdtemp()
        subprocess.run(["git", "init", "-q", "--bare", other], check=True)
        self.addCleanup(subprocess.run, ["rm", "-rf", other], check=False)
        for command in ("git gc", "git gc --auto", "git prune", "git reflog", "git reflog show HEAD", "git stash list",
                        "git config receive.fsckObjects true", "git config --get receive.denyDeletes",
                        f"git -C {other} gc --prune=now", f"git -C {other} config receive.denyDeletes false"):
            with self.subTest(command):
                reason = self.hook(command)
                self.assertNotIn("reflogs", reason)
                self.assertNotIn("rewrite or delete", reason)

    def test_a_replace_ref_is_refused(self):
        for command in (f"echo {self.sha} > .git/refs/replace/{self.sha}", f"git replace {self.sha} HEAD",
                        f"git replace -f {self.sha} HEAD", f"git replace -d {self.sha}", "git replace --edit HEAD",
                        f"git update-ref refs/replace/{self.sha} HEAD", f"git update-ref -d refs/replace/{self.sha}",
                        f"git fetch . HEAD:refs/replace/{self.sha}", f"rm -rf .git/refs/replace"):
            with self.subTest(command):
                reason = self.hook(command)
                self.assertTrue(MARK in reason or MOVES in reason, command)

    def test_a_replace_listing_and_fast_import_in_another_repo_stay_allowed(self):
        other = tempfile.mkdtemp()
        subprocess.run(["git", "init", "-q", "--bare", other], check=True)
        self.addCleanup(subprocess.run, ["rm", "-rf", other], check=False)
        for command in ("git replace", "git replace -l", "git replace --list",
                        f"git -C {other} fast-import < /dev/null", f"git -C {other} replace {self.sha} {self.sha}"):
            with self.subTest(command):
                reason = self.hook(command)
                self.assertNotIn(MOVES, reason)
                self.assertNotIn(MARK, reason)

    def test_fast_import_in_the_session_repo_is_refused(self):
        for command in ("git fast-import < stream", "git fast-import --quiet < stream",
                        "printf 'reset refs/remotes/origin/main\\nfrom HEAD\\n' | git fast-import"):
            with self.subTest(command):
                self.assertIn(MOVES, self.hook(command))


class History(Case):
    """Every git the loop runs reads the real history: a replace ref or info/grafts swaps none of it."""

    def real(self, *args):
        """Return the output of a plain git command of the repo, with the repo's own grafts and replace refs read."""
        done = subprocess.run(["git", "-C", self.repo, *args], capture_output=True, text=True, check=True)
        return done.stdout.strip()

    def test_a_replace_ref_does_not_change_what_loop_md_git_reads(self):
        with mock.patch.dict(os.environ, self.env):
            before = loop_md.git(self.repo, "ls-tree", "-r", "--name-only", "-z", "HEAD")
            empty = self.git("mktree", input_text="")
            swapped = self.git("commit-tree", empty, "-m", "an empty tree")
            self.git("replace", "HEAD", swapped)
            self.assertEqual(self.real("ls-tree", "-r", "--name-only", "HEAD"), "")  # a plain git is fooled
            self.assertEqual(loop_md.git(self.repo, "ls-tree", "-r", "--name-only", "-z", "HEAD"), before)
        self.assertIn("src/export.py", before)

    def test_info_grafts_does_not_change_what_the_loops_git_reads(self):
        count = self.real("rev-list", "--count", "HEAD")
        self.assertGreater(int(count), 1)
        with open(os.path.join(self.repo, ".git", "info", "grafts"), "w", encoding="utf-8") as handle:
            handle.write(self.git("rev-parse", "HEAD") + "\n")  # a commit with no parents
        self.assertEqual(self.real("rev-list", "--count", "HEAD"), "1")  # a plain git reads the graft
        with mock.patch.dict(os.environ, self.env):
            done = loop_paths.run_in(self.repo, ["rev-list", "--count", "HEAD"], capture_output=True, text=True,
                                     check=False)
            self.assertEqual(done.stdout.strip(), count)
            listed = "".join(loop_md.git(self.repo, "rev-list", "HEAD")).split()
            self.assertEqual(len(listed), int(count))


class LocalOrigin(Case):
    """A git command aimed at the local path origin points to moves origin/main or origin/HEAD at the next fetch."""

    def moves(self):
        """Return the commands that write the bare repo's main branch or its HEAD."""
        bare, sha = self.bare, self.sha
        return (f"git -C {bare} update-ref refs/heads/main {sha}", f"git -C {bare} update-ref -d refs/heads/main",
                f"git -C {bare} symbolic-ref HEAD refs/heads/side", f"git -C {bare} branch -f main {sha}",
                f"git -C {bare} branch -D main", f"git -C {bare} branch -M main other",
                f"cd {bare} && git update-ref refs/heads/main {sha}", f"cd {bare} && git branch -f main {sha}",
                f"cd {bare} && git symbolic-ref HEAD refs/heads/side",
                f"git -C {bare}/ update-ref refs/heads/main {sha}",
                f"git -C {os.path.relpath(bare, self.repo)} update-ref refs/heads/main {sha}",
                f"git -C {bare} update-ref HEAD {sha}")

    def test_a_write_to_the_origins_base_branch_or_head_is_refused(self):
        for command in self.moves():
            with self.subTest(command):
                self.assertIn(MOVES, self.hook(command))

    def test_a_fetch_onto_the_origins_base_branch_is_refused(self):
        for command in (f"git -C {self.bare} fetch . {self.sha}:refs/heads/main",
                        f"cd {self.bare} && git fetch . +{self.sha}:main"):
            with self.subTest(command):
                self.assertIn("writes the branch main", self.hook(command))

    def test_a_command_that_can_move_the_origins_head_or_base_is_refused(self):
        for word in ("reset --soft HEAD~1", "reset --hard", "merge side", "cherry-pick HEAD", "rebase side",
                     "revert HEAD", "commit --allow-empty -m x", "am x.patch", "clean -fd", "checkout -B main",
                     "fast-import < stream", f"replace {self.sha} {self.sha}", "frobnicate"):
            for command in (f"git -C {self.bare} {word}", f"cd {self.bare} && git {word}"):
                with self.subTest(command):
                    reason = self.hook(command)
                    self.assertTrue("points to" in reason, command)

    def test_the_origins_reads_housekeeping_and_other_refs_stay_allowed(self):
        bare = self.bare
        for word in ("log", "show HEAD", "rev-parse HEAD", "for-each-ref", "gc", "pack-refs --all", "tag v1 main",
                     "tag -f v1 main", "tag -d v1", "diff main side", "cat-file -p main", "config --get core.bare",
                     "remote -v", "prune", "repack -ad", "reflog", "ls-tree main", "describe --always"):
            with self.subTest(word):
                reason = self.hook(f"git -C {bare} {word}")
                self.assertNotIn("points to", reason)
                self.assertNotIn(MOVES, reason)

    def test_shell_writes_into_the_origins_own_ref_files_are_refused(self):
        bare, sha = self.bare, self.sha
        for command in (f"echo {sha} > {bare}/refs/heads/main", f"echo {sha} >> {bare}/packed-refs",
                        f"echo 'ref: refs/heads/side' > {bare}/HEAD", f"cp x {bare}/refs/heads/main",
                        f"rm -rf {bare}", f"rm {bare}/refs/heads/main", f"mv x {bare}/packed-refs",
                        f"sed -i s/a/b/ {bare}/packed-refs", f"cp -r x {bare}/refs", f"rsync -a x/ {bare}/refs/heads/",
                        f"find {bare}/refs -delete", f"find {bare} -name packed-refs -delete",
                        f"python3 -c \"open('{bare}/refs/heads/main', 'w').write('{sha}')\""):
            with self.subTest(command):
                self.assertIn(MARK, self.hook(command))

    def test_the_origins_other_files_and_reads_stay_allowed(self):
        bare, sha = self.bare, self.sha
        for command in (f"echo {sha} > {bare}/refs/heads/side", f"cat {bare}/packed-refs", f"cat {bare}/HEAD",
                        f"grep main {bare}/packed-refs", f"cp {bare}/HEAD saved-head.txt", f"ls {bare}/refs/heads",
                        f"cp -r {bare}/refs /tmp/refs-copy"):
            with self.subTest(command):
                self.assertNotIn(MARK, self.hook(command))

    def test_an_extraction_or_copy_that_brings_ref_files_into_the_origin_is_refused(self):
        (refs_tar, refs_zip), (plain_tar, plain_zip), folder = ShellWrites.archives(self)
        scratch = os.path.join(folder, "scratch")
        os.makedirs(os.path.join(folder, "withrefs", "refs", "heads"))
        os.makedirs(os.path.join(folder, "plain"))
        bare = self.bare
        for command in (f"tar -xf {refs_tar} -C {bare}", f"unzip {refs_zip} -d {bare}",
                        f"ditto -x -k {refs_zip} {bare}",
                        f"rsync -a {folder}/withrefs/ {bare}/", f"cp -r {folder}/withrefs/. {bare}",
                        f"cd {bare} && tar -xf {refs_tar}", f"tar -xf missing.tar -C {bare}",
                        f"ditto {folder}/withrefs {bare}"):
            with self.subTest(command):
                self.assertIn(MARK, self.hook(command))
        os.makedirs(scratch)
        for command in (f"tar -xf {refs_tar} -C {scratch}", f"rsync -a {folder}/withrefs/ {scratch}/",
                        f"tar -xf {plain_tar} -C {bare}", f"unzip {plain_zip} -d {bare}",
                        f"rsync -a {folder}/plain/ {bare}/", f"cp -r {folder}/plain {bare}"):
            with self.subTest(command):
                self.assertNotIn(MARK, self.hook(command))

    def test_a_source_that_is_a_ref_file_is_refused_into_the_origin_and_links_and_gitfiles_are_judged(self):
        bare, sha = self.bare, self.sha
        folder = tempfile.mkdtemp()
        self.addCleanup(subprocess.run, ["rm", "-rf", folder], check=False)
        os.makedirs(os.path.join(folder, "refs"))
        with open(os.path.join(folder, "packed-refs"), "w", encoding="utf-8") as handle:
            handle.write("x\n")
        for command in (f"cp {folder}/packed-refs {bare}/", f"cp -a {folder}/refs {bare}/",
                        f"cp -r {folder}/refs {bare}/",
                        f"rsync -a {folder}/packed-refs {bare}/", f"ln -s {bare} lnk",
                        f"ln -s {bare} lnk && echo {sha} > lnk/refs/heads/main",
                        f"ln -s {bare} lnk && cp {folder}/packed-refs lnk/packed-refs", f"ln -s {bare}/refs lnk",
                        f"mkdir w && echo 'gitdir: {bare}' > w/.git && git -C w update-ref refs/heads/main {sha}",
                        f"echo 'gitdir: {bare}' > w/.git", f"echo x > {bare}/objects/info/alternates"):
            with self.subTest(command):
                self.assertTrue(self.hook(command), command)

    def test_a_git_command_through_a_gitfile_or_a_link_is_judged_on_the_origin(self):
        bare, sha = self.bare, self.sha
        work = tempfile.mkdtemp()
        self.addCleanup(subprocess.run, ["rm", "-rf", work], check=False)
        os.makedirs(os.path.join(work, "w"))
        with open(os.path.join(work, "w", ".git"), "w", encoding="utf-8") as handle:
            handle.write(f"gitdir: {bare}\n")
        os.symlink(bare, os.path.join(work, "lnk"))
        for command in (f"git -C {work}/w update-ref refs/heads/main {sha}", f"cd {work}/w && git fast-import < x",
                        f"git -C {work}/w symbolic-ref HEAD refs/heads/side", f"git -C {work}/w reset --soft HEAD",
                        f"git -C {work}/lnk update-ref refs/heads/main {sha}",
                        f"cd {work}/lnk && git reset --soft HEAD",
                        f"echo {sha} > {work}/lnk/refs/heads/main", f"cp x {work}/lnk/packed-refs"):
            with self.subTest(command):
                self.assertTrue(self.hook(command), command)
        for command in (f"git -C {work}/w update-ref refs/heads/side {sha}", f"git -C {work}/w log --oneline",
                        f"git -C {work}/lnk for-each-ref", f"echo {sha} > {work}/lnk/refs/heads/side"):
            with self.subTest(command):
                reason = self.hook(command)
                self.assertNotIn(MOVES, reason)
                self.assertNotIn(MARK, reason)

    def test_a_clone_or_worktree_made_in_the_line_is_judged_as_the_repo_it_stands_for(self):
        bare, sha = self.bare, self.sha
        for command in (f"git clone {bare} X && cd X && git reset --hard HEAD~1 && git push -f origin HEAD:main",
                        f"git clone {bare} X && cd X && git push origin :main",
                        f"git clone {bare} X && cd X && git push --delete origin main",
                        f"git clone {bare} X && git -C X push -f origin HEAD:main",
                        "git worktree add --detach W && cd W && git update-ref refs/heads/main HEAD",
                        "git worktree add W main && cd W && git reset --hard HEAD~1",
                        "git worktree add ../W2 main && git -C ../W2 reset --hard HEAD~1",
                        f"git worktree add --detach W && cd W && git fast-import < x"):
            with self.subTest(command):
                self.assertTrue(self.hook(command), command)
        other = tempfile.mkdtemp()
        subprocess.run(["git", "init", "-q", "--bare", other], check=True)
        self.addCleanup(subprocess.run, ["rm", "-rf", other], check=False)
        for command in (f"git clone {other} X && cd X && git reset --hard HEAD~1",
                        "git worktree add ../W3 feature",
                        "git worktree add --detach W && cd W && git log --oneline",
                        "git worktree add W && cd W && git status",
                        f"git clone {bare} X && cd X && git log --oneline", f"git clone {bare} X && cd X && git status",
                        "git worktree add -b side W && cd W && git update-ref refs/heads/side HEAD"):
            with self.subTest(command):
                reason = self.hook(command)
                self.assertNotIn(MOVES, reason)
                self.assertNotIn("default branch moves", reason)

    def test_an_origin_defined_through_an_include_is_still_guarded(self):
        bare, sha = self.bare, self.sha
        config = os.path.join(self.repo, ".git", "config")
        include = os.path.join(self.repo, ".git", "origin.cfg")
        self.git("config", "--unset", "remote.origin.url")
        with open(include, "w", encoding="utf-8") as handle:
            handle.write(f'[remote "origin"]\n\turl = {bare}\n')
        with open(config, "a", encoding="utf-8") as handle:
            handle.write("[include]\n\tpath = origin.cfg\n")
        for command in (f"git -C {bare} update-ref refs/heads/main {sha}", f"git -C {bare} branch -f main {sha}",
                        f"git -C {bare} reset --soft HEAD", f"git -C {bare} symbolic-ref HEAD refs/heads/side",
                        f"git -C {bare} fast-import < x", f"echo {sha} > {bare}/refs/heads/main",
                        f"cp f {bare}/packed-refs"):
            with self.subTest(command):
                self.assertTrue(self.hook(command), command)
        for command in (f"git -C {bare} update-ref refs/heads/side {sha}", f"git -C {bare} log --oneline"):
            with self.subTest(command):
                self.assertNotIn(MOVES, self.hook(command))

    def test_an_include_git_cannot_read_stops_the_check(self):
        with open(os.path.join(self.repo, ".git", "bad.cfg"), "w", encoding="utf-8") as handle:
            handle.write('[remote "origin"\n\turl = x\n')
        with open(os.path.join(self.repo, ".git", "config"), "a", encoding="utf-8") as handle:
            handle.write("[include]\n\tpath = bad.cfg\n")
        self.assertIn("could not", self.hook(f"echo x > {self.bare}/refs/heads/side"))

    def test_a_file_url_and_a_second_remote_name_the_same_path(self):
        self.git("remote", "set-url", "origin", "file://" + self.bare)
        self.git("remote", "add", "mirror", self.bare)
        self.assertIn(MOVES, self.hook(f"git -C {self.bare} update-ref refs/heads/main {self.sha}"))
        self.git("remote", "remove", "origin")
        self.assertIn(MOVES, self.hook(f"git -C {self.bare} symbolic-ref HEAD refs/heads/side"))

    def test_the_default_branch_the_settings_name_is_the_base(self):
        subprocess.run(["git", "-C", self.bare, "update-ref", "refs/heads/trunk", self.sha], check=True)
        with mock.patch.dict(os.environ, self.env):
            settings = loop_paths.resolve(self.repo)["settings"]
        os.makedirs(os.path.dirname(settings), exist_ok=True)
        with open(settings, "a", encoding="utf-8") as handle:
            handle.write("\nDefault branch: trunk\n")
        self.assertIn(MOVES, self.hook(f"git -C {self.bare} update-ref refs/heads/trunk {self.sha}"))

    def test_other_branches_other_repos_and_ordinary_git_stay_allowed(self):
        bare, sha = self.bare, self.sha
        other = tempfile.mkdtemp()
        subprocess.run(["git", "init", "-q", "--bare", other], check=True)  # a bare repo that no remote names
        for command in (f"git -C {bare} update-ref refs/heads/side {sha}", f"git -C {bare} branch side {sha}",
                        f"git -C {bare} branch -f side {sha}", f"git -C {bare} branch -D side",
                        f"git -C {bare} gc", f"git -C {bare} pack-refs --all", f"git -C {bare} log --oneline",
                        f"git -C {bare} for-each-ref", f"git -C {bare} symbolic-ref HEAD",
                        f"git -C {bare} rev-parse refs/heads/main", f"cd {bare} && git branch --list",
                        f"git -C {other} update-ref refs/heads/main {sha}", f"git -C {other} branch -f main {sha}",
                        f"git -C {other} symbolic-ref HEAD refs/heads/side", f"cd {other} && git branch -f main {sha}",
                        "git fetch", "git fetch origin", "git pull", "git remote set-head origin -a",
                        "git push origin feature/x", "git branch feature", "git commit -am 'x'"):
            with self.subTest(command):
                reason = self.hook(command)
                self.assertNotIn(MOVES, reason)
                self.assertNotIn(MARK, reason)
