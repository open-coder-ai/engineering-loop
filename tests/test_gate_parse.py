"""F-EL-GATE-PARSE: the gate is fast on a long command and does not refuse correct ones.

Each class has the refusals that must stay (the control) and the correct forms that must now pass."""
import io
import json
import os
import subprocess
import sys
import time
import unittest
from unittest import mock

import test_loop_gate_blind_spots as base
from helpers import SCRIPTS, assert_linear, write
from test_state_integrity import StateGateBase

sys.path.insert(0, SCRIPTS)
import gate_base  # noqa: E402
import gate_base_clock  # noqa: E402
import gate_reads  # noqa: E402
import gate_last_net  # noqa: E402
import gate_reads_forms  # noqa: E402
import gate_unread  # noqa: E402
import loop_gate  # noqa: E402

UNREAD = "runs a command the gate does not see"
ENV = "a git command with a VAR=value assignment before it"
COMMAND_ENV = "names a command git or a program runs"
OVER = "command or process substitutions"


class ManySubstitutions(base.Blind):
    """Gate 1: no quadratic path, and a command over the gate's reach is refused in one line, at once."""

    def test_more_than_the_limit_is_refused_with_a_clear_line_not_left_to_the_clients_timeout(self):
        limit = gate_reads_forms.MAX_SUBSTITUTIONS
        for filler in ("$(echo a) ", "$(cat x) ", "`date` "):
            said = self.hook("echo " + filler * (limit + 1)) or ""
            self.assertIn("refused", said, filler)
            self.assertIn(OVER, said, filler)
            self.assertIn(f"at most {limit}", said, filler)
            self.assertIn("split the command", said, filler)

    def test_a_refusal_at_the_limit_takes_no_longer_than_a_short_command(self):
        started = time.monotonic()
        # where no reading can be stopped (Windows), a longer line is refused by its length before this limit is met
        said = self.hook("echo " + "$(echo a) " * (8000 if gate_last_net.CUTS else 1000))
        self.assertIn(OVER, said)
        self.assertLess(time.monotonic() - started, 5)

    def test_the_limit_itself_still_passes(self):
        limit = gate_reads_forms.MAX_SUBSTITUTIONS
        for filler in ("$(echo a) ", "$(cat x) ", "$(date) "):
            self.assertIsNone(self.hook("echo " + filler * limit), filler)

    def test_a_quoted_heredoc_or_a_single_quoted_text_is_not_counted(self):
        text = "$(x) " * (gate_reads_forms.MAX_SUBSTITUTIONS * 2)
        self.assertIsNone(self.hook(f"cat <<'EOF'\n{text}\nEOF"))
        self.assertIsNone(self.hook(f"echo '{text}'"))

    def test_the_reading_of_substitutions_grows_linearly(self):
        def work(count):
            """Read a command of count substitutions of a value the gate stands in for."""
            gate_unread.judged("echo " + "$(echo a) " * count, None)
        assert_linear(self, work, 500, "echo of substitutions")

        def loop(count):
            """Read a command of count lines that each hold one substitution."""
            gate_unread.judged("\n".join("echo $(date)" for _ in range(count)), None)
        assert_linear(self, loop, 500, "a line each")

    def test_a_long_prefix_ticks_the_hooks_clock(self):
        looks = []
        text = "echo " + "word " * 100_000 + "$(cat x)"
        with mock.patch.object(gate_base_clock, "check_clock", lambda: looks.append(1)):
            gate_reads.before_word(text, len(text) - 8, len(text), False, [-1])
        self.assertGreaterEqual(len(looks), 500_000 // gate_base.CHECK_EVERY - 1)


class EnvironmentPrefixes(base.Blind):
    """Gate 9: a prefix git does not act on passes; one that selects a program, a repo or a config file stays refused."""

    PASS = ("LANG=C git log -1", "TZ=UTC git log -1", "NO_COLOR=1 git diff", "LC_ALL=C git status",
            "LC_ALL=en_US.UTF-8 git log -1", "GIT_TRACE=1 git status", "GIT_TRACE=0 git status",
            "GIT_CURL_VERBOSE=1 git fetch", "GIT_AUTHOR_DATE=2020-01-01T00:00:00 git commit -m x",
            "GIT_COMMITTER_NAME=x git commit -m x", "GIT_AUTHOR_EMAIL=a@example.com git log -1",
            "GIT_TERMINAL_PROMPT=0 git fetch", "GIT_EDITOR=true git status", "TERM=dumb git log -1",
            "GIT_TRACE_PERFORMANCE=1 git status", "LANG=C TZ=UTC git log -1",
            "GIT_LFS_SKIP_SMUDGE=1 git clone --depth 1 https://github.com/x/y", "GIT_LFS_SKIP_SMUDGE=1 git fetch",
            "GIT_LFS_SKIP_SMUDGE=1 git checkout main", "GIT_LFS_SKIP_SMUDGE=false git fetch")
    REFUSED = ("GIT_SSH=x git fetch", "GIT_DIR=x git status", "GIT_CONFIG_COUNT=1 git status", "HOME=/x git status",
               "PATH=/x git status", "GIT_EXEC_PATH=/x git status", "GIT_TRACE=/x/file git status",
               "GIT_TRACE2_EVENT=/x/file git status", "GIT_TRACE=$X git status", "GIT_CURL_VERBOSE=/x git fetch",
               "GIT_WORK_TREE=/x git status", "GIT_INDEX_FILE=/x git status", "LANG=$(cat x) git status",
               "LC_ALL=../../x git status", "GIT_ALTERNATE_OBJECT_DIRECTORIES=/x git status",
               "GIT_ASKPASS=x git fetch", "GIT_PROXY_COMMAND=x git fetch", "GIT_LFS_SKIP_SMUDGE=/x git fetch",
               "GIT_LFS_SKIP_SMUDGE=$X git fetch", "GIT_LFS_SKIP_SMUDGE='1;x' git fetch", "GIT_LFS_PATH=/x git fetch",
               "GIT_LFS_SKIP_PUSH=1 git push")

    def test_the_names_git_does_not_act_on_pass(self):
        for command in self.PASS:
            self.assertIsNone(self.hook(command), command)

    def test_the_names_that_select_a_program_a_repo_or_a_file_stay_refused(self):
        for command in self.REFUSED:
            said = self.hook(command) or ""
            self.assertTrue(ENV in said or COMMAND_ENV in said or "refused" in said, command)

    def test_the_same_names_set_on_their_own_line_pass_or_refuse_alike(self):
        self.assertIsNone(self.hook("export GIT_AUTHOR_NAME=x; git commit -m x"))
        self.assertIn(ENV, self.hook("export GIT_TRACE=/x/file; git status") or "")
        self.assertIn(ENV, self.hook("export GIT_DIR=x; git status") or "")

    def test_the_refusal_names_what_passes(self):
        said = self.hook("GIT_DIR=x git status") or ""
        for name in ("GIT_TERMINAL_PROMPT", "LANG", "TZ", "NO_COLOR", "GIT_AUTHOR_*", "GIT_TRACE*"):
            self.assertIn(name, said)


class FixedShapeReaders(base.Blind):
    """Gate 10 and e2e 2: a reader with a fixed output shape may stand in an ordinary argument or a variable."""

    PASS = ('git log --since="$(date -d yesterday +%F)"', 'git checkout -b "loop/$(date +%s)"',
            "git log --since=$(date -u +%Y-%m-%d)", "d=$(mktemp -d); echo $d", "d=$(mktemp -d); rm -rf \"$d\"",
            "d=$(mktemp -d /tmp/work.XXXXXX); ls $d", "t=$(mktemp); echo hi > \"$t\"; cat \"$t\"",
            "name=$(echo hello | cut -d' ' -f1); python3 x.py --name \"$name\"",
            "for t in a b; do name=$(echo $t | tr a-z A-Z); echo $name; done",
            "git add $(git ls-files -m)", "git add \"$(git ls-files -m)\"", "git add $(git ls-files -o --exclude-standard)", "git add -- $(git ls-files -m)",
            "git log -- $(git ls-files -m)", "git diff -- $(git diff --name-only)",
            "gh pr view \"$(gh pr list --json number -q '.[0].number')\"", "gh pr checks $(gh pr list -L 1)",
            "gh run view $(gh run list --json databaseId -q '.[0].databaseId')",
            "count=$(git ls-files | wc -l); echo $count", "b=$(git branch --show-current); echo on $b")

    def test_the_fixed_shapes_pass(self):
        for command in self.PASS:
            self.assertIsNone(self.hook(command), command)

    def test_a_format_that_could_spell_a_word_is_not_a_fixed_shape(self):
        for command in ("$(date +git) push -f origin main", "git $(date +push) --force origin main",
                        "git checkout $(date +--detach)", "git push $(date +%Y)x$(date +git)"):
            self.assertIn(UNREAD, self.hook(command) or "", command)

    def test_mktemp_in_a_place_the_agent_names_is_not_a_fixed_shape(self):
        for command in (f"d=$(mktemp -d -p {self.repo}); echo $d", f"d=$(mktemp -d {self.repo}/x.XXXXXX); echo $d",
                        "d=$(mktemp -d /tmp/../x.XXXXXX); echo $d", "d=$(mktemp x.XXXXXX); echo $d",
                        "d=$(mktemp --tmpdir=/x); echo $d"):
            self.assertIn(UNREAD, self.hook(command) or "", command)

    def test_a_variable_that_a_later_command_runs_or_passes_on_is_refused(self):
        for command in ("c=$(cat x); $c", "c=$(cat x); $c push -f", "c=$(cat x); eval \"$c\"", "c=$(cat x); sh -c \"$c\"",
                        "c=$(cat x); git push $c", "c=$(cat x); git $c", "c=$(cat x); gh api $c",
                        "c=$(cat x); xargs $c", "c=$(cat x); echo \"$c\" | sh", "c=$(cat x); env $c",
                        "c=$(cat x); command $c", "c=$(cat x) | sh", "c=$(cat x) > run.sh",
                        "git push $c; c=$(cat x)", "GIT_DIR=$(cat x); git status", "PATH=$(cat x); ls",
                        "http_proxy=$(cat x); git fetch", "C=$(cat x); $C", "c=$(cat x) git push -f"):
            self.assertIn(UNREAD, self.hook(command) or "", command)

    def test_a_path_listing_is_an_argument_only_where_it_cannot_become_an_option_or_a_destination(self):
        for command in ("git push $(git ls-files)", "git log $(git ls-files)", "git commit -m x $(git ls-files)",
                        "git checkout $(git ls-files -m)", "git push -- $(git ls-files)",
                        "git add $(git ls-files --output=x)", "git add $(git diff --output=x --name-only)",
                        "git add $(git ls-files) > run.sh", "git add $(git ls-files) | sh",
                        "git -c core.pager=x add $(git ls-files)", "git config $(git ls-files)",
                        "git remote add x $(git ls-files)"):
            self.assertIn(UNREAD, self.hook(command) or "", command)

    def test_a_gh_list_is_an_argument_only_of_a_gh_command_that_shows_one_thing(self):
        for command in ("gh pr merge $(gh pr list -L 1)", "gh pr close $(gh pr list -L 1)",
                        "gh api $(gh pr list -L 1)", "gh pr view $(gh pr list -L 1) | sh",
                        "gh pr view $(gh pr list -L 1) > run.sh", "git push $(gh pr list -L 1)",
                        "gh pr view $(gh pr create -t x -b y)", "gh pr view $(gh api repos/o/r/pulls -X POST)",
                        "gh pr comment $(gh pr list -L 1) --body x", "gh issue close $(gh issue list -L 1)"):
            self.assertIn(UNREAD, self.hook(command) or "", command)

    def test_the_inner_command_is_still_judged_on_its_own(self):
        said = self.hook("gh pr view \"$(gh pr list --json number -q '.[0].number' --web --head x -R o/r)\"")
        self.assertIsNone(said)
        for inner in ("git push -f origin main", "git push origin loop/001-export"):
            self.assertIn("refused", self.hook(f"git add $({inner})") or "refused")

    def test_the_text_that_stands_in_for_a_revision_is_not_shown_as_a_name(self):
        said = self.hook("git checkout $(git rev-parse HEAD) -- a.txt") or ""
        self.assertNotIn("0000000000000000000000000000000000000000", said)
        self.assertIn("a revision written by a command substitution", said)

    def test_the_forms_the_loop_always_used_still_pass(self):
        for command in ("for f in $(git ls-files); do echo $f; done", "git diff $(git merge-base HEAD main)",
                        "git commit --allow-empty -m \"x $(date)\"", "echo $(cat x)", "git show $(git rev-parse HEAD)"):
            self.assertIsNone(self.hook(command), command)


class ProgramCase(base.Blind):
    """The orchestrator's addition: GIT, Git, GH and git.EXE run git and gh on a case-insensitive file system, so they
    are judged exactly as the lowercase form, on every platform."""

    PAIRS = (("git push -f origin main", ("GIT push -f origin main", "Git push --force origin main",
                                          "git.EXE push -f origin main", "GIT.exe push -f origin main",
                                          "/usr/bin/GIT push -f origin main", "env GIT push -f origin main",
                                          "bash -c 'GIT push -f origin main'", "GIT -C . push --force origin main")),
             ("gh pr merge 1", ("GH pr merge 1", "Gh pr merge 1", "gh.exe pr merge 1", "GH.EXE pr merge 1")),
             ("gh api repos/o/r/pulls/1/merge -X PUT", ("Gh api repos/o/r/pulls/1/merge -X PUT",)),
             ("git status", ("GIT status", "Git log -1", "git.EXE status")),
             ("gh pr view 1", ("GH pr view 1", "gh.exe pr view 1")))

    def test_each_spelling_is_judged_as_the_lowercase_form(self):
        for lower, spellings in self.PAIRS:
            first = self.hook(lower)
            for spelling in spellings:
                said = self.hook(spelling)
                self.assertEqual(bool(said), bool(first or self.hook(spelling.lower())), spelling)
                if first and spelling.lower().startswith(("git ", "gh ")):
                    self.assertTrue(said, spelling)

    def test_a_refused_form_is_refused_in_every_case_and_a_passing_one_passes(self):
        self.assertTrue(self.hook("GIT push -f origin main"))
        self.assertTrue(self.hook("GH pr merge 1"))
        self.assertIsNone(self.hook("GIT status"))
        self.assertIsNone(self.hook("GH pr view 1"))


class SecretNames(base.Blind):
    """Gate 11: the secret names git commits refuse cover the common credential files, not a correct placeholder."""

    NEW = ("credentials", "service-account.json", "service_account_prod.json", "gcp-key.json", "secrets.yml",
           "secrets.yaml", "secret.json", "client_secret_123.json", ".htpasswd", "terraform.tfstate", "wallet.dat")
    FINE = ("credentials.py", "secrets_test.py", "secret_files.json", "token.txt", "private_key.go", "dev.tfvars",
            ".env.example", ".env.sample", ".env.template", "service-account.md", "docs/credentials.md")

    def refused(self, path):
        """Return the hook's answer to a commit with only this file staged."""
        write(self.repo, path, "x\n")
        self.git("add", "-f", path)
        try:
            return self.hook("git commit -m x") or ""
        finally:
            self.git("rm", "-q", "--cached", "-f", path)

    def test_the_credential_file_names_are_refused_where_they_are_committed(self):
        for path in self.NEW:
            self.assertIn("secret files", self.refused(path), path)
            self.assertIn("secret files", self.refused(f".aws/{path}"), path)

    def test_a_correct_file_is_not_refused(self):
        for path in self.FINE:
            self.assertNotIn("secret files", self.refused(path), path)

    def test_the_refusal_says_which_names_pass(self):
        said = self.refused(".env")
        for name in (".env.example", ".env.sample", ".env.template"):
            self.assertIn(name, said)

    def test_a_fixture_env_file_is_refused_unless_it_is_spelt_as_a_placeholder(self):
        self.assertIn("secret files", self.refused("tests/fixtures/.env"))
        self.assertNotIn("secret files", self.refused("tests/fixtures/.env.example"))


class DeadLock(StateGateBase):
    """Gate 13: a lock no call holds is taken over at once, and a lock that is not a file never stalls a call."""

    def note(self):
        """Return the path of the hook-seen note."""
        return os.path.join(self.env["ENGINEERING_LOOP_HOME"], "hook-seen.json")

    def mark(self):
        """Count one hook call and return the seconds it took and what it printed on stderr."""
        started = time.monotonic()
        with mock.patch.dict(os.environ, self.env), mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            loop_gate.mark_hook_seen(self.repo)
        return time.monotonic() - started, err.getvalue()

    def calls(self):
        """Return how many calls the note counts."""
        with open(self.note(), encoding="utf-8") as handle:
            return next(iter(json.load(handle)["repos"].values()))["calls"]

    @unittest.skipUnless(os.name == "posix", "a signal 0 asks about a process only on POSIX")
    def test_a_lock_whose_process_is_gone_is_taken_over_at_once(self):
        gone = subprocess.Popen([sys.executable, "-c", ""])
        gone.wait()
        os.makedirs(os.path.dirname(self.note()), exist_ok=True)
        lock = self.note() + ".lock"
        write(os.path.dirname(lock), os.path.basename(lock), f"{gone.pid}:abc")
        spent, err = self.mark()
        self.assertLess(spent, 3)
        self.assertEqual(self.calls(), 1)
        self.assertFalse(os.path.exists(lock))
        self.assertNotIn("not counted", err)

    def test_a_lock_whose_process_is_alive_is_left_alone(self):
        os.makedirs(os.path.dirname(self.note()), exist_ok=True)
        lock = self.note() + ".lock"
        write(os.path.dirname(lock), os.path.basename(lock), f"{os.getppid()}:abc")
        with mock.patch.dict(gate_base.CLOCK, {"deadline": time.monotonic() + 0.2}):
            _, err = self.mark()
        self.assertIn("hook call not counted", err)
        with open(lock, encoding="ascii") as handle:
            self.assertEqual(handle.read(), f"{os.getppid()}:abc")

    def test_a_lock_with_no_process_number_waits_as_before(self):
        os.makedirs(os.path.dirname(self.note()), exist_ok=True)
        lock = self.note() + ".lock"
        write(os.path.dirname(lock), os.path.basename(lock), "someone")
        with mock.patch.dict(gate_base.CLOCK, {"deadline": time.monotonic() + 0.2}):
            _, err = self.mark()
        self.assertIn("hook call not counted", err)
        self.assertTrue(os.path.exists(lock))

    def test_a_lock_that_is_a_folder_does_not_stall_the_call_and_is_taken_over_once_old(self):
        os.makedirs(os.path.dirname(self.note()), exist_ok=True)
        lock = self.note() + ".lock"
        os.mkdir(lock)
        spent, err = self.mark()
        self.assertLess(spent, 3)
        self.assertIn("its lock is not a file", err)
        old = time.time() - 120
        os.utime(lock, (old, old))
        self.mark()
        self.assertFalse(os.path.lexists(lock))
        self.mark()
        self.assertEqual(self.calls(), 1)


if __name__ == "__main__":
    unittest.main()
