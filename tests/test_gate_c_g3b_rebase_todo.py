"""C-G3 row 17: a stopped rebase on a loop branch keeps a todo list whose exec and update-ref lines run when it goes
on, so a write to that file and `git rebase --continue` over such a line are refused like any other move of a project
branch; a rebase with only picks goes on, and `git rebase -x <check>` is judged by its command as it always was."""
import os
import subprocess

from helpers import write
from test_gate_project_wired import BRANCH, STEP, Wired


class RebaseTodo(Wired):
    """A repo on the loop branch with a rebase stopped after its first commit."""

    def setUp(self):
        """Commit twice on the loop branch, start an interactive rebase onto main and stop it at the first."""
        super().setUp()
        write(self.repo, "one.txt", "1\n")
        self.commit("one")
        write(self.repo, "two.txt", "2\n")
        self.commit("two")
        env = {**os.environ, "GIT_SEQUENCE_EDITOR": "sed -i '1s/^pick/edit/'", "GIT_EDITOR": "true"}
        done = subprocess.run(["git", "-C", self.repo, "rebase", "-q", "-i", "main"], env=env, capture_output=True,
                              text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.todo = os.path.join(self.repo, ".git", "rebase-merge", "git-rebase-todo")
        self.assertTrue(os.path.exists(self.todo))

    def test_a_write_to_the_todo_list_is_refused(self):
        line = "exec git branch -f project/alpha HEAD"
        for command in (f"echo '{line}' >> .git/rebase-merge/git-rebase-todo",
                        f"echo '{line}' >> {self.todo}", f"printf '%s\\n' '{line}' | tee -a {self.todo}",
                        f"sed -i '1i {line}' {self.todo}", f"cp edited-todo {self.todo}", f"rm {self.todo}"):
            with self.subTest(command=command):
                self.refused(command)

    def test_continuing_over_an_exec_or_update_ref_line_is_refused_and_over_picks_passes(self):
        self.passes("git rebase --continue")
        self.passes("git rebase --skip")
        for line in ("exec git branch -f project/alpha HEAD", "x git branch -f project/alpha HEAD",
                     "update-ref refs/heads/project/alpha", "u refs/heads/project/alpha"):
            with open(self.todo, "a", encoding="utf-8") as handle:
                handle.write(line + "\n")
            for command in ("git rebase --continue", "git rebase --skip"):
                with self.subTest(line=line, command=command):
                    self.refused(command)
            with open(self.todo, encoding="utf-8") as handle:
                kept = [each for each in handle.read().splitlines() if each != line]
            with open(self.todo, "w", encoding="utf-8") as handle:
                handle.write("\n".join(kept) + "\n")
        self.passes("git rebase --continue")

    def test_a_rebase_with_an_exec_that_only_runs_a_check_passes_and_one_that_moves_a_branch_is_refused(self):
        self.git("rebase", "--abort")
        for command in ("git rebase --exec 'git branch -f project/alpha HEAD' main",
                        "git rebase -x 'git update-ref refs/heads/project/alpha HEAD' main"):
            with self.subTest(command=command):
                self.refused(command)
        for command in ("git rebase -x false main", "git rebase -x 'python -m unittest' main", "git rebase main",
                        f"git rebase main {BRANCH}", "git rebase -i main", "git rebase --abort"):
            with self.subTest(command=command):
                self.passes(command)
        self.assertIn(STEP, self.moved("git rebase -x 'git branch -f project/alpha HEAD' main")[0])
