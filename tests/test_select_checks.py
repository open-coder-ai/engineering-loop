"""Tests for select_checks.py: check packs picked from the plan and from the real diff."""
import os
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import helpers
import quick_walk as walk
from helpers import BASH, SCRIPTS, SYMLINKS, RepoCase, can_symlink, run_script, write

sys.path.insert(0, SCRIPTS)
import select_checks
import select_checks_diff
import select_checks_read
from test_quick_path import critic, folder_with

SYMLINKS_OK = can_symlink()

PLAN = """# Plan 001: Export

## Tasks
### T01: export endpoint
- Sizing: files [2: src/reports/export.py, tests/test_export.py] · module [src/reports] · public interface [yes] · data or migration [no] · config or CI [no] → [full]

### T02: plain refactor
- Sizing: files [1: src/reports/rows.py] · module [src/reports] · public interface [no] · data or migration [no] · config or CI [no] → [small]

### T03: sign-in page
- Sizing: files [3: src/auth/login.py, web/pages/login.html, package.json] · module [src/auth] · public interface [no] · data or migration [no] · config or CI [no] → [full]
"""


LAUNCHER = helpers.PEAK_MB_SOURCE + """
import os, runpy, subprocess, sys
spawned, popen_init = [], subprocess.Popen.__init__
def record(self, *args, **kwargs):
    popen_init(self, *args, **kwargs)
    spawned.append(self)  # kept, so a Windows process handle stays open to be asked for its peak
subprocess.Popen.__init__ = record
script, report = sys.argv[1], sys.argv[2]
before = peak_mb()  # the peak, in MB, before the script runs: what this launcher itself costs
import threading, time, traceback
main_thread, jumps = threading.get_ident(), []
def watch():
    seen = before  # every 5 ms: when the peak has grown by 8 MB or more, note where the main thread is
    while True:
        now = peak_mb()
        if now >= seen + 8:
            frame = sys._current_frames().get(main_thread)
            where = " < ".join(f"{os.path.basename(f.filename)}:{f.lineno}:{f.name}"
                               for f in reversed(traceback.extract_stack(frame)[-7:])) if frame else "?"
            jumps.append(f"{seen}->{now} MB at {where}")
            seen = now
        time.sleep(0.005)
threading.Thread(target=watch, daemon=True).start()
sys.argv = [script] + sys.argv[3:]
sys.path.insert(0, os.path.dirname(script))
code = 0
try:
    runpy.run_path(script, run_name="__main__")
except SystemExit as stop:
    code = stop.code if isinstance(stop.code, int) else (0 if stop.code is None else 1)
sys.stdout.flush()
if os.path.exists("/proc/self/status"):
    with open("/proc/self/status", encoding="ascii") as handle:
        own = next(int(line.split()[1]) for line in handle if line.startswith("VmHWM:"))
    import resource
    kids = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
else:  # Windows: this process's own peak and the largest peak of the processes it started, in KB
    own, kids = peak_mb() * 1024, max([peak_mb(child) for child in spawned], default=0) * 1024
with open(report, "w", encoding="ascii") as handle:
    handle.write(f"{max(own, kids)} {own} {kids} {before}" + chr(10) + chr(10).join(jumps[-12:]))
os._exit(code)
"""


class Peak(int):
    """A peak in KB that says, when a bound on it fails, what the script itself held, what its git child held, and
    what the launcher held before the script ran."""

    def __new__(cls, peak, own, kids, before, jumps=""):
        """Return the peak, with the parts it was taken from and where the script was as its peak grew."""
        found = super().__new__(cls, peak)
        found.detail = (f"script {own} KB, git child {kids} KB, launcher before the script {before} MB; "
                        f"growth of 8 MB or more, and where the script was:\n{jumps}")
        return found


def run_measured(*args, env=None):
    """Run select_checks.py in a small launcher; return (exit code, stdout, stderr, seconds, peak RSS in KB).

    The peak is the script's own high-water mark or its git child's, whichever is larger: read inside the launcher,
    because a child forked from this large test process would report this process's size.
    """
    with tempfile.TemporaryDirectory() as folder:
        report = os.path.join(folder, "peak")
        start = time.monotonic()
        result = subprocess.run([sys.executable, "-c", LAUNCHER, os.path.join(SCRIPTS, "select_checks.py"), report,
                                 *args], capture_output=True, text=True, env={**os.environ, **(env or {})},
                                check=False)
        seconds = time.monotonic() - start
        with open(report, encoding="ascii") as handle:
            first, _, jumps = handle.read().partition("\n")
        peak, own, kids, before = (int(word) for word in first.split())
    return result.returncode, result.stdout, result.stderr, seconds, Peak(peak, own, kids, before, jumps)


# one added line per security signal of check_areas.json, so a test can walk every signal
SIGNAL_LINES = (
    "password = form['password']", "api_key = settings.key_name", "secret_key = load()", "private_key = load()",
    "claims = jwt.decode(token)", "client = oauth_client()", "digest = bcrypt.hash(value)", "kdf = argon2",
    "mac = hmac.new(key, body)", "token = csrf.issue()", "response.headers['Set-Cookie'] = value",
    "if not authorized(user):", "user = authenticate(request)", "skip_before_action :verify_authenticity_token", "os.system(command)",
    "subprocess.run(command, shell=True)", "eval(expression)", "exec(source)", "data = pickle.loads(body)",
    "data = yaml.load(body)", "node.innerHTML = text", "<div dangerouslySetInnerHTML={{__html: text}}/>",
    "requests.get(url, verify=False)", 'cursor.execute(f"select {name}")',
)

# (file, added line, a real security change, security reviewer before this change, after it)
SIGNAL_DIFFS = (
    ("src/app.py", "password = form['password']", True, True, True),
    ("src/app.py", "user = authenticate(request)", True, True, True),
    ("src/app.py", "if not user.authenticated:", True, True, True),
    ("src/app.js", "child_process.exec(command)", True, True, True),
    ("src/app.py", "exec(open(path).read())", True, True, True),
    ("src/app.py", "result = eval(request.args['q'])", True, True, True),
    ("src/app.js", "window.eval(payload)", True, True, True),
    ("src/app.py", "redis.eval(script, 1, key)", True, True, True),
    ("src/app.js", "database.exec(statement)", True, True, True),
    ("src/app.js", "require('child_process').exec(command)", True, True, True),
    ("src/app.py", "subprocess.run(command, shell=True)", True, True, True),
    ("src/app.py", "data = pickle.loads(body)", True, True, True),
    ("src/app.js", "element.innerHTML = input", True, True, True),
    ("src/app.py", "requests.get(url, verify=False)", True, True, True),
    ("src/app.rb", "skip_before_action :verify_authenticity_token", True, False, True),
    ("src/app.js", "const found = re.exec(line);", False, True, False),
    ("src/app.js", "const hit = urlPattern.exec(path);", False, True, False),
    ("src/app.js", r"const size = /(\d+)px/g.exec(style);", False, True, False),
    ("src/app.py", "model.eval()", False, True, False),
    ("src/app.py", "encoder.eval().to(device)", False, True, False),
    ("src/app.py", "# an authentic Neapolitan pizza recipe", False, True, False),
    ("src/app.py", "author = book.author_name", False, False, False),
    ("src/app.py", "# the title may hold a password reset subject", False, True, True),
)


class SecuritySignals(RepoCase):
    """A security signal in the diff: which lines select the reviewer, and that a quick run is not stopped by one."""

    def setUp(self):
        """Commit an empty production repo and write a brief whose plan declares no security check."""
        super().setUp()
        self.specs, self.project = self.specs_repo()
        self.spec = folder_with(os.path.join(self.project, "slug"))
        self.env = {"ENGINEERING_LOOP_SPECS": "", "ENGINEERING_LOOP_HOME": os.path.join(self.specs, ".none")}
        write(self.repo, "slug.py", "x = 1\n")
        self.base = self.commit("existing code")

    def diff(self):
        """Run the diff selection for the plan's task, as the quick path and check_task.py do."""
        return run_script("select_checks.py", "diff", "--base", self.base, "--repo", self.repo, "--plan",
                          os.path.join(self.spec, "plan.md"), "--task", "T01", env=self.env)

    def test_every_security_signal_has_a_sample_line(self):
        areas = select_checks.load_areas(select_checks.AREAS_FILE)
        for signal in areas["security"]["signals"]:
            with self.subTest(signal=signal):
                self.assertTrue(any(re.search(signal, line, re.IGNORECASE) for line in SIGNAL_LINES))

    def test_on_a_quick_run_every_signal_starts_the_security_reviewer_and_stops_nothing(self):
        self.assertEqual(critic(self.spec), 0)
        for line in SIGNAL_LINES:
            with self.subTest(line=line):
                write(self.repo, "slug.py", f"x = 1\n{line}\n")
                code, out, err = self.diff()
                self.assertEqual(code, 0, (out, err))
                self.assertIn("security reviewer agent: yes (security)", out)
                self.assertNotIn("UNDECLARED", out)
        _, out, _ = run_script("check_task.py", self.spec, "--task", "T01", "--base", self.base, "--repo", self.repo,
                               env=self.env, cwd=self.repo)
        self.assertRegex(out, r"(?m)^select_checks: .*security reviewer agent: yes \(security\)")

    def test_on_a_quick_run_the_ship_trigger_still_asks_for_the_close_security_review(self):
        write(self.repo, "slug.py", "x = 1\n# the title may hold a password reset subject\n")
        head = self.commit("a comment")
        code, out, err = run_script("quick_record.py", "trigger", self.spec, "--repo", self.repo, "--base",
                                    self.base, "--head", head, env=self.env)
        self.assertEqual(code, 0, (out, err))
        self.assertIn("TRIGGERED (security)", out)

    def test_on_the_full_path_an_undeclared_signal_is_still_refused(self):
        write(self.repo, "slug.py", "x = 1\n# the title may hold a password reset subject\n")
        code, out, _ = self.diff()
        self.assertEqual(code, 1, out)
        self.assertIn("UNDECLARED by the plan for T01: security", out)

    def test_on_a_quick_run_another_undeclared_area_is_still_refused(self):
        self.assertEqual(critic(self.spec), 0)
        write(self.repo, "slug.py", 'x = 1\nQUERY = "DELETE FROM users"  # password\n')
        code, out, _ = self.diff()
        self.assertEqual(code, 1, out)
        self.assertIn("UNDECLARED by the plan for T01: data\n", out)
        self.assertIn("security reviewer agent: yes (security)", out)

    def test_the_listed_diffs_select_the_security_reviewer_as_recorded(self):
        areas = select_checks.load_areas(select_checks.AREAS_FILE)
        self.assertGreaterEqual(len(SIGNAL_DIFFS), 15)
        for name, line, real, _, after in SIGNAL_DIFFS:
            with self.subTest(line=line):
                path = write(self.repo, name, f"{line}\n")
                found = select_checks.areas_of_diff(areas, self.repo, self.base, None)
                os.remove(path)
                self.assertEqual("security" in found, after)
                self.assertTrue(after or not real, "a real security change has no reviewer")

    def test_a_word_that_holds_author_selects_nothing(self):
        areas = select_checks.load_areas(select_checks.AREAS_FILE)
        write(self.repo, "src/author.py", "authors = [author.name for author in book.authored_by]\n")
        self.assertNotIn("security", select_checks.areas_of_diff(areas, self.repo, self.base, None))


class QuickReviewers(walk.Walk):
    """From the diff of a quick run to the reviewers its check-task step asks for."""

    def test_a_security_word_in_a_comment_adds_the_security_reviewer_to_the_list(self):
        spec = self.approved()
        self.build(spec)
        write(self.repo, "slug.py", walk.CODE + "\n# the title may hold a password reset subject\n")
        self.q("check-task", "--tests", "Ran 1 test OK")
        with open(os.path.join(spec, ".run", "prompts", "expected"), encoding="utf-8") as handle:
            self.assertEqual(handle.read().split(), ["review", "security"])


class SelectChecks(RepoCase):
    """select_checks.py against a plan in a specs repo and a diff in the production repo."""

    def setUp(self):
        """Put the plan in a specs repo."""
        super().setUp()
        self.specs, self.project = self.specs_repo()
        self.plan = write(self.project, "001-export/plan.md", PLAN)
        self.env = {"ENGINEERING_LOOP_SPECS": "", "ENGINEERING_LOOP_HOME": os.path.join(self.specs, ".none")}
        write(self.repo, "src/billing/charge.py", "def charge(user):\n    if not user.active:\n        raise Refused()\n")
        write(self.repo, "src/reports/guard.py", "def guard(user):\n    verify_password(user)\n    return True\n")
        self.base = self.commit("existing code")

    def diff(self, *extra):
        """Run the diff selection against the working tree."""
        return run_script("select_checks.py", "diff", "--base", self.base, "--repo", self.repo, *extra, env=self.env)

    def sensitive(self, text="- Sensitive paths: [src/billing/*, payments.py]\n"):
        """Write a settings file listing sensitive paths, outside the project folder, and return its path."""
        return write(self.specs, "elsewhere.md", text)

    def test_the_dependency_check_uses_no_raw_subprocess(self):
        with open(os.path.join(SCRIPTS, "check_dependencies.py"), encoding="utf-8") as handle:
            self.assertNotIn("subprocess", handle.read())

    def test_a_deletion_only_change_in_a_sensitive_path_selects_security_and_its_reviewer(self):
        write(self.repo, "src/billing/charge.py", "def charge(user):\n    pass\n")
        _, out, _ = self.diff("--settings", self.sensitive())
        self.assertIn("- security: sensitive path (settings file): src/billing/charge.py", out)
        self.assertIn("security reviewer agent: yes (security)", out)
        os.remove(os.path.join(self.repo, "src/billing/charge.py"))
        self.assertIn("sensitive path (settings file)", self.diff("--settings", self.sensitive())[1])
        self.assertIn("checks (diff): none", self.diff()[1])

    def test_a_removed_line_matching_a_signal_selects_security_and_says_removes(self):
        write(self.repo, "src/reports/guard.py", "def guard(user):\n    return True\n")
        _, out, _ = self.diff()
        self.assertIn("- security: src/reports/guard.py removes: verify_password(user)", out)

    def test_area_paths_match_whatever_the_case_of_the_changed_path(self):
        write(self.repo, "src/AUTH/Login.py", "def enter():\n    return 1\n")
        write(self.repo, "dockerfile", "FROM scratch\n")
        _, out, _ = self.diff()
        self.assertIn("- security: changed file src/AUTH/Login.py", out)
        self.assertIn("- infra: changed file dockerfile", out)

    def test_a_file_renamed_out_of_a_sensitive_or_manifest_path_still_selects_its_area(self):
        for old, new, area in ((".github/workflows/ci.yml", "notes.txt", "infra"),
                               ("package.json", "docs-notes.txt", "dependencies")):
            with self.subTest(old=old):
                write(self.repo, old, "name: x\n" if old.endswith("yml") else '{"name": "x"}\n')
                self.base = self.commit(f"add {old}")
                self.git("mv", old, new)
                self.assertIn(f"- {area}:", self.diff()[1])  # working tree against the base
                head = self.commit(f"move {old}")
                _code, out, err = run_script("select_checks.py", "diff", "--base", self.base, "--head", head,
                                            "--repo", self.repo, env=self.env)
                self.assertIn(f"- {area}:", out + err)  # two commits
                self.git("mv", new, old)
                self.base = self.commit(f"restore {old}")

    def test_documentation_mentioning_a_security_word_selects_only_docs(self):
        write(self.repo, "README.md", "start\nSet your password and api_key in the environment.\n")
        write(self.repo, "docs/guide.md", "DROP TABLE is never run.\n")
        _, out, _ = self.diff()
        self.assertIn("checks (diff): docs\n", out)
        self.assertIn("security reviewer agent: no", out)

    def test_sensitive_paths_are_read_from_the_settings_file_in_the_specs_repo(self):
        write(self.project, "engineering-loop.md", "- Sensitive paths: [src/billing/*]   <!-- owner list -->\n")
        write(self.repo, "src/billing/charge.py", "def charge(user):\n    pass\n")
        env = {**self.env, "ENGINEERING_LOOP_SPECS": self.specs}
        _, out, _ = run_script("select_checks.py", "diff", "--base", self.base, "--repo", self.repo, env=env)
        self.assertIn("sensitive path (settings file): src/billing/charge.py", out)

    def test_a_sensitive_file_declared_by_the_plan_selects_security(self):
        plan = write(self.project, "001-export/plan2.md", PLAN.replace("src/reports/rows.py", "src/billing/charge.py"))
        args = ("select_checks.py", "plan", plan, "--task", "T02", "--repo", self.repo)
        self.assertIn("checks T02 (plan): none", run_script(*args, env=self.env)[1])
        _, out, _ = run_script(*args, "--settings", self.sensitive(), env=self.env)
        self.assertIn("- security: sensitive path (settings file): src/billing/charge.py", out)

    def test_no_settings_file_and_a_list_of_none_are_not_errors(self):
        write(self.repo, "src/billing/charge.py", "def charge(user):\n    pass\n")
        code, out, err = self.diff()
        self.assertEqual((code, err), (0, ""), out)
        code, out, _ = self.diff("--settings", self.sensitive("- Sensitive paths: [none]\n"))
        self.assertEqual(code, 0)
        self.assertIn("checks (diff): none", out)
        self.assertEqual(self.diff("--settings", os.path.join(self.specs, "missing.md"))[0], 0)

    def test_plan_picks_areas_from_the_sizing_flags_and_the_declared_files(self):
        code, out, _ = run_script("select_checks.py", "plan", self.plan)
        self.assertEqual(code, 0, out)
        self.assertIn("checks T01 (plan): api", out)
        self.assertIn("checks T02 (plan): none", out)
        self.assertIn("checks T03 (plan): dependencies, security, ui", out)

    def test_every_pack_it_names_exists(self):
        _, out, _ = run_script("select_checks.py", "plan", self.plan)
        packs = [line.split("pack: ", 1)[1] for line in out.splitlines() if "pack: " in line]
        self.assertTrue(packs)
        for pack in packs:
            self.assertTrue(os.path.exists(pack), pack)

    def test_a_separate_security_review_runs_only_for_security_or_dependencies(self):
        _, out, _ = run_script("select_checks.py", "plan", self.plan, "--task", "T01")
        self.assertIn("security reviewer agent: no", out)
        _, out, _ = run_script("select_checks.py", "plan", self.plan, "--task", "T03")
        self.assertIn("security reviewer agent: yes (dependencies, security)", out)

    def test_a_plain_change_picks_nothing(self):
        write(self.repo, "src/reports/rows.py", "def rows():\n    return [1, 2]\n")
        code, out, _ = self.diff("--plan", self.plan, "--task", "T02")
        self.assertEqual(code, 0, out)
        self.assertIn("checks (diff): none", out)

    def checks_plan(self, line):
        """Write a plan whose only task T02 has a plain sizing block and the given `Checks:` line."""
        text = PLAN.replace("→ [small]\n", "→ [small]\n" + (f"- {line}\n" if line else ""))
        return write(self.project, "001-export/checks-plan.md", text)

    def test_a_plan_that_names_security_keeps_it_when_the_diff_selector_says_no(self):
        write(self.repo, "src/reports/rows.py", "def rows():\n    return [1, 2]\n")
        code, out, _ = self.diff("--plan", self.checks_plan("Checks: security"), "--task", "T02")
        self.assertEqual(code, 0, out)
        self.assertIn("checks (diff): security", out)
        self.assertIn("security reviewer agent: yes (security)", out)
        self.assertIn("kept security: the plan for T02 names it (declared in Checks:); the diff selector did not", out)

    def test_a_plan_and_a_diff_that_name_nothing_select_no_security(self):
        write(self.repo, "src/reports/rows.py", "def rows():\n    return [1, 2]\n")
        code, out, _ = self.diff("--plan", self.checks_plan("Checks: none"), "--task", "T02")
        self.assertEqual(code, 0, out)
        self.assertIn("checks (diff): none", out)
        self.assertIn("security reviewer agent: no", out)
        self.assertNotIn("kept ", out)

    def test_a_diff_that_names_security_selects_it_though_the_plan_does_not(self):
        write(self.repo, "src/reports/rows.py", "import os\nos.system('ls ' + name)\n")
        code, out, _ = self.diff("--plan", self.checks_plan("Checks: none"), "--task", "T02")
        self.assertEqual(code, 1, out)
        self.assertIn("security reviewer agent: yes (security)", out)
        self.assertIn("UNDECLARED by the plan for T02: security", out)
        self.assertNotIn("kept ", out)

    def test_the_union_keeps_each_plan_area_and_adds_each_diff_area(self):
        write(self.repo, "web/components/Table.tsx", "export {}\n")
        _, out, _ = self.diff("--plan", self.checks_plan("Checks: security, dependencies"), "--task", "T02")
        self.assertIn("checks (diff): dependencies, security, ui", out)
        self.assertIn("security reviewer agent: yes (dependencies, security)", out)
        self.assertIn("kept dependencies:", out)
        self.assertNotIn("kept ui", out)

    def test_diff_picks_areas_from_changed_paths(self):
        write(self.repo, "migrations/0002_add.sql", "select 1;\n")
        write(self.repo, "web/components/Table.tsx", "export {}\n")
        _, out, _ = self.diff()
        self.assertIn("checks (diff): data, ui", out)

    def test_diff_picks_security_from_what_a_line_adds_and_shows_the_line(self):
        write(self.repo, "src/reports/rows.py", "import os\nos.system('ls ' + name)\n")
        _, out, _ = self.diff()
        self.assertIn("- security: src/reports/rows.py adds: os.system('ls ' + name)", out)

    def test_the_diff_is_read_whatever_prefixes_and_quoting_the_users_git_config_asks_for(self):
        self.git("config", "diff.mnemonicPrefix", "true")
        write(self.repo, "src/reports/guard.py", "def guard(user):\n    return True\n")
        _, out, _ = self.diff()
        self.assertIn("- security: src/reports/guard.py removes: verify_password(user)", out)
        self.assertIn("security reviewer agent: yes (security)", out)

    def test_a_file_name_with_a_space_and_a_non_ascii_letter_is_read(self):
        self.git("config", "diff.mnemonicPrefix", "true")
        name = "src/reports/r\u00e9sum\u00e9 export.py"
        write(self.repo, name, "def r():\n    verify_password(1)\n")
        self.base = self.commit("a file with a name that git quotes")
        write(self.repo, name, "def r():\n    pass\n")
        _, out, _ = self.diff()
        self.assertIn(f"- security: {name} removes: verify_password(1)", out)

    def test_N3_a_removed_sql_comment_is_a_line_and_not_a_file_header(self):
        write(self.repo, "src/reports/query.sql", "-- header\nselect 1;\n-- verify_password(user)\nselect 2;\n")
        self.base = self.commit("a query")
        write(self.repo, "src/reports/query.sql", "select 1;\nselect 2;\n")
        _, out, _ = self.diff()
        self.assertIn("- security: src/reports/query.sql removes: -- verify_password(user)", out)

    def test_N3_a_removed_line_that_looks_like_a_diff_header_changes_no_file(self):
        write(self.repo, "src/reports/query.sql", "a\n-- a/other.py\n++ b/other.py\nverify_password(user)\n")
        self.base = self.commit("a query")
        write(self.repo, "src/reports/query.sql", "a\n")
        _, out, _ = self.diff()
        self.assertIn("- security: src/reports/query.sql removes: verify_password(user)", out)

    def test_N3_a_file_name_that_git_quotes_for_a_tab_or_a_quote_keeps_its_removed_lines(self):
        for name in ("src/reports/ta\tb.py", 'src/reports/qu"ote.py', "src/reports/back\\slash.py"):
            write(self.repo, name, "def r():\n    verify_password(1)\n")
            self.base = self.commit("a file with a name that git quotes")
            write(self.repo, name, "def r():\n    pass\n")
            _, out, _ = self.diff()
            printed = name.replace("\t", "\\x09")  # a control character prints visibly
            self.assertIn(f"- security: {printed} removes: verify_password(1)", out, repr(name))
            self.git("checkout", "--", ".")

    def test_a_user_diff_tool_and_noprefix_config_do_not_change_the_result(self):
        self.git("config", "diff.noprefix", "true")
        self.git("config", "diff.external", "false")
        write(self.repo, "src/reports/guard.py", "def guard(user):\n    return True\n")
        self.assertIn("- security: src/reports/guard.py removes:", self.diff()[1])

    def test_diff_picks_ai_from_a_model_client_import_or_call_and_shows_the_line(self):
        write(self.repo, "src/reports/summary.py", "import openai\n\n\ndef summarise(text):\n    return text\n")
        write(self.repo, "src/reports/ask.py", "def ask(client, text):\n    return client.chat.completions.create(text)\n")
        write(self.repo, "web/lib/ask.js", "import OpenAI from 'openai'\n")
        _, out, _ = self.diff()
        self.assertIn("checks (diff): ai", out)
        self.assertIn("- ai: src/reports/ask.py adds: return client.chat.completions.create(text)", out)

    def test_diff_picks_ai_from_a_removed_call_and_from_a_prompt_or_evaluation_path(self):
        write(self.repo, "src/reports/ask.py", "def ask(client, text):\n    return client.chat.completions.create(text)\n")
        self.base = self.commit("a call")
        write(self.repo, "src/reports/ask.py", "def ask(client, text):\n    return text\n")
        self.assertIn("- ai: src/reports/ask.py removes: return client.chat.completions.create(text)", self.diff()[1])
        for name in ("prompts/system.txt", "app/prompts/system.txt", "summary.prompt", "evals/cases.json",
                     "evaluations/cases.json"):
            self.commit("clean")
            self.base = self.git("rev-parse", "HEAD")
            write(self.repo, name, "x\n")
            self.assertIn("- ai: changed file " + name, self.diff()[1], name)

    def test_a_change_with_no_model_call_does_not_pick_ai(self):
        write(self.repo, "README.md", "We call openai and anthropic here; see api.openai.com.\n")
        write(self.repo, "src/sms.py", "def send(client):\n    return client.messages.create(to='1', body='hi')\n")
        write(self.repo, "src/prompt_utils.py", "from openai_compat import x\nPROMPTS = []\n")
        write(self.repo, "src/evaluate.py", "def evaluate(items):\n    return len(items)\n")
        _, out, _ = self.diff()
        self.assertIn("checks (diff): docs", out)
        self.assertNotIn("- ai:", out)

    def test_an_ai_pack_the_plan_did_not_declare_is_reported_and_one_it_declared_is_not(self):
        write(self.repo, "src/reports/ask.py", "def ask(client, text):\n    return client.chat.completions.create(text)\n")
        code, out, _ = self.diff("--plan", self.plan, "--task", "T02")
        self.assertEqual((code, "UNDECLARED by the plan for T02: ai" in out), (1, True), out)
        declared = PLAN.replace("### T02: plain refactor", "### T02: plain refactor\n- Checks: ai")
        code, out, _ = self.diff("--plan", write(self.project, "001-export/plan.md", declared), "--task", "T02")
        self.assertEqual(code, 0, out)

    def test_a_word_that_only_looks_risky_does_not_pick_security(self):
        write(self.repo, "src/lexer.py", "def next_token(text):\n    return text.split()[0]\n")
        write(self.repo, "src/authors.py", "AUTHORS = ['a']\n")
        _, out, _ = self.diff()
        self.assertIn("checks (diff): none", out)

    def test_an_area_the_plan_did_not_declare_is_reported(self):
        write(self.repo, "src/reports/rows.py", "password = input()\n")
        code, out, _ = self.diff("--plan", self.plan, "--task", "T02")
        self.assertEqual(code, 1)
        self.assertIn("UNDECLARED by the plan for T02: security", out)

    def test_an_area_the_task_lists_on_its_checks_line_is_declared(self):
        plan = write(self.project, "001-export/plan-checks.md", PLAN + "\n### T04: guard\n"
                     "- Sizing: files [1: src/reports/rows.py] · module [src/reports] · public interface [no] · "
                     "data or migration [no] · config or CI [no] → [small]\n- Risk: high · Checks: Security, `docs`\n")
        write(self.repo, "src/reports/rows.py", "password = input()\n")
        code, out, _ = self.diff("--plan", plan, "--task", "T04")
        self.assertEqual(code, 0, out)
        self.assertIn("- security: src/reports/rows.py adds: password = input()", out)
        code, out, _ = run_script("select_checks.py", "plan", plan, "--task", "T04", "--repo", self.repo, env=self.env)
        self.assertIn("checks T04 (plan): docs, security", out)
        code, out, _ = self.diff("--plan", plan, "--task", "T02")
        self.assertEqual(code, 1, out)

    def test_a_declared_area_is_not_reported(self):
        write(self.repo, "src/reports/api/export.py", "def export(): return 1\n")
        code, out, _ = self.diff("--plan", self.plan, "--task", "T01")
        self.assertEqual(code, 0, out)

    def test_committed_range_is_checked_with_head(self):
        write(self.repo, "package.json", "{}\n")
        head = self.commit("[001] T03: deps")
        _, out, _ = self.diff("--head", head)
        self.assertIn("checks (diff): dependencies", out)

    def test_unknown_task_is_an_input_error(self):
        self.assertEqual(run_script("select_checks.py", "plan", self.plan, "--task", "T09")[0], 2)

    def test_a_pyc_under_a_pack_folder_selects_nothing(self):
        write(self.repo, "migrations/__pycache__/0001.cpython-313.pyc", "bytes")
        write(self.repo, "src/reports/rows.py", "def rows():\n    return [1, 2]\n")
        code, out, _ = self.diff("--plan", self.plan, "--task", "T02")
        self.assertEqual(code, 0, out)
        self.assertIn("checks (diff): none", out)

    def pack(self, name, header, folder="packs"):
        """Write a project check pack with this first line and return the folder of packs."""
        write(os.path.join(self.specs, folder), name, header + "\n# Checks: model\n")
        return os.path.join(self.specs, folder)

    def test_a_project_pack_is_selected_by_its_own_paths_and_signals_and_named_by_its_own_file(self):
        folder = self.pack("model-gate.md", '<!-- area: {"paths": ["src/gate/*"], "signals": ["call_model\\\\("]} -->')
        write(self.repo, "src/gate/model.py", "x = 1\n")
        write(self.repo, "src/reports/rows.py", "def rows():\n    call_model(1)\n")
        code, out, err = self.diff("--project-checks", folder)
        self.assertEqual(code, 0, out + err)
        self.assertIn("checks (diff): model-gate", out)
        self.assertIn("- model-gate: changed file src/gate/model.py", out)
        self.assertIn(f"pack: {os.path.join(folder, 'model-gate.md')}", out)

    def test_a_project_pack_is_found_in_the_project_folder_without_an_argument(self):
        write(self.project, "project/checks/model-gate.md",
              '<!-- area: {"paths": ["src/gate/*"], "signals": []} -->\n# Checks: model\n')
        write(self.repo, "src/gate/model.py", "x = 1\n")
        env = {**self.env, "ENGINEERING_LOOP_SPECS": self.specs}
        _, out, _ = run_script("select_checks.py", "diff", "--base", self.base, "--repo", self.repo, env=env)
        self.assertIn("checks (diff): model-gate", out)

    def test_a_malformed_project_pack_is_refused_with_a_line_naming_it(self):
        bad = {
            "no-header.md": "# Checks: model",
            "not-json.md": "<!-- area: {paths} -->",
            "extra.md": '<!-- area: {"paths": ["a"], "signals": [], "color": "red"} -->',
            "paths-not-list.md": '<!-- area: {"paths": "a/*", "signals": []} -->',
            "empty-entry.md": '<!-- area: {"paths": [], "signals": []} -->',
            "bad-regex.md": '<!-- area: {"paths": [], "signals": ["("]} -->',
            "bad-sizing.md": '<!-- area: {"paths": ["a"], "sizing": "bogus"} -->',
            "security.md": '<!-- area: {"paths": ["a"], "signals": []} -->',
        }
        for name, header in bad.items():
            folder = self.pack(name, header, folder="bad-" + name)
            code, out, err = self.diff("--project-checks", folder)
            self.assertEqual(code, 2, (name, out, err))
            self.assertIn(os.path.join(folder, name), out + err)

    def test_a_pack_named_like_a_built_in_in_another_letter_case_is_refused(self):
        for number, name in enumerate(("Security.md", "SECURITY.md", "Data.md")):  # folder names unique in any case
            folder = self.pack(name, '<!-- area: {"paths": ["a"], "signals": []} -->', folder=f"case-{number}")
            code, out, err = self.diff("--project-checks", folder)
            self.assertEqual(code, 2, (name, out, err))
            self.assertIn(os.path.join(folder, name), out + err)

    @SYMLINKS
    def test_a_symbolic_link_in_the_packs_folder_is_no_pack(self):
        folder = self.pack("model-gate.md", '<!-- area: {"paths": ["src/gate/*"], "signals": []} -->')
        outside = write(self.specs, "elsewhere/linked.md", '<!-- area: {"paths": ["src/gate/*"], "signals": []} -->\n')
        os.symlink(outside, os.path.join(folder, "linked.md"))
        write(self.repo, "src/gate/model.py", "x = 1\n")
        code, out, err = self.diff("--project-checks", folder)
        self.assertEqual(code, 0, out + err)
        self.assertIn("checks (diff): model-gate", out)
        self.assertNotIn("linked", out)

    def test_without_project_packs_the_built_in_areas_alone_are_read(self):
        write(self.repo, "migrations/0002_add.sql", "select 1;\n")
        _, out, _ = self.diff()
        self.assertIn("checks (diff): data", out)

    def test_section_prints_only_that_section_of_each_selected_pack_and_only_limits_it(self):
        write(self.repo, "migrations/0002_add.sql", "select 1;\n")
        write(self.repo, "src/reports/guard.py", "def guard(user):\n    return True\n")
        _, out, _ = self.diff("--section", "Review")
        self.assertIn("data pack, Review section (", out)
        self.assertIn("security pack, Review section (", out)
        self.assertNotIn("## ", out)
        self.assertNotIn("Verify section", out)
        self.assertNotIn("Apply the migration to a fresh database", out)
        _, out, _ = self.diff("--section", "Review", "--only", "security")
        self.assertIn("security pack, Review section (", out)
        self.assertNotIn("data pack, Review section", out)
        self.assertIn("  pack: ", out)

    def test_section_given_twice_prints_both_sections_of_each_pack(self):
        write(self.repo, "src/reports/guard.py", "def guard(user):\n    return True\n")
        code, out, err = self.diff("--section", "Code", "--section", "Review", "--only", "security")
        self.assertEqual(code, 0, out + err)
        self.assertIn("security pack, Code section (", out)
        self.assertIn("security pack, Review section (", out)
        self.assertNotIn("Verify section", out)

    def test_only_naming_an_unknown_area_is_refused_with_a_line_naming_it(self):
        write(self.repo, "src/reports/guard.py", "def guard(user):\n    return True\n")
        code, out, err = self.diff("--section", "Review", "--only", "securty")
        self.assertEqual(code, 2, out + err)
        self.assertIn("securty", err)
        self.assertEqual(out, "")
        code, _, err = run_script("select_checks.py", "plan", self.plan, "--task", "T01", "--repo", self.repo,
                                  "--section", "Review", "--only", "api,nope", env=self.env)
        self.assertEqual(code, 2)
        self.assertIn("nope", err)

    def test_only_without_section_is_refused(self):
        code, out, err = self.diff("--only", "security")
        self.assertEqual(code, 2, out + err)
        self.assertIn("--section", err)

    def test_without_section_the_report_is_unchanged_and_a_plan_task_can_print_its_section(self):
        _, out, _ = self.diff()
        self.assertNotIn("section (", out)
        code, out, err = run_script("select_checks.py", "plan", self.plan, "--task", "T01", "--repo", self.repo,
                                    "--section", "Tests", env=self.env)
        self.assertEqual(code, 0, out + err)
        self.assertIn("api pack, Tests section (", out)
        self.assertNotIn("Plan section", out)

    def test_packs_prints_the_named_section_of_every_pack_and_nothing_else(self):
        code, out, err = run_script("select_checks.py", "packs", "--section", "Plan", "--repo", self.repo, env=self.env)
        self.assertEqual(code, 0, out + err)
        for area in ("api", "ui", "data", "security", "infra", "dependencies", "ai", "docs"):
            self.assertIn(f"{area} pack, Plan section (", out)
        for other in ("Tests", "Code", "Review", "Verify"):
            self.assertNotIn(f"{other} section", out)

    def test_packs_includes_a_project_pack_and_says_when_it_lacks_the_section(self):
        folder = self.pack("model-gate.md", '<!-- area: {"paths": ["src/gate/*"], "signals": []} -->')
        code, out, err = run_script("select_checks.py", "packs", "--section", "Plan", "--project-checks", folder,
                                    "--repo", self.repo, env=self.env)
        self.assertEqual(code, 0, out + err)
        self.assertIn("model-gate pack, Plan section (", out)
        self.assertIn("(this pack has no Plan section: read the file)", out)

    def cannot_check(self, make):
        """Make a manifest with make(path), run `plan` on it, and assert exit 2 naming it, fast and small."""
        path = os.path.join(self.specs, "bad-plan.md")
        make(path)
        code, out, err, seconds, rss = run_measured("plan", path, "--repo", self.repo, env=self.env)
        self.assertEqual(code, 2, out + err)
        self.assertIn(path, err)
        self.assertLess(seconds, 2)
        self.assertLess(rss, 200 * 1024, rss.detail)

    def test_a_sparse_manifest_over_the_cap_cannot_be_checked(self):
        def make(path):
            with open(path, "wb") as handle:
                handle.truncate(1 << 30)
        self.cannot_check(make)

    @unittest.skipUnless(os.path.exists("/dev/zero") and SYMLINKS_OK, "needs /dev/zero and symbolic links")
    def test_a_manifest_that_links_to_dev_zero_cannot_be_checked(self):
        self.cannot_check(lambda path: os.symlink("/dev/zero", path))

    @unittest.skipUnless(hasattr(os, "mkfifo"), "needs named pipes")
    def test_a_named_manifest_that_is_a_pipe_with_no_writer_reads_empty_and_does_not_hang(self):
        fifo = os.path.join(self.specs, "empty-plan.md")
        os.mkfifo(fifo)
        code, out, err, seconds, _ = run_measured("plan", fifo, "--repo", self.repo, env=self.env)
        self.assertEqual(code, 2, out + err)
        self.assertIn("plan.md has no tasks", err)
        self.assertLess(seconds, 2)

    @unittest.skipUnless(hasattr(os, "mkfifo") and hasattr(select, "poll"), "needs named pipes and poll")
    def test_a_named_manifest_whose_writer_sends_nothing_stops_at_the_deadline(self):
        fifo = os.path.join(self.specs, "stalled-plan.md")
        os.mkfifo(fifo)
        writer = os.open(fifo, os.O_RDWR)
        self.addCleanup(os.close, writer)
        with mock.patch.object(select_checks_read, "READ_SECONDS", 1):
            start = time.monotonic()
            with self.assertRaises(select_checks.NotRead) as raised:
                select_checks.read_capped(fifo, anywhere=True)
        self.assertEqual(str(raised.exception), "no data within 1 s")
        self.assertLess(time.monotonic() - start, 5)

    @unittest.skipUnless(hasattr(os, "mkfifo") and hasattr(select, "poll"), "needs named pipes and poll")
    def test_a_named_manifest_that_is_a_pipe_with_a_writer_is_read(self):
        fifo = os.path.join(self.specs, "live-plan.md")
        os.mkfifo(fifo)
        writer = subprocess.Popen(["sh", "-c", 'cat "$0" > "$1"', self.plan, fifo])
        self.addCleanup(writer.wait)
        code, out, err = run_script("select_checks.py", "plan", fifo, "--task", "T01", "--repo", self.repo,
                                    env=self.env)
        self.assertEqual(code, 0, out + err)
        self.assertIn("checks T01 (plan):", out)

    @unittest.skipUnless(shutil.which("bash") and os.path.exists("/dev/fd"), "needs bash process substitution")
    def test_a_plan_from_process_substitution_is_read(self):
        script = os.path.join(SCRIPTS, "select_checks.py")
        result = subprocess.run([BASH, "-c", 'python3 "$0" plan <(cat "$1") --task T01 --repo "$2"', script,
                                 self.plan, self.repo], capture_output=True, text=True, env={**os.environ, **self.env},
                                check=False)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("checks T01 (plan):", result.stdout)

    @unittest.skipUnless(os.path.exists("/dev/stdin"), "needs /dev/stdin")
    def test_a_plan_on_stdin_is_read(self):
        code, out, err = run_script("select_checks.py", "plan", "/dev/stdin", "--task", "T01", "--repo", self.repo,
                                    env=self.env, stdin=PLAN)
        self.assertEqual(code, 0, out + err)
        self.assertIn("checks T01 (plan):", out)

    @unittest.skipUnless(os.path.exists("/dev/null"), "needs /dev/null")
    def test_settings_dev_null_is_read_as_empty(self):
        code, out, err = self.diff("--settings", "/dev/null")
        self.assertEqual((code, out), (0, self.QUIET), out + err)

    @unittest.skipUnless(os.path.exists("/dev/zero"), "needs /dev/zero")
    def test_a_named_dev_zero_stops_at_the_cap_fast(self):
        code, out, err, seconds, rss = run_measured("plan", "/dev/zero", "--repo", self.repo, env=self.env)
        self.assertEqual(code, 2, out + err)
        self.assertIn("/dev/zero: it is over 2 MB", err)
        self.assertLess(seconds, 2)
        self.assertLess(rss, 200 * 1024, rss.detail)

    def test_a_manifest_that_is_a_directory_cannot_be_checked(self):
        self.cannot_check(os.mkdir)

    @unittest.skipUnless(SYMLINKS_OK, "needs symbolic links")
    def test_a_plan_or_settings_file_named_on_the_command_line_may_link_to_a_file_anywhere(self):
        outside = write(tempfile.mkdtemp(), "plan.md", PLAN)
        self.addCleanup(shutil.rmtree, os.path.dirname(outside))
        link = os.path.join(self.specs, "outside-plan.md")
        os.symlink(outside, link)
        code, out, err = run_script("select_checks.py", "plan", link, "--task", "T01", "--repo", self.repo, env=self.env)
        self.assertEqual(code, 0, out + err)
        settings = write(os.path.dirname(outside), "settings.md", "- Sensitive paths: [src/billing/*]\n")
        os.symlink(settings, os.path.join(self.specs, "settings-outside.md"))
        write(self.repo, "src/billing/new.py", "x = 1\n")
        code, out, err = self.diff("--settings", os.path.join(self.specs, "settings-outside.md"))
        self.assertEqual(code, 0, out + err)
        self.assertIn("security", out)

    @unittest.skipUnless(SYMLINKS_OK, "needs symbolic links")
    def test_a_plan_or_settings_file_that_links_to_a_regular_file_inside_the_checkout_is_read(self):
        os.symlink(self.plan, os.path.join(self.specs, "linked-plan.md"))
        code, out, err = run_script("select_checks.py", "plan", os.path.join(self.specs, "linked-plan.md"),
                                    "--task", "T01", "--repo", self.repo, env=self.env)
        self.assertEqual(code, 0, out + err)
        self.assertIn("checks T01 (plan):", out)
        real = write(self.specs, "sub/settings.md", "- Sensitive paths: [src/billing/*]\n")
        os.symlink(real, os.path.join(self.specs, "settings-link.md"))
        write(self.repo, "src/billing/new.py", "x = 1\n")
        code, out, err = self.diff("--settings", os.path.join(self.specs, "settings-link.md"))
        self.assertEqual(code, 0, out + err)
        self.assertIn("security", out)

    def test_a_manifest_just_under_the_cap_is_still_read(self):
        path = write(self.specs, "big-plan.md", PLAN + "x" * (select_checks.MAX_BYTES - len(PLAN.encode("utf-8"))))
        code, out, err = run_script("select_checks.py", "plan", path, "--task", "T01", "--repo", self.repo, env=self.env)
        self.assertEqual(code, 0, out + err)
        self.assertIn("checks T01 (plan):", out)

    QUIET = "checks (diff): none\nsecurity reviewer agent: no\n"

    def quiet(self):
        """Run the diff, assert exit 0, no area and a stdout equal to main's, and return its stderr."""
        code, out, err = self.diff()
        self.assertEqual((code, out), (0, self.QUIET), out + err)
        return err

    def test_a_3_mb_untracked_json_lock_does_not_stop_the_run_and_its_unread_content_is_assumed(self):
        write(self.repo, "lock.json", '{"a": "' + "x" * (3 * 1024 * 1024) + '"}\n')
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        self.assertIn("checks (diff): ai, data, security\n", out)
        self.assertIn("not read: lock.json: beyond 2 MB; content signals assumed", err)

    def test_an_untracked_text_file_one_byte_over_the_cap_is_read_to_the_cap_with_a_note(self):
        write(self.repo, "big.txt", "x" * select_checks.MAX_BYTES + "y")
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        self.assertIn("not read: big.txt: beyond 2 MB; content signals assumed", err)

    def test_a_signal_past_the_cap_of_a_5_mb_text_file_still_selects_security(self):
        write(self.repo, "big.txt", "x\n" * (3 * 1024 * 1024 // 2) + "api_key = 1\n" + "y\n" * (1024 * 1024))
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        self.assertIn("- security: big.txt: beyond 2 MB: not read, so its content signals are assumed", out)

    def test_a_5_mb_png_with_a_signal_word_in_its_bytes_selects_nothing(self):
        with open(os.path.join(self.repo, "pic.png"), "wb") as handle:
            handle.write(b"\x89PNG\0" + b"api_key" * 700_000)
        self.assertIn("not read: pic.png: binary, beyond 2 MB", self.quiet())

    def test_an_untracked_text_file_at_the_cap_has_no_note(self):
        write(self.repo, "edge.txt", "x" * select_checks.MAX_BYTES)
        self.assertEqual(self.quiet(), "")

    def test_the_first_2_mb_of_an_over_cap_text_file_still_select_an_area(self):
        write(self.repo, "big.txt", "verify_password(user)\n" + "x" * select_checks.MAX_BYTES)
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        self.assertIn("- security: big.txt adds: verify_password(user)", out)

    def test_a_5_mb_binary_untracked_modified_or_committed_does_not_stop_the_run(self):
        binary = b"\x89PNG\0" + b"\x01" * (5 * 1024 * 1024)
        with open(os.path.join(self.repo, "pic.png"), "wb") as handle:
            handle.write(binary)
        self.assertIn("not read: pic.png: binary, beyond 2 MB", self.quiet())
        base = self.commit("add the picture")
        with open(os.path.join(self.repo, "pic.png"), "wb") as handle:
            handle.write(binary + b"\x02")
        code, out, err = run_script("select_checks.py", "diff", "--base", self.base, "--repo", self.repo, env=self.env)
        self.assertEqual((code, out), (0, self.QUIET), out + err)
        code, out, err = run_script("select_checks.py", "diff", "--base", self.base, "--head", base, "--repo",
                                    self.repo, env=self.env)
        self.assertEqual((code, out), (0, self.QUIET), out + err)

    @unittest.skipUnless(SYMLINKS_OK, "needs symbolic links")
    def test_untracked_links_to_a_file_a_folder_and_nothing_do_not_stop_the_run(self):
        os.symlink("guard.py", os.path.join(self.repo, "src/reports/link.py"))
        os.symlink("reports", os.path.join(self.repo, "src/folder-link"))
        os.symlink("missing.py", os.path.join(self.repo, "dangling.py"))
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        self.assertIn("security: src/reports/link.py adds: verify_password(user)", out)

    @unittest.skipUnless(os.path.exists("/dev/zero") and SYMLINKS_OK, "needs /dev/zero and symbolic links")
    def test_an_untracked_link_to_dev_zero_is_noted_not_read(self):
        os.symlink("/dev/zero", os.path.join(self.repo, "zero.txt"))
        self.assertIn("not read: zero.txt: a symbolic link to a file outside the checkout", self.quiet())

    def test_the_diff_is_read_line_by_line_as_io_stringio_read_it_without_holding_it_again(self):
        """The unread cause of the 282 MB peak: io.StringIO over a 32 MB text keeps it again at four bytes a character."""
        import io
        for text in ("", "\n", "a", "a\n", "a\nb", "a\n\nb\n", "\n\na", "x\r\ny\r\n", "é\n+ü\r\n"):
            expected = [line.removesuffix("\n") for line in io.StringIO(text, newline="\n")]
            self.assertEqual(list(select_checks_diff.lines_of(text)), expected, repr(text))

    def test_a_tracked_file_changed_by_150_mb_is_noted_not_diffed_in_memory(self):
        write(self.repo, "src/billing/huge.txt", "x\n")
        base = self.commit("a small file")
        write(self.repo, "src/billing/huge.txt", "".join(f"line {number}\n" for number in range(14_000_000)))
        code, out, err, seconds, rss = run_measured("diff", "--base", base, "--repo", self.repo, env=self.env)
        self.assertEqual(code, 0, out + err)
        self.assertIn("not read: src/billing/huge.txt: beyond 2 MB", err)
        self.assertLess(seconds, 20)
        self.assertLess(rss, 200 * 1024, rss.detail)

    def many_small_changes(self, count, size):
        """Commit `count` small files, then rewrite each to `size` lines; return the base commit."""
        names = [f"src/many/file{number}.json" for number in range(count)]
        for name in names:
            write(self.repo, name, "x\n")
        base = self.commit("small files")
        for name in names:
            write(self.repo, name, "".join(f"line {number}\n" for number in range(size)))
        return base

    def test_a_tracked_diff_over_32_mb_is_cut_noted_and_the_run_goes_on(self):
        base = self.many_small_changes(14, 280_000)
        code, out, err, seconds, rss = run_measured("diff", "--base", base, "--repo", self.repo, env=self.env)
        self.assertEqual(code, 0, out + err)
        self.assertIn("not read: git diff: beyond 32 MB; content signals assumed", err)
        self.assertIn("checks (diff): ai, data, security\n", out)
        self.assertLess(seconds, 10)
        self.assertLess(rss, 200 * 1024, rss.detail)

    def test_two_thousand_small_json_files_over_32_mb_in_all_are_cut_noted_and_the_run_goes_on(self):
        base = self.many_small_changes(1800, 2000)
        code, out, err, seconds, rss = run_measured("diff", "--base", base, "--repo", self.repo, env=self.env)
        self.assertEqual(code, 0, out + err)
        self.assertIn("not read: git diff: beyond 32 MB; content signals assumed", err)
        self.assertLess(seconds, 10)
        self.assertLess(rss, 200 * 1024, rss.detail)

    def test_a_git_command_past_the_deadline_is_killed_and_what_it_wrote_is_kept(self):
        slow = [sys.executable, "-c", "import sys, time\nprint('a\\nb\\npartial', end='')\nsys.stdout.flush()\ntime.sleep(60)"]
        with mock.patch.object(select_checks_diff, "DIFF_SECONDS", 1):
            start = time.monotonic()
            text, cut = select_checks_diff.bounded_git(slow)
        self.assertEqual((text, cut), ("a\nb\n", "over 1 s"))
        self.assertLess(time.monotonic() - start, 10)

    def test_a_git_command_that_fails_still_stops_the_run(self):
        code, out, err = run_script("select_checks.py", "diff", "--base", "no-such-commit", "--repo", self.repo,
                                    env=self.env)
        self.assertEqual(code, 2, out + err)


if __name__ == "__main__":
    import unittest

    unittest.main()
