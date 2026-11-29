"""Tests for the hook on wrappers: every command a wrapper's command string runs, the folder it runs in, and a
program the gate does not read that runs git push."""
import test_loop_gate_blind_spots as base

PUSHES = (  # each runs a refused push under real bash and the real tool
    "su -c 'true; git push -f'", "su -c 'git status && git push origin :loop/001-export'",
    "su -c 'true; git push origin HEAD:main'", "script -qc 'true; git push -f' out.log",
    "flock lock -c 'true | git push -f'", "watch -n1 'true; git push -f'", "su root -- -c 'git push -f'",
    "su -s /bin/bash root -- -c 'git push --force'", "sudo -D {repo} git push -f", "env -C {repo} git push -f",
    "env --chdir={repo} git push -f", "sudo --chdir {repo} git push -f origin HEAD",
)
HIDDEN = ("unshare git push -f", "runuser -u root -- git push -f", "setpriv --reuid 0 git push -f",
          "prlimit --nofile=1 git push -f", "chroot / git push -f", "nsenter -t 1 git push -f",
          "systemd-run git push -f", "strace -f git push -f origin HEAD", "busybox git-push -f origin HEAD",
          "unshare git -c alias.p=push p -f", "unshare sh -c 'git push -f'", "unshare bash -c 'true; git push -f'",
          "nsenter -t 1 -m -- sh -c 'git push -f'", "setpriv --reuid=0 busybox sh -c 'git push -f'",
          'unshare "$(which git)" push -f', "unshare $(which git) push -f", "unshare `which git` push -f",
          "parallel ::: 'git push -f'", "parallel git push ::: -f")
SILENT = ("echo git push", "grep push", "echo git push -f origin main", "printf '%s' 'git push -f'",
          "grep -rn 'git push' docs", 'grep -r "git push" docs/', "su -c 'git status'", "watch -n1 git status",
          "env -C {repo} git status", "unshare git status", "strace git status", "make -j$(nproc)",
          "timeout 60 git push origin loop/001-x", "su root", "flock lock -c 'git status'", "unshare git push origin HEAD",
          "parallel echo ::: a b", "unshare $(which git) status")


class Hook(base.Blind):
    """What a wrapper runs is judged like the command itself; a program the gate does not read cannot hide a push."""

    def said(self, command, **where):
        """Return the hook's refusal for a command (with {repo} filled in), or an empty text."""
        return self.hook(command.replace("{repo}", self.repo), **where) or ""

    def test_every_command_a_wrapper_runs_is_judged_in_the_folder_it_runs_in(self):
        for command in PUSHES:
            self.assertIn("refused", self.said(command, cwd=self.tools if "{repo}" in command else None), command)
            if "{repo}" not in command:
                self.assertEqual(self.said(command, cwd=self.plain, env=self.unknown()), "", command)

    def test_what_a_program_the_gate_does_not_model_runs_is_judged(self):
        for command in HIDDEN:
            self.assertIn("refused", self.said(command), command)
            self.assertEqual(self.said(command, cwd=self.plain, env=self.unknown()), "", command)

    def test_a_command_that_only_names_git_push_passes(self):
        for command in SILENT:
            self.assertEqual(self.said(command), "", command)
