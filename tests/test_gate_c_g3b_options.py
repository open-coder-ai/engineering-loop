"""C-G3 rows 8, 10 and 11: the option forms of git init and clone, unzip and tar, and cp and mv are read as the
programs read them; each form of the record is refused, and the everyday correct form still passes."""
import os
import shutil
import subprocess
import tempfile

from helpers import run_script, write
from test_gate_layout2 import Layout2Base

NEEDLE = "verify checkout"
NESTED = "would create a repository"


class OptionForms(Layout2Base):
    """A specs repo with a verify checkout, and commands whose options sit where the old reader did not look."""

    def setUp(self):
        """Prepare a checkout the way the driver does, and make a repository and a plain folder outside."""
        super().setUp()
        code, out, err = run_script("verify_checkout.py", "prepare", "--repo", self.repo, env=self.env)
        self.assertEqual(code, 0, out + err)
        self.co = next(line[len("checkout: "):] for line in out.splitlines() if line.startswith("checkout: "))
        self.verify = os.path.join(os.path.realpath(self.specs), ".run", "verify")
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.out = os.path.realpath(scratch.name)
        self.e = os.path.join(self.out, "e")
        subprocess.run(["git", "init", "-q", self.e], check=True)
        write(self.e, "README.md", "x\n")
        self.plain = os.path.join(self.out, "plain")
        write(self.plain, "a.txt", "a\n")
        write(self.out, "note.txt", "n\n")
        subprocess.run(["tar", "-cf", os.path.join(self.out, "a.tar"), "-C", self.out, "e"], check=True)
        shutil.make_archive(os.path.join(self.out, "a"), "zip", root_dir=self.out, base_dir="e")

    def sessions(self):
        """Return (label, cwd, session) for a shell with no session, the main clone and a feature session."""
        return (("no session", self.repo, None), ("main clone", self.repo, self.repo), ("feature", self.mine, self.mine))

    def refused_everywhere(self, command):
        """Assert that every session kind is refused the command with a finding about a verify checkout."""
        self.refused_in_specs(command, NEEDLE)

    def allowed_everywhere(self, command):
        """Assert that no session kind is refused the command for a verify checkout."""
        self.allowed_in_specs(command, NEEDLE)

    def refused_in_specs(self, command, needle):
        """Assert that a command is refused with a finding that has needle, for every session kind."""
        for label, cwd, session in self.sessions():
            found = self.refusals(command, cwd, session)
            self.assertTrue(any(needle in item for item in found), f"{label}: {command!r} -> {found}")

    def allowed_in_specs(self, command, needle):
        """Assert that no session kind is refused the command for needle."""
        for label, cwd, session in self.sessions():
            found = [item for item in self.refusals(command, cwd, session) if needle in item]
            self.assertEqual(found, [], f"{label}: {command!r}")

    def test_row_8_git_init_and_clone_with_an_option_after_the_folder_are_refused(self):
        nested = os.path.join(self.specs, "nested")
        for command in (f"git init {nested}", f"git init {nested} -b main", f"git init {nested} --initial-branch main",
                        f"git init -b main {nested}", f"git init --initial-branch=main {nested}",
                        f"git clone {self.e} {nested} --depth 1", f"git clone {self.e} {nested} -b main",
                        f"git clone {self.e} {nested} --branch main --depth 1", f"git clone --depth 1 {self.e} {nested}",
                        f"git clone -o up {self.e} {nested}", f"git clone {self.e} {nested} --dep 1"):
            with self.subTest(command=command):
                self.refused_in_specs(command, NESTED)

    def test_row_8_the_same_commands_elsewhere_pass(self):
        outside = os.path.join(self.out, "fresh")
        for command in (f"git init {outside}", f"git init {outside} -b main", f"git init -b main {outside}",
                        f"git clone {self.e} {outside} --depth 1", f"git clone --depth 1 -b main {self.e} {outside}",
                        f"git -C {self.out} init -b main", f"cd {self.out} && git clone {self.e} --depth 1"):
            with self.subTest(command=command):
                self.allowed_in_specs(command, NESTED)

    def test_row_10_unzip_and_tar_with_a_clustered_target_are_refused(self):
        zipped, tarred = os.path.join(self.out, "a.zip"), os.path.join(self.out, "a.tar")
        for command in (f"unzip -od {self.verify} {zipped}", f"unzip -qd {self.verify} {zipped}",
                        f"unzip -d {self.verify} {zipped}", f"tar -xvC {self.verify} -f {tarred}",
                        f"tar -xC {self.verify} -f {tarred}", f"tar xvCf {self.verify} {tarred}",
                        f"tar -xf {tarred} --direc={self.verify}", f"tar -x -f {tarred} --dir {self.verify}",
                        f"tar -xf {tarred} -C {self.verify}", f"tar -xf {tarred} -C{self.verify}"):
            with self.subTest(command=command):
                self.refused_everywhere(command)

    def test_row_10_the_same_unpacks_elsewhere_pass(self):
        zipped, tarred = os.path.join(self.out, "a.zip"), os.path.join(self.out, "a.tar")
        elsewhere = os.path.join(self.out, "plain")
        for command in (f"unzip -od {elsewhere} {zipped}", f"unzip -qd {elsewhere} {zipped}",
                        f"tar -xvC {elsewhere} -f {tarred}", f"tar xvCf {elsewhere} {tarred}",
                        f"tar -xf {tarred} --directory={elsewhere}", f"unzip -l {zipped}", f"tar -tvf {tarred}"):
            with self.subTest(command=command):
                self.allowed_everywhere(command)

    def test_row_11_cp_and_mv_with_t_in_a_cluster_are_refused(self):
        for command in (f"cp -rt {self.verify} {self.e}", f"cp -at {self.verify} {self.e}",
                        f"cp -r -t {self.verify} {self.e}", f"cp -rt{self.verify} {self.e}",
                        f"cp -r --target={self.verify} {self.e}", f"cp -r --target-directory {self.verify} {self.e}",
                        f"mv -ft {self.verify} {self.e}"):
            with self.subTest(command=command):
                self.refused_everywhere(command)
        self.refused_everywhere(f"mv -ft {os.path.join(self.out, 'away')} {self.co}")

    def test_row_11_the_same_copies_elsewhere_pass(self):
        elsewhere = os.path.join(self.out, "plain")
        for command in (f"cp -rt {elsewhere} {self.e}", f"cp -at {elsewhere} {self.e}", f"mv -ft {elsewhere} {self.e}",
                        f"cp -r {self.e} {elsewhere}", f"cp -rt {self.verify} {self.plain}",
                        f"cp -rt {self.verify} {os.path.join(self.out, 'note.txt')}"):
            with self.subTest(command=command):
                self.allowed_everywhere(command)

    def test_row_21_a_config_read_with_one_word_and_a_grep_with_a_valued_letter_are_not_refused_as_writes(self):
        specs = f"git -C {self.specs} "
        for command in ("config user.name", "config get user.name", "config --get user.name", "config --list"):
            self.allowed_in_specs(specs + command, "specs repo: git config")
        for command in ("grep -eO .", "grep -e O .", "grep -nA3 foo", "grep -ne O ."):
            self.allowed_in_specs(specs + command, "runs a program")
        for command in ("config user.name x", "config --add a.b c", "config --global user.name", "config -e"):
            self.refused_in_specs(specs + command, "specs repo: git config")
        for command in ("grep -O less x", "grep -nO less x", "grep --open-files-in-pager=less x"):
            self.refused_in_specs(specs + command, "runs a program")
