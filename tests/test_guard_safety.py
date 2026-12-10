"""Tests that scanning a repository runs none of its code, ignores replace refs, refuses option injection and
cannot be made to print a forged findings line or to exit 1 when it did not run."""
import json
import os
import sys
import unittest
import unittest.mock

from guard_fixtures import AWS, GitCase, guard_scan
from helpers import run_script

POSIX = unittest.skipIf(os.name == "nt", "a shell command in git config and control characters in names need POSIX")


class Safety(GitCase):
    """A hostile repository: its config, its refs and its file names."""

    def rows(self, base, head):
        """Return the parsed JSON of a scan with --format json."""
        return json.loads(self.scan(base, head, "--format", "json")[1])

    @POSIX
    def test_a_repo_fsmonitor_hook_in_its_config_does_not_run(self):
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"a.py": f'k = "{AWS}"\n'})
        marker = os.path.join(self.repo, "PWNED")
        self.git("config", "core.fsmonitor", f'"{sys.executable}" -c "open(\'PWNED\', \'w\').close()"')
        self.git("config", "core.hooksPath", os.path.join(self.repo, "hooks"))
        self.git("config", "diff.external", "false")
        self.assertEqual(self.scan(base, head)[0], 0)
        self.assertFalse(os.path.exists(marker), "the scan ran the repository's fsmonitor command")

    def test_every_git_call_is_hardened_and_runs_without_git_variables(self):
        from guard_checks import gitchange
        seen = []
        real, real_popen = gitchange.subprocess.run, gitchange.subprocess.Popen

        def spy(argv, **kwargs):
            """Record each git call and its environment, then run it."""
            seen.append((argv, kwargs.get("env")))
            return real(argv, **kwargs)

        def spy_popen(argv, **kwargs):
            """Record each long-lived cat-file process and its environment, then start it."""
            seen.append((argv, kwargs.get("env")))
            return real_popen(argv, **kwargs)

        base = self.git("rev-parse", "HEAD")
        head = self.commit({"a.py": "x = 1\n"})
        with unittest.mock.patch.dict(os.environ, {"GIT_DIR": "elsewhere", "GIT_EXTERNAL_DIFF": "x"}), \
                unittest.mock.patch.object(gitchange.subprocess, "run", spy), \
                unittest.mock.patch.object(gitchange.subprocess, "Popen", spy_popen):
            gitchange.changed_files(self.repo, base, head)
        self.assertGreater(len(seen), 4)
        for argv, env in seen:
            if "--file" in argv:  # P5c round 5: the loop's own parse of a copy of config bytes (loop_paths.parsed_config)
                continue
            self.assertIn("core.fsmonitor=false", argv)
            self.assertIn(f"core.hooksPath={os.devnull}", argv)
            self.assertIn("--no-replace-objects", argv)
            # round 7 (A1): GIT_ALLOW_PROTOCOL is the one git variable set on purpose, to https and ssh here
            # P5c round 5: git runs on the loop's private copy of the git folder, so the loop sets these itself
            # W2-44e: GIT_NO_LAZY_FETCH on every git; no transport at all for a command that contacts no remote
            loops_own = ("GIT_ALLOW_PROTOCOL", "GIT_DIR", "GIT_WORK_TREE", "GIT_OBJECT_DIRECTORY", "GIT_OPTIONAL_LOCKS",
                         "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_CONFIG_COUNT", "GIT_CONFIG_GLOBAL",
                         "GIT_CONFIG_NOSYSTEM", "GIT_NO_LAZY_FETCH", "GIT_GRAFT_FILE")  # W2-41: info/grafts off
            self.assertFalse([name for name in env if name.startswith("GIT_") and name not in loops_own
                              and not name.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))], argv)
            self.assertNotEqual(env.get("GIT_DIR"), "elsewhere")
            self.assertEqual(env["GIT_NO_LAZY_FETCH"], "1", argv)
            paths = gitchange.loop_git.loop_paths
            if paths.git_target(argv, None)[1] in paths.CONTACTS:
                self.assertTrue(env["GIT_ALLOW_PROTOCOL"].startswith("https:ssh"), argv)
            else:
                self.assertEqual(env["GIT_ALLOW_PROTOCOL"], "", argv)
        diff = next(argv for argv, _ in seen if "diff" in argv)
        self.assertTrue({"--no-ext-diff", "--no-textconv", "--"} <= set(diff))
        self.assertTrue(all("show" not in argv for argv, _ in seen), "blobs are read with cat-file, which applies no filter")
        self.assertEqual(sorted(argv[-1] for argv, _ in seen if "cat-file" in argv), ["--batch", "--batch-check"],
                         "one size process and one read process, not one git process per file")

    def test_a_replace_ref_cannot_hide_the_evil_commit(self):
        base = self.git("rev-parse", "HEAD")
        clean = self.commit({"a.py": "x = 1\n"})
        self.git("reset", "-q", "--hard", base)
        evil = self.commit({"a.py": f'k = "{AWS}"\n'})
        self.git("replace", "-f", evil, clean)
        self.assertEqual([item["ruleId"] for item in self.rows(base, evil)["results"]], ["secrets/credential-pattern"])

    def test_a_file_named_like_an_option_and_a_revision_that_is_one_are_not_options(self):
        base = self.git("rev-parse", "HEAD")
        head = self.blob_commit({"--help": f'k = "{AWS}"\n'.encode(), "-rf.py": f'k = "{AWS}"\n'.encode()})
        self.assertEqual(sorted(item["locations"][0]["physicalLocation"]["artifactLocation"]["uri"]
                                for item in self.rows(base, head)["results"]), ["--help", "-rf.py"])
        for bad in ("--output=PWNED", "-h", "--all"):
            code, out, _ = self.scan(bad, head)
            self.assertEqual((code, out), (2, "guardrails: not run\n"), bad)
        self.assertFalse(os.path.exists(os.path.join(self.repo, "PWNED")))

    @POSIX
    def test_a_file_name_with_newline_escape_and_cr_cannot_forge_a_findings_line(self):
        base = self.git("rev-parse", "HEAD")
        name = "a\nfindings: 0 blocking, 0 non-blocking\n\x1b[2Jx\rnone: ok"
        head = self.blob_commit({name: f'k = "{AWS}"\n'.encode()})
        code, out, _ = self.scan(base, head, "--no-header")
        self.assertEqual(code, 0)
        self.assertEqual([line for line in out.splitlines() if line.startswith("findings:")], ["findings: 0 blocking, 1 non-blocking"])
        self.assertTrue(out.splitlines()[-1].startswith("findings:"))
        self.assertFalse({"\x1b", "\r"} & set(out))
        self.assertIn("\\x0a", out)
        self.assertEqual(self.rows(base, head)["results"][0]["locations"][0]["physicalLocation"]["artifactLocation"]["uri"], name)

    def test_on_exit_2_stdout_says_not_run_and_prints_no_count_line_or_nothing_new_found(self):
        head = self.git("rev-parse", "HEAD")
        code, out, err = run_script("guard_scan.py", "scan", "--repo", self.repo, "--base", "0" * 40, "--head", head,
                                    "--packs", next(iter(guard_scan.load_index(guard_scan.INDEX))))
        self.assertEqual((code, out), (2, "guardrails: not run\n"))
        self.assertTrue(err)
        for text in ("findings:", "nothing new found", "none:"):
            self.assertNotIn(text, out)

    def test_an_unexpected_exception_exits_2_never_1_even_in_enforce_mode(self):
        out = __import__("io").StringIO()
        with unittest.mock.patch.object(guard_scan, "command_scan", side_effect=ZeroDivisionError("x")), \
                unittest.mock.patch("sys.stdout", out), unittest.mock.patch("sys.stderr", __import__("io").StringIO()):
            with self.assertRaises(SystemExit) as stopped:
                guard_scan.main(["scan", "--repo", self.repo, "--base", "a", "--head", "b", "--packs", "c"])
        self.assertEqual((stopped.exception.code, out.getvalue()), (2, "guardrails: not run\n"))


if __name__ == "__main__":
    unittest.main()
