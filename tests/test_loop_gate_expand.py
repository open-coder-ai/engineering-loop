"""Tests for the gate's reading of expansions in a push, a comment inside a substitution, and the exec wrapper."""
import test_loop_gate_blind_spots as base

FORCE = "an agent never forces a push"
HIDDEN = "a push word holds a variable"
PLACES = ([], ["-b", "project/demo", "main"], ["main"])
# (command, what the default branch makes of the word once its expansions are taken out: a force or nothing)
WORDS = (
    ("git push origin HEAD $NOPE--force", True), ('git push origin HEAD "$NOPE"--force', True),
    ("git push origin HEAD $NOPE-f", True), ("git push origin $NOPE:feature", True),
    ("git push origin HEAD ${F:- --force}", True), ("git push origin HEAD ${A:-${B:--f}}", True),
    ("git push origin HEAD ${F:-}-f", True), ("git push origin HEAD ${B:-}:feature", True),
    ("git push origin HEAD ${S:-+HEAD:x}", True), ("git push ${F:--f} origin HEAD", True),
    ("git push origin HEAD ${F/#/-f}", False), ("git push origin $BRANCH", False), ("git push origin HEAD $F", False),
    ("git push origin HEAD $(echo -f)", False), ("git push origin HEAD `echo -f`", True),
    ("git push -o$X origin HEAD", False), ("git push --signed=$S origin HEAD", False),
    ("git push --push-option=$X origin HEAD", False), ("git push -o $X origin HEAD", False),
    ("git push -$X origin HEAD", False),
)
KNOWN = (
    ("X='a -f'; git push -o$X origin HEAD", FORCE), ("X='HEAD -f'; git push origin $X", FORCE),
    ("X=+HEAD:x; git push origin $X", FORCE), ("X=:feature; git push origin $X", FORCE),
    ("X=HEAD; git push origin $X", None),
)
QUOTED = (
    'git push -o "$X" origin HEAD', 'git push --push-option "$X" origin HEAD',
    'git push "--push-option=$X" origin HEAD', 'git push -o "ci.$X" origin HEAD', 'git push "-o$X" origin HEAD',
    'git push "--signed=$S" origin HEAD',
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

    def test_a_push_word_with_an_expansion_is_unreadable_on_a_loop_and_a_project_branch(self):
        for place in PLACES[:2]:
            if place:
                self.git("checkout", "-q", *place)
            for command, _ in WORDS:
                self.assertTrue(self.reason(command), (place, command))
                self.assertIn(HIDDEN, self.reason(command) if FORCE not in self.reason(command) else HIDDEN, command)

    def test_on_the_default_branch_what_is_left_of_the_word_is_judged_as_written(self):
        self.git("checkout", "-q", "main")
        for command, forced in WORDS:
            self.assertEqual(FORCE in self.reason(command), forced, command)
            self.assertNotIn(HIDDEN, self.reason(command), command)

    def test_a_force_in_a_variable_the_command_sets_is_read_on_every_branch(self):
        for place in PLACES:
            if place:
                self.git("checkout", "-q", *place)
            for command, says in KNOWN:
                if says:
                    self.assertIn(says, self.reason(command), (place, command))
                elif not place:
                    self.assertIsNone(self.hook(command), command)

    def test_the_value_of_an_option_in_double_quotes_passes(self):
        for place in PLACES[:2]:
            if place:
                self.git("checkout", "-q", *place)
            for command in QUOTED:
                self.assertIsNone(self.hook(command), (place, command))
        for command in ('git push "$F" origin HEAD', 'git push "--for$X" origin HEAD', 'git push origin "$X"'):
            self.assertIn(HIDDEN, self.reason(command), command)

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
