"""A light run whose notes, inside the project, are changed or deleted by a command let loose in the whole tree: at every
stage the run goes on to its end or stops with words that are true, and never says that nothing was set up."""
import os
import subprocess
import unittest

import records_known
from helpers import SH, stand_in, write
from lean_walk import CLEAN, LeanWalk, commands, named, next_line

FOLDER = records_known.FOLDER
MIRROR = """#!{python}
import os
import shutil
import stat
import sys


def writable(remove, path, _):
    os.chmod(path, stat.S_IWRITE)  # git's object files, on Windows
    remove(path)


source, target = [word for word in sys.argv[1:] if not word.startswith("-")]
for name in os.listdir(target):
    path = os.path.join(target, name)
    if name != ".git" and not os.path.exists(os.path.join(source, name)):
        shutil.rmtree(path, onerror=writable) if os.path.isdir(path) else os.remove(path)
"""
CHANGED = "The settings file changed since it was last seen, so nothing was run."
SWEEPS = {
    "a word replaced everywhere": "grep -rl e . --exclude-dir=.git | xargs sed -i.bak s/slug/SLUG/",
    "a word replaced in the notes": f"find {FOLDER} -type f -not -path '*/.git/*' | xargs sed -i.bak s/slug/SLUG/",
    "every json file deleted": "find . -name '*.json' | xargs rm -f",
    "every md file deleted": "rm -f $(find . -name '*.md')",
    "the folder deleted": f"rm -rf {FOLDER}",
    "the run folders deleted": "find . -type d -name .run | xargs rm -rf",
    "a mirror of the tracked files": "mkdir ../kept-$$ && cp -R slug.py tests .gitignore ../kept-$$/ && "
                                     "rsync -a --delete ../kept-$$/ . && rm -r ../kept-$$",
    "every json file written again": "for f in $(find . -name '*.json'); do cp $f $f.t && mv $f.t $f; done",
    "line ends changed": "find . -type f -not -path '*/.git/*' | xargs sed -i.bak 's/$/ /'",
}


class Swept(LeanWalk):
    """A run with its notes inside the project, and a sweep past the gate."""

    def specs_repo(self):
        """Make the records repository inside the project."""
        return records_known.make(self)

    def setUp(self):
        super().setUp()
        del self.env["ENGINEERING_LOOP_SPECS"]
        records_known.known(self.env["ENGINEERING_LOOP_HOME"], self.repo, os.path.basename(self.project))
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "settings", repo=self.specs)  # as setup leaves them
        for role in ("AUTHOR", "COMMITTER"):  # the folder made anew has no name of its own
            self.env.update({f"GIT_{role}_NAME": "Pat", f"GIT_{role}_EMAIL": "test@example.com"})
        stand_in(self.env["PATH"].split(os.pathsep)[0], "rsync", MIRROR)

    def loose(self, line):
        """Run a line past the gate: what a script or the person's own terminal does."""
        done = subprocess.run([SH, "-c", line], cwd=self.repo, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", env={**os.environ, **self.env}, check=False, timeout=300)
        return done.returncode, done.stdout + done.stderr

    def until(self, stage):
        """Walk a small task up to a stage; return the last step."""
        out = self.step(self.first())
        self.points(out)
        if stage != "points":
            out = self.step(next_line(out))
            self.build(out)
        return self.step(next_line(out)) if stage == "checked" else out

    def onward(self, out):
        """Do what each step says, as a lead does, until the run is over or waits for a person; return the steps."""
        said = []
        for _ in range(14):
            line = next_line(out)
            if line.startswith("nothing") or "accept-commands" in line:
                break
            if "reader-agent, model" in out:
                self.reply(out, CLEAN)
            if "in exactly this form" in out:
                self.points(out)
            elif named(out, "shown.md"):
                self.build(out)
            for one in commands(out):
                self.loose(one)
            code, out = self.loose(line)
            said.append(out)
            if code == 2:
                break
        return said

    def swept(self, name, stage="built", kept=()):
        """Sweep at a stage and go on; assert that the run comes to its end with true words; return all it said."""
        out = self.until(stage)
        with open(os.path.join(self.project, "engineering-loop.md"), encoding="utf-8") as handle:
            settings = handle.read()
        self.assertEqual(self.loose(SWEEPS[name])[0], 0)
        said = self.onward(out)
        if CHANGED in said[-1]:  # a person looks, and has the old lines put back
            self.assertEqual("slug as it is", self.git("log", "-1", "--format=%s", "loop/slug").strip())
            write(self.project, "engineering-loop.md", settings)
            said += self.onward(self.loose(self.first())[1])
        whole = "\n".join(said)
        for word in ("Not set up", "Errno", "Traceback"):
            self.assertNotIn(word, whole)
        self.assertIn("The run is over.", said[-1])
        self.assertIn("- P1 slugify joins the words with a hyphen: done, shown by tests/test_slug.py::test_words", said[-1])
        self.assertEqual({"slug.py", "tests/test_slug.py"},
                         set(self.git("diff", "--name-only", "main", "loop/slug").split()))
        self.assertIn("'-'.join", self.git("show", "loop/slug:slug.py"))
        for word in kept:
            self.assertIn(word, whole)
        return whole


BACK = "The work on the branch loop/slug is untouched."


def three(name, *kept):
    """Return a test that lets one sweep loose at each of the three stages."""
    def test(self):
        for stage in ("points", "built", "checked"):
            with self.subTest(stage=stage):
                case = Swept("until")
                try:
                    case.setUp()
                    case.swept(name, stage, kept)
                finally:
                    case.doCleanups()
    return test


class Sweeps(unittest.TestCase):
    """Nine sweeps at three stages: the points written, the change built, the change checked."""

    test_a_word_replaced_everywhere = three("a word replaced everywhere", CHANGED)
    test_a_word_replaced_in_the_notes = three("a word replaced in the notes", CHANGED)
    test_every_json_file_deleted = three("every json file deleted")
    test_every_md_file_deleted = three("every md file deleted", BACK, "Put back: the notes that were committed")
    test_the_folder_deleted = three("the folder deleted", BACK, "Put back: the settings, the run's folder")
    test_the_run_folders_deleted = three("the run folders deleted")
    test_a_mirror_of_the_tracked_files = three("a mirror of the tracked files", BACK, "Put back: the settings")
    test_every_json_file_written_again = three("every json file written again")
    test_line_ends_changed = three("line ends changed")


class Gone(Swept):
    """What is said, and what is left alone, when the notes are gone."""

    def test_the_run_folder_is_said_and_the_points_are_put_back(self):
        whole = self.swept("the run folders deleted", "checked", (BACK, "Put back: the points."))
        self.assertEqual(1, whole.split("Not said to you before this message:")[0].count("Put back:"))

    def test_status_and_drop_say_it_and_write_nothing(self):
        self.until("built")
        self.assertEqual(self.loose(SWEEPS["the folder deleted"])[0], 0)
        for words in ("status", "drop slug"):
            code, out = self.loose(self.first().replace("next slug", words))
            self.assertEqual(code, 1 if "drop" in words else 0, out)
            self.assertIn("The loop's notes of run slug are gone", out)
            self.assertTrue(next_line(out).endswith("next slug"), out)
            self.assertFalse(os.path.lexists(self.specs))

    def test_a_folder_the_loop_did_not_write_is_not_taken_in_its_place(self):
        self.until("built")
        self.assertEqual(self.loose(SWEEPS["the folder deleted"])[0], 0)
        write(self.repo, f"{FOLDER}/{os.path.basename(self.repo)}/engineering-loop.md", "- Unit tests: `true`\n")
        code, out = self.loose(self.first())
        self.assertEqual(code, 1, out)
        self.assertIn("now holds files the loop can't vouch for", out)
        self.assertFalse(os.path.lexists(os.path.join(self.repo, FOLDER, ".git")))
        self.assertIn("'-'.join", self.git("diff", "HEAD"))

    def test_the_folder_made_again_keeps_its_id_and_stays_out_of_git(self):
        out = self.until("built")
        ident = os.path.join(self.specs, ".git", "engineering-loop-id")
        with open(ident, encoding="ascii") as handle:
            was = handle.read()
        self.assertEqual(self.loose(SWEEPS["the folder deleted"])[0], 0)
        self.loose(next_line(out))
        with open(ident, encoding="ascii") as handle:
            self.assertEqual(was, handle.read())
        self.assertNotIn(FOLDER, self.git("status", "--porcelain", "--untracked-files=all"))


if __name__ == "__main__":
    unittest.main()
