"""Tests for the fixture marker's scope, package.json edge cases, the uses: key in every YAML shape, and the skip scan's size."""
import json
import sys
import time
import unittest

from guard_fixtures import TEST_URL, added, edited, hits

sys.path.insert(0, __import__("helpers").SCRIPTS)
from guard_checks.text_checks import conditional_lines  # noqa: E402
from guard_scan import REGISTRY, baseline  # noqa: E402

SHA = "0123456789abcdef0123456789abcdef01234567"
WORKFLOW = ".github/workflows/ci.yml"


def levels(check, *files):
    """Return the (line, severity) of what a check adds."""
    from guard_scan import added_findings
    return [(item.line, item.severity) for item in added_findings(REGISTRY[check], list(files), baseline(list(files)))]


class Marker(unittest.TestCase):
    """The marker counts only in a real test file, and every use is a warning."""

    LINE = f"url = {TEST_URL}  # guard-scan: fixture\n"

    def test_it_is_ignored_in_look_alike_paths_and_for_config_and_secret_named_files(self):
        for path in ("src/app.py", "docs/how.md", "testing/app.py", "config/prod_test.yaml", "src/fixtures/prod.json",
                     "src/tests/prod.env", "src/tests/prod.yml", "src/__tests__/data.json", "src/fixtures/a.py",
                     "tests/.env", "tests/keys/server.pem", "test/id_rsa", "src/tests/a.py", "specs/a.py"):
            self.assertEqual(len(hits("secrets/credential-pattern", added(path, self.LINE))), 1, path)
            self.assertEqual(hits("secrets/fixture-marker-used", added(path, self.LINE)), [], path)

    def test_it_is_honoured_in_test_modules_and_top_level_test_folders(self):
        for path in ("tests/a.py", "tests/data/prod.json", "test/a.yaml", "src/test_secrets.py", "pkg/a_test.py",
                     "pkg/a_test.go", "src/a.test.js", "src/a.spec.tsx", "web/__tests__/a.js"):
            self.assertEqual(hits("secrets/credential-pattern", added(path, self.LINE)), [], path)
            self.assertEqual(hits("secrets/fixture-marker-used", added(path, self.LINE)), [(path, 1)], path)

    def test_the_file_marker_works_only_in_a_test_file_and_every_use_is_a_warning(self):
        text = f"# guard-scan: fixture-file\nurl = {TEST_URL}\n"
        self.assertEqual(hits("secrets/credential-pattern", added("src/data.py", text)), [("src/data.py", 2)])
        self.assertEqual(hits("secrets/credential-pattern", added("tests/data.py", text)), [])
        self.assertEqual(levels("secrets/fixture-marker-used", added("tests/data.py", text)), [(1, "warning")])
        self.assertEqual(levels("secrets/fixture-marker-used", edited("tests/a.py", text, text + "x = 1\n")), [])


class Manifests(unittest.TestCase):
    """package.json: a BOM, a file that does not parse, and the scripts npm runs on install."""

    def test_a_utf_8_bom_does_not_hide_a_postinstall_script(self):
        text = "﻿" + json.dumps({"scripts": {"postinstall": "node x.js"}})
        self.assertEqual(levels("supply-chain/install-script", added("package.json", text)), [(1, "blocker")])

    def test_a_package_json_that_does_not_parse_is_a_warning_and_one_that_always_did_is_not_new(self):
        self.assertEqual(levels("supply-chain/install-script", added("package.json", "{")), [(1, "warning")])
        self.assertEqual(levels("supply-chain/install-script", edited("package.json", "{", "{ ")), [])

    def test_a_package_json_that_does_not_parse_is_also_a_file_not_scanned(self):
        from guard_scan import scan
        for mode, unscanned, level in (("enforce", "fail", "blocker"), ("enforce", "warn", "warning"),
                                       ("report", "fail", "warning")):
            pack = {"checks": ["supply-chain/install-script"], "mode": mode, "unscanned": unscanned}
            found = [(item.check, item.severity) for item in scan([added("package.json", "{")], pack)]
            self.assertIn(("scan/file-not-scanned", level), found, mode)
        pack = {"checks": ["supply-chain/install-script"], "mode": "enforce", "unscanned": "fail"}
        self.assertEqual([(item.check, item.severity) for item in scan([edited("package.json", "{", "{ ")], pack)],
                         [("scan/file-not-scanned", "blocker")])  # changed and unparsable, whatever its base
        self.assertEqual(scan([edited("package.json", "{", "{")._replace(kind="renamed", old_path="a/package.json")],
                              pack), [])  # moved without a change: nothing new to read
        self.assertEqual(scan([added("package.json", '{"scripts": {}}')], pack), [])

    def test_the_scripts_npm_runs_on_install_are_listed_and_only_the_install_only_ones_block(self):
        for name, level in (("preinstall", "blocker"), ("install", "blocker"), ("postinstall", "blocker"),
                            ("prepublish", "warning"), ("preprepare", "warning"), ("prepare", "warning"),
                            ("postprepare", "warning")):
            text = json.dumps({"scripts": {name: "husky"}})
            self.assertEqual(levels("supply-chain/install-script", added("package.json", text)), [(1, level)], name)
        self.assertEqual(hits("supply-chain/install-script", added("package.json", '{"scripts": {"test": "x"}}')), [])


class Uses(unittest.TestCase):
    """The uses: key in block, flow, next-line and CR-only shapes; and what is not one."""

    def lines(self, text):
        """Return the line numbers the check reports for a workflow text."""
        return [line for _, line in hits("supply-chain/unpinned-action", added(WORKFLOW, text))]

    def test_flow_style_next_line_and_cr_only_files_are_read(self):
        self.assertEqual(self.lines("steps:\n  - {uses: actions/checkout@main, with: {a: b}}\n"), [2])
        self.assertEqual(self.lines("steps: [{uses: actions/checkout@v4}, {name: x, uses: a/b@main}]\n"), [1, 1])
        self.assertEqual(self.lines("steps:\n  - uses:\n      actions/checkout@v4\n"), [3])
        self.assertEqual(self.lines("steps:\r  - uses: actions/checkout@v4\r  - run: x\r"), [2])
        self.assertEqual(self.lines('steps:\r\n  - "uses": "actions/checkout@v4"\r\n'), [2])
        self.assertEqual(self.lines("steps:\n  - uses: org/repo/.github/workflows/x.yml@main\n"), [2])

    def test_pinned_local_commented_and_unrelated_lines_stay_silent(self):
        text = (f"steps:\n  - {{uses: actions/checkout@{SHA}}}\n  - uses: ./local\n  # - uses: a/b@main\n"
                "  - run: echo uses: a/b@main\n  - name: uses a thing\n    with:\n      uses: ''\n"
                f"  - uses:\n      actions/cache@{SHA}\n  - uses: docker://alpine@sha256:{'ab' * 32}\n")
        self.assertEqual(self.lines(text), [])

    def test_a_hash_inside_a_quoted_flow_value_is_no_comment(self):
        self.assertEqual(self.lines('steps:\n  - {name: "step #1", uses: actions/checkout@v4}\n'), [2])
        self.assertEqual(self.lines("steps:\n  - {name: 'it''s #2', uses: actions/checkout@v4}\n"), [2])
        self.assertEqual(self.lines('steps:\n  - {name: a#b, uses: actions/checkout@v4}\n'), [2])
        self.assertEqual(self.lines('steps:\n  - {name: x} # , uses: actions/checkout@v4\n'), [])

    def test_an_explicit_uses_key_is_reported_because_it_is_not_read(self):
        self.assertEqual(self.lines("steps:\n  - ? uses\n    : actions/checkout@v4\n"), [2])
        self.assertEqual(self.lines("steps:\n  - ? 'uses'\n    : actions/checkout@v4\n"), [2])
        self.assertEqual(self.lines("steps:\n  - ? name\n    : x\n"), [])

    def test_a_flow_value_closed_by_a_bracket_or_brace_is_cut_there(self):
        self.assertEqual(self.lines(f"steps: [{{uses: a/b@{SHA}}}]\n"), [])

    def test_a_comment_before_the_value_and_an_upper_case_docker_scheme_are_read(self):
        self.assertEqual(self.lines("steps:\n  - uses: # comment\n      actions/checkout@v4\n"), [3])
        self.assertEqual(self.lines("steps:\n  - uses: # a\n      # b\n      actions/checkout@v4\n"), [4])
        self.assertEqual(self.lines(f"steps:\n  - uses: # pinned\n      actions/checkout@{SHA}\n"), [])
        self.assertEqual(self.lines("steps:\n  - uses: DOCKER://alpine:3.19\n"), [2])
        self.assertEqual(self.lines(f"steps:\n  - uses: Docker://alpine@sha256:{'ab' * 32}\n"), [])


class RunOnce(unittest.TestCase):
    """A run-once package (npx, uvx, pipx run) with no version or @latest is a warning; pinned and installed ones pass."""

    LOCK = '{"packages": {"node_modules/eslint": {"version": "9.0.0"}}}\n'

    def found(self, *files):
        """Return (file, line, severity) of what the run-once check adds to the files."""
        from guard_checks.supply_chain import unpinned_run_once
        from guard_scan import added_findings
        change = list(files)
        return [(item.file, item.line, item.severity)
                for item in added_findings(unpinned_run_once, change, baseline(change))]

    def lines(self, text, path=WORKFLOW):
        """Return the line numbers reported in one added file."""
        return [line for _, line, _ in self.found(added(path, text))]

    def test_the_pairs_fire_on_latest_and_no_version_and_pass_on_a_pinned_version(self):
        for bad, good in (("npx foo@latest", "npx foo@1.2.3"), ("npx foo", "npx foo@1.2.3"),
                          ("npx -y @scope/foo", "npx -y @scope/foo@2.0.0"), ("uvx ruff check", "uvx ruff@0.3.0 check"),
                          ("uvx ruff@latest", "uvx --from 'ruff==0.3.0' ruff"), ("pipx run black", "pipx run black==24.1.0"),
                          ("pipx run --spec black black", "pipx run --spec black==24.1.0 black"),
                          ("uv tool run --with x ruff==1", "uv tool run --with x==2 ruff==1"),
                          ("npx --package=foo@latest bar", "npx --package=foo@1.0.0 bar")):
            self.assertEqual(self.lines(f"steps:\n  - run: {bad}\n"), [2], bad)
            self.assertEqual(self.lines(f"steps:\n  - run: {good}\n"), [], good)

    def test_a_name_the_lockfile_or_manifest_holds_passes_with_no_version_but_not_with_latest(self):
        script = added("ci.sh", "npx eslint .\n")
        self.assertEqual(self.found(script), [("ci.sh", 1, "warning")])
        self.assertEqual(self.found(script, added("package-lock.json", self.LOCK)), [])
        self.assertEqual(self.found(script, added("yarn.lock", "eslint@^9.0.0:\n  version \"9.0.0\"\n")), [])
        self.assertEqual(self.found(script, added("pnpm-lock.yaml", "packages:\n  /eslint@9.0.0:\n")), [])
        self.assertEqual(self.found(added("ci.sh", "npx eslint@latest .\n"), added("package-lock.json", self.LOCK)),
                         [("ci.sh", 1, "warning")])
        self.assertEqual(self.found(added("ci.sh", "npx tsc -p .\n"), added("package.json", '{\n  "devDependencies": {\n'
                                                                             '    "typescript": "^5.0.0"\n  }\n}\n')), [])
        self.assertEqual(self.found(added("ci.sh", "uvx ruff\n"), added("uv.lock", 'name = "ruff"\n')),
                         [("ci.sh", 1, "warning")], "uvx runs an isolated copy: a lockfile does not pin it")

    def test_a_package_json_script_is_read_as_its_decoded_value(self):
        text = '{\n  "scripts": {\n    "a": "npx only-allow pnpm",\n    "b": "npx @11ty/eleventy",\n' \
               '    "c": "npx -p typescript@5.3 -y -- tsc"\n  },\n  "devDependencies": {"x": "1"}\n}\n'
        self.assertEqual(self.lines(text, "package.json"), [3, 4])
        installed = text.replace('{"x": "1"}', '{\n    "@11ty/eleventy": "^3.0.0"\n  }')
        self.assertEqual(self.lines(installed, "docs/package.json"), [3])

    def test_prose_comments_local_runs_variables_and_other_files_stay_silent(self):
        text = ('steps:\n  - name: "Test uvx shell completions"\n  - run: for binary in uv uvx uvw; do echo; done\n'
                "  # - run: npx foo\n  - run: npx --no-install foo\n  - run: npx $TOOL\n  - run: npx ./bin/x.js\n"
                "  - run: uvx --help\n  - run: cp target/release/uvx dist/uvx\n  - run: npx ${{ inputs.tool }}\n"
                "  - run: echo pnpx foo\n")
        self.assertEqual(self.lines(text), [])
        self.assertEqual(self.lines("npx foo@latest\n", "docs/how.md"), [])
        self.assertEqual(self.lines("RUN npx foo@latest\n", "Dockerfile"), [1])
        self.assertEqual(self.lines("build:\n\t@npx foo\n", "Makefile"), [2])
        self.assertEqual(self.lines("set -e\nCI=1 npx foo && echo done\n", "tools/x.sh"), [2])

    def test_the_two_slow_inputs_of_the_review_take_linear_time(self):
        def seconds(files):
            """Return the best of three times the check takes on the files."""
            best = None
            for _ in range(3):
                start = time.monotonic()
                self.found(*files)
                best = min(best or 1e9, time.monotonic() - start)
            return best

        for build in (lambda n: [added("ci.sh", "';a='" * n + "\n")],
                      lambda n: [added("ci.sh", "npx eslint .\n"),
                                 added("package.json", '{"devDependencies": {"eslint": "1"' + " " * (n * 3) + "x\n")],
                      lambda n: [added("ci.sh", ";npx a" * n + "\n")],
                      lambda n: [added("package.json", '{"scripts": {' + ",".join(f'"n\\u00e9{i}": "echo"' for i in range(n // 8))
                                       + "}}\n")],
                      lambda n: [added("Dockerfile", "FROM n\nRUN " + "--a " * n + "npx b\n")]):
            small, large = seconds(build(8000)), seconds(build(32000))
            self.assertLess(large, 8 * small + 0.05, "4x the input must not take 16x the time")
            self.assertLess(large, 5, "the nested repeat took 25 s at a quarter of this size")

    def test_a_file_with_a_thousand_unended_heredocs_is_read_to_its_last_line_without_recursion(self):
        for opener in ("cat <<E\n", "cat <<E1 <<E2 <<E3\n", "x=$(cat <<E\n"):
            self.assertEqual(self.lines(opener * 3000 + "npx a\n", "ci.sh"), [3001], opener)
        self.assertEqual(self.lines("steps:\n  - run: |\n" + "      cat <<E\n" * 3000 + "      npx a\n"), [3003])
        self.assertEqual(self.lines("cat <<E\nx\nE\n" * 3000 + "npx a\n", "ci.sh"), [9001])

    def test_a_json_nested_deeper_than_the_stack_still_gives_every_key_its_offset(self):
        from guard_checks.supply_chain import Pairs, place
        node = Pairs([("leaf", 1)])
        for _ in range(5000):
            node = Pairs([("k", [node])])
        offsets = iter(range(100000))
        place(node, offsets)
        self.assertEqual(next(offsets), 5001)
        small = Pairs([("a", 1), ("b", Pairs([("c", [Pairs([("d", 2)])])])), ("e", 3)])
        place(small, iter(range(10, 20)))
        self.assertEqual((small.offsets, small[1][1].offsets, small[1][1][0][1][0].offsets), ([10, 11, 14], [12], [13]))
        deep = '{"scripts": {"x": "npx a"}, "n": ' + "[" * 600 + "]" * 600 + "}\n"
        self.assertIn(self.lines(deep, "package.json"), ([1], []))

    def test_the_scan_of_unended_heredocs_and_deeply_nested_json_grows_linearly_with_the_input(self):
        def seconds(file):
            """Return the best of two CPU times the check takes on the file."""
            best = None
            for _ in range(2):
                start = time.process_time()
                self.found(file)
                best = min(best or 1e9, time.process_time() - start)
            return best

        for build in (lambda n: added("ci.sh", "cat <<E\n" * n), lambda n: added("ci.sh", "cat <<E1 <<E2 <<E3\n" * n),
                      lambda n: added("ci.sh", "x=$(cat <<E\n" * n),
                      lambda n: added(WORKFLOW, "jobs:\n  a:\n    steps:\n" + "      - run: |\n          cat <<E\n" * n),
                      lambda n: added("Dockerfile", "FROM n\nRUN <<E\n" + "x\n" * n),
                      lambda n: added("package.json", '{"scripts": {"x": "npx a"}, "n": ' + "[" * n + "]" * n + "}\n"),
                      lambda n: added("ci.sh", "cat <<EOF " * n + "\n"),
                      lambda n: added("tox.ini", "[testenv]\ncommands =\n" + "    npx a\n" * n),
                      lambda n: added(".devcontainer.json", "{" + '/* c */ "a": 1, // x\n' * n + '"postCreateCommand": "npx a",}'),
                      lambda n: added("bin/x", "#!/bin/sh\n" + "cat <<E\n" * n),
                      lambda n: added(".pre-commit-config.yaml", "".join(f"  - id: a{i}\n    entry: npx a{i}\n" for i in range(n)))):
            small, large = seconds(build(3000)), seconds(build(12000))
            self.assertLess(large, 8 * max(small, 0.02), "4x the input must not take 8x the time")

    def test_an_end_word_of_a_script_heredoc_is_exact_and_one_of_a_workflow_block_is_indented(self):
        self.assertEqual(self.lines("cat <<EOF\nx\n  EOF\nnpx a\nEOF\nnpx b\n", "a.sh"), [6])
        self.assertEqual(self.lines("cat <<EOF\nx\nEOF\nnpx a\n", "a.sh"), [4])
        self.assertEqual(self.lines("cat <<-EOF\n\tx\n\tEOF\nnpx a\n", "a.sh"), [4])
        self.assertEqual(self.lines("cat <<EOF\nx\n\tEOF\nnpx a\nEOF\nnpx b\n", "a.sh"), [6])
        self.assertEqual(self.lines("steps:\n  - run: |\n      cat <<EOF\n      x\n      EOF\n      npx a\n"), [6])

    def test_a_heredoc_that_feeds_a_shell_is_read_through_a_pipe_a_prefix_or_a_container(self):
        for head in ("cat <<EOF | sh", "cat <<EOF | sudo bash -s", "sudo bash <<EOF", "sudo -E bash <<EOF",
                     "docker exec -i x sh -s <<EOF", "kubectl exec -i p -- bash <<EOF", "cat <<EOF |& ssh h",
                     "cat <<EOF | tee f | sh"):
            self.assertEqual(self.lines(f"{head}\nnpx a\nEOF\nnpx b\n", "a.sh"), [2, 4], head)
        for head in ("cat <<EOF | tee f", "sudo tee f <<EOF", "docker exec -i x cat <<EOF", "cat <<EOF && sh -c true",
                     "cat <<EOF > f", "cat <<EOF | tee f | cat"):
            self.assertEqual(self.lines(f"{head}\nnpx a\nEOF\nnpx b\n", "a.sh"), [4], head)

    def test_a_make_recipe_heredoc_body_is_data_only_under_oneshell(self):
        recipe = "t:\n\tcat <<EOF\n\tnpx a\n\tEOF\n\tnpx b\n"
        self.assertEqual(self.lines(recipe, "Makefile"), [3, 5])
        self.assertEqual(self.lines(".ONESHELL:\n" + recipe, "Makefile"), [6])
        self.assertEqual(self.lines(".ONESHELL:\nt:\n\tcat <<EOF\n\n\tnpx a\n\tEOF\nu:\n\tnpx b\n", "Makefile"), [8])

    def test_a_dockerfile_escape_directive_sets_the_continuation_character(self):
        text = "# escape=`\nFROM n\nRUN npx a `\n  && npx b\n"
        self.assertEqual(self.lines(text, "Dockerfile"), [3, 4])
        self.assertEqual(self.lines("# syntax=x\n# Escape = `\nFROM n\nRUN npx a `\n  && npx b\n", "Dockerfile"), [4, 5])
        self.assertEqual(self.lines("FROM n\nRUN npx a \\\n  && npx b\n", "Dockerfile"), [2, 3])
        self.assertEqual(self.lines("# escape=`\nFROM n\nRUN dir C:\\\nRUN npx b\n", "Dockerfile"), [4])
        self.assertEqual(self.lines("FROM n\n# escape=`\nRUN npx a \\\n  && npx b\n", "Dockerfile"), [3, 4])

    def test_a_tox_ini_command_and_a_pre_commit_entry_are_read_and_the_other_keys_are_not(self):
        tox = "[tox]\nenvlist = a\n[testenv]\nallowlist_externals = npx\ndescription = run npx cowsay\ncommands =\n    pytest\n" \
              "    npx cowsay\n    -uvx ruff check\n    py3: pipx run black\ncommands_pre = npx a\n# npx b\n"
        self.assertEqual(self.lines(tox, "tox.ini"), [8, 9, 10, 11])
        self.assertEqual(self.lines("[testenv]\ncommands = npx cowsay\n", "web/tox.ini"), [2])
        self.assertEqual(self.lines("[testenv]\ncommands = npx cowsay@1.5.0 {posargs} \\\n    --flag\ndeps = npx\n", "tox.ini"), [])
        hooks = "repos:\n- repo: local\n  hooks:\n  - id: x\n    name: npx cowsay\n    entry: npx cowsay\n    language: system\n" \
                "  - id: y\n    entry: bash -c 'uvx ruff'\n  - id: z\n    entry: npx cowsay@1.5.0\n"
        self.assertEqual(self.lines(hooks, ".pre-commit-config.yaml"), [6, 9])
        self.assertEqual(self.lines("- id: x\n  entry: pipx run black\n", ".pre-commit-hooks.yaml"), [2])

    def test_a_devcontainer_lifecycle_command_is_read_with_its_comments_and_trailing_commas(self):
        text = ('{\n  // set up\n  "name": "uses npx cowsay",\n  "postCreateCommand": "npm ci && npx cowsay",\n'
                '  "postStartCommand": ["npx", "-y", "cowsay@1.5.0"], /* pinned */\n'
                '  "onCreateCommand": {"a": "uvx ruff", "b": ["pipx", "run", "black==24.1.0"], "c": ["npx", "tsc"],},\n'
                '  "updateContentCommand": "npx cowsay@1.0.0 // not a comment",\n  "features": {"x": "npx foo"},\n}\n')
        for path in ("devcontainer.json", ".devcontainer.json", ".devcontainer/devcontainer.json",
                     ".devcontainer/python/devcontainer.json"):
            self.assertEqual(self.lines(text, path), [4, 6], path)
        self.assertEqual(self.lines(text, "devcontainer.jsonc"), [])
        self.assertEqual(self.lines('{"postCreateCommand": ', ".devcontainer.json"), [])

    def test_an_extensionless_shebang_script_and_a_husky_hook_are_read_as_shell(self):
        for path, text, expected in (("bin/deploy", "#!/usr/bin/env bash\nnpx a\n", [2]), ("setup", "#!/bin/sh -e\nuvx ruff\n", [2]),
                                     ("run", "#! /usr/bin/env -S bash -e\nnpx a\n", [2]), ("bin/x", "#!/usr/bin/zsh\nnpx a\n", [2]),
                                     ("bin/py", "#!/usr/bin/env python3\nnpx a\n", []), ("bin/notes", "npx a\n", []),
                                     ("bin/deploy.txt", "#!/bin/sh\nnpx a\n", []), ("bin/empty", "#!\nnpx a\n", []),
                                     (".husky/pre-commit", "npx a\n", [1]), ("web/.husky/pre-push", "#!/bin/sh\nnpx a\n", [2]),
                                     (".husky/pre-commit", "cat <<EOF\n  npx a\nEOF\nnpx b\n", [4])):
            self.assertEqual(self.lines(text, path), expected, path)
        manifest = added("package.json", '{"devDependencies": {"lint-staged": "15.0.0"}}\n')
        self.assertEqual(self.found(added(".husky/pre-commit", "npx lint-staged\n"), manifest), [])
        self.assertEqual(self.found(added("bin/deploy", "#!/bin/sh\nnpx lint-staged\n"), manifest), [])
        self.assertEqual(len(self.found(added(".husky/pre-commit", "npx lint-staged\n"))), 1)

    def test_npm_exec_pnpm_dlx_yarn_dlx_bunx_and_uv_with_a_global_option_are_runners(self):
        for bad, good in (("npm exec cowsay", "npm exec cowsay@1.5.0"), ("npm exec -- cowsay", "npm exec -- cowsay@1.5.0"),
                          ("npm exec --package=foo@latest -- bar", "npm exec --package=foo@1.0.0 -- bar"),
                          ("pnpm dlx cowsay", "pnpm dlx cowsay@1.5.0"), ("pnpm dlx cowsay@latest", "pnpm dlx cowsay@1.5.0"),
                          ("pnpm dlx --package cowsay cowsay", "pnpm dlx --package cowsay@1.5.0 cowsay"),
                          ("yarn dlx cowsay", "yarn dlx cowsay@1.5.0"), ("yarn dlx -p cowsay cowsay", "yarn dlx -p cowsay@1 cowsay"),
                          ("bunx cowsay", "bunx cowsay@1.5.0"), ("bunx --bun cowsay", "bunx --bun cowsay@1.5.0"),
                          ("uv --quiet tool run ruff", "uv --quiet tool run ruff==0.3.0"),
                          ("uv -q --color never tool run ruff", "uv -q --color=never tool run ruff@0.3.0"),
                          ("uv --cache-dir c tool run --from ruff ruff", "uv --cache-dir c tool run --from ruff==1 ruff")):
            self.assertEqual(self.lines(f"steps:\n  - run: {bad}\n"), [2], bad)
            self.assertEqual(self.lines(f"steps:\n  - run: {good}\n"), [], good)
        for command in ("npm run build", "npm exec -c 'echo hi'", "pnpm dlx", "pnpm add cowsay", "pnpm exec tsc", "yarn add dlx",
                        "bun run x", "uv --quiet pip install x", "uv --quiet tool list", "uv --bogus tool run ruff",
                        "uv tool install ruff", "npm exec --no -- tsc"):
            self.assertEqual(self.lines(f"steps:\n  - run: {command}\n"), [], command)
        self.assertEqual(self.lines(json.dumps({"scripts": {"x": "cross-env A=1 pnpm dlx cowsay"}}) + "\n", "package.json"), [1])

    def test_the_argument_of_an_option_is_never_read_as_the_package(self):
        for command in ("uvx --constraint c.txt pkg==1", "uvx --python-platform linux pkg==1", "uvx --torch-backend cpu pkg==1",
                        "uvx --lock-timeout 5 pkg==1", "uvx -i https://x/simple pkg==1", "uvx --cert c.pem pkg==1",
                        "uvx --allow-insecure-host h pkg==1", "uvx --no-build-isolation-package p pkg==1",
                        "uvx --override o.txt pkg==1", "uvx --build-constraint b.txt pkg==1", "uvx --exclude-newer-package p=d pkg==1",
                        "uv tool run --constraint c.txt pkg==1", "npx --prefix web pkg@1", "npm exec --prefix web -- pkg@1",
                        "npx --unknown-flag web pkg@1", "npm exec -- npx pkg@1", "pnpm dlx --allow-build x pkg@1",
                        "bunx --cwd web pkg@1", "bunx --registry r pkg@1", "pipx run --python p pkg==1"):
            self.assertEqual(self.lines(f"steps:\n  - run: {command}\n"), [], command)
        for command in ("uvx --constraint c.txt pkg", "uvx -w x --no-cache pkg", "npx --prefix web pkg", "npx --yes --quiet pkg",
                        "npm exec --prefix web -- pkg", "uvx --unknown=1 pkg", "bunx --cwd web pkg", "pnpm dlx --silent pkg"):
            self.assertEqual(self.lines(f"steps:\n  - run: {command}\n"), [2], command)
        self.assertEqual(self.lines("steps:\n  - run: uvx --unknown-flag pkg\n"), [], "an unknown option may take the next word")

    def test_a_global_option_before_the_subcommand_and_bun_x_are_read_and_an_extra_in_the_name_is_unpinned(self):
        for command in ("pnpm --filter web dlx pkg", "pnpm -C dir dlx pkg", "pnpm -w --silent dlx pkg", "yarn --cwd web dlx pkg",
                        "bun x pkg", "bun x --bun pkg", "uv tool run pkg[extra]", "uvx pkg[extra]", "npm --prefix web exec pkg"):
            self.assertEqual(self.lines(f"steps:\n  - run: {command}\n"), [2], command)
        for command in ("pnpm --filter web dlx pkg@1.0.0", "bun x pkg@1", "uv tool run pkg[extra]==1", "bun run x", "pnpm --filter web add pkg",
                        "yarn --cwd web add pkg", "pnpm --unknown dlx pkg"):
            self.assertEqual(self.lines(f"steps:\n  - run: {command}\n"), [], command)

    def test_a_words_list_with_many_heredoc_openers_on_one_line_is_read_in_linear_time(self):
        def seconds(n):
            """Return the best of two CPU times the check takes on a line of n openers."""
            best = None
            for _ in range(2):
                start = time.process_time()
                self.found(added("ci.sh", "cat <<EOF " * n + "\n"))
                best = min(best or 1e9, time.process_time() - start)
            return best

        self.assertLess(seconds(48000), 8 * max(seconds(12000), 0.02), "4x the openers must not take 8x the time")

    def test_a_text_nested_past_the_stack_is_reported_as_not_read_and_the_rest_still_scanned(self):
        for depth in (10000, 100000):
            nested = '{"scripts": {"x": "npx a"}, "n": ' + "[" * depth + "]" * depth + "}\n"
            devcontainer = nested.replace('"scripts"', '"postCreateCommand"')
            for path, text in (("package.json", nested), (".devcontainer/devcontainer.json", devcontainer),
                               (".devcontainer.json", devcontainer)):
                found = self.found(added(path, text), added("ci.sh", "npx b\n"))
                self.assertEqual(sorted(found), sorted([(path, 1, "warning"), ("ci.sh", 1, "warning")]), path)
                from guard_checks.supply_chain import unpinned_run_once
                self.assertIn("were not checked", unpinned_run_once([added(path, text)])[0].message, path)
            # a Dockerfile exec-form list nested past the stack only loses that one command: the file is still read
            self.assertEqual(self.found(added("Dockerfile", "FROM n\nRUN " + "[" * depth + "\n"), added("ci.sh", "npx b\n")),
                             [("ci.sh", 1, "warning")])
            from guard_checks.supply_chain import install_script, unparsable_manifest
            self.assertTrue(unparsable_manifest(added("package.json", nested)))
            self.assertEqual([item.message[:35] for item in install_script([added("package.json", nested)])],
                             ["package.json does not parse as JSON"])

    def test_a_lockfile_passes_npm_exec_and_bunx_but_not_the_isolated_pnpm_dlx_and_yarn_dlx(self):
        lock = added("package-lock.json", self.LOCK)
        for command, found in (("npm exec eslint", 0), ("bunx eslint", 0), ("pnpm dlx eslint", 1), ("yarn dlx eslint", 1),
                               ("npm exec eslint@latest", 1), ("bunx eslint@latest", 1)):
            self.assertEqual(len(self.found(added("ci.sh", f"{command}\n"), lock)), found, command)

    def test_prose_and_text_that_is_not_a_command_stay_silent(self):
        workflow = ("steps:\n  - name: npx build step\n  - name: npx smoke\n    description: \"npx wrapper for the tool\"\n"
                    "    title: uvx upgrade notes\n    with:\n      args: npx foo\n    run: |\n"
                    "      echo \"npx is not installed\"\n      echo 'uvx ruff failed'\n      echo npx is required >&2\n"
                    "      git commit -m 'npx foo added'\n      sed -i 's|npx foo|npx foo@1.0.0|' f\n"
                    "      cat <<EOF\n      npx foo\n      uvx ruff\n      EOF\n      printf '%s\\n' \"run npx foo\"\n")
        self.assertEqual(self.lines(workflow), [])
        self.assertEqual(self.lines('{"description": "npx starter for apps", "keywords": ["npx foo"]}\n',
                                    "package.json"), [])
        self.assertEqual(self.lines('FROM x\nLABEL description="npx foo image"\nENV HINT="uvx ruff"\n', "Dockerfile"),
                         [])
        self.assertEqual(self.lines("X := hello\nnpx-note:\n\techo 'npx foo'\n", "Makefile"), [])
        self.assertEqual(self.lines("cat > a.md <<'EOF'\nnpx foo\nEOF\necho done\n", "tools/x.sh"), [])

    def test_commands_in_each_reader_are_found(self):
        self.assertEqual(self.lines("job:\n  script:\n    - npm ci\n    - npx cowsay\n", ".gitlab-ci.yml"), [4])
        self.assertEqual(self.lines("steps:\n  - run: |\n      echo \"X=$(npx -y @p/b install)\" >> e\n"), [3])
        self.assertEqual(self.lines("FROM x\nRUN --mount=type=cache,target=/c npx a\nrun npx b\nCMD [\"npx\", \"c\"]\n"
                                    "RUN apt-get x && \\\n    npx d\n", "Dockerfile"), [2, 3, 4, 6])
        self.assertEqual(self.lines("all:\n\t@npx a\n\t$(Q)npx b\n", "Makefile"), [2, 3])
        self.assertEqual(self.lines("sudo -E npx a\ntimeout 60 npx b\n{ npx c; }\n! npx d\n/usr/bin/npx e\n"
                                    "nohup npx f &\n", "x.sh"), [1, 2, 3, 4, 5, 6])
        self.assertEqual(self.lines('{"scripts": {"a": "x", "b": "npx c"}, "lint-staged": {"*.js": ["npx d"]}}\n',
                                    "package.json"), [1])

    def test_a_comment_hides_a_call_and_a_hash_inside_a_word_does_not(self):
        self.assertEqual(self.lines("# npx a\necho ok # npx b\necho a#b; npx c\n# x; npx d\necho ok # then; npx e\n",
                                    "x.sh"), [3])
        self.assertEqual(self.lines("steps:\n  - run: |\n      # a && npx a\n      npx b  # c; npx c\n"), [4])

    def test_a_here_string_or_a_shift_does_not_hide_the_lines_after_it(self):
        self.assertEqual(self.lines('steps:\n  - run: |\n      read -r a <<< "$x"\n  - run: npx a\n  - run: uvx b\n'), [4, 5])
        self.assertEqual(self.lines('grep a <<< "$x"; npx a\nn=$((1<<3))\nnpx b\n(( n << 2 )) && npx c\n', "a.sh"), [1, 3, 4])
        self.assertEqual(self.lines('t:\n\tgrep a <<< "$$x"\n\tnpx a\n', "Makefile"), [3])
        self.assertEqual(self.lines('FROM n\nRUN grep a <<< "$x"\nRUN npx a\n', "Dockerfile"), [3])

    def test_a_heredoc_body_is_read_for_a_shell_and_skipped_for_data_and_an_unended_one_is_read(self):
        self.assertEqual(self.lines("bash <<EOF\nnpx a\nEOF\nssh h <<'EOF'\nnpx b\nEOF\n", "a.sh"), [2, 5])
        self.assertEqual(self.lines("cat <<EOF | npx a\nnpx b\nEOF\nnpx c\n", "a.sh"), [1, 4])
        self.assertEqual(self.lines("FROM n\nRUN <<EOF\nnpx a\nEOF\nRUN cat <<EOF > /x\nnpx b\nEOF\nRUN npx c\n",
                                    "Dockerfile"), [3, 8])
        self.assertEqual(self.lines("cat <<EOF\nnpx a\n", "a.sh"), [2])
        self.assertEqual(self.lines("steps:\n  - run: |\n      cat <<EOF\n      x\n  - run: npx a\n"), [5])

    def test_a_call_inside_a_shell_string_or_behind_a_wrapper_is_found(self):
        for command in ("bash -c 'npx a'", 'sh -ec "npx a"', "cross-env A=1 npx a", "watch 'npx a'", "nodemon --exec npx a",
                        "pnpm exec npx a", 'concurrently "npx a" "tsc -w"', "xvfb-run -a npx a", "dotenv -- npx a"):
            self.assertEqual(self.lines(json.dumps({"scripts": {"x": command}}) + "\n", "package.json"), [1], command)
        for command in ("bash script.sh", "watch -n 5 make", "pnpm add npx", "concurrently 'tsc -w' 'vite'"):
            self.assertEqual(self.lines(json.dumps({"scripts": {"x": command}}) + "\n", "package.json"), [], command)

    def test_a_make_rule_recipe_an_indented_item_and_a_repeated_scripts_key_are_read(self):
        self.assertEqual(self.lines("t: ; npx a\nX := b; npx c\n", "Makefile"), [1])
        self.assertEqual(self.lines("steps:\n  -   run: uvx a\n  -\trun: uvx b\n"), [2, 3])
        self.assertEqual(self.lines('{\n  "scripts": {\n    "x": "npx a"\n  },\n  "scripts": {\n    "y": "npx b"\n  }\n}\n',
                                    "package.json"), [3, 6])
        self.assertEqual(self.lines('{"scripts": {"\\u00e9": "echo", "x": "npx a"},\n "lint-staged": {"*": "npx b"}}\n',
                                    "package.json"), [1, 2])

    def test_a_bin_whose_name_differs_from_its_package_passes_in_every_lockfile(self):
        for name, text in (("package-lock.json", '{"packages": {"node_modules/@biomejs/biome": {}}}\n'),
                           ("package.json", '{"devDependencies": {"@biomejs/biome": "1.0.0"}}\n'),
                           ("yarn.lock", '"@biomejs/biome@^1.0.0":\n  version "1.0.0"\n'),
                           ("pnpm-lock.yaml", "packages:\n  '@biomejs/biome@1.0.0':\n"),
                           ("bun.lock", '{"packages": {"@biomejs/biome": ["@biomejs/biome@1.0.0"]}}\n')):
            self.assertEqual(self.found(added("ci.sh", "npx biome ci\n"), added(name, text)), [], name)
        self.assertEqual(len(self.found(added("ci.sh", "npx biome ci\n"))), 1)

    def test_only_an_added_call_is_reported(self):
        old = "steps:\n  - run: npx foo\n"
        self.assertEqual(self.found(edited(WORKFLOW, old, old + "  - run: make\n")), [])
        self.assertEqual(self.found(edited(WORKFLOW, old, old + "  - run: uvx ruff\n")), [(WORKFLOW, 3, "warning")])


class SkipScan(unittest.TestCase):
    """conditional_lines makes one pass with a stack, so a big file is cheap."""

    BLOCKS = {"if", "elif", "else", "try", "except", "for", "while"}

    def test_the_flags_follow_blocks_and_stop_at_a_function(self):
        lines = ["class T:", "    def a(self):", "        if x:", "            for y in z:", "                skip()",
                 "        skip()", "    def b(self):", "        try:", "            pass", "        except E:",
                 "            skip()", "        with c:", "            skip()", "", "        # note", "        skip()"]
        flags = conditional_lines(lines, self.BLOCKS)
        self.assertEqual([flags[i] for i in (4, 5, 10, 12, 15)], [True, False, True, False, False])

    def test_twenty_thousand_skip_lines_are_scanned_in_well_under_the_time_the_quadratic_walk_took(self):
        text = "class T(unittest.TestCase):\n    def test_a(self):\n" + "        self.skipTest('x')\n" * 20_000
        start = time.monotonic()
        found = hits("tests/unconditional-skip", added("tests/test_big.py", text))
        self.assertEqual(len(found), 20_000)
        self.assertLess(time.monotonic() - start, 5, "the old walk took 22 s at this size")


if __name__ == "__main__":
    unittest.main()
