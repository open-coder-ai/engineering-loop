"""P5c: the gate refuses a session's copy, move or unpacking of a git repository into `<specs>/.run/verify`, and the
removal of a recorded verify checkout, for every kind of session; `verify-checkouts.json` is a protected record.

A write of `.gitattributes` inside a checkout stays allowed: the config check before the driver's git there makes it
harmless. Each refusal asserted here is allowed on the P5b merge (789972a).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from helpers import SCRIPTS, run_script, write
from test_gate_layout2 import Layout2Base

sys.path.insert(0, SCRIPTS)

NEEDLE = "verify checkout"


class VerifyCheckouts(Layout2Base):
    """A recorded verify checkout under the specs repo's .run/verify, a repository outside, and the three session kinds."""

    def setUp(self):
        """Prepare a checkout the way the driver does, and make a repository and a plain folder outside."""
        super().setUp()
        code, out, err = run_script("verify_checkout.py", "prepare", "--repo", self.repo, env=self.env)
        self.assertEqual(code, 0, out + err)
        self.co = next(line[len("checkout: "):] for line in out.splitlines() if line.startswith("checkout: "))
        self.verify = os.path.join(os.path.realpath(self.specs), ".run", "verify")
        self.assertEqual(os.path.dirname(os.path.realpath(self.co)), self.verify)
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
        shutil.make_archive(os.path.join(self.out, "a"), "zip", root_dir=self.out, base_dir="e")  # no zip program on Windows

    def sessions(self):
        """Return (label, cwd, session) for a shell with no session, the main clone and a feature session."""
        return (("no session", self.repo, None), ("main clone", self.repo, self.repo), ("feature", self.mine, self.mine))

    def refused_everywhere(self, command):
        """Assert that every session kind is refused the command with a finding about a verify checkout."""
        for label, cwd, session in self.sessions():
            found = self.refusals(command, cwd, session)
            self.assertTrue(any(NEEDLE in item for item in found), f"{label}: {command!r} -> {found}")

    def allowed_everywhere(self, command):
        """Assert that no session kind is refused the command for a verify checkout."""
        for label, cwd, session in self.sessions():
            found = [item for item in self.refusals(command, cwd, session) if NEEDLE in item]
            self.assertEqual(found, [], f"{label}: {command!r}")

    def test_a_repository_copied_moved_synced_or_unpacked_into_the_verify_folder_is_refused(self):
        e, co, verify, out = self.e, self.co, self.verify, self.out
        for command in (f"cp -a {e} {co}", f"cp -r {e} {verify}/x", f"cp -R {e} {co}/sub", f"mv {e} {co}",
                        f"mv {e} {verify}/", f"rsync -a {e}/ {co}/", f"rsync -a {e} {verify}/", f"cp -a {e}/.git {verify}/y",
                        f"install -d {e} {verify}/z", f"cp -a -t {verify} {e}", f"cp -a {e} {verify}/{{x,y}}",
                        f"cd {verify} && cp -a {e} .", f"cd {verify} && mv {e} engineering-loop-verify-abcd1234",
                        f"cp -a {out}/e* {verify}/", f"cp -a $SOMEWHERE {verify}/x",
                        f"tar -xf {out}/a.tar -C {verify}", f"tar xf {out}/a.tar --directory={verify}",
                        f"cd {verify} && tar -xf {out}/a.tar", f"cd {co} && tar xzf {out}/a.tar",
                        f"bsdtar -xf {out}/a.tar -C {co}", f"unzip {out}/a.zip -d {verify}",
                        f"cd {verify} && unzip {out}/a.zip", f"7z x {out}/a.zip -o{verify}",
                        f"cd {verify} && cpio -idv < {out}/a.cpio"):
            with self.subTest(command=command):
                self.refused_everywhere(command)

    def test_a_recorded_checkout_is_not_removed_or_moved_by_any_session(self):
        co, verify = self.co, self.verify
        for command in (f"rm -rf {co}", f"rm -r {co}/", f"rm -rf {co} {self.out}/x", f"rmdir {co}", f"mv {co} {self.out}/x",
                        f"mv {co} {co}.old", f"cd {verify} && rm -rf {os.path.basename(co)}",
                        f"cd {verify} && rm -rf engineering-loop-verify-*", f"rm -rf {verify}/*", f"rm -rf {verify}",
                        f"rm -rf {os.path.dirname(verify)}", f"rm -rf {self.specs}",
                        f"find {verify} -maxdepth 1 -name 'engineering-loop-verify-*' -exec rm -rf {{}} +",
                        f"find {co} -maxdepth 0 -delete", f"rm -rf $HOME/x {co}", f"rm -rf \"$X\"/.run/verify"):
            with self.subTest(command=command):
                self.refused_everywhere(command)

    def test_the_work_a_session_does_inside_a_checkout_stays_allowed(self):
        co, verify, out = self.co, self.verify, self.out
        for command in (f"echo '* filter=x' > {co}/.gitattributes", f"printf x > {co}/.gitattributes",
                        f"cp {out}/note.txt {co}/note.txt", f"cp -a {self.plain} {co}/plain", f"rm -rf {co}/build",
                        f"rm {co}/README.md", f"mv {co}/README.md {co}/README.old", f"mkdir -p {co}/build",
                        f"cp -a {self.plain} {verify}/notes", f"mv {self.plain} {verify}/notes2",
                        f"ls {verify}", f"cat {co}/README.md", f"cp -a {co} {out}/copy", f"cp -a {co}/README.md {out}",
                        f"tar -xf {out}/a.tar -C {out}", f"tar -cf {out}/b.tar -C {verify} .",
                        f"tar -tf {out}/a.tar", f"unzip -l {out}/a.zip", f"rm -rf {out}/e", f"rm -rf {out}/plain"):
            with self.subTest(command=command):
                self.allowed_everywhere(command)

    def test_a_write_of_gitattributes_inside_a_checkout_by_the_file_tools_is_not_refused_for_a_checkout(self):
        for label, _, session in self.sessions():
            reason = self.file_tool("Write", os.path.join(self.co, ".gitattributes"), session)
            self.assertNotIn(NEEDLE, reason, label)
            self.assertNotIn("a .git in a specs repo", reason, label)

    def test_the_proved_swap_as_one_command_is_stopped_at_the_removal_of_the_checkout(self):
        """The copy `e2` does not exist when the line is judged, so the `mv` back cannot be read as a repository: the
        refusal that stops the swap is the removal of the recorded checkout."""
        command = (f"cp -a {self.co} {self.out}/e2 && printf '[filter \"x\"]\\n clean=x' >> {self.out}/e2/.git/config "
                   f"&& rm -rf {self.co} && mv {self.out}/e2 {self.co}")
        for label, cwd, session in self.sessions():
            found = [item for item in self.refusals(command, cwd, session) if NEEDLE in item and "rm would" in item]
            self.assertEqual(len(found), 1, f"{label}: {found}")


class CheckoutRecord(Layout2Base):
    """verify-checkouts.json in the loop home lists the verify checkouts the driver made: no session writes it."""

    def test_a_write_to_the_record_is_refused_to_every_kind_of_session(self):
        record = os.path.join(self.home, "verify-checkouts.json")
        write(self.home, "verify-checkouts.json", json.dumps({"checkouts": {}}))
        for command in (f"echo '{{}}' > {record}", f"tee {record}", f"cp other.json {record}", f"rm {record}",
                        f"sed -i s/a/b/ {record}", f"python3 -c \"open('{record}', 'w').write('{{}}')\"",
                        f"mv other.json {record}"):
            for label, cwd, session in (("no session", self.repo, None), ("main", self.repo, self.repo),
                                        ("feature", self.mine, self.mine)):
                with self.subTest(command=command, session=label):
                    self.assertTrue(self.refused(command, "verify-checkouts.json", cwd, session),
                                    self.refusals(command, cwd, session))
        for label, session in (("no session", None), ("main", self.repo), ("feature", self.mine)):
            self.assertIn("verify-checkouts.json", self.file_tool("Write", record, session), label)
            self.assertIn("verify-checkouts.json", self.file_tool("Edit", record, session), label)

    def test_a_read_passes(self):
        record = os.path.join(self.home, "verify-checkouts.json")
        write(self.home, "verify-checkouts.json", "{}\n")
        self.assertFalse(self.refused(f"cat {record}", "verify-checkouts.json", self.repo))


if __name__ == "__main__":
    unittest.main()
