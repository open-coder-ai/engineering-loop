"""Paths with a space and another interpreter spelling on the quick path, and no path of this computer in the pull
request body (fixture: quick_walk.py)."""
import json
import os
import shlex
import shutil
import sys
import tempfile
import unittest

from helpers import SCRIPTS, run_script, stand_in, write
from quick_walk import AGENT, Walk, read
from quick_walk import body_file as body_file_of

sys.path.insert(0, SCRIPTS)
import person_step  # noqa: E402
import quick_ship  # noqa: E402


class Spaced(Walk):
    """The plugin and the specs repo sit in folders with a space, and only `py -3` starts a python."""

    python = ["py", "-3"]

    def specs_repo(self):
        folder = tempfile.TemporaryDirectory(prefix="my specs ")
        self.addCleanup(folder.cleanup)
        specs = os.path.realpath(folder.name)
        self.git("init", "-q", "-b", "main", repo=specs)
        write(specs, "README.md", "specs\n")
        self.git("add", "-A", repo=specs)
        self.git("commit", "-q", "-m", "start", repo=specs)
        return specs, os.path.join(specs, os.path.basename(self.repo))

    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory(prefix="my plugin ")
        self.addCleanup(folder.cleanup)
        plugin = os.path.join(os.path.realpath(folder.name), "engineering-loop")
        shutil.copytree(os.path.dirname(SCRIPTS), plugin, ignore=shutil.ignore_patterns("__pycache__"))
        self.scripts = os.path.join(plugin, "scripts")
        fakes = tempfile.TemporaryDirectory()
        self.addCleanup(fakes.cleanup)
        for name in ("python3", "python"):
            stand_in(fakes.name, name, "#!{python}\nimport sys\nsys.exit(1)\n")
        stand_in(fakes.name, "py", "#!{python}\nimport os, sys\nos.execv(sys.executable, [sys.executable, "
                                   "*[word for word in sys.argv[1:] if word != '-3']])\n")
        self.env["PATH"] = fakes.name + os.pathsep + self.env["PATH"]
        settings = os.path.join(self.project, "engineering-loop.md")
        write(self.project, "engineering-loop.md", read(settings).replace("`python3 -m", "`py -3 -m"))

    def table(self, spec, fail=()):
        row = f"| unit tests in {self.repo} | 1 passed, log in {os.path.expanduser('~')}/logs | |\n"
        return super().table(spec, fail).replace("| unit tests | 1 passed, 0 failed | |\n", row)

    @unittest.skipIf(os.name == "nt", "the stand-in launchers are POSIX scripts")
    def test_every_printed_command_splits_and_the_body_names_no_path_of_this_computer(self):
        spec = self.approved()
        split = shlex.split(self.approval)
        self.assertEqual(split[:4], ["py", "-3", os.path.join(self.scripts, "check_backlog.py"), "approve"])
        self.assertEqual(split[4:], [spec, "--by", "Pat"])
        self.assertEqual(person_step.step_of(split)[0], "check_backlog.py")
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": self.approval},
                   "cwd": self.repo, "session_id": "s-lead",
                   "permission_mode": "default"}
        code, out, err = run_script(os.path.join(self.scripts, "loop_gate.py"), "hook", env={**self.env, **AGENT},
                                    stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        self.assertIn('"ask"', out)
        self.build(spec)
        self.commit_reviewed()
        self.verified(spec)
        body_file = body_file_of(self.open_pr())
        self.assertEqual(body_file, os.path.join(spec, ".run", "pr-body.md"))
        body = read(body_file)
        for path in (self.repo, self.specs, self.home, os.path.expanduser("~"), tempfile.gettempdir() + "/"):
            self.assertNotIn(path, body)
        self.assertIn("in the specs folder on this machine, not published", body)
        printed = [line for line in self.typed if line.startswith("py -3 ")]
        self.assertGreater(len(printed), 8)
        for line in printed:
            self.assertTrue(os.path.isfile(shlex.split(line)[2]), line)
        log = read(spec, ".run", "run-log.jsonl")  # the RUN-LOG line with a spaced spec folder was read
        self.assertIn('"verifier-agent"', log)


class Link(unittest.TestCase):
    """The specs repo's address is named only when it is a hosted one, without what signs in to it."""

    def test_hosted_addresses_lose_their_user_and_token_and_local_ones_are_not_named(self):
        cases = {"https://user:secret@github.com/o/specs.git": "github.com/o/specs.git",
                 "git@github.com:o/specs.git": "github.com/o/specs.git",
                 "ssh://git@host.example:22/o/specs.git": "host.example/o/specs.git"}
        for address, shown in cases.items():
            found = quick_ship.HOSTED.match(address)
            self.assertEqual(f"{found.group('host')}/{found.group('rest')}", shown, address)
        for local in ("/srv/specs.git", "C:/Users/First Last/specs", "file:///home/x/specs", "../specs"):
            self.assertIsNone(quick_ship.HOSTED.match(local), local)


if __name__ == "__main__":
    unittest.main()
