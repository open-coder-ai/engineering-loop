"""GATE-FIX-4, security review of b3667f0: a shell word after a command's own words, a -T list read before a later
--verbatim-files-from, TAR_OPTIONS, --remove-files, and cpio, pax and 7z; each refused case with a correct form."""
import os
import subprocess
from unittest import mock

from test_gate_plugin_holes import OnItemBranch
from gate_launchers import named_paths


def shell_path(*parts):
    """Return a path as an agent's Bash tool takes it unquoted: Git Bash drops a backslash, so forward slashes."""
    return os.path.join(*parts).replace(os.sep, "/")


class ShellWordAfterTheWords(OnItemBranch):
    """A shell word or git word later in a command does not turn off the judging of the command's own words."""

    def test_a_trailing_shell_or_git_word_does_not_hide_a_write_into_the_plugin(self):
        scripts = os.path.join(self.root, "scripts")
        script = os.path.join(scripts, "loop_gate.py")
        for tail in ("bash", "sh", "git", "zsh", "busybox sh"):
            for command in (f"chmod 000 {script} {tail}", f"tar -cf {script} x {tail}",
                            f"tar -xf a.tar --exclude {tail} -C {scripts}", f"mv {script} {tail}",
                            f"truncate -s 0 {script} {tail}", f"sed -i s/a/b/ {script} {tail}"):
                self.assertTrue(self.refused(command, self.outside), command)

    def test_the_same_commands_elsewhere_and_harmless_ones_pass(self):
        scripts = os.path.join(self.root, "scripts")
        script = os.path.join(scripts, "loop_gate.py")
        for command in ("echo hi bash", "grep -r bash docs", f"chmod 600 {self.outside}/x bash",
                        f"cp /etc/hostname {script} bash",
                        f"tar -cf {self.outside}/o.tar x sh", f"tar -xf a.tar --exclude sh -C {self.outside}",
                        f"sudo cat {script}", f"cat {script} | bash", f"git -C {self.outside} status"):
            self.assertFalse(self.refused(command, self.outside), command)


class VerbatimPerList(OnItemBranch):
    """--verbatim-files-from turns off -C lines only for a -T after it."""

    def test_a_list_read_before_the_verbatim_option_is_refused(self):
        for command in (f"tar -xf a.tar -T l --verbatim-files-from -C {self.outside}",
                        f"tar -xf a.tar --files-from=l --verbatim-files-from",
                        f"tar -xf a.tar --verbatim-files-from --no-verbatim-files-from -T l",
                        f"tar -xf a.tar -T l -T m --verbatim-files-from"):
            self.assertTrue(self.refused(command, self.outside), command)

    def test_a_list_read_after_it_passes(self):
        for command in (f"tar -xf a.tar --verbatim-files-from -T l -C {self.outside}",
                        f"tar -xf a.tar --verbatim-files-from -T l -T m -C {self.outside}",
                        f"tar -xf a.tar --no-verbatim-files-from --verbatim-files-from --files-from l"):
            self.assertFalse(self.refused(command, self.outside), command)


class TarOptionsVariable(OnItemBranch):
    """TAR_OPTIONS is read first by tar, so its -C counts."""

    def test_options_in_the_variable_are_read(self):
        outside = shell_path(self.outside)
        scripts = shell_path(self.root, "scripts")
        for command in (f"TAR_OPTIONS='-C {scripts}' tar -xf a.tar", f"env TAR_OPTIONS=-C{scripts} tar -xf a.tar",
                        f"export TAR_OPTIONS=\"-C {scripts}\"; tar -xf a.tar", 'TAR_OPTIONS="$X" tar -xf a.tar',
                        f"TAR_OPTIONS='--remove-files' tar -cf {outside}/o.tar -C {scripts} ."):
            self.assertTrue(self.refused(command, self.outside), command)
        with mock.patch.dict(os.environ, {"TAR_OPTIONS": f"-C {scripts}"}):
            self.assertTrue(self.refused("tar -xf a.tar", self.outside))

    def test_harmless_options_in_the_variable_pass(self):
        for command in (f"TAR_OPTIONS=--totals tar -xf a.tar -C {self.outside}",
                        f"TAR_OPTIONS='-C {self.outside}' tar -xf a.tar", "unset TAR_OPTIONS; tar -tf a.tar"):
            self.assertFalse(self.refused(command, self.outside), command)
        with mock.patch.dict(os.environ, {"TAR_OPTIONS": "--totals"}):
            self.assertFalse(self.refused("tar -xf a.tar", self.outside))


class RemoveFiles(OnItemBranch):
    """--remove-files deletes what the create archives."""

    def test_a_create_that_removes_what_it_archives_writes_it(self):
        scripts = os.path.join(self.root, "scripts")
        for command, cwd in ((f"tar -cf {self.outside}/o.tar --remove-files {scripts}/loop_gate.py", self.outside),
                             (f"tar -cf {self.outside}/o.tar --remove-files -C {self.root} scripts", self.outside),
                             (f"tar -cf {self.outside}/o.tar --remove x", scripts),
                             (f"tar -cf {self.outside}/o.tar --remove-files -T list", self.outside)):
            self.assertTrue(self.refused(command, cwd), command)

    def test_the_same_create_elsewhere_and_a_plain_read_pass(self):
        scripts = os.path.join(self.root, "scripts")
        for command, cwd in ((f"tar -cf {self.outside}/o.tar --remove-files x", self.outside),
                             (f"tar -cf {self.outside}/o.tar --remove-files -C {self.outside} .", scripts),
                             (f"tar -cf {self.outside}/o.tar -C {scripts} .", self.outside),
                             (f"tar -cf {self.outside}/o.tar {scripts}/loop_gate.py", self.outside)):
            self.assertFalse(self.refused(command, cwd), command)


class OtherExtractors(OnItemBranch):
    """cpio -i, pax -r and 7z x write where they are told, and pax -s says nothing about where."""

    def test_an_extract_into_the_plugin_is_refused(self):
        scripts = shell_path(self.root, "scripts")
        for command, cwd in (("cpio -i", scripts), (f"cpio -id -D {scripts}", self.outside),
                             (f"cpio -p {scripts}", self.outside), (f"cpio -i --directory={scripts}", self.outside),
                             ("pax -r -f a.pax", scripts), (f"pax -r -s ',^,{scripts}/,' -f a.pax", self.outside),
                             (f"pax -rw src {scripts}", self.outside), (f"7z x a.7z -o{scripts}", self.outside),
                             ("7z x a.7z", scripts), ("7za e a.7z", scripts), (f"7z a {scripts}/o.7z x", self.outside)):
            self.assertTrue(self.refused(command, cwd), command)

    def test_the_same_forms_elsewhere_pass(self):
        outside = shell_path(self.outside)
        scripts = shell_path(self.root, "scripts")
        for command, cwd in (("cpio -i", self.outside), ("cpio -t", scripts),
                             (f"cpio -o -O {outside}/a.cpio", scripts),
                             (f"cpio -id -D {outside}", scripts), ("pax -r -f a.pax", self.outside),
                             ("pax -w -f o.pax x", self.outside),
                             (f"7z x a.7z -o{outside}", scripts), ("7z x a.7z", self.outside),
                             ("7z l a.7z", scripts), (f"7z x -aoa a.7z -o{outside}", scripts)):
            self.assertFalse(self.refused(command, cwd), command)


class LauncherOwnWords(OnItemBranch):
    """A launcher's own options and operands are judged; the launched command's words are left to its own judging."""

    def test_a_launchers_own_paths_are_judged_with_a_shell_word_after_them(self):
        scripts = os.path.join(self.root, "scripts")
        for command in (f"busybox rm -rf {scripts} bash", f"busybox tar -xf a.tar -C {scripts} sh",
                        f"docker cp c:/x {scripts}/loop_gate.py sh",
                        f"docker run -v {scripts}:/m alpine sh -c 'rm -rf /m'",
                        f"npm install --prefix {scripts} bash", f"ssh -E {scripts}/loop_gate.py host bash",
                        f"rsync -a {self.outside}/ {scripts}/ -e ssh", f"rsync -ae ssh {self.outside}/ {scripts}/",
                        f"rsync -a {self.outside}/ {scripts}/ --rsh ssh", f"find {scripts} -delete sh"):
            self.assertTrue(self.refused(command, self.outside), command)

    def test_harmless_launcher_forms_pass(self):
        scripts = os.path.join(self.root, "scripts")
        for command in ("docker ps", "ssh host ls", "npm test", "busybox ls", "busybox sh -c 'echo hi'",
                        f"rsync -a {scripts}/ {self.outside}/", f"rsync -a {scripts}/ {self.outside}/ -e ssh",
                        f"docker run -v {self.outside}:/m alpine sh -c 'ls /m'",
                        f"npm install --prefix {self.outside} bash",
                        f"env -C {scripts} sh -c 'echo hi'", f"sudo cat {scripts}/loop_gate.py", "xargs echo hi bash"):
            self.assertFalse(self.refused(command, self.outside), command)


class FolderAndMountForms(OnItemBranch):
    """A mount, a working folder or a command a setting runs reaches the plugin as a path does."""

    def test_a_mount_a_working_folder_or_a_setting_that_reaches_the_plugin_is_refused(self):
        s = shell_path(self.root, "scripts")
        for command in (f"docker run --mount type=bind,src={s},dst=/m alpine rm /m/x",
                        f"docker run --mount=type=bind,source={s},target=/m alpine sh -c 'rm /m/x'",
                        f"podman run --mount type=bind,src={s},dst=/m alpine rm /m/x",
                        f"docker run -v{s}:/m alpine rm /m/x", f"nsenter -w{s} rm -rf x", f"nsenter --wd={s} rm x",
                        f"unshare -w{s} rm x", f"systemd-run -p WorkingDirectory={s} rm x",
                        f"systemd-run -pWorkingDirectory={s} sh -c 'rm x'",
                        f"systemd-run --property=WorkingDirectory={s} rm x",
                        f"git -c core.sshCommand='sh -c \"rm {s}/x\"' fetch", f"git -c core.pager='rm {s}/x' log",
                        f"GIT_SSH_COMMAND='rm {s}/x' git fetch", f"git -c core.editor='rm {s}/x' commit",
                        f"git -c sequence.editor='rm {s}/x' rebase -i HEAD~1", f"git -c diff.external='rm {s}/x' diff",
                        f"git -c core.fsmonitor='rm {s}/x' status"):
            self.assertTrue(self.refused(command, self.outside), command)

    def test_a_volume_source_is_named_in_every_spelling_a_drive_letter_included(self):
        for word in ("-vC:/p/scripts:/m", "-v=C:/p/scripts:/m", "-itvC:/p/scripts:/m:ro", "--volume=C:/p/scripts:/m",
                     "C:/p/scripts:/m"):
            self.assertIn("C:/p/scripts", named_paths("docker", [word]), word)
        self.assertIn("C:\\p\\scripts", named_paths("podman", ["-vC:\\p\\scripts:/m"]))
        self.assertEqual(named_paths("tar", ["-vC:/p/scripts:/m"]), [])

    def test_a_volume_attached_to_a_bundle_or_an_equals_sign_reaches_the_plugin(self):
        s = shell_path(self.root, "scripts")
        for command in (f"podman run -v={s}:/m alpine rm /m/x", f"docker run -itv{s}:/m alpine rm /m/x"):
            self.assertTrue(self.refused(command, self.outside), command)

    def test_the_same_forms_elsewhere_and_a_plain_setting_pass(self):
        s = os.path.join(self.root, "scripts")
        o = self.outside
        for command in (f"docker run --mount type=bind,src={o},dst=/m alpine rm /m/x", f"docker run -v{o}:/m alpine ls",
                        f"nsenter -w{o} rm -rf x", f"systemd-run -p WorkingDirectory={o} rm x",
                        "git -c core.sshCommand='ssh -i key' fetch", "GIT_SSH_COMMAND='ssh -i key' git fetch",
                        f"git -c core.pager='cat' log -1 {s}", f"git -c core.editor=true commit",
                        f"git -c diff.external='diff {o}/a {o}/b' diff"):
            self.assertFalse(self.refused(command, o), command)


class ReadOnlyLaunches(OnItemBranch):
    """A read-only applet and a find whose -exec command only reads are not writes."""

    def test_read_only_applets_and_exec_commands_pass(self):
        s = os.path.join(self.root, "scripts")
        for command in (f"busybox ls {s}", f"busybox cat {s}/loop_gate.py", f"busybox grep -r x {s}",
                        f"find {s} -name '*.py' -exec grep -l bash {{}} +", f"find {s} -type f -exec cat {{}} ';'",
                        f"find {s} -name '*.py' -exec grep -l x {{}} \\;",
                        "find . -name '*.pyc' -exec rm {} \\;",
                        "find build -type f -exec rm {} +", f"find {self.outside} -name x -exec rm {{}} ';'"):
            self.assertFalse(self.refused(command, self.outside), command)

    def test_a_write_by_an_applet_or_an_exec_command_is_refused(self):
        s = os.path.join(self.root, "scripts")
        for command in (f"busybox rm -rf {s}", f"busybox cp x {s}/f", f"find {s} -name '*.py' -exec rm {{}} +",
                        f"find {s} -type f -exec sed -i s/a/b/ {{}} \\;", f"find {s} -exec sh -c 'rm {{}}' ';'",
                        f"find {s} -delete", f"find {self.outside} -exec cp {{}} {s}/ ';'",
                        f"find {os.path.dirname(self.root)} -name '*.py' -exec rm {{}} +"):
            self.assertTrue(self.refused(command, self.outside), command)


class ConfigEnvAndHooksPath(OnItemBranch):
    """--config-env names a variable whose value is the setting, and core.hooksPath names scripts git runs."""

    def judged(self, command, cwd):
        """Say whether the gate refuses the command for any reason (these refusals are not the plugin's)."""
        return bool(self.refusals(command, cwd))

    def plain_repo(self):
        """Return a git repo the loop knows nothing of, in the folder outside."""
        folder = os.path.join(self.outside, "plain")
        os.makedirs(folder, exist_ok=True)
        subprocess.run(["git", "init", "-q", folder], check=True)
        return folder

    def test_a_command_given_through_config_env_is_judged(self):
        s = os.path.join(self.root, "scripts")
        plain = self.plain_repo()
        for command in (f"X='rm -rf {s}' git --config-env=core.sshCommand=X fetch",
                        f"X='rm -rf {s}' git --config-env core.pager=X log",
                        "git --config-env=core.sshCommand=X fetch", "git --config-env core.pager=Y log -1",
                        'X="$(cat y)" git --config-env=core.sshCommand=X fetch'):
            self.assertTrue(self.judged(command, plain), command)

    def test_a_harmless_setting_passes(self):
        plain = self.plain_repo()
        self.assertFalse(self.judged("git -c core.sshCommand='ssh -i key' fetch", self.outside))
        for command in ("git -c core.editor=true commit --allow-empty -m x", "git -c user.name=N log -1"):
            self.assertFalse(self.judged(command, plain), command)

    def test_a_hooks_path_outside_the_repo_is_refused_for_a_command_that_runs_hooks(self):
        plain = self.plain_repo()
        for command in (f"git -c core.hooksPath={self.outside} commit -m x", "git -c core.hooksPath=/x merge main",
                        "git --config-env=core.hooksPath=X rebase main", f"git -c core.hooksPath={self.outside} push"):
            self.assertTrue(self.judged(command, plain), command)

    def test_the_repos_own_hooks_and_a_command_that_runs_none_pass(self):
        outside = shell_path(self.outside)
        plain = self.plain_repo()
        own = shell_path(plain, ".git", "hooks")
        for command in (f"git -c core.hooksPath={own} commit --allow-empty -m x",
                        f"git -c core.hooksPath={outside} status", f"git -c core.hooksPath={outside} log -1",
                        "git commit --allow-empty -m x"):
            self.assertFalse(self.judged(command, plain), command)
