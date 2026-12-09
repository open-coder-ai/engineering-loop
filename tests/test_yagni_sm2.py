"""Tests for YAGNI SM2: task line counts and dependency manifests checked against the plan."""
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

from helpers import SCRIPTS, SYMLINKS, RepoCase, run_script, write

sys.path.insert(0, SCRIPTS)

import check_dependencies


def task_row(text, task="T01"):
    """Return the cells of the task's row in run-summary.md."""
    line = next(line for line in text.splitlines() if line.startswith(f"| {task} |"))
    return [cell.strip() for cell in line.strip("|").split("|")]


class RunSummaryLineCounts(RepoCase):
    """collect_run_summary.py records lines added and removed by a task's commits."""

    def setUp(self):
        """Create a spec folder outside the production repo."""
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.spec_dir = os.path.join(folder.name, "001-export")
        write(self.spec_dir, "spec.md", "# Spec 001: Export\n")

    def record_task(self, commit):
        """Record the build agent and one task event, returning the task event's result."""
        for kind in ("start", "agent"):
            code, out, err = run_script(
                "collect_run_summary.py", "record", self.spec_dir, kind, "--stage", "build",
                "--agent", "implementer-agent", "--task", "T01",
            )
            self.assertEqual(code, 0, out + err)
        return run_script(
            "collect_run_summary.py", "record", self.spec_dir, "task", "--task", "T01", "--path", "small",
            "--declared", "2", "--actual", "2", "--commit", commit, "--repo", self.repo,
        )

    def summary(self):
        """Write and read run-summary.md."""
        code, out, err = run_script("collect_run_summary.py", "write", self.spec_dir)
        self.assertEqual(code, 0, out + err)
        with open(os.path.join(self.spec_dir, "run-summary.md"), encoding="utf-8") as handle:
            return handle.read()

    def test_lines_added_and_removed_are_counted_separately_for_code_and_tests(self):
        write(self.repo, "src/old.py", "one\ntwo\n")
        write(self.repo, "tests/test_old.py", "old\n")
        self.commit("starting point")
        os.remove(os.path.join(self.repo, "src/old.py"))
        os.remove(os.path.join(self.repo, "tests/test_old.py"))
        write(self.repo, "src/new.py", "one\ntwo\nthree\n")
        write(self.repo, "tests/test_new.py", "one\ntwo\n")
        commit = self.commit("task work")

        code, out, err = self.record_task(commit)
        self.assertEqual(code, 0, out + err)
        text = self.summary()
        self.assertIn("Code lines added / removed", text)
        self.assertIn("Test lines added / removed", text)
        self.assertEqual(task_row(text)[1:], ["small", "2 / 2", "3 / 2", "2 / 1", "0", commit])

    def test_a_commit_that_cannot_be_diffed_is_unmeasured_not_zero(self):
        missing = "0" * 40
        code, out, err = self.record_task(missing)
        self.assertEqual(code, 0, out + err)
        row = task_row(self.summary())
        self.assertEqual((row[3], row[4]), ("unmeasured", "unmeasured"))


NAMING_SPELLINGS = (
    ("requirements", "requests", ("requests", "Requests", "REQUESTS", "requests==2.31.0", "requests-2.31.0", "requests-2.31.0.tar.gz")),
    ("requirements", "ruamel.yaml", ("ruamel.yaml", "ruamel_yaml", "ruamel-yaml", "Ruamel.YAML")),
    ("requirements", "python-dateutil", ("python-dateutil", "python_dateutil", "python.dateutil")),
    ("requirements", "pydantic", ("pydantic", "pydantic[email]", "pydantic==2.5", "pydantic>=2,<3")),
    ("requirements", "typing_extensions", ("typing_extensions", "typing-extensions", "Typing.Extensions")),
    ("package.json", "@scope/pkg", ("@scope/pkg", "@scope/pkg@1.2.3", "@scope/pkg^1.0", "@Scope/Pkg")),
    ("package.json", "left-pad", ("left-pad", "Left-Pad")),
    ("package.json", "lodash", ("lodash", "Lodash", "lodash@4.17.21")),
    ("package.json", "next", ("next", "NEXT", "next@14")),
    ("cargo.toml", "serde_json", ("serde_json", "serde-json", "Serde_JSON")),
    ("go.mod", "github.com/gorilla/mux", ("github.com/gorilla/mux", "mux", "github.com/gorilla/mux@v1.8.0", "GitHub.com/Gorilla/Mux",
                                       "gorilla/mux")),
    ("go.mod", "github.com/jackc/pgx/v5", ("github.com/jackc/pgx/v5", "jackc/pgx", "pgx", "pgx/v5", "jackc/pgx/v5")),
    ("go.mod", "golang.org/x/sync", ("golang.org/x/sync", "x/sync", "sync")),
    ("go.mod", "github.com/foo/bar/v3", ("github.com/foo/bar/v3", "github.com/foo/bar", "bar", "foo/bar", "github.com/foo/bar/v3")),
    ("go.mod", "github.com/foo/bar/v2", ("github.com/foo/bar/v2", "github.com/foo/bar", "bar", "foo/bar", "foo/bar/v2", "bar/v2")),
    ("go.mod", "github.com/foo/bar", ("github.com/foo/bar", "bar", "github.com/foo/bar/v1")),  # a /v1 folder
)

NAMING_TEMPLATES = (
    "Add {n}.", "- Add {n}", "Use `{n}`.", "Dependency: {n}", "{n}?", "should we add {n}?", "Why {n}?",
    "see https://pypi.org/project/{n}/", "see https://github.com/org/{n}", "see https://crates.io/crates/{n}",
    "see https://docs.rs/{n}/latest", "tools/{n}", "{n}’s API", "“{n}”", "‘{n}’", "{n}—a client", "{n}–a client",
    "{n}…", "{n}→httpx", "{n}/urllib3", "http/{n}", "{n}+urllib3", "(`{n}`)", "[{n}](https://example.invalid)",
    "| dependency | {n} |", "pip install {n}", "npm install {n}", "cargo add {n}", "go get {n}", "*{n}*", "**{n}**",
    "_{n}_", "{n}, axios and zod", "{n};", "{n}:", "'{n}'", '"{n}"', "<{n}>", "{n}!", "{n}.", "{n}\n", "\t{n}",
    "1. {n}", "# {n}", "> {n}", "{n} (new)", "[{n}]", "{n}==2.31", "{n}>=1", "{n}~=1.0", "{n}@1.2.3", "{n} v1.2.3",
    "{n}#readme", "{n}&co", "{n}|x", "uses {n} for HTTP", "depends on {n}", "requires {n} >= 2",
    "Approach: replace the hand-written client with {n}, keep the retry code", "No new dependency except {n}.",
    "Add {n}, then remove it again if the tests are slow.", "{n} (see 2.1)", "{n}\n- tests", "T01 — {n}",
)

# `name.attr` and joined forms: the rule reads these as a longer token, so they do not name the package.
NAME_ATTR_TEMPLATES = ("{n}.get()", "{n}.exceptions", "{n}.comments", "{n}-based", "{n}_session")

NON_NAMING = (
    ("requirements", "requests", ("request", "requests-mock", "grequests", "requestsx", "xrequests", "requests2",
                                  "requests-oauthlib", "requests-2", "requests-2.x", "requests.get()", "requests_toolbelt", "prequests", "")),
    ("requirements", "numpy", ("py", "numpydoc", "numpy2", "numpy-stubs", "pynumpy", "num")),
    ("requirements", "django", ("djangorestframework", "django-rest-framework", "django.contrib", "djang")),
    ("requirements", "toml", ("tomli", "toml-sort", "tomllib", "tomlkit")),
    ("requirements", "ruamel.yaml", ("ruamel", "yaml", "ruamel.yaml.comments", "ruamel.yaml.clib")),
    ("package.json", "lodash", ("lodash-es", "lodash.merge", "lodash4", "mylodash", "lodash_es")),
    ("package.json", "react", ("react-dom", "preact", "reactive", "react-dom/server", "reactjs")),
    ("package.json", "@scope/pkg", ("@other/pkg", "@scope/pkg-extra", "@scope/pkg.js", "scope/pkg", "pkg", "scope", "@scopes/pkg")),
    ("package.json", "pkg", ("@scope/pkg", "@other/pkg", "pkgs", "pkg-extra")),
    ("cargo.toml", "serde", ("serde_derive", "serde-json", "serde_json", "serdes", "deserde")),
    ("cargo.toml", "anyhow", ("anyhow-ext", "anyhows", "thiserror")),
    ("go.mod", "github.com/gorilla/mux", ("github.com/gorilla/muxer", "github.com/gorilla/handlers", "gorilla",
                                          "muxer", "github.com/other/muxer")),
    ("go.mod", "github.com/foo/bar/v2", ("v2", "v3", "github.com/foo/baz/v2", "github.com/foo/bar-extra", "foo")),
    # The same last element under another owner or another major version is another module.
    ("go.mod", "github.com/evil/mux", ("github.com/gorilla/mux", "gorilla/mux", "tools/mux", "x/y/mux")),
    ("go.mod", "evil.io/github.com/gorilla/mux", ("github.com/gorilla/mux", "x/gorilla/mux", "evil.io/gorilla/mux")),
    ("go.mod", "github.com/aws/aws-sdk-go", ("github.com/aws-aws/sdk-go", "aws-aws/sdk-go", "sdk-go", "aws")),
    ("go.mod", "github.com/aws-aws/sdk-go", ("github.com/aws/aws-sdk-go", "aws-sdk-go")),
    ("go.mod", "github.com/hashicorp-go/version", ("github.com/hashicorp/go-version",)),
    ("go.mod", "github.com/google-go/cmp", ("github.com/google/go-cmp",)),
    ("go.mod", "github.com/go/yaml/yaml", ("github.com/go-yaml/yaml",)),
    ("go.mod", "github.com/golang/jwt", ("github.com/golang-jwt/jwt/v5",)),
    ("go.mod", "gopkg.in/yaml/v3", ("gopkg.in/yaml.v3",)),
    ("go.mod", "github.com/foo/bar-baz", ("github.com/foo/bar/baz", "github.com/foo/bar_baz")),
    ("go.mod", "github.com/acme/tool", ("github.com/other/tool", "other/tool", "github.com/other/tools")),
    ("go.mod", "github.com/foo/bar/v3", ("bar/v2", "foo/bar/v2", "v2", "github.com/foo/bar/v2",
                                         "github.com/foo/bar/v1", "github.com/foo/bar/v4")),
    ("go.mod", "github.com/foo/bar", ("github.com/foo/bar/v2", "github.com/foo/bar/v3")),
    ("go.mod", "github.com/foo/bar/v2", ("github.com/foo/bar/v1", "github.com/foo/bar/v3")),
    ("package.json", "next", ("next-auth", "nextjs", "next.config", "next.js", "Next.js", "next-js", "next-14")),
    ("package.json", "highlight", ("highlight.js", "Highlight.js")),
    ("package.json", "chart", ("chart.js",)),
    ("package.json", "config", ("src/config.js", "config.js")),
    ("package.json", "babel-core", ("@babel/core", "babel", "babel_core", "babel.core")),
    ("package.json", "@babel/core", ("babel-core", "babel/core", "babel", "@babel-core")),
    ("package.json", "socket-io", ("socket.io", "socket_io")),
    ("package.json", "left-pad", ("left_pad", "left.pad", "left pad")),
    ("package.json", "node", ("node-7z", "node.js", "Node.js", "node-18", "node-v20")),
    ("package.json", "react", ("react-360", "react-3d-viewer", "react-18")),
    ("requirements", "base", ("base-64", "utf-8", "sha-256", "iso-8601")),
    ("requirements", "ruamel.yaml", ("ruamel yaml", "ruamel/yaml", "ruamel yaml clib")),
    ("package.json", "babel", ("@babel/core", "@babel/preset-env")),
    ("requirements", "requests", ("requests.Session", "requests.get", "requests-based", "requests-mock-2.1")),
    ("requirements", "pandas", ("pandas.DataFrame", "pandas-stubs")),
)
NON_NAMING_PROSE = ("", "Use no new dependency.", "The design needs a fast http client.", "No package is added.",
                    "See section 2 for the approach.", "Nothing to install.")


def naming_corpus():
    """Return (naming phrasings, non-naming entries) as (kind, name, plan) tuples for the plan-naming rule."""
    naming = [(kind, name, template.format(n=spelling))
              for kind, name, spellings in NAMING_SPELLINGS for spelling in spellings for template in NAMING_TEMPLATES
              # a Go tail is not a name when it follows `/` (it is then the tail of some other path)
              if not (kind == "go.mod" and ("/{n}" in template or "{n}/" in template)
                      and spelling.split("/")[0] != name.split("/")[0])]
    other = []
    for kind, name, lookalikes in NON_NAMING:
        for lookalike in lookalikes:
            other += [(kind, name, lookalike), (kind, name, "Add " + lookalike + ".")]
        other += [(kind, name, prose) for prose in NON_NAMING_PROSE]
    other += [(kind, name, template.format(n=spelling))
              for kind, name, spellings in NAMING_SPELLINGS if kind != "go.mod"  # a Go short form names it anyway
              for spelling in spellings[:1] for template in NAME_ATTR_TEMPLATES]
    return naming, other


class DependencyManifests(RepoCase):
    """select_checks.py diff refuses an added package its task and approach do not name."""

    def setUp(self):
        """Put the plan outside the production repo and isolate the loop configuration."""
        super().setUp()
        write(self.repo, "package.json", "{}\n")
        self.base = self.commit("an empty dependency manifest")
        self.specs, self.project = self.specs_repo()
        self.env = {"ENGINEERING_LOOP_SPECS": "", "ENGINEERING_LOOP_HOME": os.path.join(self.specs, ".none")}

    def plan_for(self, path, package=None):
        """Write a plan whose approach names package only when one is given."""
        mention = f"Use `{package}` for the export work." if package else "Use no new dependency."
        text = f"""# Plan 001: Export

## Approach
### 2.1 Dependency choice
{mention}

## Tasks
### T01: dependency
- Requirements: R1 · Approach sections: [2.1] · After: none
- Do: add the dependency the approach names
- Done when: tests pass
- Test files: none · Interfaces: none
- Sizing: files [1: {path}] · module [.] · public interface [no] · data or migration [no] · config or CI [no] → [small]
- Risk: normal · Checks: dependencies
"""
        return write(self.project, "001-export/plan.md", text)

    def diff(self):
        """Run the diff check against the working tree."""
        return run_script(
            "select_checks.py", "diff", "--base", self.base, "--repo", self.repo,
            "--plan", os.path.join(self.project, "001-export/plan.md"), "--task", "T01", env=self.env,
        )

    commit_mode = False

    def advance(self):
        """Make the current state the new base, committing only when something changed."""
        self.base = self.commit("keep it") if self.git("status", "--porcelain") else self.git("rev-parse", "HEAD")

    def test_name_status_output_ends_with_a_nul_and_is_read_whole(self):
        """git diff -z ends its output with a NUL; the trailing empty field must not be read as a path."""
        write(self.repo, "old/package.json", '{"dependencies": {"one": "1"}}\n')
        base = self.commit("a manifest")
        os.makedirs(os.path.join(self.repo, "web"))
        self.git("mv", "old/package.json", "web/package.json")
        write(self.repo, "requirements.txt", "two\n")
        head = self.commit("a rename and an addition")
        renames, added, deleted = check_dependencies.manifest_move_info(self.repo, base, head)
        self.assertEqual((renames, added, deleted), ({"web/package.json": "old/package.json"}, {"requirements.txt"}, set()))

    def test_an_unexpected_exception_exits_cannot_check_never_undeclared(self):
        import contextlib
        import io

        import select_checks
        self.plan_for("package.json", "named-package")
        write(self.repo, "package.json", '{"dependencies": {"named-package": "1"}}\n')
        argv = ["diff", "--base", self.base, "--repo", self.repo,
                "--plan", os.path.join(self.project, "001-export/plan.md"), "--task", "T01"]
        output = io.StringIO()
        with mock.patch.dict(os.environ, self.env), \
                mock.patch.object(check_dependencies, "check_manifests", side_effect=RuntimeError("boom")), \
                contextlib.redirect_stdout(output):
            code = select_checks.main(argv)
        self.assertEqual(code, 2, output.getvalue())
        self.assertIn("CANNOT CHECK", output.getvalue())
        self.assertIn("RuntimeError: boom", output.getvalue())
        with mock.patch.object(check_dependencies, "parse_dependencies", side_effect=KeyError("pnpm")):
            undeclared, cannot, checked, _notes = check_dependencies.check_manifests(
                self.repo, self.base, None, ["package.json"], "## Tasks\n", "T01")
        self.assertEqual((undeclared, checked), ([], []))
        self.assertEqual(cannot[0][0], "package.json")
        self.assertIn("KeyError", cannot[0][1])

    def test_a_pnpm_key_without_overrides_is_read(self):
        self.assertEqual(
            check_dependencies.parse_dependencies("package.json", '{"pnpm": {"onlyBuiltDependencies": ["x"]}}'), set())
        self.plan_for("package.json")
        write(self.repo, "package.json", '{"pnpm": {"onlyBuiltDependencies": ["x"]}}\n')
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("Traceback", out + err)

    def test_requires_python_is_not_an_unread_dependency_section(self):
        notes = []
        text = '[project]\nrequires-python = ">=3.9"\ndependencies = ["named-package"]\n'
        if check_dependencies.tomllib is None:
            self.skipTest("needs tomllib")
        self.assertEqual(check_dependencies.parse_dependencies("pyproject.toml", text, notes), {"named-package"})
        self.assertEqual(notes, [])

    def test_known_manifests_the_checker_does_not_read_are_never_silent(self):
        names = [
            "setup.py", "setup.cfg", "tox.ini", "environment.yml", "composer.json", "deno.json", "go.work",
            "Pipfile", "app/App.csproj", "pixi.toml", "mix.exs", "pubspec.yaml", "Package.swift", "conanfile.txt",
        ]
        for name in names:
            with self.subTest(name=name):
                self.plan_for(name)
                write(self.repo, name, "something new\n")
                code, out, err = self.diff()
                self.assertEqual(code, 0, out + err)
                self.assertIn(f"not checked: {name}:", out)
                self.assertNotIn("every added package is named", out)
                self.advance()

    def test_requirements_variants_are_read_with_the_requirements_reader(self):
        names = ["requirements/dev.txt", "dev-requirements.txt", "constraints.txt", "requirements.in",
                 "reqs/test-requirements.in", "requirements-dev.txt"]
        for name in names:
            with self.subTest(name=name):
                self.plan_for(name)
                write(self.repo, name, "other-package==1\n")
                code, out, err = self.diff()
                self.assertEqual(code, 1, out + err)
                self.assertIn(f"UNDECLARED dependency in {name}: other-package", out)
                self.advance()

    def test_nested_package_json_overrides_are_walked(self):
        text = '{"overrides": {"a": {"b": "npm:evilpkg@1", "c": {"d": "npm:@s/deep@2"}}}}'
        self.assertEqual(check_dependencies.parse_dependencies("package.json", text),
                         {"a", "evilpkg", "c", "@s/deep"})
        self.plan_for("package.json", "a")
        write(self.repo, "package.json", text + "\n")
        code, out, err = self.diff()
        self.assertEqual(code, 1, out + err)
        self.assertIn("UNDECLARED dependency in package.json: evilpkg", out)

    def test_untracked_manifests_in_build_folders_are_not_silent(self):
        for name in ("dist/package.json", "build/requirements.txt", "target/Cargo.toml"):
            with self.subTest(name=name):
                self.plan_for(name)
                write(self.repo, ".gitignore", "")
                write(self.repo, name, '{"dependencies": {"other-package": "1"}}\n' if name.endswith("json") else "x\n")
                code, out, err = self.diff()
                if self.commit_mode:
                    self.assertIn(f"{name}", out)  # committed files are all in the diff, so the manifest is read
                else:
                    self.assertEqual(code, 0, out + err)
                    self.assertIn(f"not checked: {name}:", out)
                self.assertNotIn("every added package is named", out)
                os.remove(os.path.join(self.repo, name))
                self.advance()

    def test_a_package_that_is_an_ordinary_word_in_the_plan_passes_as_a_known_limit(self):
        """Accepted limit: a package named like a plan word ("new") passes when the plan uses the word."""
        self.plan_for("requirements.txt")
        write(self.repo, "requirements.txt", "new\n")
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        self.assertIn("checked: requirements.txt: every added package is named in T01", out)
        write(self.repo, "requirements.txt", "unmentioned-package\n")
        code, out, err = self.diff()
        self.assertEqual(code, 1, out + err)
        self.assertIn("UNDECLARED dependency in requirements.txt: unmentioned-package", out)
        self.assertNotIn("every added package is named", out)

    def test_plan_naming_forms(self):
        """The whole-token rule: ordinary phrasings name a package; absent, longer or other-scope names do not."""
        names = check_dependencies.plan_names
        for kind, name, plan in (
                ("package.json", "lodash", "Add lodash."),
                ("package.json", "lodash", "- Do: Add lodash, axios and zod."),
                ("package.json", "zod", "- Do: Add lodash, axios and zod."),
                ("package.json", "lodash", "Add the lodash package to the project."),
                ("requirements", "requests", "depends on Requests>=2"),
                ("requirements", "requests", "depends on Requests&gt;=2"),
                ("requirements", "requests", "Add requests==2.31"),
                ("package.json", "lodash", "Dependency: lodash"),
                ("package.json", "lodash", "Dependency:lodash"),
                ("package.json", "react", "Use React for the UI."),
                ("package.json", "lodash", "Add\n- lodash"),
                ("package.json", "lodash", "*lodash*"),
                ("package.json", "lodash", "_lodash_"),
                ("package.json", "lodash", "[lodash](https://example.invalid/lodash)"),
                ("package.json", "lodash", "Add `lodash@4.17.21`."),
                ("cargo.toml", "anyhow", "Use anyhow crate"),
                ("requirements", "typing_extensions", "Add typing-extensions."),
                ("requirements", "typing-extensions", "Add typing_extensions."),
                ("requirements", "uvicorn", "Add uvicorn[standard]."),
                ("package.json", "@scope/pkg", "Add @scope/pkg@1.2.3."),
                ("go.mod", "github.com/acme/tool", "Add github.com/acme/tool."),
                ("go.mod", "github.com/acme/tool", "Add tool."),
                ("go.mod", "github.com/foo/bar/v2", "Add bar."),
                ("go.mod", "github.com/foo/bar/v2", "Add github.com/foo/bar."),
                ("go.mod", "github.com/foo/bar/v3", "Add github.com/foo/bar."),  # no suffix: any major version
                ("go.mod", "github.com/foo/bar", "Add github.com/foo/bar/v1."),  # a /v1 folder is the unsuffixed module
                ("go.mod", "github.com/foo/bar/v3", "Add github.com/foo/bar/v3."),
                ("requirements", "ruamel.yaml", "Add ruamel_yaml."),  # PEP 503: '-', '_' and '.' are one
                ("cargo.toml", "serde_json", "Add serde-json."),
                # a Go plan mention of the tail of the path names the module (owner/repo, x/sync, pgx/v5)
                ("go.mod", "github.com/gorilla/mux", "Use gorilla/mux"),
                ("go.mod", "github.com/jackc/pgx/v5", "Use pgx/v5"),
                ("go.mod", "github.com/jackc/pgx/v5", "Use jackc/pgx."),
                ("go.mod", "golang.org/x/sync", "Use x/sync"),
                ("go.mod", "golang.org/x/sync", "Use golang.org/x/sync/errgroup."),
                ("go.mod", "github.com/foo/bar/v2", "Add foo/bar/v2."),
                ("go.mod", "github.com/foo/bar/v3", "Add foo/bar."),  # no /vN: any major version
                ("requirements", "requests", "Pin requests-2.31.0."),  # a name and a dotted version
                ("requirements", "requests", "Fetch requests-2.31.0.tar.gz."),
                ("requirements", "requests", "Pin requests==2.31 and requests@2."),
                ("requirements", "requests", "Add requests?"),
                ("requirements", "requests", "Add tools/requests."),
                ("package.json", "@scope/pkg", "Add @scope/pkg^1.0.")):
            self.assertTrue(names(kind, name, plan), (kind, name, plan))
        for kind, name, plan in (
                ("package.json", "lodash", "Add axios."),  # absent from the plan
                ("package.json", "lodash", ""),
                ("requirements", "requests", "Add flask and click."),
                ("cargo.toml", "serde", "Use anyhow."),
                ("package.json", "lodash", "Add lodash-es."),  # only a substring of a longer token
                ("package.json", "lodash", "Add mylodash."),
                ("requirements", "requests", "Add requests-oauthlib."),
                ("requirements", "named-package", "Use named-package.evil."),
                ("package.json", "pkg", "Add @scope/pkg."),  # wrong npm scope, both directions
                ("package.json", "@scope/pkg", "Add pkg."),
                ("package.json", "@scope/pkg", "Add @other/pkg."),
                ("go.mod", "github.com/acme/tool", "Add github.com/other/tool."),  # same last element, other owner
                ("go.mod", "github.com/acme/tool", "Add github.com/other/tools."),  # different last element
                ("go.mod", "github.com/evil/mux", "Add github.com/gorilla/mux."),
                ("go.mod", "github.com/evil/mux", "Use gorilla/mux"),
                ("go.mod", "github.com/foo/bar/v3", "Add bar/v2."),  # a tail with a version is not a name
                ("go.mod", "github.com/foo/bar/v3", "Add github.com/foo/bar/v2."),  # a /vN plan path names only that major
                ("go.mod", "github.com/foo/bar", "Add github.com/foo/bar/v2."),
                ("go.mod", "github.com/foo/bar/v2", "Add github.com/foo/bar/v1."),
                ("go.mod", "github.com/foo/bar/v3", "Add foo/bar/v2."),
                # a full path must equal the manifest path, separators and all
                ("go.mod", "evil.io/github.com/gorilla/mux", "Add github.com/gorilla/mux."),
                ("go.mod", "github.com/aws/aws-sdk-go", "Add github.com/aws-aws/sdk-go."),
                ("go.mod", "github.com/aws-aws/sdk-go", "Add github.com/aws/aws-sdk-go."),
                ("go.mod", "github.com/hashicorp-go/version", "Add github.com/hashicorp/go-version."),
                ("go.mod", "github.com/google-go/cmp", "Add github.com/google/go-cmp."),
                ("go.mod", "github.com/go/yaml/yaml", "Add github.com/go-yaml/yaml."),
                ("go.mod", "github.com/golang/jwt", "Add github.com/golang-jwt/jwt/v5."),
                ("go.mod", "gopkg.in/yaml/v3", "Add gopkg.in/yaml.v3."),
                ("go.mod", "github.com/foo/bar-baz", "Add github.com/foo/bar/baz."),
                ("go.mod", "github.com/evil/mux", "Use gorilla/mux"),  # the same last element under another owner
                ("go.mod", "github.com/gorilla/mux", "Use evil/mux"),
                ("go.mod", "github.com/attacker/x/sync", "Use x/sync errgroup."),  # a tail from the middle of the path
                ("go.mod", "github.com/foo/a/b/c", "Use b/c."),
                ("go.mod", "evil.io/github.com/gorilla/mux", "Use gorilla/mux"),  # not the tail right after the host
                ("go.mod", "github.com/foo/a/b/c", "Use a/b/c."),
                ("go.mod", "github.com/jackc/pgx/v5", "Use pgx/v4"),  # a plan /vN names only that major version
                ("go.mod", "github.com/gorilla/mux", "Use https://evil.example/gorilla/mux/x"),  # beside a slash
                ("go.mod", "go.uber.org/zap", "See https://github.com/uber-go/zap."),  # a vanity path named by its repo
                ("go.mod", "github.com/gorilla/mux", "Use mux/v2."),
                # a file name or brand ending in .js is not the package of that stem
                ("package.json", "highlight", "Add highlight.js."),
                ("package.json", "chart", "Add chart.js."),
                ("package.json", "config", "Read the port in src/config.js."),
                ("package.json", "next", "Use Next.js."),
                ("package.json", "@scope/pkg", "Add @scope/pkg.js."),
                # npm names that differ by separator or scope are other packages
                ("package.json", "babel-core", "Add @babel/core."),
                ("package.json", "babel", "Add @babel/core."),
                ("package.json", "socket-io", "Add socket.io."),
                ("package.json", "left-pad", "Add left_pad."),
                ("package.json", "@scope/pkg", "Add scope/pkg."),
                ("package.json", "node", "Add node-7z."),  # a hyphen and a digit is not a version
                ("package.json", "react", "Add react-360."),
                ("requirements", "requests", "Add requests-2."),  # a hyphen and one number is not a version
                ("requirements", "requests", "Add requests-2.x."),
                ("requirements", "ruamel.yaml", "Add ruamel yaml."),
                ("requirements", "requests", "Add requests.get."),
                ("requirements", "pandas", "Add pandas.DataFrame."),
                ("go.mod", "github.com/foo/bar/v2", "Add v2."),  # a version suffix names nothing
                ("package.json", "@scope/pkg", "Add scope."),
                ("requirements", "requests", "Add requests.get() calls."),  # name.attr reads as a longer token
                ("requirements", "requests", "Add requests-mock."),
                ("go.mod", "github.com/acme/tool", "Add github.com/acme/other."),
                ("go.mod", "github.com/acme/tool", "Add tools.")):
            self.assertFalse(names(kind, name, plan), (kind, name, plan))
        # Accepted limits, pinned as current behaviour: an ordinary word passes, a negation is not read.
        self.assertTrue(names("requirements", "new", "Use no new dependency."))
        self.assertTrue(names("package.json", "lodash", "Do not add lodash."))
        # More accepted limits: a bare common Go word; look-alike letters and zero-width characters do not match.
        self.assertTrue(names("go.mod", "golang.org/x/net", "The service needs a net connection."))
        self.assertTrue(names("go.mod", "github.com/gorilla/mux", "Use the standard library mux."))
        # The tail right after the host names a module whatever its host: `owner/repo` cannot tell hosts apart.
        self.assertTrue(names("go.mod", "evil.io/gorilla/mux", "Use gorilla/mux"))
        self.assertFalse(names("requirements", "requests", "Add ｒｅｑｕｅｓｔｓ."))  # fullwidth letters do not match
        self.assertFalse(names("requirements", "requests", "Add req\u200buests."))  # a zero-width space inside the name

    def test_the_naming_rule_on_a_large_corpus_refuses_no_naming_phrasing_and_passes_only_the_accepted_limits(self):
        """Over 600 naming phrasings all name their package; over 200 non-naming entries pass only as accepted limits."""
        naming, other = naming_corpus()
        self.assertGreaterEqual(len(naming), 600)
        self.assertGreaterEqual(len(other), 200)
        refused = [case for case in naming if not check_dependencies.plan_names(*case)]
        self.assertEqual(refused, [], f"{len(refused)} of {len(naming)} naming phrasings refused")
        wrong = [case for case in other if check_dependencies.plan_names(*case)]
        self.assertEqual(wrong, [], f"{len(wrong)} of {len(other)} non-naming entries passed")
        for case in other:
            self.assertFalse(check_dependencies.plan_names(*case), case)
        # The two accepted limits are the only ordinary passes.
        self.assertTrue(check_dependencies.plan_names("requirements", "requests", "the user requests a retry"))
        self.assertTrue(check_dependencies.plan_names("package.json", "lodash", "Do not add lodash."))

    def test_a_manifest_that_is_not_a_regular_file_is_not_checked_and_says_why(self):
        if not hasattr(os, "mkfifo") or self.commit_mode:
            self.skipTest("needs a FIFO and the working-tree mode")
        self.plan_for("package.json")
        os.mkfifo(os.path.join(self.repo, "requirements.txt"))  # git cannot list a FIFO, tracked or not
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        self.assertIn("not checked: requirements.txt: not a regular file", out)
        self.assertNotIn("every added package is named", out)

    @staticmethod
    def cpu_seconds(work, repeats=3):
        """Return the least CPU time of a few runs of work(), so a noisy neighbour does not decide a growth test."""
        best = None
        for _ in range(repeats):
            started = time.process_time()
            work()
            best = min(best, time.process_time() - started) if best is not None else time.process_time() - started
        return best

    def assertLinear(self, work_for, small, label):
        """Assert that 4x the input takes under 8x the CPU time (a growth bound, not a wall-clock limit)."""
        small_time = self.cpu_seconds(work_for(small))
        large_time = self.cpu_seconds(work_for(4 * small))
        self.assertLess(large_time, 8 * max(small_time, 0.002), f"{label}: {small_time:.3f}s then {large_time:.3f}s")

    def test_a_go_module_path_of_forty_thousand_elements_is_linear_not_quadratic(self):
        def work_for(count):
            path = "/".join(["a"] * count)
            return lambda: (check_dependencies.plan_names("go.mod", path, "No new dependency."),
                            check_dependencies.plan_names("go.mod", "github.com/foo/" + path, "Add github.com/foo/a."))
        self.assertLinear(work_for, 10000, "a long Go path")
        self.assertFalse(check_dependencies.plan_names("go.mod", "/".join(["a"] * 40000), "No new dependency."))
        self.plan_for("go.mod")
        write(self.repo, "go.mod", "module m\n\nrequire " + "/".join(["a"] * 40000) + " v1.0.0\n")
        code, out, err = self.diff()
        self.assertEqual(code, 2, out + err)
        self.assertIn("go.mod has a line over 8192 characters", out)
        write(self.repo, "go.mod", "module m\n\nrequire " + "/".join(["a"] * 400) + " v1.0.0\n")
        code, out, err = self.diff()
        self.assertEqual(code, 1, out + err)
        self.assertIn("UNDECLARED dependency in go.mod:", out)

    def test_a_very_long_name_is_not_checked_and_says_why(self):
        self.plan_for("requirements.txt", "named-only")
        write(self.repo, "requirements.txt", "p" * 999000 + "==1\n")
        code, out, err = self.diff()
        self.assertEqual(code, 2, out + err)
        self.assertIn("has a package name over 1024 characters", out)
        write(self.repo, "go.mod", "module m\n\nrequire " + "x" * 900000 + " v1.0.0\n")
        code, out, err = self.diff()
        self.assertEqual(code, 2, out + err)
        self.assertIn("go.mod has a line over 8192 characters", out)

    def test_sixty_thousand_added_names_end_to_end_are_undeclared_not_cannot_check(self):
        self.plan_for("requirements.txt", "named-only")
        write(self.repo, "requirements.txt", "".join(f"pkg-{number}==1\n" for number in range(60000)))
        code, out, err = self.diff()
        self.assertEqual(code, 1, out + err)
        self.assertIn("UNDECLARED dependency: 59950 more packages not shown (first 50 listed, 60000 in all)", out)
        self.assertNotIn("CANNOT CHECK", out)
        self.plan_for("requirements.txt", "pkg " * 20)  # the plan repeats the first word of every name
        code, out, err = self.diff()
        self.assertEqual(code, 1, out + err)
        self.assertNotIn("CANNOT CHECK", out)

    def test_many_names_against_a_plan_that_repeats_their_first_word_grow_linearly(self):
        def work_for(count):
            plan = " ".join(["test"] * 500) + " filler"
            names = [f"test-{number}" for number in range(count)]
            return lambda: [check_dependencies.python_plan_names(name, plan) for name in names]
        self.assertLinear(work_for, 5000, "names sharing a first word")
        self.assertLinear(lambda count: (lambda: [check_dependencies.python_plan_names(f"pkg-{number}", "pkg " * 50)
                                                  for number in range(count)]), 5000, "names, plan words repeated")

    def test_a_plan_with_too_many_candidate_matches_cannot_be_checked(self):
        plan = "test-1 " * 1000
        names = [f"test-1-{number}" for number in range(2000)]  # every name shares its first two words with the plan
        check_dependencies.LOOKUP_BUDGET[0] = 100000
        try:
            with self.assertRaises(check_dependencies.CannotCheck):
                for name in names:
                    check_dependencies.python_plan_names(name, plan)
        finally:
            check_dependencies.LOOKUP_BUDGET[0] = None

    def test_a_package_first_added_from_a_git_or_url_source_is_not_silent(self):
        self.plan_for("package.json", "lodash")
        for path, text in (
                ("package.json", '{"dependencies": {"lodash": "github:evil/lodash"}}\n'),
                ("package.json", '{"dependencies": {"lodash": "git+ssh://git@evil.example/lodash.git"}}\n'),
                ("requirements.txt", "lodash @ https://evil.example/lodash.whl\n"),
                ("requirements.txt", "git+https://evil.example/x.git#egg=lodash\n")):
            write(self.repo, path, text)
            code, out, err = self.diff()
            self.assertEqual(code, 0, out + err)
            self.assertIn(f"not checked: {path}: lodash is added from", out)
            self.assertNotIn(f"checked: {path}: every added package is named", out)
            os.remove(os.path.join(self.repo, path))
            self.advance()

    def test_an_undeclared_line_prints_the_exact_string_to_write_in_the_plan(self):
        self.plan_for("package.json", "lodash")
        write(self.repo, "package.json", '{"dependencies": {"left-pad": "1.0.0"}}\n')
        code, out, err = self.diff()
        self.assertEqual(code, 1, out + err)
        self.assertIn("UNDECLARED dependency in package.json: left-pad is not named in the plan for T01; "
                      "write `left-pad` exactly in the task line or its approach", out)

    def test_the_undeclared_list_is_cut_at_fifty_with_a_count(self):
        self.plan_for("requirements.txt", "named-only")
        write(self.repo, "requirements.txt", "".join(f"pkg-{number}==1\n" for number in range(120)))
        code, out, err = self.diff()
        self.assertEqual(code, 1, out + err)
        self.assertEqual(out.count("UNDECLARED dependency in requirements.txt:"), 50)
        self.assertIn("UNDECLARED dependency: 70 more packages not shown (first 50 listed, 120 in all)", out)

    def test_the_success_line_names_only_the_files_it_covers(self):
        self.plan_for("package.json", "named-package")
        write(self.repo, "package.json", '{"dependencies": {"named-package": "1.0.0"}}\n')
        write(self.repo, "Project.toml", "[deps]\nUnnamedPkg = \"1\"\n")
        write(self.repo, "MODULE.bazel", 'bazel_dep(name = "unnamed", version = "1")\n')
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        self.assertIn("checked: package.json: every added package is named in T01", out)
        for name in ("Project.toml", "MODULE.bazel"):
            self.assertIn(f"not checked: {name}:", out)
            self.assertNotIn(f"checked: package.json, {name}", out)

    def test_the_known_manifest_file_lists_the_files_it_should(self):
        for name in ("Project.toml", "MODULE.bazel", "Chart.yaml", "build.zig.zon", "gleam.toml", "dune-project",
                     "foo.opam", "DESCRIPTION", "packages.lock.json", "mise.toml", "package.json5", "jsr.json",
                     "importmap.json", "WORKSPACE"):
            self.assertTrue(check_dependencies.unparsed_manifest_reason(name), name)
        for name in ("Dockerfile", ".pre-commit-config.yaml", ".github/workflows/ci.yml"):
            self.assertFalse(check_dependencies.unparsed_manifest_reason(name), name)

    def test_a_changed_source_of_an_existing_name_is_not_silent(self):
        if check_dependencies.tomllib is None:
            self.skipTest("needs tomllib")
        for path, old, new in (
                ("requirements.txt", "evilpkg==1.0\n", "evilpkg @ https://example.invalid/evilpkg.whl\n"),
                ("pyproject.toml", '[project]\ndependencies = ["evilpkg>=1"]\n',
                 '[project]\ndependencies = ["evilpkg @ https://example.invalid/e.whl"]\n'),
                ("Cargo.toml", '[dependencies]\nevilpkg = "1"\n',
                 '[dependencies]\nevilpkg = { git = "https://example.invalid/e.git" }\n')):
            with self.subTest(path=path):
                write(self.repo, path, old)
                self.base = self.commit(f"registry {path}")
                self.plan_for(path)
                write(self.repo, path, new)
                code, out, err = self.diff()
                self.assertEqual(code, 0, out + err)
                self.assertIn(f"not checked: {path}: source of evilpkg changed", out)
                self.assertNotIn(f"checked: {path}: every added package is named", out)
                os.remove(os.path.join(self.repo, path))
                self.advance()

    def test_attached_short_options_are_not_skipped(self):
        notes = []
        self.assertEqual(check_dependencies.parse_requirements("-rother.txt\n", notes, "r.txt"), set())
        self.assertEqual(notes, ["r.txt: included requirements -rother.txt"])
        text = "-egit+https://example.invalid/r.git#egg=evilpkg\n"
        self.assertEqual(check_dependencies.parse_requirements(text, [], "r.txt"), {"evilpkg"})

    def test_package_source_options_are_not_silent(self):
        for line in ("--extra-index-url https://example.invalid/simple", "-f https://example.invalid/wheels",
                     "--trusted-host example.invalid", "--index-url=https://example.invalid/simple",
                     "-ihttps://example.invalid/simple", "--find-links=wheels"):
            with self.subTest(line=line):
                notes = []
                self.assertEqual(check_dependencies.parse_requirements(line + "\n", notes, "r.txt"), set())
                self.assertEqual(len(notes), 1, notes)
                self.assertIn("r.txt: package source option", notes[0])

    def test_a_same_name_source_swap_is_not_silent(self):
        write(self.repo, "package.json", '{"dependencies": {"evilpkg": "^1.0.0"}}\n')
        self.base = self.commit("a registry package")
        self.plan_for("package.json")
        write(self.repo, "package.json", '{"dependencies": {"evilpkg": "github:attacker/evilpkg"}}\n')
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        self.assertIn("not checked: package.json: evilpkg now comes from github:attacker/evilpkg", out)
        self.assertNotIn("every added package is named", out)

    def test_a_cibuildwheel_build_command_is_not_silent(self):
        if check_dependencies.tomllib is None:
            self.skipTest("needs tomllib")
        notes = []
        text = '[tool.cibuildwheel]\nbefore-build = "pip install evilpkg"\n'
        check_dependencies.parse_dependencies("pyproject.toml", text, notes)
        self.assertEqual(notes, ["pyproject.toml: section tool.cibuildwheel.before-build not read"])

    def test_a_revision_that_looks_like_an_option_is_not_passed_to_git_as_one(self):
        self.plan_for("package.json")
        target = os.path.join(self.repo, "leaked.txt")
        for extra in (["--base=--output=" + target], ["--base", self.base, "--head=--output=" + target]):
            code, out, err = run_script(
                "select_checks.py", "diff", *extra, "--repo", self.repo,
                "--plan", os.path.join(self.project, "001-export/plan.md"), "--task", "T01", env=self.env)
            self.assertFalse(os.path.exists(target), extra)
            self.assertNotEqual(code, 0, out + err)

    def test_an_added_package_the_plan_does_not_name_is_refused(self):
        self.plan_for("package.json", "named-package")
        write(self.repo, "package.json", '{"dependencies": {"other-package": "1.0.0"}}\n')
        code, out, err = self.diff()
        self.assertEqual(code, 1, out + err)
        self.assertIn("UNDECLARED dependency in package.json: other-package is not named in the plan for T01", out)

    def test_an_added_package_the_approach_names_passes(self):
        self.plan_for("package.json", "named-package")
        write(self.repo, "package.json", '{"dependencies": {"named-package": "1.0.0"}}\n')
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        self.assertIn("every added package is named in T01", out)

    def test_a_manifest_with_no_added_package_passes(self):
        self.plan_for("package.json", "named-package")
        write(self.repo, "package.json", '{"scripts": {"test": "true"}}\n')
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        self.assertIn("every added package is named in T01", out)

    def test_a_removed_package_passes_even_when_the_plan_does_not_name_it(self):
        write(self.repo, "package.json", '{"dependencies": {"old-package": "1.0.0"}}\n')
        self.base = self.commit("a package already present")
        self.plan_for("package.json")
        write(self.repo, "package.json", "{}\n")
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        self.assertIn("every added package is named in T01", out)

    def test_a_manifest_that_cannot_be_parsed_is_refused_as_cannot_check(self):
        self.plan_for("package.json", "named-package")
        write(self.repo, "package.json", '{"dependencies": \n')
        code, out, err = self.diff()
        self.assertEqual(code, 2, out + err)
        self.assertIn("dependency check CANNOT CHECK package.json:", out)
        self.assertNotIn("Traceback", out + err)

    def test_a_hostile_manifest_neither_crashes_nor_hangs_the_check(self):
        huge = "{" + " " * 1000001 + "}"
        deep = '{"dependencies": ' + '{"x": ' * 100 + "0" + "}" * 100 + "}\n"
        invalid_utf8 = b'{"dependencies": {"named-package": "\xff"}}\n'
        for name, content in (("huge", huge), ("deeply nested", deep), ("invalid UTF-8", invalid_utf8)):
            with self.subTest(name=name):
                self.plan_for("package.json", "named-package")
                path = os.path.join(self.repo, "package.json")
                if isinstance(content, bytes):
                    with open(path, "wb") as handle:
                        handle.write(content)
                else:
                    write(self.repo, "package.json", content)
                started = time.monotonic()
                code, out, err = self.diff()
                elapsed = time.monotonic() - started
                self.assertLess(elapsed, 5, name)
                self.assertEqual(code, 2, out + err)
                self.assertIn("dependency check CANNOT CHECK package.json:", out)
                self.assertNotIn("Traceback", out + err)
                os.remove(path)
                self.git("restore", "--source=HEAD", "--", "package.json")

    def test_each_manifest_format_is_parsed_in_its_own_format(self):
        cases = (
            ("requirements.txt", "named-package", "named-package[extra]>=1.0  # comment\n"),
            ("requirements-prod.txt", "named-package", "named-package==1.0\n"),
            ("pyproject.toml", "named-package", '[project]\ndependencies = ["named-package>=1.0"]\n'),
            ("go.mod", "named-package", "module example.com/x\n\nrequire named-package v1.0.0\n"),
            ("Cargo.toml", "named-package", '[dependencies]\nnamed-package = "1"\n'),
        )
        import check_dependencies
        for path, package, text in cases:
            with self.subTest(path=path):
                if check_dependencies.tomllib is None and path.endswith(".toml"):
                    self.assertRaises(check_dependencies.NotChecked, check_dependencies.parse_dependencies, path, text)
                else:
                    self.assertEqual(check_dependencies.parse_dependencies(path, text), {package})
        deep = "[" + ".".join(["a"] * 1500) + ".dependencies]\nnamed-package = \"1\"\n"
        started = time.monotonic()
        expected = check_dependencies.NotChecked if check_dependencies.tomllib is None else check_dependencies.CannotCheck
        with self.assertRaises(expected):
            check_dependencies.parse_dependencies("Cargo.toml", deep)
        self.assertLess(time.monotonic() - started, 5)
        if check_dependencies.tomllib is None:
            self.assertRaises(check_dependencies.NotChecked, check_dependencies.parse_dependencies,
                              "pyproject.toml", cases[2][2])

    def test_a_plan_may_name_the_version_but_a_longer_package_name_does_not_count(self):
        import check_dependencies
        self.assertTrue(check_dependencies.plan_names("package.json", "named-package", "Use named-package@1.0."))
        self.assertTrue(check_dependencies.plan_names("build.gradle", "group:artifact", "Use group:artifact:1.0."))
        self.assertFalse(check_dependencies.plan_names("package.json", "@scope/pkg", "Use scope."))
        self.assertFalse(check_dependencies.plan_names("package.json", "named-package", "Use named-package-evil."))
        self.assertTrue(check_dependencies.plan_names("requirements", "named-package", "Use named_package."))
        self.assertFalse(check_dependencies.plan_names("requirements", "named-package", "Use named-package.evil."))

    def test_package_json_reads_dependencies_and_dev_dependencies(self):
        import check_dependencies
        text = '{"dependencies": {"one": "1"}, "devDependencies": {"two": "2"}}\n'
        self.assertEqual(check_dependencies.parse_dependencies("package.json", text), {"one", "two"})

    def test_manifests_in_test_paths_are_not_checked(self):
        self.plan_for("tests/fixtures/package.json")
        write(self.repo, "tests/fixtures/package.json", '{"dependencies": {"other-package": "1.0.0"}}\n')
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        self.assertIn("not checked: tests/fixtures/package.json: test directory", out)
        self.assertNotIn("every added package is named", out)
        os.remove(os.path.join(self.repo, "tests", "fixtures", "package.json"))
        self.plan_for("tests/requirements.txt")
        write(self.repo, "tests/requirements.txt", "other-package==1.0\n")
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        self.assertIn("not checked: tests/requirements.txt: test directory", out)
        self.assertNotIn("every added package is named", out)

    def test_python_package_names_are_compared_in_pep_503_normal_form_without_extras(self):
        write(self.repo, "requirements.txt", "Foo_Bar==1.0\nproj==1.0\n")
        self.base = self.commit("the Python packages already present")
        self.plan_for("requirements.txt")
        write(self.repo, "requirements.txt", "foo-bar[extra]==1.0\nproj[x]==1.0\n")
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        write(self.repo, "requirements.txt", "foo-bar[extra]==1.0\nproj[x]==1.0\nother-package==1.0\n")
        code, out, err = self.diff()
        self.assertEqual(code, 1, out + err)
        self.assertIn("UNDECLARED dependency in requirements.txt: other-package", out)

    def test_requirements_local_paths_editable_paths_and_includes_are_not_false_blocks(self):
        write(self.repo, "requirements.txt", "")
        self.base = self.commit("an empty requirements file")
        self.plan_for("requirements.txt")
        write(self.repo, "requirements.txt", "\ufeff.\n./pkg\n.[socks]\n-r other.txt\n-e .\n")
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        notes = [line for line in out.splitlines() if line.startswith("not checked:")]
        self.assertEqual(len(notes), 5, out)
        write(self.repo, "requirements.txt", "other-package==1.0\n")
        code, out, err = self.diff()
        self.assertEqual(code, 1, out + err)
        self.assertIn("UNDECLARED dependency in requirements.txt: other-package", out)

    def test_python_plan_name_checks_do_not_rescan_the_plan_for_every_package(self):
        import check_dependencies
        plan = "Use a package. " + "filler words " * 12000
        self.assertGreater(len(plan), 100000)
        started = time.monotonic()
        for number in range(2000):
            check_dependencies.python_plan_names(f"package-{number}", plan)
        self.assertLess(time.monotonic() - started, 2)

    def test_toml_without_tomllib_reports_not_checked_and_claims_no_package_set(self):
        import check_dependencies
        files = ["pyproject.toml", "Cargo.toml"]
        with mock.patch.object(check_dependencies, "tomllib", None), \
                mock.patch.object(check_dependencies, "bytes_at_revision", return_value=b""), \
                mock.patch.object(check_dependencies, "bytes_in_worktree", return_value=b"[project]\ndependencies=[]\n"):
            undeclared, cannot, checked, notes = check_dependencies.check_manifests(
                "repo", "base", None, files, "## Tasks\n", "T01")
        self.assertEqual((undeclared, cannot, checked), ([], [], []))
        self.assertIn("pyproject.toml: needs Python 3.11+ (no TOML parser here)", notes)
        self.assertIn("Cargo.toml: needs Python 3.11+ (no TOML parser here)", notes)

    def test_toml_without_tomllib_prints_not_checked_exits_zero_and_claims_no_set(self):
        import contextlib
        import io

        import check_dependencies
        import select_checks
        self.plan_for("pyproject.toml")
        write(self.repo, "pyproject.toml", '[project]\ndependencies = ["other-package"]\n')
        output = io.StringIO()
        argv = [
            "diff", "--base", self.base, "--repo", self.repo,
            "--plan", os.path.join(self.project, "001-export/plan.md"), "--task", "T01",
        ]
        with mock.patch.dict(os.environ, self.env), mock.patch.object(check_dependencies, "tomllib", None), \
                contextlib.redirect_stdout(output):
            code = select_checks.main(argv)
        out = output.getvalue()
        self.assertEqual(code, 0, out)
        self.assertIn("not checked: pyproject.toml: needs Python 3.11+ (no TOML parser here)", out)
        self.assertNotIn("every added package is named", out)
        self.assertNotIn("CANNOT CHECK", out)

    def test_tomllib_reads_declaring_sections_or_marks_them_not_checked(self):
        if check_dependencies.tomllib is None:
            self.skipTest("tomllib is absent")
        pyproject = """[build-system]
requires = ["build-requirement"]

[project]
dependencies = ["project-requirement"]

[project.optional-dependencies]
test = ["optional-requirement"]

[dependency-groups]
dev = ["group-requirement"]

[tool.poetry.dependencies]
python = "^3.9"
poetry-requirement = "^1"

[tool.poetry.dependencies.subtable-requirement]
version = "^1"

[tool.poetry.dev-dependencies]
legacy-dev-requirement = "^1"

[tool.poetry.group.test.dependencies]
poetry-group-requirement = "*"

[tool.uv]
dev-dependencies = ["uv-dev-requirement"]

[tool.pdm.dev-dependencies]
test = ["pdm-dev-requirement"]
"""
        self.assertEqual(
            check_dependencies.parse_dependencies("pyproject.toml", pyproject, []),
            {"build-requirement", "project-requirement", "optional-requirement", "group-requirement",
             "poetry-requirement", "subtable-requirement", "legacy-dev-requirement", "poetry-group-requirement",
             "uv-dev-requirement", "pdm-dev-requirement"})
        inline = '[tool.poetry]\ndependencies = { inline-requirement = "^1", python = "^3" }\n'
        self.assertEqual(check_dependencies.parse_dependencies("pyproject.toml", inline, []), {"inline-requirement"})
        cargo = """[dependencies]
renamed = { package = "real-crate", version = "1" }

[target.x86_64-unknown-linux-gnu]
dependencies = { target-crate = "1" }

[target.'cfg(windows)'.dependencies]
cfg-crate = "1"
"""
        self.assertEqual(
            check_dependencies.parse_dependencies("Cargo.toml", cargo, []),
            {"real-crate", "target-crate", "cfg-crate"})

    def test_package_json_reads_peer_optional_and_npm_alias_targets(self):
        import check_dependencies
        text = ('{"dependencies": {"alias": "npm:real-package@1", "plain": "1"},'
                '"peerDependencies": {"peer-package": "1"},'
                '"optionalDependencies": {"optional-package": "1"}}\n')
        self.assertEqual(
            check_dependencies.parse_dependencies("package.json", text),
            {"real-package", "plain", "peer-package", "optional-package"})
        scoped = '{"dependencies": {"alias": "npm:@scope/real-package@1"}}\n'
        self.assertEqual(check_dependencies.parse_dependencies("package.json", scoped), {"@scope/real-package"})

    def test_unparsed_manifests_and_lockfiles_are_not_silent(self):
        import check_dependencies
        files = [
            "Gemfile", "pom.xml", "build.gradle", "build.gradle.kts", "package-lock.json", "yarn.lock",
            "poetry.lock", "Cargo.lock", "go.sum", "Gemfile.lock", "pnpm-lock.yaml", "uv.lock", "pdm.lock",
            "libs.versions.toml",
        ]
        undeclared, cannot, checked, notes = check_dependencies.check_manifests(
            "repo", "base", None, files, "## Tasks\n", "T01")
        self.assertEqual((undeclared, cannot, checked), ([], [], []))
        for path in files:
            with self.subTest(path=path):
                self.assertIn(f"{path}: not a supported format", notes)

    def test_a_lockfile_only_change_reports_not_checked_and_exits_zero(self):
        self.plan_for("package-lock.json")
        write(self.repo, "package-lock.json", '{"packages": {"node_modules/other-package": {}}}\n')
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        self.assertIn("not checked: package-lock.json:", out)
        self.assertNotIn("every added package is named", out)

    def test_a_gradle_kotlin_dsl_change_reports_not_checked_and_exits_zero(self):
        self.plan_for("build.gradle.kts")
        write(self.repo, "build.gradle.kts", 'dependencies { implementation("group:artifact:1") }\n')
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        self.assertIn("not checked: build.gradle.kts:", out)
        self.assertNotIn("every added package is named", out)

    def test_go_replace_and_quoted_module_paths_are_not_silent(self):
        import check_dependencies
        notes = []
        text = 'module example.com/x\n\nrequire "quoted.example/module" v1.0.0\nreplace example.com/old => example.com/new v1.0.0\n'
        self.assertEqual(check_dependencies.parse_dependencies("go.mod", text, notes), set())
        self.assertIn("go.mod: section quoted module paths not read", notes)
        self.assertIn("go.mod: section replace directive not read", notes)

    def test_valid_requirement_shapes_that_are_not_named_are_not_refused(self):
        self.plan_for("requirements.txt")
        write(self.repo, "requirements.txt", "")
        self.base = self.commit("an empty requirements file")
        lines = (
            "git+https://example.invalid/owner/repo.git\n"
            ".[test] --pre\n"
            "https://example.invalid/packages/other_package-1.0-py3-none-any.whl\n"
        )
        write(self.repo, "requirements.txt", lines)
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("CANNOT CHECK", out)
        self.assertIn("not checked: requirements.txt: requirement line git+https://example.invalid/owner/repo.git", out)
        self.assertIn(
            "not checked: requirements.txt: requirement line "
            "https://example.invalid/packages/other_package-1.0-py3-none-any.whl", out)
        self.assertGreaterEqual(len([line for line in out.splitlines() if line.startswith("not checked:")]), 2, out)
        self.assertNotIn("every added package is named", out)

    def test_package_json_reads_override_resolution_and_pnpm_alias_targets(self):
        text = ('{"overrides":{"alias":"npm:override-real@1","plain":"1"},'
                '"resolutions":{"resolution-package":"1"},'
                '"pnpm":{"overrides":{"pnpm-alias":"npm:@scope/pnpm-real@1"}}}')
        self.assertEqual(check_dependencies.parse_dependencies("package.json", text),
                         {"override-real", "plain", "resolution-package", "@scope/pnpm-real"})

    def test_unread_toml_dependency_sections_are_not_silent(self):
        if check_dependencies.tomllib is None:
            self.skipTest("tomllib is absent")
        pyproject = """[tool.hatch.envs.test]
dependencies = ["hatch-dep"]
[tool.flit.metadata]
requires = ["flit-dep"]
[tool.pixi]
dependencies = { pixi-dep = "*" }
[tool.poetry]
requires-plugins = { plugin = "*" }
[tool.cibuildwheel]
test-requires = ["wheel-dep"]
[tool.pdm]
overrides = { pdm-override = "1" }
[tool.uv]
sources = { source = { git = "x" } }
override-dependencies = ["uv-override"]
constraint-dependencies = ["uv-constraint"]
"""
        notes = []
        check_dependencies.parse_dependencies("pyproject.toml", pyproject, notes)
        for name in ("tool.hatch.envs.test.dependencies", "tool.flit.metadata.requires",
                     "tool.pixi.dependencies", "tool.poetry.requires-plugins",
                     "tool.cibuildwheel.test-requires", "tool.pdm.overrides", "tool.uv.sources",
                     "tool.uv.override-dependencies", "tool.uv.constraint-dependencies"):
            self.assertIn(f"pyproject.toml: section {name} not read", notes)
        notes = []
        check_dependencies.parse_dependencies("Cargo.toml", '[patch.crates-io]\nx={path="x"}\n[replace]\ny={path="x"}\n', notes)
        self.assertIn("Cargo.toml: section patch.crates-io not read", notes)
        self.assertIn("Cargo.toml: section replace not read", notes)

    def test_go_other_directives_and_word_boundaries_are_not_silent(self):
        notes = []
        text = ('module example.com/x\nrequire example.com/real v1.0.0\ntool example.com/tool\n'
                'exclude (\nrequire.example/path v1.0.0\n)\ntool (\nrequire.other/path v1.0.0\n)\n')
        self.assertEqual(check_dependencies.parse_dependencies("go.mod", text, notes), {"example.com/real"})
        self.assertIn("go.mod: section exclude directive not read", notes)
        self.assertIn("go.mod: section tool directive not read", notes)

    def test_plan_name_trailing_punctuation_is_a_boundary(self):
        for plan in ("Add lodash.", "Add lodash...", "Add lodash/", "Add [lodash](https://example.invalid)."):
            self.assertTrue(check_dependencies.plan_names("package.json", "lodash", plan), plan)
        self.assertTrue(check_dependencies.plan_names("go.mod", "github.com/spf13/cobra", "Use github.com/spf13/cobra."))
        self.assertFalse(check_dependencies.plan_names("package.json", "lodash", "Use lodash.evil."))

    def test_editable_url_with_egg_name_is_read(self):
        text = "--editable=git+https://example.invalid/repo.git#egg=editable-package\n"
        self.assertEqual(check_dependencies.parse_dependencies("requirements.txt", text, []), {"editable-package"})

    def test_moved_manifest_is_compared_with_its_old_path(self):
        write(self.repo, "package.json", '{"dependencies":{"lodash":"1"}}\n')
        self.base = self.commit("existing package")
        self.plan_for("web/package.json")
        os.makedirs(os.path.join(self.repo, "web"))
        self.git("mv", "package.json", "web/package.json")
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        self.assertIn("every added package is named", out)

    def test_split_manifest_without_a_rename_match_is_not_silent(self):
        write(self.repo, "package.json", '{"dependencies":{"lodash":"1"}}\n')
        self.base = self.commit("existing package")
        self.plan_for("web/package.json")
        os.remove(os.path.join(self.repo, "package.json"))
        write(self.repo, "web/package.json", '{"dependencies":{"lodash":"1","other-package":"1"}}\n')
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        self.assertIn("not checked: web/package.json: moved manifest not compared", out)
        self.assertNotIn("every added package is named", out)

    def test_bounded_name_checks_stay_linear_on_a_large_plan(self):
        import check_dependencies
        plan = "a" * 500000
        self.assertEqual(len(plan), 500000)
        started = time.monotonic()
        for number in range(5000):
            check_dependencies.bounded_name(plan, "a" * (1 + number % 20))
        self.assertLess(time.monotonic() - started, 2)

    def test_manifest_count_cap_marks_the_rest_without_failing(self):
        import check_dependencies
        files = [f"m{number:03}/package.json" for number in range(201)]
        with mock.patch.object(check_dependencies, "bytes_at_revision", return_value=None), \
                mock.patch.object(check_dependencies, "bytes_in_worktree", return_value=b'{"dependencies":{}}\n'):
            result = check_dependencies.check_manifests("repo", "base", None, files, "## Tasks\n", "T01")
        undeclared, cannot, checked, notes = result
        self.assertEqual((undeclared, cannot), ([], []))
        self.assertLessEqual(len(checked), 200)
        self.assertTrue(any(note.endswith(": limit") for note in notes), notes)

    def test_manifest_total_bytes_cap_marks_the_rest_without_failing(self):
        import check_dependencies
        files = [f"m{number}/package.json" for number in range(10)]
        payload = b'{"dependencies":{}}' + b" " * 950000
        with mock.patch.object(check_dependencies, "bytes_at_revision", return_value=None), \
                mock.patch.object(check_dependencies, "bytes_in_worktree", return_value=payload):
            result = check_dependencies.check_manifests("repo", "base", None, files, "## Tasks\n", "T01")
        undeclared, cannot, checked, notes = result
        self.assertEqual((undeclared, cannot), ([], []))
        self.assertLess(len(checked), len(files))
        self.assertTrue(any(note.endswith(": limit") for note in notes), notes)

    @SYMLINKS
    def test_a_symlinked_parent_directory_is_refused_in_worktree_mode(self):
        write(self.repo, "deps/package.json", "{}\n")
        self.base = self.commit("a real manifest directory")
        self.plan_for("deps/package.json")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        write(folder.name, "package.json", '{"dependencies": {"outside-package": "1"}}\n')
        os.remove(os.path.join(self.repo, "deps", "package.json"))
        os.rmdir(os.path.join(self.repo, "deps"))
        os.symlink(folder.name, os.path.join(self.repo, "deps"), target_is_directory=True)
        code, out, err = self.diff()
        self.assertEqual(code, 2, out + err)
        self.assertIn("dependency check CANNOT CHECK deps/package.json:", out)
        self.assertIn("symlink", out)


class DependencyManifestsCommitMode(DependencyManifests):
    """Every working-tree case again, with the task's work committed and compared as base to --head."""

    commit_mode = True

    def diff(self):
        """Commit the working tree, then run the diff check from the base to that commit."""
        status = self.git("status", "--porcelain", "--untracked-files=all")
        head = self.commit("task work") if status else self.git("rev-parse", "HEAD")
        return run_script(
            "select_checks.py", "diff", "--base", self.base, "--head", head, "--repo", self.repo,
            "--plan", os.path.join(self.project, "001-export/plan.md"), "--task", "T01", env=self.env,
        )

    @SYMLINKS
    def test_a_symlinked_parent_directory_is_refused_in_worktree_mode(self):
        """A committed symlink is not followed: the manifest behind it is gone from the tree, so nothing is read."""
        write(self.repo, "deps/package.json", "{}\n")
        self.base = self.commit("a real manifest directory")
        self.plan_for("deps/package.json")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        write(folder.name, "package.json", '{"dependencies": {"outside-package": "1"}}\n')
        os.remove(os.path.join(self.repo, "deps", "package.json"))
        os.rmdir(os.path.join(self.repo, "deps"))
        os.symlink(folder.name, os.path.join(self.repo, "deps"), target_is_directory=True)
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("outside-package", out + err)


if __name__ == "__main__":
    unittest.main()
