"""Tests that a push hidden in git's own options, in a command git or another tool runs, or in xargs is refused."""
import test_loop_gate_blind_spots as base

FORCE = "an agent never forces a push"
CANNOT = "cannot read"
PROGRAM = "runs a push"
CONFIG_ENV = "--config-env"
STDIN = "words from stdin"
LITERAL = "word the gate cannot read"
OPTIONS = (
    "S=$(printf +HEAD:main); git -c remote.origin.push=$S push", "git -c remote.origin.mirror=$(echo true) push",
    "M=$(echo true); git -c remote.origin.mirror=$M push", "git -c remote.origin.push=`echo +HEAD:x` push",
    'A=$(echo push -f); git -c alias.p="$A" p', "X=$(echo push -f); git $X push", 'git -c "$C" push',
    "git --exec-path=$E push", "git -c user.name=$N push",
    "git --no-pager -c core.pager=$P push origin HEAD", "git -c remote.origin.push=$(echo +x) push origin",
)
RUNS = (
    "git -c credential.helper='!git push -f origin HEAD:x' ls-remote origin",
    "git -c alias.x='!git push -f origin HEAD:x' x", "git -c core.fsmonitor='!git push -f origin HEAD:x' status",
    "git rebase -x 'git push -f origin HEAD:x' HEAD~1", "git rebase --exec='git push -f origin HEAD:x' HEAD~1",
    "git rebase --exec 'git push --delete origin x' HEAD~1", "git filter-branch --tree-filter 'git push -f o x' HEAD",
    "git filter-branch --msg-filter='git push -f origin HEAD:x' HEAD", "git difftool -x 'git push -f origin HEAD:x'",
    "git mergetool --extcmd='git push -f origin HEAD:x'", "git bisect run git push -f",
    "watch 'git push -f origin HEAD:x'",
    "parallel 'git push -f origin HEAD:x' ::: a", "find . -exec git push -f origin HEAD:x ';'",
    "find . -exec sh -c 'git push -f origin HEAD:x' \\;", "git submodule foreach 'git push -f'",
    "git http-push --force https://example.com/r HEAD", "git http-push -D https://example.com/r x",
    "git http-push --delete https://example.com/r x", "git http-push https://example.com/r +HEAD:x",
)
PROGRAMS = (
    "git -c diff.external='git push origin HEAD:x' diff HEAD~1", "git -c core.sshCommand='git push origin HEAD' fetch",
    "git -c core.pager='git push origin HEAD' log -1", "git -c core.editor='git push origin HEAD' commit -m x",
    "git -c sequence.editor='git push origin HEAD' rebase -i HEAD~1", "git -c credential.helper=push fetch",
    "git -c core.hooksPath=push commit -m x",
)
HIDDEN_IN_VALUES = (
    "git -c core.askPass='git push -f origin HEAD:main' fetch",
    "git -c diff.x.command='git push -f origin HEAD:main' diff HEAD~1",
    "git -c diff.x.textconv='git push -f origin HEAD:main' log -p",
    "git -c filter.x.clean='git push -f origin HEAD:main' add .",
    "git -c merge.x.driver='git push -f origin HEAD:main' merge y",
    "git -c core.pager='git pu\"sh\" -f origin HEAD:main' log",
    "git -c core.alternateRefsCommand='git push -f origin HEAD:main' push origin HEAD",
    "git -c core.x='git send-pack -f' log", "git -c core.x='git http-push --force' log",
)
STDIN_PUSHES = (
    "echo -f | xargs git push origin HEAD:feature/x", "echo +HEAD:main | xargs git push origin",
    "echo x | parallel git push origin", "git ls-files | xargs git send-pack", "git ls-files | xargs git http-push",
    "echo -f | xargs -I{} git push {} origin HEAD", "echo x | xargs env git push origin",
    "echo push -f | xargs git", "echo push | xargs git", "printf '%s\\n' push | parallel git",
)
ALLOWED = (
    "git -C . push origin HEAD", "git --no-pager log -1", "git -c push.default=current push",
    "git -c core.pager=cat log -1",
    "git -c core.sshCommand='ssh' fetch", "git -c user.name=Claude -c user.email=a@b.c status",
    'git -C "$PWD" status', 'git push origin "feature/a b"', "git push origin 'feature/a b'",
    "git -c user.name=\"A B\" commit -m x", "git -c core.editor=\"code --wait\" commit",
    "git -c core.pager='less -R' log",
    "git -c alias.lg='log --oneline' lg", "git -c core.sshCommand='ssh -i k' fetch",
    'git -c http.extraHeader="Authorization: Bearer x" fetch',
    "git -c user.name='A B' push origin HEAD",
    "git -c alias.lg='log --oneline' -c core.pager=cat lg", "git -c color.ui=always diff",
    "git -c core.quotepath=off log",
    "git ls-files | xargs git add", "git ls-files | xargs git rm -q", "git rebase -x 'make test' HEAD~1",
    "watch 'git status'", "parallel 'git status' ::: a", "find . -name x -exec git status ';'",
)


class Nested(base.Blind):
    """Where a push can hide besides its own words: git's options, a command another command runs, stdin."""

    def places(self):
        """Yield each kind of branch the repo can be on: loop, project, feature and default."""
        for place in ([], ["-B", "project/demo", "main"], ["-B", "feature", "main"], ["main"]):
            if place:
                self.git("checkout", "-q", *place)
            yield place

    def refused(self, commands, says):
        """Every command is refused on every kind of branch, with one of the words in says."""
        for place in self.places():
            for command in commands:
                said = self.hook(command) or ""
                self.assertTrue(any(word in said for word in says), (place, command, said))

    def test_an_option_before_the_subcommand_that_is_not_plain_text_is_refused(self):
        self.refused(OPTIONS, (CANNOT, FORCE))

    def test_a_command_a_setting_or_another_command_runs_is_judged_as_a_command(self):
        self.refused(RUNS, (FORCE,))

    def test_a_setting_that_runs_a_program_with_push_in_its_value_is_refused(self):
        self.refused(PROGRAMS, (PROGRAM,))

    def test_any_setting_with_push_in_its_value_is_refused_and_a_shell_value_is_judged(self):
        self.refused(HIDDEN_IN_VALUES, (PROGRAM,))
        self.refused(("git -c alias.l=' !git push -f origin HEAD:main' l", "git -c alias.l='!git push --delete o x' l"),
                     (FORCE,))
        self.refused(("git --config-env=core.pager=P log", "git --config-env core.pager=P log"), (CONFIG_ENV,))

    def test_a_push_through_xargs_or_parallel_takes_its_words_from_stdin_and_is_refused(self):
        self.refused(STDIN_PUSHES, (STDIN,))

    def test_ordinary_commands_with_options_and_nested_commands_are_not_refused_for_this(self):
        for place in self.places():
            for command in ALLOWED:
                said = self.hook(command) or ""
                for word in (FORCE, PROGRAM, STDIN, "option the gate cannot read", LITERAL):
                    self.assertNotIn(word, said, (place, command))
