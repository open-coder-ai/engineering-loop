"""GATE-FIX-4 (H-GATE-FIX-3-10.2): the plugin guard reads GNU tar's real option table.

An option that takes no value (--anchored, --wildcards, --totals, -B, -M ...) never hides the -C after it; one that
asks for a value (--pax-option, --exclude-tag-all ...) does take the next word; a -C after a -C goes on from the
last; an extract whose target the archive or a list decides (-P, -T) is refused; each has a form that still passes.
"""
import os
import sys

from test_gate_plugin_holes import OnItemBranch
from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import gate_trust_tar  # noqa: E402

NO_VALUE = ("--anchored", "--wildcards", "--no-anchored", "--ignore-case", "--no-ignore-case",
            "--wildcards-match-slash", "--totals", "--checkpoint", "--occurrence", "--backup", "--atime-preserve",
            "--one-top-level", "--exclude-vcs-ignores", "--exclude-vcs", "--exclude-caches", "--keep-old-files",
            "--overwrite", "--no-same-owner", "--numeric-owner", "--verbose", "--anch", "--wildcards-match", "--tot",
            "-B", "-M", "-s", "-R", "-Z", "-v", "-k", "-m", "-p", "-U", "-h", "-S", "-G", "-j", "-J", "-z", "-a", "-W",
            "-i")


def shell_path(*parts):
    """Return a path as an agent's Bash tool takes it unquoted: Git Bash drops a backslash, so forward slashes."""
    return os.path.join(*parts).replace(os.sep, "/")


class TarValueOptions(OnItemBranch):
    """An option that takes no value is not allowed to eat the -C after it."""

    def test_an_option_with_no_value_does_not_hide_the_folder(self):
        scripts = os.path.join(self.root, "scripts")
        for option in NO_VALUE:
            for command in (f"tar -x {option} -C {scripts} -f a.tar", f"tar -xf a.tar {option} --directory {scripts}",
                            f"tar -xf a.tar -C {scripts} {option}"):
                self.assertTrue(self.refused(command, self.outside), command)

    def test_the_same_forms_aimed_outside_pass(self):
        for option in NO_VALUE:
            for command in (f"tar -x {option} -C {self.outside} -f a.tar", f"tar -xf a.tar {option} -C {self.outside}"):
                self.assertFalse(self.refused(command, os.path.join(self.root, "scripts")), command)

    def test_an_option_that_asks_for_a_value_takes_the_next_word(self):
        scripts = os.path.join(self.root, "scripts")
        for option in ("--pax", "--pax-option", "--exclude-tag-all", "--exclude", "--transform", "-N", "-K"):
            command = f"tar -x -f a.tar {option} -C {self.outside}"
            self.assertTrue(self.refused(command, scripts), command)
            self.assertFalse(self.refused(command, self.outside), command)
        for command in (f"tar -x -f a.tar --pax-option=x -C {self.outside}", f"tar -x --exclude=x -C {self.outside}",
                        f"tar -x -f a.tar --transform s,a,b, -C {self.outside}", f"tar -x --level 0 -C {self.outside}"):
            self.assertFalse(self.refused(command, scripts), command)

    def test_a_bundle_whose_value_holds_an_equals_sign_is_read(self):
        outside = shell_path(self.outside)
        scripts = shell_path(self.root, "scripts")
        for command in (f"tar -xfa=b.tar -C {scripts}", f"tar -xvfa=b.tar --directory={scripts}",
                        f"tar -xf a=b.tar -C {scripts}", f"tar -xfa=b.tar -C{scripts}"):
            self.assertTrue(self.refused(command, self.outside), command)
        for command in (f"tar -xfa=b.tar -C {outside}", f"tar -xf a=b.tar -C {outside}"):
            self.assertFalse(self.refused(command, shell_path(self.root, "scripts")), command)


class TarChainedFolders(OnItemBranch):
    """A relative -C goes on from the -C before it, and --one-top-level=DIR from the last."""

    def test_a_relative_folder_after_another_is_read_from_the_first(self):
        scripts = os.path.join(self.root, "scripts")
        deep = os.path.join(self.outside, "sub")
        os.makedirs(deep, exist_ok=True)
        onward = os.path.relpath(scripts, self.outside)
        self.assertTrue(self.refused(f"tar -x -f a.tar -C {self.outside} -C {onward}", deep))
        self.assertTrue(self.refused(f"tar -x -f a.tar -C {self.outside} --directory {onward}", deep))
        self.assertTrue(self.refused(f"tar -x -f a.tar -C {self.outside} -C {onward}", self.outside))

    def test_a_chain_that_stays_outside_passes(self):
        scripts = os.path.join(self.root, "scripts")
        deep = os.path.join(self.outside, "sub")
        os.makedirs(deep, exist_ok=True)
        onward = os.path.relpath(scripts, deep)  # right from the cwd deep, wrong once it follows -C outside
        self.assertFalse(self.refused(f"tar -x -f a.tar -C {self.outside} -C {onward}", deep))
        self.assertFalse(self.refused(f"tar -x -f a.tar -C {self.outside} -C sub", scripts))
        self.assertFalse(self.refused(f"tar -x -f a.tar -C {self.outside} -C {deep}", scripts))

    def test_a_top_level_folder_is_judged_from_the_last_folder(self):
        scripts = os.path.join(self.root, "scripts")
        onward = os.path.relpath(scripts, self.outside)
        for command, cwd in ((f"tar -x -f a.tar -C {self.outside} --one-top-level={onward}", self.outside),
                             (f"tar -x -f a.tar --one-top-level={os.path.relpath(scripts, self.root)}", self.root),
                             (f"tar -x -f a.tar --one-top-level=scripts -C {self.root}", self.outside)):
            self.assertTrue(self.refused(command, cwd), command)
        for command in (f"tar -x -f a.tar -C {self.outside} --one-top-level=out",
                        "tar -x -f a.tar --one-top-level=out"):
            self.assertFalse(self.refused(command, self.outside), command)


class TarNamesTheArchiveDecides(OnItemBranch):
    """-P and a -T list say where an extract lands, so the gate cannot see it."""

    def test_an_extract_with_absolute_names_or_a_list_is_refused(self):
        for command in (f"tar -xPf a.tar -C {self.outside}", f"tar -x -f a.tar --absolute-names -C {self.outside}",
                        f"tar -x -f a.tar --abs -C {self.outside}", f"tar xPf a.tar -C {self.outside}",
                        f"tar -xf a.tar -T list.txt -C {self.outside}", f"tar -xf a.tar --files-from list.txt",
                        f"tar -xf a.tar --files-from=list.txt --verbatim-files-from --no-verbatim-files-from",
                        f"tar -xf a.tar -Tlist.txt"):
            self.assertTrue(self.refused(command, self.outside), command)

    def test_reading_writing_an_archive_and_a_verbatim_list_pass(self):
        for command in (f"tar -tPf a.tar -C {self.outside}", f"tar -cPf {self.outside}/o.tar -C {self.outside} x",
                        f"tar -tf a.tar -T list.txt", f"tar -cf {self.outside}/o.tar -T list.txt",
                        f"tar -xf a.tar --verbatim-files-from -T list.txt -C {self.outside}",
                        f"tar -xf a.tar --no-verbatim-files-from --verbatim-files-from -T list.txt -C {self.outside}",
                        f"tar -xOPf a.tar", f"tar -xf a.tar -C {self.outside}"):
            self.assertFalse(self.refused(command, self.outside), command)

    def test_an_option_that_is_not_in_the_table_is_refused_when_it_may_extract(self):
        scripts = os.path.join(self.root, "scripts")
        for command in (f"tar -x --no-such-option -C {scripts} -f a.tar", f"tar -x -f a.tar --ig -C {scripts}",
                        f"tar -x --no-such-option -f a.tar -C {self.outside}", f"tar -xq -f a.tar -C {self.outside}"):
            self.assertTrue(self.refused(command, self.outside), command)
        self.assertFalse(self.refused(f"tar -c --no-such-option -f {self.outside}/o.tar x", self.outside))


class TarSideFiles(OnItemBranch):
    """tar writes a snapshot (-g), a listing (--index-file) and a volume number (--volno-file) where it is told."""

    def test_a_file_tar_writes_in_the_plugin_is_refused_whatever_the_mode(self):
        scripts = os.path.join(self.root, "scripts")
        out = f"tar -cf {self.outside}/o.tar"
        for command in (f"{out} -g {scripts}/snap x", f"{out} -g{scripts}/s x", f"{out} --index-file={scripts}/i x",
                        f"tar -tf a.tar --index-file {scripts}/i", f"{out} -M --volno-file={scripts}/v x",
                        f"{out} --listed-incremental {scripts}/snap x", f"{out} --index={scripts}/i x"):
            self.assertTrue(self.refused(command, self.outside), command)

    def test_the_same_files_elsewhere_pass(self):
        scripts = os.path.join(self.root, "scripts")
        for command in (f"tar -cf {self.outside}/o.tar -g {self.outside}/snap x", f"tar -tf a.tar -v",
                        f"tar -cf {self.outside}/o.tar --index-file={self.outside}/i x",
                        f"tar -cf {self.outside}/o.tar --volno-file {self.outside}/v -M x"):
            self.assertFalse(self.refused(command, scripts), command)


class TarRunsAProgram(OnItemBranch):
    """An option that makes tar run a program can write anywhere, so it is refused in every mode."""

    def test_each_option_that_runs_a_program_is_refused(self):
        for option in ("--to-command=prog", "--to-command prog", "-I zstd", "-Izstd", "--use-compress-program=zstd",
                       "--use=zstd", "-F s.sh", "--info-script=s.sh", "--new-volume-script=s.sh", "--rsh-command=ssh",
                       "--rmt-command=rmt", "--checkpoint=1 --checkpoint-action=exec=sh",
                       "--checkpoint-action exec=sh"):
            for command in (f"tar -xf a.tar {option} -C {self.outside}", f"tar -tf a.tar {option}",
                            f"tar -cf {self.outside}/o.tar {option} x"):
                self.assertTrue(self.refused(command, self.outside), command)

    def test_plain_compression_and_a_harmless_checkpoint_action_pass(self):
        for command in (f"tar -xzf a.tgz -C {self.outside}", f"tar -xJf a.txz -C {self.outside}",
                        f"tar -xjf a.tbz -C {self.outside}", f"tar -czf {self.outside}/o.tgz x",
                        f"tar -xf a.tar --zstd -C {self.outside}",
                        f"tar -cf {self.outside}/o.tar --checkpoint=1 --checkpoint-action=echo=x x"):
            self.assertFalse(self.refused(command, self.outside), command)


class TarTable(OnItemBranch):
    """The table read by tar_places: a long option by exact name or unique prefix, a value only where tar takes one."""

    def places(self, *words):
        """Return tar_places for the words."""
        return gate_trust_tar.tar_places(list(words))

    def test_no_name_is_in_two_lists(self):
        value, optional, plain = (set(getattr(gate_trust_tar, name)) for name in
                                  ("WITH_VALUE", "OPTIONAL_VALUE", "WITHOUT_VALUE"))
        self.assertFalse(value & optional or value & plain or optional & plain)
        self.assertFalse({"anchored", "wildcards", "totals", "ignore-case", "no-anchored"} & value)

    def test_each_list_gives_the_next_word_only_to_an_option_that_asks_for_it(self):
        kept = {"directory", "file", "listed-incremental", "index-file", "volno-file"}  # their word is a place
        for name in set(gate_trust_tar.WITH_VALUE) - kept:
            places = self.places("-x", f"--{name}", "-C", "d")
            self.assertEqual([place for place in places if place != gate_trust_tar.UNKNOWN],
                             [gate_trust_tar.HERE], name)
        for name in gate_trust_tar.OPTIONAL_VALUE + gate_trust_tar.WITHOUT_VALUE:
            if name not in ("to-stdout", "absolute-names"):
                self.assertEqual(self.places("-x", f"--{name}", "-C", "d"), ["d"], name)

    def test_the_short_options_that_take_a_value_and_the_ones_that_do_not(self):
        for letter in gate_trust_tar.SHORT_WITH_VALUE.replace("C", "").replace("f", "").replace("g", ""):
            places = [place for place in self.places("-x", f"-{letter}", "-C", "d") if place != gate_trust_tar.UNKNOWN]
            self.assertEqual(places, [gate_trust_tar.HERE], letter)
        for letter in gate_trust_tar.SHORT_FLAGS.replace("x", "").replace("O", "").replace("P", ""):
            if letter not in "ctdruA":
                self.assertEqual(self.places("-x", f"-{letter}", "-C", "d"), ["d"], letter)
        self.assertEqual(self.places("-xC", "d", "-f", "a.tar"), ["d"])
        self.assertEqual(self.places("xCf", "d", "a.tar"), ["d"])
        self.assertEqual(self.places("-xvCd", "-f", "a.tar"), ["d"])
        self.assertEqual(self.places("-x", "--direc=d", "--", "-C", "e"), ["d"])
