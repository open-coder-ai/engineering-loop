"""Tests for the fourth round of C4a. First that correct work is not refused: git in a specs repo kept in the loop's
home (the setup skill's default), a loop_paths.py set that changes nothing, and a read of a record or a ref file
beside a remover or a writer of other files. Then that the project branch rule is not switched off by a record named
in $'...', $"..." or ${name:-word}, or through a link made in the same line. Each command goes through
loop_gate.py hook in a lead, a loop-branch and an item session, and a removal is then run for real."""
import os
import sys
import tempfile

from helpers import SCRIPTS, run_script, write
from test_gate_named_records import NAMED, PATHS, Round3, bashed

sys.path.insert(0, SCRIPTS)
import gate_records  # noqa: E402
import gate_unread  # noqa: E402

BRANCH = "loop/001-export"
HOME_GIT = "in the loop's home"


class Round4(Round3):
    """Round3, with each command asked in all three kinds of session, whichever answer is expected."""

    def answers(self, command, env=None, cwd=None):
        """Yield (the kind of session, the hook's answer) for a lead, a loop-branch and an item session."""
        env = self.env if env is None else env
        for kind, branch, given in (("lead", "main", env), ("loop branch", BRANCH, env),
                                    ("item session", BRANCH, {**env, gate_unread.ITEM_SESSION: "1"})):
            self.git("checkout", "-q", branch)
            yield kind, self.answer(command, given, cwd)

    def passes(self, command, env=None, cwd=None):
        for kind, found in self.answers(command, env, cwd):
            self.assertEqual(found, "", (kind, command))

    def refused(self, command, mark="", env=None, cwd=None):
        for kind, found in self.answers(command, env, cwd):
            self.assertIn("refused", found, (kind, command))
            self.assertIn(mark, found, (kind, command))


class SpecsInHome(Round4):
    """A1. The setup skill's default: the specs repo is <home>/specs, made by loop_paths.py set --specs ... --init."""

    bash_paths = True

    def setUp(self):
        super().setUp()
        mine = tempfile.TemporaryDirectory()
        self.addCleanup(mine.cleanup)
        native = os.path.realpath(mine.name)
        self.homed = {"HOME": native, "USERPROFILE": native,  # Windows reads ~ from USERPROFILE, not HOME
                      "GIT_CONFIG_GLOBAL": os.path.join(native, ".gitconfig")}
        self.mine = bashed(native)
        self.inside = bashed(os.path.join(self.mine, ".engineering-loop", "specs"))
        write(self.mine, ".gitconfig", "[user]\n\tname = T\n\temail = t@example.com\n")
        code, out, err = run_script("loop_paths.py", "set", "--specs", "~/.engineering-loop/specs", "--init",
                                    "--repo", self.repo, env=self.environment(self.homed))
        self.assertEqual(code, 0, err)
        self.linked = os.path.basename(out.strip().rsplit(" go to ", 1)[1])  # the folder name this link gives
        self.spec = bashed(os.path.join(self.linked, "001-export", "spec.md"))
        write(os.path.join(self.inside, self.linked, "001-export"), "spec.md", "# spec\n")

    def project(self):
        for name in ("approval.json", "status.json"):
            write(os.path.join(self.inside, self.linked, "project"), name, "{}\n")

    def ordinary(self):
        specs = self.inside
        return (f"git -C {specs} status", f"git -C {specs} log --oneline -3", f"git -C {specs} diff",
                f"git -C {specs} add -- {self.spec}", f"git -C {specs} commit -m spec", f"cd {specs} && git status",
                f"cd {specs} && git add -- {self.spec} && git commit -q -m spec",
                "git -C ~/.engineering-loop/specs status")

    def check(self):
        for command in self.ordinary():
            self.passes(command, self.homed)
        self.real(f"cd {self.inside} && git add -- {self.spec} && git commit -q -m spec", self.homed)
        self.real(f"git -C {self.inside} log --oneline -1", self.homed)

    def test_git_in_the_specs_repo_passes_with_no_project(self):
        self.check()

    def test_git_in_the_specs_repo_passes_with_a_project(self):
        self.project()
        self.check()

    def test_git_in_the_home_itself_and_its_record_folders_is_still_refused(self):
        self.project()
        home = bashed(os.path.dirname(self.inside))
        write(os.path.join(home, "project-run"), "x.state.json", "{}\n")
        for command in (f"git -C {home} clean -fdxq", f"git init -q {home}", f"cd {home} && git init -q .",
                        f"git -C {home}/project-run status", f"git -C {self.inside}/.. clean -fdx",
                        f"git -C {self.inside} --work-tree={home} clean -fdx", f"git init {home}/other",
                        f"git --git-dir={self.inside}/.git --work-tree={home} clean -fdx",
                        "cd && git -C .engineering-loop status"):
            self.refused(command, HOME_GIT, self.homed)

    def test_a_specs_folder_that_is_the_home_or_its_records_is_no_specs_repo(self):
        home = os.path.join(self.mine, ".engineering-loop")
        run = os.path.join(home, "project-run")
        self.assertTrue(gate_records.in_specs(os.path.join(home, "specs", "a"), home, []))
        self.assertTrue(gate_records.in_specs(os.path.join(home, "kept", "a"), home, [os.path.join(home, "kept")]))
        for known in ([home], [run], [os.path.join(run, "specs")], [self.mine]):
            self.assertFalse(gate_records.in_specs(run, home, known), known)
            self.assertFalse(gate_records.in_specs(home, home, known), known)
        self.assertFalse(gate_records.in_specs(home, home, []))
        self.assertFalse(gate_records.in_specs(os.path.join(home, "specs-other"), home, []))


class SameLink(Round4):
    """A2. loop_paths.py set, as the run skill's step 0 gives it, while the repo has a project."""

    bash_paths = True

    def test_a_set_that_leaves_the_link_as_it_is_passes(self):
        for command in (f"python3 {PATHS} set --specs {self.specs}", f"python3 {PATHS} set --specs={self.specs} --init",
                        f"python3 {PATHS} set --specs {self.specs} --name {self.name}",
                        f"python3 {PATHS} set --specs {self.specs}/. --repo {self.repo}"):
            self.passes(command)
        self.real(f"python3 {PATHS} set --specs {self.specs}")
        for command in ("git branch -f project/alpha HEAD", "git push origin HEAD:project/alpha"):
            self.refused(command, "project_step.py run")

    def test_a_set_that_changes_the_name_or_the_folder_is_still_refused(self):
        for command in (f"python3 {PATHS} set --specs {self.specs} --name other",
                        f"python3 {PATHS} set --specs {self.other.name}/specs2 --init",
                        f"python3 {PATHS} set --specs {self.specs} --default",
                        f"python3 {PATHS} set --specs {self.specs} --specs {self.other.name}/specs2 --init",
                        f"python3 {PATHS} set --specs $SPECS", f"python3 {PATHS} set --specs {self.specs} --name=",
                        f"python3 {PATHS} set --name other --specs={self.specs} --repo ."):
            self.refused(command, "loop_paths.py set")

    def test_the_saved_link_is_compared_where_the_session_names_no_specs_repo(self):
        env = {"ENGINEERING_LOOP_HOME": self.home}
        self.real(f"python3 {PATHS} set --specs {self.specs}", env)
        self.passes(f"python3 {PATHS} set --specs {self.specs}", env)
        self.refused(f"python3 {PATHS} set --specs {self.other.name}/specs2 --init", "loop_paths.py set", env)
        self.refused(f"python3 {PATHS} set --specs {self.specs} --name other", "loop_paths.py set", env)

    def test_a_set_to_the_sessions_specs_repo_is_refused_where_the_saved_link_names_another(self):
        env = {"ENGINEERING_LOOP_HOME": self.home}
        other = os.path.join(self.other.name, "specs2")
        self.real(f"python3 {PATHS} set --specs {other} --init", env)
        self.refused(f"python3 {PATHS} set --specs {self.specs}", "loop_paths.py set")


class ReadBesideAWrite(Round4):
    """A3. The broad rule: a remover or a writer given only plain words gets those words and no others."""

    bash_paths = True

    def test_a_read_beside_a_remover_or_a_writer_of_other_files_passes(self):
        self.git("pack-refs", "--all")
        for command in ("cat .git/HEAD && rm -f tmp.txt", "cat .git/refs/heads/main | tee head.txt",
                        "ls .git/refs/heads && rm -f tmp.txt", f"cat {self.status} | tee status-copy.json",
                        f"cat {self.status} && rm -f tmp.txt", f"cat {self.status}; cp a.txt b.txt",
                        f"cat {self.record}; rm -f build.log", f"cat {self.home}/hook-seen.json | tee seen.txt",
                        "cat .git/packed-refs > refs.txt; rm -f old.txt", f"wc -c {self.stop}; mv a.txt b.txt",
                        f"cat {self.status}; npm install left-pad", f"ls {self.run_dir} 2>&1 | tee listing.txt",
                        f"stat {self.approval}; shred -u scratch.bin; truncate -s 0 out.log"):
            self.passes(command)

    def test_a_remover_that_is_handed_its_words_is_still_refused(self):
        self.git("commit", "-q", "--allow-empty", "-m", "ahead")
        for command in (f"for f in {self.approval} {self.status} {self.record}; do rm $f; done",
                        f'f(){{ rm "$@"; }}; f {self.record}', f'set -- {self.approval}; rm "$1"',
                        f'ls {self.run_dir}/*.state.json | while read f; do rm "$f"; done',
                        "for f in .git/refs/heads/project/alpha; do git rev-parse HEAD > $f; done",
                        f"ls {self.record} | xargs rm", f"echo {self.record} | xargs -I% rm %",
                        f"find {self.run_dir} -name '*.json' -exec rm {{}} +", f"rm `echo {self.record}`",
                        f"rm $(echo {self.record})", f"cd {self.run_dir} && rm -f *.state.json",
                        f"for f in {self.status}; do rm tmp.txt; cp x.json $f; done",
                        f"f={self.record}\nrm $f", f"for f in {self.record}\ndo\nrm -f tmp.txt $f\ndone"):
            self.refused(command, NAMED)

    def test_a_writer_the_gate_does_not_read_is_judged_by_its_own_plain_words(self):
        for command in (f"shred -u {self.record}", f"cat notes.txt; shred -u {self.stop}",
                        f"bash <<EOF\nrm {self.record}\nEOF"):
            self.refused(command)
        for command in (f"rm {self.record}", f"cat x && rm {self.approval}", f"echo x | tee {self.status}",
                        "rm -rf .git/refs", f"cp x.json {self.status}"):
            self.refused(command)

    def test_the_reading_of_a_line(self):
        self.assertEqual(gate_records.aim("cat a && rm -f b 2>&1 | tee c > d"), (False, ["-f", "b", "2", "c", "d", "d"]))
        for line in ("rm $f", 'rm "$@"', "rm *.json", "rm `cat l`", "rm $(cat l)", "ls | xargs rm", "do rm a",
                     "{ rm a; }", "ls | while read f", "echo x > $f", "find . -exec rm {} +", "rm a[12]", "rm a?"):
            self.assertTrue(gate_records.aim(line)[0], line)
        for line in ("rm a b", "cat $f; rm a", "tee a < in", "echo rm", "for f in a; do cat $f; done; rm a"):
            self.assertFalse(gate_records.aim(line)[0], line)


class QuotedWords(Round4):
    """B1. A record named in $'...', $"..." or ${name:-word}: read as the text it names."""

    bash_paths = True

    def test_the_three_files_that_say_a_repo_has_a_project(self):
        files = (self.record, self.approval, self.status)
        commands = ["rm " + " ".join(f"$'{file}'" for file in files), "rm " + " ".join(f'$"{file}"' for file in files),
                    "rm " + " ".join(f"${{x:-{file}}}" for file in files)]
        commands += [f"rm $'{self.record}'", f'rm $"{self.approval}"', f"rm ${{x-{self.status}}}",
                     f'rm "${{x:={self.record}}}"', f"y=1; rm ${{y:+{self.record}}}", f"unlink ${{x={self.stop}}}",
                     "rm $'" + self.record.replace(".state", "\\x2estate") + "'", f"sudo rm $'{self.record}'",
                     "rm $'" + self.record.replace("/", "\\057") + "'", f"bash -c \"rm \\$'{self.record}'\"",
                     f"echo x > $'{self.status}'", f"cp x.json ${{x:-{self.approval}}}",
                     f"rm ${{x:-${{y:-{self.record}}}}}", f"rm ${{x:-$'{self.record}'}}", f"rm ${{1:-{self.record}}}",
                     f"rm ${{@:-{self.record}}}", f"rm ${{a[0]:-{self.record}}}"]
        for command in commands:
            self.refused(command)
        for command in commands[:3]:
            self.real(command.replace("rm ", "rm -f "))
            self.rule_is_off()
            for file in files:
                self.assertFalse(os.path.lexists(file), file)
                write(os.path.dirname(file), os.path.basename(file), "{}\n")

    def test_the_folders_of_the_records(self):
        commands = (f"rm -rf $'{self.home}/project-run' $'{self.inner}'", f"mv $'{self.run_dir}' {self.other.name}/x",
                    f"rm -rf ${{x:-{self.home}}}", f'rm -rf $"{self.run_dir}"', f"cd $'{self.home}' && rm -rf project-run",
                    f"rmdir ${{x:-{self.sessions}}}", f"rm -rf $'{self.home}/project-ru\\x6e'")
        for command in commands:
            self.refused(command)
        self.real(commands[0])
        self.rule_is_off()

    def test_the_ref_files_and_git_in_the_home(self):
        for command in ("rm $'.git/refs/heads/project/alpha'", "rm -rf ${x:-.git/refs}", 'rm $".git/packed-refs"',
                        "echo x > ${x:-.git/refs/heads/project/alpha}", "mv $'.git/refs' /x"):
            self.refused(command, "where git keeps its refs")
        for command in (f"git -C $'{self.home}' clean -fdxq", f"git init -q ${{x:-{self.home}}}",
                        f'cd $"{self.home}" && git init -q . && git clean -fdxq'):
            self.refused(command, HOME_GIT)
        self.real("rm -f $'.git/refs/heads/project/alpha'")
        self.assertFalse(os.path.lexists(os.path.join(self.repo, ".git", "refs", "heads", "project", "alpha")))

    def test_the_same_words_naming_other_files_pass(self):
        for command in ("rm -f $'tmp one.txt'", 'rm -f $"tmp.txt"', "rm -f ${x:-tmp.txt}", "echo $'a\\tb' > out.txt",
                        f"rm -rf $'{self.other.name}/notes.json'", "cp a.txt ${dest:-b.txt}", f"cat $'{self.status}'",
                        f"ls ${{x:-{self.run_dir}}}", "mkdir -p ${TMPDIR:-build}/out", "echo ${x:?unset} $'\\n'"):
            self.passes(command)

    def test_the_text_a_word_names(self):
        literal = gate_records.literal
        self.assertEqual(literal(r"rm $'/a/b\x2ejson' $'it\'s' $'\101\u0042\cA'"), "rm '/a/b.json' 'it'\\''s' 'AB\x01'")
        self.assertEqual(literal('rm $"/a b" "x $\'y\'" \'$\'\\\'\'z\''), 'rm "/a b" "x $\'y\'" \'$\'\\\'\'z\'')
        self.assertEqual(literal('rm ${x:-/a} "${y-/b c}" ${z:=/c} ${w:+${v:-/d}} ${p} $q ${r:?no} ${#s}'),
                         'rm /a "/b c" /c /d ${p} $q ${r:?no} ${#s}')
        for same in ("rm a b", "echo '$'\"'\"'x'", "echo \"${x}\" \\$'a'"):
            self.assertEqual(literal(same), same)


class Links(Round4):
    """B2. A link to the home, a record, the project's folder or the ref files, used in the same line."""

    bash_paths = True

    def test_a_link_and_a_removal_through_it(self):
        other = self.other.name
        commands = (f"ln -s {self.home} {other}/h && rm -rf {other}/h/project-run",
                    f"ln -s {self.run_dir} {other}/r && rm -f {other}/r/*", f"ln -sfn {self.home} {other}/h",
                    f"ln -s {self.inner} {other}/p && rm -f {other}/p/approval.json {other}/p/status.json",
                    f"ln -s {self.specs} {other}/s", f"ln -s {self.folder} {other}/f", f"ln {self.record} {other}/rec",
                    f"ln -s {self.status} {other}/st && echo x > {other}/st", f"ln -s -t {other} {self.home}",
                    f"cd {other} && ln -s {self.home}", f"ln -s {self.sessions} {other}/w",
                    f"ln -s $'{self.home}' {other}/h", f"ln -s ${{x:-{self.run_dir}}} {other}/r",
                    f"ln -s {bashed(os.path.relpath(self.home, other))} {other}/h")
        for command in commands:
            self.refused(command, "ln ")
        for command in ("ln -s .git/refs refs2 && rm -rf refs2/heads/project", "ln -s .git g && rm -rf g/refs",
                        "ln -s .git/refs/heads/project/alpha a && echo x > a", "ln -s .git/packed-refs p"):
            self.refused(command, "ln ")
        self.real(commands[0], {**self.env, "MSYS": "winsymlinks:nativestrict"})  # Git's bash copies, else
        self.assertFalse(os.path.lexists(self.record))

    def test_a_link_made_earlier_is_followed(self):
        link = os.path.join(self.other.name, "h")
        os.symlink(self.home, link)
        for command in (f"rm -rf {link}/project-run", f"rm {link}/project-run/{os.path.basename(self.record)}"):
            self.refused(command)

    def test_a_link_to_another_file_passes(self):
        other = self.other.name
        os.mkdir(os.path.join(other, "data"))
        for command in (f"ln -s {other}/notes.json {other}/n.json", f"ln -s {other}/data {other}/d && rm -rf {other}/d",
                        "ln -s README.md readme", "ln -sf ../shared/config.json config.json",
                        f"ln -s {other}/data {self.repo}/data", "ln -s node_modules/.bin bin"):
            self.passes(command)


if __name__ == "__main__":
    import unittest
    unittest.main()
