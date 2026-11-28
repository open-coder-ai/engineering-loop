"""Tests that each guard check catches its violation, spares correct work, and reports only what a change adds."""
import json
import unittest

from guard_fixtures import AWS, BIDI, GITHUB, TEST_URL, ZERO_WIDTH, ChangedFile, added, edited, hits


class Checks(unittest.TestCase):
    """Each check on files built in memory: its made-up violation, then the correct work it must leave alone."""

    def test_secret_pattern_catches_a_vendor_token_and_a_named_value(self):
        self.assertEqual(hits("secrets/credential-pattern", added("app.py", f'x = 1\naws = "{AWS}"\n')), [("app.py", 2)])
        self.assertEqual(hits("secrets/credential-pattern", added("app.py", f"t = '{GITHUB}'\n")), [("app.py", 1)])

    def test_secret_pattern_is_silent_on_the_test_url_with_the_fixture_marker_and_not_without_it(self):
        marked = f"url = {TEST_URL}  # guard-scan: fixture\n"
        self.assertEqual(hits("secrets/credential-pattern", added("tests/test_paths.py", marked)), [])
        self.assertEqual(hits("secrets/credential-pattern", added("tests/test_paths.py", f"url = {TEST_URL}\n")),
                         [("tests/test_paths.py", 1)])

    def test_a_file_marker_in_the_first_lines_spares_the_whole_file_and_a_late_one_does_not(self):
        early = f"# guard-scan: fixture-file\nurl = {TEST_URL}\naws = '{AWS}'\n"
        self.assertEqual(hits("secrets/credential-pattern", added("tests/data.py", early)), [])
        late = "x = 1\n" * 6 + "# guard-scan: fixture-file\n" + f"aws = '{AWS}'\n"
        self.assertEqual(len(hits("secrets/credential-pattern", added("tests/data.py", late))), 1)

    def test_secret_pattern_is_silent_on_references_and_placeholders(self):
        text = 'password = "${DB_PASSWORD}"\napi_key = os.environ["API_KEY"]\ntoken = "your-token-here"\npassword = getpass()\n'
        self.assertEqual(hits("secrets/credential-pattern", added("config.py", text)), [])

    def test_secret_file_name_catches_dotenv_keys_and_a_rename_to_one_and_spares_templates(self):
        change = [added(".env", "A=1\n"), added("deploy/id_rsa", "x\n"), added("keys/server.pem", "x\n"),
                  added(".env.example", "A=\n"), added("keys/id_ed25519.pub", "ssh-ed25519 x\n")]
        self.assertEqual(sorted(path for path, _ in hits("secrets/secret-file-name", *change)),
                         [".env", "deploy/id_rsa", "keys/server.pem"])
        self.assertEqual(hits("secrets/secret-file-name", ChangedFile(".env.local", "A=1\n", "A=1\n", "renamed", "config.txt")),
                         [(".env.local", 0)])

    def test_secret_file_name_does_not_report_a_secret_file_that_was_already_there(self):
        self.assertEqual(hits("secrets/secret-file-name", edited(".env", "A=1\n", "A=2\n")), [])
        self.assertEqual(hits("secrets/secret-file-name", ChangedFile(".env.bak", "A\n", "A\n", "renamed", ".env")), [])

    def test_unpinned_action_catches_a_tag_and_a_branch_and_an_image_without_a_digest(self):
        sha = "0123456789abcdef0123456789abcdef01234567"
        text = ("jobs:\n  a:\n    steps:\n      - uses: actions/checkout@v4\n      - uses: org/repo/.github/workflows/x.yml@main\n"
                f"      - uses: actions/setup-python@{sha} # v5\n      - uses: ./local\n      - uses: docker://alpine:3\n"
                f"      - uses: docker://alpine@sha256:{'ab' * 32}\n      - uses: actions/cache\n")
        self.assertEqual([line for _, line in hits("supply-chain/unpinned-action", added(".github/workflows/ci.yml", text))],
                         [4, 5, 8, 10])

    def test_unpinned_action_is_silent_on_an_ordinary_workflow_edit_and_on_other_files(self):
        sha = "0123456789abcdef0123456789abcdef01234567"
        old = "on: push\njobs:\n  a:\n    steps:\n      - uses: actions/checkout@v4\n      - run: make test\n"
        new = old.replace("make test", "make test lint").replace("on: push", "on: [push, pull_request]")
        self.assertEqual(hits("supply-chain/unpinned-action", edited(".github/workflows/ci.yml", old, new)), [])
        self.assertEqual(hits("supply-chain/unpinned-action", added("docs/how.md", "- uses: actions/checkout@v4\n")), [])
        bumped = new.replace("checkout@v4", "checkout@v5")
        self.assertEqual(hits("supply-chain/unpinned-action", edited(".github/workflows/ci.yml", old, bumped)),
                         [(".github/workflows/ci.yml", 5)])
        pinned = new.replace("checkout@v4", f"checkout@{sha}")
        self.assertEqual(hits("supply-chain/unpinned-action", edited(".github/workflows/ci.yml", old, pinned)), [])

    def test_install_script_catches_the_three_hooks_and_spares_other_scripts_and_a_plugin_json_edit(self):
        manifest = '{\n  "name": "x",\n  "scripts": {\n    "test": "jest",\n    "postinstall": "node setup.js"\n  }\n}\n'
        self.assertEqual(hits("supply-chain/install-script", added("web/package.json", manifest)), [("web/package.json", 5)])
        for name in ("preinstall", "install"):
            self.assertEqual(len(hits("supply-chain/install-script", added("package.json", json.dumps({"scripts": {name: "x"}})))), 1)
        quiet = json.dumps({"scripts": {"test": "jest", "build": "tsc", "prepublishOnly": "x", "preinstalled": "y"}})
        self.assertEqual(hits("supply-chain/install-script", added("package.json", quiet)), [])
        plugin_old, plugin_new = '{"name": "p", "version": "1.0.0"}\n', '{"name": "p", "version": "1.0.1"}\n'
        self.assertEqual(hits("supply-chain/install-script", edited(".claude-plugin/plugin.json", plugin_old, plugin_new)), [])
        self.assertEqual(hits("supply-chain/install-script", added("package.json", "not json {")), [("package.json", 1)])

    def test_a_lockfile_changed_without_its_manifest_is_reported_and_with_it_is_not(self):
        lock = edited("package-lock.json", "{}\n", '{"a": 1}\n')
        self.assertEqual(hits("supply-chain/lockfile-without-manifest", lock), [("package-lock.json", 0)])
        manifest = edited("package.json", "{}\n", '{"a": 1}\n')
        self.assertEqual(hits("supply-chain/lockfile-without-manifest", lock, manifest), [])
        self.assertEqual(hits("supply-chain/lockfile-without-manifest", edited("web/yarn.lock", "a\n", "b\n"), manifest),
                         [("web/yarn.lock", 0)])
        self.assertEqual(hits("supply-chain/lockfile-without-manifest", edited("Cargo.lock", "a\n", "b\n"),
                              edited("Cargo.toml", "a\n", "b\n")), [])
        self.assertEqual(hits("supply-chain/lockfile-without-manifest", manifest, edited("README.md", "a\n", "b\n")), [])

    def test_a_binary_lockfile_and_a_deleted_one_are_judged_by_the_change_not_the_text(self):
        binary = ChangedFile("bun.lockb", None, None, "modified", None, "binary")
        self.assertEqual(hits("supply-chain/lockfile-without-manifest", binary), [("bun.lockb", 0)])
        self.assertEqual(hits("supply-chain/lockfile-without-manifest", ChangedFile("Cargo.lock", "a\n", None, "deleted")), [])

    def test_invisible_char_catches_bidi_and_zero_width_and_spares_ordinary_non_ascii_text(self):
        text = f"x = 1\naccess = 'user{BIDI} // admin'\nname{ZERO_WIDTH}2 = 3\n"
        self.assertEqual([line for _, line in hits("text/invisible-character", added("a.py", text))], [2, 3])
        quiet = "caf\u00e9 \u65e5\u672c\u8a9e \U0001F600 \u0627\u0644\u0639\u0631\u0628\u064a\u0629 \u2014 \u2192\n"
        self.assertEqual(hits("text/invisible-character", added("a.md", quiet)), [])
        self.assertEqual(hits("text/invisible-character", added("a.txt", "\ufeffplain\n")), [])

    def test_unconditional_skips_are_reported_in_python_and_javascript_and_java(self):
        python = ("import unittest\n\nclass T(unittest.TestCase):\n    @unittest.skip('later')\n    def test_a(self):\n"
                  "        pass\n\n    @pytest.mark.skip\n    def test_b(self):\n        pass\n\n"
                  "    def test_c(self):\n        self.skipTest('no')\n        assert 1\n\n"
                  "    @pytest.mark.skip(reason='x')\n    def test_d(self):\n        pass\n")
        self.assertEqual([line for _, line in hits("tests/unconditional-skip", added("tests/test_a.py", python))],
                         [4, 8, 13, 16])
        script = "describe('a', () => {\n  it.skip('b', () => {});\n  xit('c', () => {});\n  it.only('d', () => {});\n})\n"
        self.assertEqual([line for _, line in hits("tests/unconditional-skip", added("src/a.test.js", script))], [2, 3])
        java = "class ATest {\n  @Disabled\n  void a() {}\n  @DisabledOnOs(OS.WINDOWS)\n  void b() {}\n}\n"
        self.assertEqual([line for _, line in hits("tests/unconditional-skip", added("src/ATest.java", java))], [2])

    def test_expected_failures_constant_conditions_and_other_spellings_are_reported(self):
        python = ("class T:\n    @unittest.expectedFailure\n    def test_a(self): pass\n"
                  "    @pytest.mark.xfail\n    def test_b(self): pass\n    @pytest.mark.xfail(reason='flaky')\n"
                  "    def test_c(self): pass\n    @mark.skip('x')\n    def test_d(self): pass\n"
                  "    @unittest.skipIf(True, 'x')\n    def test_e(self): pass\n    @skipUnless(False, 'x')\n"
                  "    def test_f(self): pass\n    @pytest.mark.skipif(True, reason='x')\n    def test_g(self): pass\n")
        self.assertEqual([line for _, line in hits("tests/unconditional-skip", added("tests/test_a.py", python))],
                         [2, 4, 6, 8, 10, 12, 14])
        quiet = ("class T:\n    @pytest.mark.xfail(sys.platform == 'win32', reason='x')\n    def test_a(self): pass\n"
                 "    @unittest.skipIf(IS_WINDOWS, 'x')\n    def test_b(self): pass\n")
        self.assertEqual(hits("tests/unconditional-skip", added("tests/test_b.py", quiet)), [])
        csharp = ('class FooTests {\n  [Fact(Skip = "later")]\n  public void A() {}\n  [Test, Ignore("x")]\n'
                  '  public void B() {}\n  [Ignore]\n  public void C() {}\n  [IgnoreDataMember]\n  public int D;\n'
                  '  [Fact]\n  public void E() {}\n}\n')
        self.assertEqual([line for _, line in hits("tests/unconditional-skip", added("src/FooTests.cs", csharp))],
                         [2, 4, 6])
        java = "class ATest {\n  @org.junit.jupiter.api.Disabled\n  void a() {}\n  @org.junit.Ignore\n  void b() {}\n}\n"
        self.assertEqual([line for _, line in hits("tests/unconditional-skip", added("src/ATest.java", java))], [2, 4])
        script = "it.failing('a', () => {});\nit['skip']('b', () => {});\ntest.failing.each([1])('c', () => {});\n"
        self.assertEqual([line for _, line in hits("tests/unconditional-skip", added("src/a.test.js", script))], [1, 2, 3])

    def test_conditional_skips_are_silent(self):
        python = ("import sys, unittest\n\nclass T(unittest.TestCase):\n    @unittest.skipIf(sys.platform == 'win32', 'posix')\n"
                  "    def test_a(self):\n        pass\n\n    @unittest.skipUnless(have(), 'x')\n    def test_b(self):\n        pass\n\n"
                  "    @pytest.mark.skipif(sys.version_info < (3, 12), reason='x')\n    def test_c(self):\n        pass\n\n"
                  "    def test_d(self):\n        if not shutil.which('bash'):\n            self.skipTest('bash and git are needed')\n"
                  "        try:\n            os.symlink(a, b)\n        except OSError:\n            self.skipTest('no symbolic links here')\n\n"
                  "    def test_e(self):\n        for item in items:\n            with open(item) as f:\n"
                  "                if f.read():\n                    pytest.skip('x')\n\n"
                  "    def test_f(self):\n        if cond: self.skipTest('x')\n\n"
                  "SYMLINKS = unittest.skipUnless(can_symlink(), 'no links')\n")
        self.assertEqual(hits("tests/unconditional-skip", added("tests/test_a.py", python)), [])
        script = "describe('a', () => {\n  it.skipIf(win)('b', () => {});\n  it('c', () => {});\n})\n"
        self.assertEqual(hits("tests/unconditional-skip", added("src/a.test.js", script)), [])

    def test_a_skip_in_a_file_that_is_not_a_test_and_a_skip_inside_a_helper_without_a_block_differ(self):
        self.assertEqual(hits("tests/unconditional-skip", added("docs/how.py", "@unittest.skip('x')\n")), [])
        helper = "def need_bash():\n    self.skipTest('x')\n"
        self.assertEqual(hits("tests/unconditional-skip", added("tests/helpers.py", helper)), [("tests/helpers.py", 2)])


class OnlyNew(unittest.TestCase):
    """A violation the change did not add is not reported; one it adds is, even beside an old one."""

    def test_a_violation_already_in_the_file_is_not_reported_when_the_change_adds_a_harmless_line(self):
        old = f'aws = "{AWS}"\nx = 1\n'
        self.assertEqual(hits("secrets/credential-pattern", edited("a.py", old, old + "y = 2\n")), [])

    def test_a_violation_that_only_moves_is_not_reported_and_a_second_copy_is(self):
        old = f'x = 1\naws = "{AWS}"\n'
        self.assertEqual(hits("secrets/credential-pattern", edited("a.py", old, "import os\n\n" + old)), [])
        self.assertEqual(hits("secrets/credential-pattern", edited("a.py", old, old + old)), [("a.py", 4)])

    def test_a_new_violation_beside_an_old_one_is_reported_alone(self):
        old = f'aws = "{AWS}"\n'
        self.assertEqual(hits("secrets/credential-pattern", edited("a.py", old, old + f't = "{GITHUB}"\n')), [("a.py", 2)])

    def test_a_deleted_file_reports_nothing_and_a_renamed_one_reports_only_what_the_rename_adds(self):
        self.assertEqual(hits("secrets/credential-pattern", ChangedFile("a.py", f'k = "{AWS}"\n', None, "deleted")), [])
        same = f'k = "{AWS}"\n'
        self.assertEqual(hits("secrets/credential-pattern", ChangedFile("b.py", same, same, "renamed", "a.py")), [])
        grown = same + f't = "{GITHUB}"\n'
        self.assertEqual(hits("secrets/credential-pattern", ChangedFile("b.py", same, grown, "renamed", "a.py")), [("b.py", 2)])

    def test_a_pre_existing_unconditional_skip_and_install_script_are_not_reported_when_the_file_is_edited(self):
        old = "class T:\n    @unittest.skip('x')\n    def test_a(self): pass\n"
        self.assertEqual(hits("tests/unconditional-skip", edited("tests/test_a.py", old, old + "# note\n")), [])
        before = '{"scripts": {"postinstall": "a"}}'
        self.assertEqual(hits("supply-chain/install-script", edited("package.json", before, before.replace("}}", ', "x": "y"}}'))), [])
        changed = before.replace('"a"', '"b"')
        self.assertEqual(len(hits("supply-chain/install-script", edited("package.json", before, changed))), 1)
