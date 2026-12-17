"""C-G3 rows 9 and 15: a record named after a NUL in $'...' is not the word bash runs, and an extglob names the loop's
folder; each is refused as the record's own delete is, and the correct form of each still passes."""
import os

from test_gate_plain_work import Round4


class RecordDeletes(Round4):
    """The records of a started project, deleted through text bash reads another way."""

    bash_paths = True

    def test_text_after_a_nul_is_dropped_so_the_word_before_it_is_what_xargs_removes(self):
        self.refused(f"printf '%s\\n' $'{self.record}\\0x' | xargs rm -f")
        self.refused(f"printf '%s\\n' $'{self.approval}\\x00more' | xargs rm -f")
        self.passes(f"printf '%s\\n' $'notes.txt\\0{self.record}' | xargs rm -f")
        self.passes(f"printf '%s\\n' $'{self.record}' | xargs ls")

    def test_an_extglob_that_names_the_loops_folder_is_refused_and_one_that_cannot_reach_it_passes(self):
        project = os.path.dirname(self.approval)
        parent = os.path.dirname(project)
        name = os.path.basename(project)
        for pattern in (f"@({name})", f"+({name})", f"!(zzz)", f"@({name}|x)"):
            self.refused(f"rm -rf {parent}/{pattern}")
        self.refused(f"rm -rf {project}/@(approval).json")
        self.passes(f"rm -rf {self.other.name}/@(notes).json")
        self.passes(f"rm -rf {self.other.name}/notes.json")
        self.passes(f"echo {parent}/@(x)")



    def test_a_negated_subshell_at_a_command_start_is_still_read_as_commands(self):
        for command in ("!(git push origin main)", "true;!(git push origin main)",
                        "echo x && !(git push origin main)", "if !(git push origin main); then :; fi",
                        "while !(git push origin main); do break; done", "echo hi\n!(git push origin main)"):
            self.refused(command)

    def test_an_extglob_in_an_argument_still_passes(self):
        for command in ("ls !(*.md)", "rm -f -- !(keep).tmp", "cp @(a|b).txt out/"):
            self.passes(command)
