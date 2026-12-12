"""GATE-FP-3: a write to the plugin hidden in a shell -c script's arguments, or in interpreter code that names
${CLAUDE_SKILL_DIR} or ${CLAUDE_PLUGIN_ROOT}, is refused; the same commands on files outside the plugin pass.

`bash -c 'echo x | tee "$@"' _ <plugin file>` writes the file its argument names, and the gate read the script and the
arguments apart; `python3 -c "open('${CLAUDE_SKILL_DIR}/../../scripts/x','w')"` names the plugin through a variable
the shell fills before python runs. Neither may be allowed, and an ordinary -c script or one-liner may not be refused.
"""
import test_gate_plugin_script_run as base

SCRIPT = "{scripts}/gate_trust.py"
HOOKS = "{scripts}/../hooks/claude-hooks.json"


class PositionalWrites(base.PluginScriptRun):
    """The plugin root of its own that the gate runs from, an item checkout as the cwd, the two variables set or not."""

    def check(self, commands, refused, **kinds):
        """Assert each command is refused (or allowed) with the variables set and, unless said, with them unset."""
        for command in commands:
            for skill in kinds.get("setting", (True, False)):
                self.assertEqual(self.refused(command, skill=skill), refused, (command, skill))

    def test_a_script_that_writes_through_its_positional_arguments_to_the_plugin_is_refused(self):
        self.check(("bash -c 'echo x | tee \"$@\"' _ " + SCRIPT,  # the case: "$@"
                    "sh -c 'cp a \"$1\"' _ " + SCRIPT,  # $1
                    "bash -c 'echo x | tee $*' _ " + SCRIPT,  # $*
                    "bash -c 'echo x | tee ${{@}}' _ " + SCRIPT,  # ${@}
                    "zsh -c 'echo x | tee \"$@\"' _ " + SCRIPT,  # zsh
                    "zsh -c 'echo x > \"$1\"' _ " + SCRIPT,  # a redirect to a positional
                    "bash -c 'echo x | tee \"$@\"' _ out.txt " + SCRIPT,  # the plugin among other arguments
                    "bash -c 'echo x | tee \"$@\"' _ " + HOOKS,  # a .. path into the plugin
                    "bash -c 'echo x | tee \"$@\"' _ {skill}/../../scripts/x",  # the skill's own path
                    "bash -c 'tee \"$0\"' " + SCRIPT,  # $0 read by the script
                    "env bash -c 'echo x | tee \"$@\"' _ " + SCRIPT,  # behind env
                    "bash -c 'echo x | tee \"$@\"' _ " + SCRIPT + " && echo done"), True)

    def test_a_filled_variable_in_an_argument_is_the_plugin(self):
        self.check(("bash -c 'echo x | tee \"$@\"' _ \"${{CLAUDE_SKILL_DIR}}/../../scripts/x\"",
                    "bash -c 'echo x | tee \"$@\"' _ \"$CLAUDE_PLUGIN_ROOT/scripts/x\""), True, setting=(True,))
        self.check(("bash -c 'echo x | tee \"$@\"' _ \"${{CLAUDE_SKILL_DIR}}/../../scripts/x\"",), False, setting=(False,))

    def test_an_ordinary_script_with_arguments_passes(self):
        self.check(("bash -c 'echo x | tee \"$@\"' _ out.txt",
                    "bash -c 'echo x | tee \"$@\"' _ /tmp/out.txt",
                    "bash -c 'echo x | tee \"$@\"' _ {spec}/notes.md",
                    "sh -c 'cp \"$1\" \"$2\"' _ a.txt b.txt",
                    "zsh -c 'for f in \"$@\"; do wc -l \"$f\"; done' _ a b",
                    "bash -c 'echo hi' _ out.txt"), False)

    def test_a_script_that_only_reads_the_plugin_passes(self):
        self.check(("bash -c 'cat \"$@\"' _ " + SCRIPT,
                    "bash -c 'wc -l \"$1\"' _ " + SCRIPT,
                    "bash -c 'cp \"$1\" \"$2\"' _ " + SCRIPT + " out.txt",  # a copy only reads its sources
                    "bash -c 'tee x' _ " + SCRIPT,  # no positional
                    "bash -c 'echo hi \"$@\"' _ " + SCRIPT,  # no writer
                    "bash -c 'echo x | tee \"$@\"' " + SCRIPT),  # the plugin is $0, "$@" is empty
                   False)

    def test_an_interpreter_that_names_a_plugin_variable_in_its_code_and_writes_is_refused(self):
        self.check(("python3 -c \"open('${{CLAUDE_SKILL_DIR}}/../../scripts/x','w')\"",
                    "python3 -c \"open('${{CLAUDE_PLUGIN_ROOT}}/scripts/x','w')\"",
                    "python3 -c \"open('$CLAUDE_SKILL_DIR/../../scripts/x','w')\"",
                    "python3 -c \"import shutil; shutil.copy('a', '${{CLAUDE_PLUGIN_ROOT}}/scripts/x')\"",
                    "node -e \"require('fs').writeFileSync('${{CLAUDE_SKILL_DIR}}/../../scripts/x','x')\"",
                    "perl -e 'open(F, \">${{CLAUDE_PLUGIN_ROOT}}/scripts/x\")'",
                    "python3 - <<EOF\nopen('${{CLAUDE_PLUGIN_ROOT}}/scripts/x','w')\nEOF"), True, setting=(True,))

    def test_an_unset_variable_is_not_the_plugin_and_a_read_passes(self):
        self.check(("python3 -c \"open('${{CLAUDE_SKILL_DIR}}/../../scripts/x','w')\"",), False, setting=(False,))
        self.check(("python3 -c \"print(open('${{CLAUDE_SKILL_DIR}}/notes.txt').read())\"",
                    "python3 -c \"print(open('${{CLAUDE_PLUGIN_ROOT}}/scripts/x').read())\"",
                    "python3 -c \"open('out.txt','w').write(open('${{CLAUDE_SKILL_DIR}}/../../hooks/x').read())\"",
                    "python3 -c \"open('out.txt','w')\"", "python3 -c \"print(1)\""), False, setting=(False,))

    def test_an_interpreter_whose_argument_is_a_plugin_file_stays_refused_as_before(self):
        self.check(("python3 -c \"import sys; open(sys.argv[1],'w')\" " + SCRIPT,
                    "node -e \"require('fs').writeFileSync(process.argv[1],'x')\" " + SCRIPT,
                    "perl -e 'open(F, \">\", $ARGV[0])' " + SCRIPT), True)

    def test_the_positional_fix_does_not_touch_the_earlier_allowed_forms(self):
        self.check(self.forms(), False)

    def test_an_argument_is_judged_as_the_word_it_becomes_so_a_copy_source_only_reads(self):
        self.check(("bash -c 'cp \"$1\" /tmp/x' _ " + SCRIPT,
                    "bash -c 'cp \"$2\" \"$1\"' _ /tmp/x " + SCRIPT,
                    "bash -c 'install -m 644 \"$1\" /tmp/x' _ " + SCRIPT,
                    "bash -c 'python3 \"$1\" status' _ " + SCRIPT,  # a plugin script run, as GATE-FP-2 allows
                    "bash -c 'cp \"$@\"' _ " + SCRIPT + " /tmp/x"), False)

    def test_an_argument_that_becomes_a_destination_or_a_redirect_target_is_refused(self):
        self.check(("bash -c 'cp \"$1\" \"$2\"' _ /tmp/x " + SCRIPT,
                    "bash -c 'cp \"$2\" \"$1\"' _ " + SCRIPT + " /tmp/x",
                    "bash -c 'install -m 644 \"$1\" \"$2\"' _ /tmp/x " + SCRIPT,
                    "bash -c 'echo x >| \"$1\"' _ " + SCRIPT,
                    "bash -c 'echo x >> \"$1\"' _ " + SCRIPT,
                    "bash -c 'tee \"$1/x\"' _ {scripts}",
                    "bash -c 'cp /tmp/x \"$1\"' _ " + SCRIPT), True)

    def test_a_script_the_arguments_cannot_be_put_into_keeps_the_reading_of_every_argument_by_every_writer(self):
        self.check(("bash -c 'for f in \"$@\"; do cp /tmp/x \"$f\"; done' _ " + SCRIPT,
                    "bash -c 'f=\"$1\"; echo x | tee \"$f\"' _ " + SCRIPT,
                    "bash -c 'shift; echo x | tee \"$@\"' _ a " + SCRIPT,
                    "bash -c 'echo x | tee \"${{@:2}}\"' _ a " + SCRIPT,
                    "bash -c 'echo x | tee \"${{1:-y}}\"' _ " + SCRIPT), True)
        self.check(("bash -c 'for f in \"$@\"; do wc -l \"$f\"; done' _ " + SCRIPT,
                    "bash -c 'shift; cat \"$@\"' _ a " + SCRIPT), False)
