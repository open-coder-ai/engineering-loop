"""Tests for the allow-list of push words, a comment inside a substitution, and the exec wrapper."""
import test_loop_gate_blind_spots as base

FORCE = "an agent never forces a push"
HIDDEN = "a word the gate cannot read"
PLACES = ([], ["-b", "project/demo", "main"], ["main"])
UNREADABLE = (
    "git push origin HEAD $NOPE--force", 'git push origin HEAD "$NOPE"--force', "git push origin HEAD $NOPE-f",
    "git push origin $NOPE:feature", "git push origin HEAD ${F:- --force}", "git push origin HEAD ${A:-${B:--f}}",
    "git push origin HEAD ${F:-}-f", "git push origin HEAD ${F/#/-f}", "git push origin ${B:-}:feature",
    "X='a -f'; git push -o$X origin HEAD", "X='HEAD -f'; git push origin $X", "X=+HEAD:x; git push origin $X",
    "git push origin HEAD --${N:+x}force", "git push origin ${N:+x}+HEAD:feature/x",
    "git push origin ${N:+x}:feature/x",
    "git push origin HEAD -${N:+x}f", "git push origin HEAD --${N+x}force", "git push origin HEAD --${N:=}force",
    "git push origin HEAD ${F:+-f}", "git push origin HEAD ${F:=-f}", "git push origin HEAD ${F#x}",
    "git push origin HEAD ${F^^}", "git push origin HEAD ${F@Q}", "git push origin HEAD ${!F}",
    "git push origin HEAD ${F[0]}", 'git push origin HEAD "${A[@]}"', "git push origin HEAD $1",
    "git push origin HEAD $@",
    "git push origin HEAD $*", "git push origin HEAD $'--force'", "git push origin HEAD $'\\x2d-force'",
    'git push origin HEAD $"--force"', "git push origin HEAD {-f,}", "git push origin HEAD {,-f}",
    "git push origin HEAD {--force,}", "git push origin {+HEAD:feature/x,}", "git push origin HEAD {:feature/x,}",
    "git push origin HEAD -{f,}", "git push origin HEAD --{force,}", "git push {--delete,} origin feature/x",
    "git push origin HEAD {--mirror,}", "git push origin HEAD -[f]", "git push origin HEAD --forc?",
    "git push origin HEAD --forc[e]", "git push origin HEAD [-]-force", "git push origin HEAD --forc*",
    "touch ./--force; git push origin HEAD --forc?", "git push origin HEAD ~", "git push origin HEAD --for${N}ce",
    "git push origin HEAD --for${N:+x}ce", "git push origin HEAD --f`true`orce", "git push origin HEAD --f$(true)orce",
    "git push origin HEAD --f${N:-$(echo)}orce", "git push origin --f$(true)orce feature/x",
    "git push -o $X -o \"$X\" origin HEAD", "read X < opts.txt; git push -o $X -o \"$X\" origin HEAD",
    "X=$(cat opts.txt); git push -o $X -o \"$X\" origin HEAD", 'git push --push-option=$X origin HEAD # "$X"',
    'git push -o "$X" origin HEAD', 'git push "--push-option=$X" origin HEAD', 'git push -o"$X" origin HEAD',
    'git push -o "$X" origin "$X"', 'git push "--repo=$X" HEAD', 'git push origin "$BRANCH"', "git push origin $BRANCH",
    "git push origin HEAD --f\\orce", 'git push origin "unclosed', "git push origin 'unclosed",
)
ALLOWED = (
    "git push -u origin loop/001-x", "git push origin HEAD:refs/heads/x", "git push --follow-tags origin HEAD",
    "git push -o 'ci.skip' origin HEAD", "git push origin feature/a-b_c.1", "git push origin v1.2.3",
    "git push --push-option=key=value origin HEAD", "git push -o 'two words' origin HEAD",
    "git push origin HEAD~1:refs/heads/x", 'git push origin "feature+x"', "git push origin 'a$b'",
)
COMMENTS = (
    ('echo "$(true #c \\\ngit push -f origin HEAD)"', FORCE), ("echo `true #c \\\ngit push -f origin HEAD`", FORCE),
    ("echo $(true #c \\\ngit push -f origin HEAD)", FORCE), ('x="$(true #c \\\ngit push -f origin HEAD)"', FORCE),
    ('echo "$(true #c \\\ngit push --delete origin x)"', FORCE),
    ('echo "$(true #c \\\ngit push origin main)"', "default branch"),
    ('echo "$(true #c \\\ngit commit --no-verify -m x)"', "skips git hooks"),
)
MULTILINE = (
    "git commit --allow-empty -m 'first line\n\nbody one\nbody two'",
    'git commit --allow-empty -m "subject\n\n- item \\\n  continued\n- item two"',
    "git commit --allow-empty -F - <<'EOF'\nSubject\n\nit's a body \\\nwith continuation\nEOF",
    "gh pr view 12 \\\n  --json state,title \\\n  --jq .state",
    "python -m pytest -q \\\n  tests/test_export.py \\\n  -k slow",
    "for f in src/*.py; do \\\n  echo \"$f\"; \\\ndone",
    "git log --oneline \\\n  --graph \\\n  -n 5",
    "git add src/export.py \\\n  tests/test_export.py", "git status --short && \\\ngit diff --stat",
    "# a comment line\ngit status\n# another \\\ngit log -1 --oneline", "echo done # trailing comment \\\necho next",
    "git commit --allow-empty -m 'say \"never --force\" \\\n and +main'",
    "git fetch origin \\\n  main", "curl -s \\\n  -H 'Accept: application/json' \\\n  https://example.com/x",
)


class Expand(base.Blind):
    """What a push word holds is read before it can hide a flag; a comment never hides a command."""

    def reason(self, command):
        """Return the hook's refusal for a command, or an empty string."""
        return self.hook(command) or ""

    def places(self):
        """Yield each kind of branch the repo can be on: loop, project, feature and default."""
        for place in ([], ["-b", "project/demo", "main"], ["-b", "feature", "main"], ["main"]):
            if place:
                self.git("checkout", "-q", *place)
            yield place

    def test_a_push_word_that_is_not_plain_literal_text_is_refused_on_every_branch(self):
        for place in self.places():
            for command in UNREADABLE:
                said = self.reason(command)
                self.assertTrue(HIDDEN in said or FORCE in said, (place, command, said))

    def test_a_push_word_the_shell_could_expand_is_refused_even_when_it_forces_nothing(self):
        """By design: git push origin "$BRANCH" is refused too, on every branch; write the branch out."""
        for place in self.places():
            for command in ('git push origin "$BRANCH"', "git push origin $BRANCH", "git push origin HEAD:$B"):
                self.assertIn(HIDDEN, self.reason(command), (place, command))

    def test_a_plain_push_is_not_refused_for_its_words_on_any_branch(self):
        for place in self.places():
            for command in ALLOWED:
                said = self.reason(command)
                self.assertNotIn(HIDDEN, said, (place, command))
                self.assertNotIn(FORCE, said, (place, command))
        self.git("checkout", "-q", "-b", "loop/002-y", "main")
        for command in ("git push -u origin loop/002-y", "git push origin HEAD:refs/heads/loop/002-y"):
            self.assertIsNone(self.hook(command), command)

    def test_single_quoted_text_is_literal_and_the_word_is_judged_as_written(self):
        for place in self.places():
            self.assertNotIn(HIDDEN, self.reason("git push -o 'a $b {c} *' origin HEAD"), place)
            self.assertIn(FORCE, self.reason("git push '--force' origin HEAD"), place)
            self.assertIn(FORCE, self.reason("git push origin '+HEAD:x'"), place)

    def test_a_force_in_a_variable_the_command_sets_is_read_and_refused(self):
        for place in self.places():
            for command in ("X=-f; git push $X origin HEAD", "X=+HEAD:x; git push origin $X",
                            "X=:feature; git push origin $X"):
                self.assertIn(FORCE, self.reason(command), (place, command))

    def test_a_comment_inside_a_substitution_does_not_hide_the_next_line(self):
        for place in PLACES:
            if place:
                self.git("checkout", "-q", *place)
            for command, says in COMMENTS:
                if says == "skips git hooks" and place:
                    continue
                self.assertIn(says, self.reason(command), (place, command))

    def test_a_multi_line_command_with_continuations_and_comments_is_still_silent(self):
        for place in PLACES[1:]:
            self.git("checkout", "-q", *place)
            for command in MULTILINE:
                self.assertIsNone(self.hook(command), (place, command))

    def test_exec_with_combined_flags_is_read(self):
        for place in PLACES:
            if place:
                self.git("checkout", "-q", *place)
            for command in ("exec -la x git push -f", "exec -cla x git push -f", "exec -l -a x git push -f",
                            "exec -c git push -f"):
                self.assertIn(FORCE, self.reason(command), (place, command))
