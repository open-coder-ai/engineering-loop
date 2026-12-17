"""tools/select_tests.py: which tier a run is, which modules a draft runs, and that the committed mapping is sound."""
import importlib.util
import ast
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
sys.path.insert(0, TOOLS)
spec = importlib.util.spec_from_file_location("select_tests", os.path.join(TOOLS, "select_tests.py"))
select_tests = importlib.util.module_from_spec(spec)
spec.loader.exec_module(select_tests)
import test_shards  # noqa: E402

MAPPING = select_tests.load_map()
EVERYTHING = test_shards.modules()
TIMES = test_shards.load_times()
DERIVED = {path: modules for path, modules in select_tests.derive().items()
           if not any(select_tests.matches(glob, path) for glob in MAPPING["whole"])}
SCRIPT = "plugins/engineering-loop/scripts/check_task.py"
SKILL = "plugins/engineering-loop/skills/build/SKILL.md"
SKILLS = os.path.join(ROOT, "plugins", "engineering-loop", "skills")
# Modules the review of the first round traced reading skill text without the literal name (glob, walk, helper).
SKILL_READERS_SEEN = ("test_gate_unread_item", "test_guard_index", "test_loop_md_bounded", "test_review3_driver",
                      "test_state_integrity")
WALKS = ("walk", "glob", "iglob", "rglob", "iterdir", "scandir", "listdir")
SKILL_HELPERS = ("test_command_census", "test_headless_rules")  # test modules that read every skill file
SKILL_WORDS = re.compile(r"(?<![\w-])(skills|plugins)(?![\w-])")
LOADERS = ("import_module", "__import__", "spec_from_file_location", "load_source", "run_path", "run_module")
ROOT_NAMES = re.compile(r"ROOT|REPO|PLUGIN|SKILL")


def skill_files():
    """Return the repository paths of every skills/<name>/SKILL.md."""
    return sorted(f"plugins/engineering-loop/skills/{name}/SKILL.md" for name in os.listdir(SKILLS)
                  if os.path.isfile(os.path.join(SKILLS, name, "SKILL.md")))


def missing_key(path):
    """Return the failure message for a skill file whose key in tools/test_map/ is missing or short."""
    return f"add a key for {os.path.dirname(path)} ({path}) in tools/test_map/, with every skill reader"


def calls_of(tree):
    """Return (the called name's last part, the call) for every call in a parsed module."""
    return [(item.func.attr if isinstance(item.func, ast.Attribute) else getattr(item.func, "id", ""), item)
            for item in ast.walk(tree) if isinstance(item, ast.Call)]


def reads_skills(text, helpers=SKILL_HELPERS):
    """Say whether a test module's source may read skill files (best-effort; a source it cannot classify counts).

    It does when it names SKILL.md; walks or globs with a string that holds a skills or plugins path
    part (alone or inside a longer path), or from a ROOT, REPO, PLUGIN or SKILL name that no path part narrows; imports a helper that reads
    every skill (`import a, helper`, `from tests.helper import x`, `from tests import helper`); loads one by name
    through importlib or `__import__`; or loads a module by a name it does not spell, or does not parse.
    """
    if "SKILL.md" in text:
        return True
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return True
    words = [item.value for item in ast.walk(tree) if isinstance(item, ast.Constant) and isinstance(item.value, str)]
    imported = set()
    for item in ast.walk(tree):
        if isinstance(item, ast.Import):
            imported |= {alias.name.split(".")[-1] for alias in item.names}
        elif isinstance(item, ast.ImportFrom):
            imported |= {(item.module or "").split(".")[-1]} | {alias.name for alias in item.names}
    if imported & set(helpers):
        return True
    for name, call in calls_of(tree):
        if name in LOADERS:
            named = [value for arg in call.args + [key.value for key in call.keywords]
                     for value in [item.value for item in ast.walk(arg) if isinstance(item, ast.Constant)]
                     if isinstance(value, str)]
            if any(helper in value for value in named for helper in helpers):
                return True
            if name in ("import_module", "__import__") and not named:
                return True
        if name in WALKS:
            parts = [item for arg in call.args + [call.func] for item in ast.walk(arg)]
            named = [item.value for item in parts if isinstance(item, ast.Constant) and isinstance(item.value, str)
                     and not set(item.value) & set("*?[")]
            rooted = [item.id for item in parts if isinstance(item, ast.Name) and ROOT_NAMES.search(item.id)]
            if any(SKILL_WORDS.search(value) for value in words) or (rooted and not named):
                return True
    return False


def skill_readers(folder=os.path.join(ROOT, "tests")):
    """Return the test modules of a folder whose source reads skill files, by reads_skills()."""
    found = set()
    for name in os.listdir(folder):
        if re.fullmatch(r"test_\w+\.py", name):
            with open(os.path.join(folder, name), encoding="utf-8") as handle:
                if reads_skills(handle.read()):
                    found.add(name[:-3])
    return found


def plan(event="pull_request", draft=True, changed=(), mapping=None):
    """Return the plan for a run, with the committed mapping unless one is given."""
    return select_tests.plan(event, draft, None if changed is None else list(changed), mapping or MAPPING,
                             EVERYTHING, TIMES)


class TierFromTheEvent(unittest.TestCase):
    """Only a push to a pull request that is still a draft runs less than the whole suite."""

    def assertWhole(self, result):
        self.assertEqual(result["tier"], "full")
        self.assertIsNone(result["modules"])
        self.assertEqual(result["count"], select_tests.FULL_SHARDS)

    def test_a_ready_pull_request_runs_the_whole_suite_whatever_changed(self):
        for changed in (["docs/README.md"], [SCRIPT], []):
            self.assertWhole(plan(draft=False, changed=changed))

    def test_a_push_to_main_and_a_run_by_hand_run_the_whole_suite(self):
        for event in ("push", "workflow_dispatch", "schedule"):
            self.assertWhole(plan(event=event, draft=False, changed=["docs/README.md"]))
            self.assertWhole(plan(event=event, draft=True, changed=["docs/README.md"]))

    def test_a_draft_whose_changed_files_are_unknown_runs_the_whole_suite(self):
        self.assertWhole(plan(changed=None))

    def test_a_changed_path_with_no_mapping_selects_the_whole_suite(self):
        for path in ("plugins/engineering-loop/skills/rules/gate-layers.md",
                     "plugins/engineering-loop/hooks/hooks.json", "tests/helpers.py", "something/new.txt",
                     ".github/CODEOWNERS"):
            self.assertNotIn(path, MAPPING["paths"])
            result = plan(changed=[path])
            self.assertWhole(result)
            self.assertIn("no mapping", result["reason"])

    def test_one_unmapped_path_among_mapped_ones_selects_the_whole_suite(self):
        self.assertWhole(plan(changed=[SCRIPT, "something/new.txt"]))

    def test_a_change_to_what_decides_which_tests_run_selects_the_whole_suite(self):
        for path in (".github/workflows/ci.yml", "tools/select_tests.py", "tools/test_map/core.txt",
                     "tools/test_map/paths/x.txt", "tools/test_shards.py", "tools/test_times.json"):
            result = plan(changed=[SCRIPT, path])
            self.assertWhole(result)
            self.assertIn("decides which tests run", result["reason"])
            self.assertNotIn(path, MAPPING["paths"])

    def test_a_mapping_that_names_a_missing_module_selects_the_whole_suite(self):
        broken = {**MAPPING, "paths": {SCRIPT: ["test_does_not_exist"]}}
        self.assertWhole(plan(changed=[SCRIPT], mapping=broken))

    def test_a_deleted_test_module_selects_the_whole_suite(self):
        self.assertWhole(plan(changed=["tests/test_deleted_long_ago.py"]))


class DraftTier(unittest.TestCase):
    """A draft runs the core set and the modules the changed files map to."""

    def test_a_mapped_script_runs_its_modules_and_the_core_set(self):
        result = plan(changed=[SCRIPT])
        self.assertEqual(result["tier"], "draft")
        self.assertEqual(set(result["modules"]), set(MAPPING["paths"][SCRIPT]) | set(MAPPING["core"]))
        self.assertIn("test_check_task", result["modules"])

    def test_a_changed_test_module_runs_itself(self):
        result = plan(changed=["tests/test_select_tests.py"])
        self.assertEqual(result["tier"], "draft")
        self.assertIn("test_select_tests", result["modules"])

    def test_no_changed_file_runs_the_core_set(self):
        result = plan(changed=[])
        self.assertEqual((result["tier"], result["modules"]), ("draft", sorted(MAPPING["core"])))

    def test_the_modules_are_sorted_once_each_and_part_of_the_suite(self):
        result = plan(changed=[SCRIPT, "tools/build_packaging.py"])
        self.assertEqual(result["modules"], sorted(set(result["modules"])))
        self.assertLessEqual(set(result["modules"]), set(EVERYTHING))

    def test_the_shard_count_follows_the_estimated_seconds_and_never_exceeds_the_modules(self):
        fast = {**MAPPING, "paths": {SCRIPT: ["test_agent_packaging"]}}  # one fast module: its own times decide, not the map's
        small = plan(changed=[SCRIPT], mapping=fast)
        self.assertEqual(small["count"], 1)
        slow = {**MAPPING, "paths": {SCRIPT: ["test_project_run", "test_dry_run_project", "test_dry_run_agent"]}}
        result = plan(changed=[SCRIPT], mapping=slow)
        self.assertGreater(result["count"], 1)
        self.assertLessEqual(result["count"], len(result["modules"]))
        for number in range(result["count"]):
            self.assertTrue(test_shards.shard_ids(number, result["count"], result["modules"]), number)

    def test_the_core_set_is_small_and_fast(self):
        seconds = sum(TIMES.get(name, 0) for name in MAPPING["core"])
        self.assertLess(seconds, 60)
        self.assertLess(len(MAPPING["core"]), 30)


SCRIPTS = "plugins/engineering-loop/scripts"


def node(name):
    """Return the import-graph node of a script."""
    return f"{SCRIPTS}/{name}"


class FollowsImports(unittest.TestCase):
    """A change to a script also selects the modules of every script that imports it, directly or not."""

    SUITE = [f"test_m{number}" for number in range(10)]

    def mapping(self, **entries):
        """Return a mapping whose scripts have the given modules (name -> list)."""
        paths = {f"{SCRIPTS}/{name}.py": modules for name, modules in entries.items()}
        return {"core": ["test_m9"], "whole": [], "docs": {"paths": [], "modules": []}, "paths": paths}

    def run_plan(self, changed, graph, mapping):
        """Return the plan of a draft that changes the named scripts."""
        paths = [f"{SCRIPTS}/{name}.py" for name in changed]
        return select_tests.plan("pull_request", True, paths, mapping, self.SUITE, {}, graph)

    def test_a_changed_helper_selects_the_modules_of_its_importer_and_of_theirs(self):
        graph = {node("helper"): {node("middle")}, node("middle"): {node("top")}}
        mapping = self.mapping(helper=["test_m0"], middle=["test_m1"], top=["test_m2"])
        self.assertEqual(self.run_plan(["helper"], graph, mapping)["modules"], ["test_m0", "test_m1", "test_m2", "test_m9"])
        self.assertEqual(self.run_plan(["top"], graph, mapping)["modules"], ["test_m2", "test_m9"])

    def test_a_script_nothing_imports_adds_nothing(self):
        graph = {node("helper"): {node("top")}}
        mapping = self.mapping(helper=["test_m0"], top=["test_m2"], alone=["test_m3"])
        self.assertEqual(self.run_plan(["alone"], graph, mapping)["modules"], ["test_m3", "test_m9"])

    def test_a_cycle_ends(self):
        graph = {node("a"): {node("b")}, node("b"): {node("a")}}
        mapping = self.mapping(a=["test_m0"], b=["test_m1"])
        self.assertEqual(self.run_plan(["a"], graph, mapping)["modules"], ["test_m0", "test_m1", "test_m9"])
        self.assertEqual(select_tests.reaching(node("a"), graph), {node("a"), node("b")})

    def test_reaching_more_than_half_the_suite_runs_all_of_it_and_says_so(self):
        graph = {node("helper"): {node("top")}}
        mapping = self.mapping(helper=["test_m0", "test_m1"], top=["test_m2", "test_m3", "test_m4"])
        result = self.run_plan(["helper"], graph, mapping)
        self.assertEqual((result["tier"], result["modules"], result["count"]), ("full", None, 16))
        self.assertIn("more than half", result["reason"])

    def test_a_file_that_does_not_parse_runs_the_whole_suite_for_a_script_but_not_for_a_test(self):
        mapping = self.mapping(helper=["test_m0"])
        self.assertEqual(self.run_plan(["helper"], False, mapping)["tier"], "full")
        self.assertEqual(select_tests.plan("pull_request", True, ["tests/test_select_tests.py"], mapping, self.SUITE + ["test_select_tests"],
                                            {}, False)["tier"], "draft")

    def test_the_graph_is_read_from_import_statements(self):
        with tempfile.TemporaryDirectory() as folder:
            for top in select_tests.MAPPED_ROOTS:
                os.makedirs(os.path.join(folder, top))
            scripts = os.path.join(folder, SCRIPTS)
            os.makedirs(os.path.join(scripts, "pkg"))
            files = {"base.py": "X = 1\n", "mid.py": "import base\n", "top.py": "def f():\n    from mid import X\n",
                     "pkg/part.py": "import base\n", "user.py": "import pkg.part\nfrom . import base\nimport os\n",
                     "self.py": "import self\n"}
            for name, text in files.items():
                with open(os.path.join(scripts, name), "w", encoding="utf-8") as handle:
                    handle.write(text)
            graph = select_tests.importers(folder)
            self.assertEqual(graph[node("base")], {node("mid"), node("pkg")})
            self.assertEqual(graph[node("mid")], {node("top")})
            self.assertEqual(graph[node("pkg")], {node("user")})
            self.assertNotIn(node("self"), graph)
            with open(os.path.join(scripts, "broken.py"), "w", encoding="utf-8") as handle:
                handle.write("def (:\n")
            with self.assertRaises(SyntaxError):
                select_tests.importers(folder)

    def test_a_data_file_selects_the_modules_of_the_script_that_reads_it(self):
        data = f"{SCRIPTS}/areas.json"
        graph = {node("areas.json"): {node("reader")}}
        mapping = self.mapping(**{"areas.json": ["test_m0"], "reader": ["test_m1"]})
        result = select_tests.plan("pull_request", True, [data], mapping, self.SUITE, {}, graph)
        self.assertEqual(result["modules"], ["test_m0", "test_m1", "test_m9"])

    def test_a_data_file_that_no_script_or_tool_names_runs_the_whole_suite(self):
        mapping = self.mapping(**{"areas.json": ["test_m0"]})
        result = {}
        for graph in ({}, {node("other.json"): {node("reader")}}):
            result = select_tests.plan("pull_request", True, [f"{SCRIPTS}/areas.json"], mapping, self.SUITE, {}, graph)
            self.assertEqual(result["tier"], "full")
        self.assertIn("data file", result["reason"])

    def test_a_script_that_runs_another_or_reads_a_data_file_depends_on_it_but_a_comment_does_not(self):
        with tempfile.TemporaryDirectory() as folder:
            for top in select_tests.MAPPED_ROOTS:
                os.makedirs(os.path.join(folder, top))
            scripts = os.path.join(folder, SCRIPTS)
            files = {"worker.py": "X = 1\n", "areas.json": "{}\n", "other.json": "{}\n", "quiet.py": "Y = 1\n",
                     "caller.py": '"""Runs quiet.py and reads other.json."""\n# worker.py areas.json\n'
                                  'import subprocess\nsubprocess.run(["python3", "worker.py"])\nREAD = "areas.json"\n'}
            for name, text in files.items():
                with open(os.path.join(scripts, name), "w", encoding="utf-8") as handle:
                    handle.write(text)
            graph = select_tests.importers(folder)
        self.assertEqual(graph[node("worker")], {node("caller")})
        self.assertEqual(graph[node("areas.json")], {node("caller")})
        self.assertNotIn(node("quiet"), graph)
        self.assertNotIn(node("other.json"), graph)

    def test_in_this_repository_the_data_files_and_subprocess_scripts_reach_their_readers_tests(self):
        graph = select_tests.importers()
        mapping = select_tests.updated(MAPPING, DERIVED)
        cases = {"check_areas.json": ("test_select_checks", "test_check_task", "test_e2e_run"),
                 "secret_files.json": ("test_guard_checks_more", "test_guard_safety", "test_loop_gate"),
                 "headless.json": ("test_confirmation2_driver", "test_dry_run_project"),
                 "gate_project_options.json": ("test_gate_project_options",),
                 "guard_scan.py": ("test_project_trust_more",),
                 "select_checks.py": ("test_dry_run", "test_dry_run_clean_guard"),
                 "check_coverage.py": ("test_dry_run",)}
        edges = {"check_areas.json": "select_checks", "secret_files.json": "gate_base", "headless.json": "project_run",
                 "gate_project_options.json": "gate_project_read", "guard_scan.py": "project_guard_run",
                 "select_checks.py": "dry_run", "check_coverage.py": "dry_run"}
        for name, reader in edges.items():
            target = node(name[:-3] if name.endswith(".py") else name)
            self.assertIn(node(reader), graph[target], name)
        for name, wanted in cases.items():
            result = select_tests.plan("pull_request", True, [f"{SCRIPTS}/{name}"], mapping, EVERYTHING, TIMES, graph)
            self.assertTrue(result["modules"] is None or set(wanted) <= set(result["modules"]), name)

    def test_when_the_graph_cannot_be_built_the_whole_suite_runs(self):
        for error in (SyntaxError("bad"), OSError("gone"), ValueError("odd")):
            with tempfile.TemporaryDirectory() as folder, unittest.mock.patch.object(select_tests, "importers", side_effect=error):
                changed = os.path.join(folder, "changed")
                with open(changed, "wb") as handle:
                    handle.write(f"{SCRIPT}\0".encode())
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertEqual(select_tests.main(["--event", "pull_request", "--draft", "true",
                                                        "--changed", changed]), 0)
            values = dict(line.split("=", 1) for line in out.getvalue().splitlines())
            self.assertEqual((values["tier"], values["modules"], values["count"]), ("full", "", "16"), error)
            self.assertIn("could not be parsed", values["summary"])

    def test_a_package_file_counts_as_its_package(self):
        self.assertEqual(select_tests.node_of(f"{SCRIPTS}/guard_checks/secrets.py"), node("guard_checks"))
        self.assertEqual(select_tests.node_of(f"{SCRIPTS}/loop_gate.py"), node("loop_gate"))
        self.assertEqual(select_tests.node_of(f"{SCRIPTS}/headless.json"), node("headless.json"))
        self.assertIsNone(select_tests.node_of("docs/a.md"))

    def test_in_this_repository_a_change_to_gate_seen_reaches_loop_gates_tests(self):
        graph = select_tests.importers()
        self.assertIn(node("loop_gate"), select_tests.reaching(node("gate_seen"), graph))
        mapping = select_tests.updated(MAPPING, DERIVED)
        for name in ("gate_seen", "gate_session", "gate_reads", "loop_md"):
            result = select_tests.plan("pull_request", True, [f"{SCRIPTS}/{name}.py"], mapping, EVERYTHING, TIMES, graph)
            modules = result["modules"]
            self.assertTrue(modules is None or {"test_gate_a4", "test_a2_fail_closed", "test_e2e_run"} <= set(modules), name)
        small = select_tests.plan("pull_request", True, [SCRIPT], mapping, EVERYTHING, TIMES, graph)
        self.assertEqual(small["tier"], "draft")


class DocsTier(unittest.TestCase):
    """A change to docs, Markdown or figure files only runs the figure and docs tests."""

    def test_docs_markdown_and_figures_run_the_docs_tests_alone(self):
        for changed in (["docs/architecture.md"], ["README.md", "CHANGELOG.md"], ["docs/assets/hero.png"],
                        ["plugins/engineering-loop/README.md", "docs/assets/overview.json"]):
            result = plan(changed=changed)
            self.assertEqual(result["tier"], "docs", changed)
            self.assertEqual(result["modules"], sorted(MAPPING["docs"]["modules"]))
        self.assertIn("test_figure", MAPPING["docs"]["modules"])

    def test_a_skill_is_not_a_doc_even_though_it_is_markdown(self):
        result = plan(changed=["plugins/engineering-loop/skills/rules/SKILL.md"])
        self.assertEqual(result["tier"], "draft")
        self.assertNotEqual(result["tier"], "docs")
        self.assertIn("test_check_skill_frontmatter", result["modules"])

    def test_docs_with_a_mapped_script_run_both_sets(self):
        result = plan(changed=["docs/architecture.md", SCRIPT])
        self.assertEqual(result["tier"], "draft")
        self.assertLessEqual(set(MAPPING["docs"]["modules"]), set(result["modules"]))
        self.assertIn("test_check_task", result["modules"])

    def test_docs_with_an_unmapped_file_run_everything(self):
        self.assertEqual(plan(changed=["docs/architecture.md", "something/new.txt"])["tier"], "full")

    def test_a_ready_pull_request_that_changes_only_docs_still_runs_everything(self):
        self.assertEqual(plan(draft=False, changed=["docs/architecture.md"])["tier"], "full")


class Globs(unittest.TestCase):
    """`*` stays in one folder, `**` crosses folders, everything else is literal."""

    def test_matching(self):
        match = select_tests.matches
        self.assertTrue(match("docs/**", "docs/assets/hero.png"))
        self.assertTrue(match("*.md", "README.md"))
        self.assertFalse(match("*.md", "plugins/engineering-loop/skills/x/SKILL.md"))
        self.assertFalse(match("docs/**", "docsx/a.md"))
        self.assertFalse(match("a.py", "ab.py"))
        self.assertTrue(match("a?.py", "ab.py"))


class OutputLines(unittest.TestCase):
    """The tool's output is read as $GITHUB_OUTPUT lines, so a hostile path must stay on one line."""

    def run_tool(self, *args):
        """Run the tool and return its stdout lines."""
        done = subprocess.run([sys.executable, os.path.join(TOOLS, "select_tests.py"), *args], capture_output=True,
                              text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.splitlines()

    def changed_file(self, folder, *paths):
        """Write a NUL-separated list of paths and return its name."""
        name = os.path.join(folder, "changed")
        with open(name, "wb") as handle:
            handle.write(b"\0".join(path.encode() for path in paths) + b"\0")
        return name

    def test_a_hostile_path_cannot_add_an_output_line(self):
        with tempfile.TemporaryDirectory() as folder:
            hostile = "x\ntier=docs\n::set-output name=tier::docs"
            lines = self.run_tool("--event", "pull_request", "--draft", "true",
                                  "--changed", self.changed_file(folder, hostile))
        self.assertEqual([line.split("=")[0] for line in lines], ["tier", "modules", "count", "shards", "summary"])
        self.assertEqual(lines[0], "tier=full")
        self.assertNotIn("\n", "".join(lines))

    def test_a_draft_prints_its_modules_count_and_shard_list(self):
        with tempfile.TemporaryDirectory() as folder:
            lines = self.run_tool("--event", "pull_request", "--draft", "true",
                                  "--changed", self.changed_file(folder, SCRIPT))
        values = dict(line.split("=", 1) for line in lines)
        self.assertEqual(values["tier"], "draft")
        self.assertIn("test_check_task", values["modules"].split())
        self.assertEqual(json.loads(values["shards"]), list(range(int(values["count"]))))
        self.assertTrue(values["summary"].startswith("tier draft: "))

    def test_the_whole_suite_prints_no_module_list_and_sixteen_shards(self):
        values = dict(line.split("=", 1) for line in self.run_tool("--event", "push"))
        self.assertEqual((values["tier"], values["modules"], values["count"]), ("full", "", "16"))
        self.assertEqual(json.loads(values["shards"]), list(range(16)))

    def test_a_draft_that_changes_one_skill_file_runs_the_frontmatter_check(self):
        with tempfile.TemporaryDirectory() as folder:
            lines = self.run_tool("--event", "pull_request", "--draft", "true",
                                  "--changed", self.changed_file(folder, SKILL))
        values = dict(line.split("=", 1) for line in lines)
        self.assertEqual(values["tier"], "draft")
        self.assertIn("test_check_skill_frontmatter", values["modules"].split())

    def test_a_draft_without_a_changed_file_list_runs_everything(self):
        values = dict(line.split("=", 1) for line in self.run_tool("--event", "pull_request", "--draft", "true"))
        self.assertEqual(values["tier"], "full")


class CommittedMapping(unittest.TestCase):
    """tools/test_map/ names real modules, and never less than the tests that name a file."""

    def test_every_named_module_exists(self):
        named = set(MAPPING["core"]) | set(MAPPING["docs"]["modules"])
        for modules in MAPPING["paths"].values():
            named |= set(modules)
        self.assertEqual(sorted(named - set(EVERYTHING)), [])

    def test_every_key_of_the_mapping_is_a_real_path_or_a_folder_glob(self):
        for key in MAPPING["paths"]:
            folder = key[:-3] if key.endswith("/**") else key
            self.assertTrue(os.path.exists(os.path.join(ROOT, folder)), key)

    def test_a_test_module_added_since_the_file_was_written_is_still_selected(self):
        """The run merges the tool's own scan of the tests into the committed mapping, so a new module cannot be missed."""
        with tempfile.TemporaryDirectory() as folder:
            for top in select_tests.MAPPED_ROOTS:
                os.makedirs(os.path.join(folder, top))
            open(os.path.join(folder, "plugins/engineering-loop/scripts/check_task.py"), "w").close()
            os.makedirs(os.path.join(folder, "tests"))
            with open(os.path.join(folder, "tests", "test_brand_new.py"), "w", encoding="utf-8") as handle:
                handle.write("import check_task\n")
            derived = select_tests.derive(folder)
        self.assertEqual(derived[SCRIPT], ["test_brand_new"])
        merged = select_tests.updated(MAPPING, derived)
        self.assertIn("test_brand_new", merged["paths"][SCRIPT])
        self.assertLessEqual(set(MAPPING["paths"][SCRIPT]), set(merged["paths"][SCRIPT]))
        result = select_tests.plan("pull_request", True, [SCRIPT], merged, EVERYTHING + ["test_brand_new"], TIMES)
        self.assertIn("test_brand_new", result["modules"])

    def test_the_whole_suite_is_never_narrowed_by_the_scan(self):
        merged = select_tests.updated(MAPPING, DERIVED)
        self.assertEqual(plan(draft=False, changed=[SCRIPT], mapping=merged)["modules"], None)

    def test_the_folder_is_in_the_layout_the_tool_writes(self):
        found = {}
        for base, _, names in os.walk(select_tests.MAP):
            for name in names:
                with open(os.path.join(base, name), encoding="utf-8", newline="") as handle:
                    found[os.path.relpath(base, select_tests.MAP).replace(os.sep, "/") + "/" + name] = handle.read()
        self.assertEqual({key[2:] if key.startswith("./") else key: text for key, text in found.items()},
                         select_tests.render(MAPPING))

    def test_every_list_is_a_file_of_one_module_for_each_line(self):
        files = select_tests.render(MAPPING)
        self.assertEqual(files["core.txt"].splitlines(), MAPPING["core"])
        self.assertEqual(files["paths/plugins/engineering-loop/scripts/check_task.py.txt"].splitlines(),
                         MAPPING["paths"]["plugins/engineering-loop/scripts/check_task.py"])
        self.assertEqual(files["paths/evals/@.txt"].splitlines(), MAPPING["paths"]["evals/**"])
        self.assertEqual(len([name for name in files if name.startswith("paths/")]), len(MAPPING["paths"]))
        for name, text in files.items():
            self.assertTrue(text.endswith("\n") and "\r" not in text and "\n\n" not in text, name)

    def test_the_layout_reads_back_the_mapping_it_was_written_from(self):
        with tempfile.TemporaryDirectory() as folder:
            target = os.path.join(folder, "test_map")
            select_tests.write_map(MAPPING, target)
            self.assertEqual(select_tests.load_map(target), MAPPING)
            self.assertEqual(list(select_tests.load_map(target)["paths"]), list(MAPPING["paths"]))

    def test_writing_removes_the_file_of_a_source_that_left_the_mapping(self):
        with tempfile.TemporaryDirectory() as folder:
            target = os.path.join(folder, "test_map")
            select_tests.write_map(MAPPING, target)
            smaller = {**MAPPING, "paths": dict(list(MAPPING["paths"].items())[1:])}
            select_tests.write_map(smaller, target)
            self.assertEqual(select_tests.load_map(target), smaller)

    def test_update_map_rewrites_the_files_from_what_they_held_and_a_second_run_changes_nothing(self):
        def snapshot(folder):
            found = {}
            for base, _, names in os.walk(folder):
                for name in names:
                    with open(os.path.join(base, name), "rb") as handle:
                        found[os.path.relpath(os.path.join(base, name), folder)] = handle.read()
            return found
        with tempfile.TemporaryDirectory() as folder:
            copy = os.path.join(folder, "test_map")
            select_tests.write_map(MAPPING, copy)
            before = select_tests.MAP
            select_tests.MAP = copy
            try:
                self.assertEqual(select_tests.main(["--update-map"]), 0)
                first = snapshot(copy)
                self.assertEqual(select_tests.main(["--update-map"]), 0)
            finally:
                select_tests.MAP = before
            self.assertEqual(snapshot(copy), first)
            self.assertEqual(select_tests.load_map(copy), select_tests.updated(MAPPING, DERIVED))

    def test_a_file_that_is_not_a_txt_file_under_paths_is_refused_not_ignored(self):
        with tempfile.TemporaryDirectory() as folder:
            target = os.path.join(folder, "test_map")
            select_tests.write_map(MAPPING, target)
            with open(os.path.join(target, "paths", "stray.json"), "w", encoding="utf-8") as handle:
                handle.write("[]\n")
            with self.assertRaises(ValueError) as caught:
                select_tests.load_map(target)
            self.assertIn("paths/stray.json", str(caught.exception))
            before = select_tests.MAP
            select_tests.MAP = target
            try:
                with contextlib.redirect_stderr(io.StringIO()) as shown:
                    self.assertEqual(select_tests.main(["--update-map"]), 2)
            finally:
                select_tests.MAP = before
            self.assertEqual(len(shown.getvalue().splitlines()), 1)
            self.assertIn("stray.json", shown.getvalue())

    def test_update_map_refuses_sources_whose_files_would_collide(self):
        for names in (["tools/a.py", "tools/A.py"], ["tools/x/**", "tools/x/@"], ["@"], ["tools/x/**", "tools/X/**"]):
            mapping = {**MAPPING, "paths": {name: ["test_x"] for name in names}}
            with self.assertRaises(ValueError) as caught:
                select_tests.render(mapping)
            self.assertTrue(any(name in str(caught.exception) for name in names), names)
        with tempfile.TemporaryDirectory() as folder:
            target = os.path.join(folder, "test_map")
            select_tests.write_map(MAPPING, target)
            first = next(iter(MAPPING["paths"]))
            bad = {**MAPPING, "paths": {**MAPPING["paths"], first.upper(): ["test_x"]}}
            with self.assertRaises(ValueError):
                select_tests.write_map(bad, target)
            self.assertEqual(select_tests.load_map(target), MAPPING)

    def test_two_branches_that_add_different_modules_to_one_source_merge_without_a_conflict(self):
        key = "plugins/engineering-loop/scripts/check_task.py"
        modules = MAPPING["paths"][key]
        self.assertGreater(len(modules), 3)
        ours = {**MAPPING, "paths": {**MAPPING["paths"], key: sorted(modules + ["test_aaa_ours"])}}
        theirs = {**MAPPING, "paths": {**MAPPING["paths"], key: sorted(modules + ["test_zzz_theirs"])}}
        with tempfile.TemporaryDirectory() as folder:
            texts = []
            for name, mapping in (("base", MAPPING), ("ours", ours), ("theirs", theirs)):
                texts.append(os.path.join(folder, name))
                with open(texts[-1], "w", encoding="utf-8", newline="") as handle:
                    handle.write(select_tests.render(mapping)["paths/" + key + ".txt"])
            done = subprocess.run(["git", "merge-file", "-p", texts[1], texts[0], texts[2]], capture_output=True,
                                  text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("test_aaa_ours", done.stdout)
        self.assertIn("test_zzz_theirs", done.stdout)

    def test_an_update_adds_a_module_that_names_a_file_and_removes_none(self):
        before = {**MAPPING, "paths": {SCRIPT: ["test_hand_added"]}}
        after = select_tests.updated(before, {SCRIPT: ["test_check_task"], "tools/new.py": ["test_new"], "x": []})
        self.assertEqual(after["paths"], {SCRIPT: ["test_check_task", "test_hand_added"], "tools/new.py": ["test_new"]})

    def test_every_skill_file_selects_the_frontmatter_check_and_the_docs_modules(self):
        found = skill_files()
        self.assertIn(SKILL, found)
        for path in found:
            result = plan(changed=[path])
            self.assertEqual(result["tier"], "draft", missing_key(path))
            wanted = {"test_check_skill_frontmatter"} | set(MAPPING["docs"]["modules"]) | set(MAPPING["core"])
            self.assertLessEqual(wanted, set(result["modules"]), path)

    def test_every_test_module_that_reads_a_skill_file_is_mapped_from_every_skill_file(self):
        readers = skill_readers()
        self.assertIn("test_check_skill_frontmatter", readers)
        for name in SKILL_READERS_SEEN:
            self.assertIn(name, readers)
        for path in skill_files():
            mapped = set(MAPPING["paths"].get(path, [])) | set(MAPPING["core"])
            self.assertEqual(sorted(readers - mapped), [], missing_key(path))

    def test_the_reader_scan_finds_a_glob_a_walk_and_a_shared_helper(self):
        cases = {"x = glob.glob(os.path.join(PLUGIN, 'skills', '**', '*.md'))\n": True,
                 "for top in ('plugins', 'tests'):\n    os.walk(top)\n": True,
                 "from test_command_census import census\n": True,
                 "import test_headless_rules as headless\n": True,
                 "path = 'skills/build/SKILL.md'\n": True,
                 "os.listdir(os.path.join(ROOT, 'tests'))\n": False,
                 "name = 'skills'\n": False}
        for text, expected in cases.items():
            self.assertEqual(reads_skills(text), expected, text)

    def test_the_reader_scan_sees_a_walk_a_path_and_an_import_that_the_first_scan_missed(self):
        cases = ['for path in Path(ROOT, "plugins").rglob("*.md"):\n    self.assertNotIn("ZZQQ", path.read_text())\n',
                 'for path in (ROOT / "x").glob("*.md"):\n    pass\nbase = "plugins/engineering-loop"\n',
                 'os.walk(os.path.join(ROOT, "plugins", "engineering-loop"))\n',
                 'Path(PLUGIN).iterdir()\n', 'os.walk(ROOT)\n', 'Path(ROOT).rglob("*.md")\n',
                 'for name in os.listdir(SKILLS_DIR):\n    pass\n',
                 'from tests.test_command_census import census\n',
                 'from tests import test_headless_rules\n',
                 'import os, test_command_census\n',
                 'import importlib\nimportlib.import_module("test_command_census")\n',
                 'import importlib\nimportlib.import_module("tests.test_headless_rules")\n',
                 'import importlib\nimportlib.import_module(name)\n',
                 '__import__(NAME)\n',
                 'importlib.util.spec_from_file_location("c", os.path.join(TESTS, "test_command_census.py"))\n',
                 'def broken(:\n']
        for text in cases:
            self.assertTrue(reads_skills(text), text)

    def test_the_reader_scan_leaves_alone_a_module_that_reads_no_skill(self):
        cases = ['os.listdir(os.path.join(ROOT, "tests"))\n', 'name = "skills"\n',
                 'import os, importlib\nimportlib.import_module("project_run")\n',
                 'from tests.helpers import load\n', 'Path(ROOT, "tests").rglob("*.md")\n',
                 'os.walk(folder)\nname = "engineering-loop.md"\n',
                 'import test_census_not\n']
        for text in cases:
            self.assertFalse(reads_skills(text), text)

    def test_a_new_test_that_walks_the_plugin_folder_is_a_reader_and_so_has_to_be_mapped(self):
        with tempfile.TemporaryDirectory() as folder:
            for name, text in {"test_zz_new.py": 'Path(ROOT, "plugins").rglob("*.md")\n',
                               "test_zz_helper.py": "import os, test_command_census\n",
                               "test_zz_plain.py": "x = 1\n", "notes.py": "SKILL.md\n"}.items():
                with open(os.path.join(folder, name), "w", encoding="utf-8") as handle:
                    handle.write(text)
            found = skill_readers(folder)
        self.assertEqual(found, {"test_zz_new", "test_zz_helper"})
        mapped = set(MAPPING["paths"][SKILL]) | set(MAPPING["core"])
        self.assertEqual(sorted(found - mapped), ["test_zz_helper", "test_zz_new"])

    def test_the_two_modules_whose_skill_reads_were_not_mutated_are_readers(self):
        readers = skill_readers()
        for name in ("test_project_run", "test_dry_run_agent"):
            self.assertIn(name, readers)
            self.assertIn(name, MAPPING["paths"][SKILL])

    def test_the_core_set_and_the_docs_set_are_lists_of_unique_modules(self):
        for names in (MAPPING["core"], MAPPING["docs"]["modules"]):
            self.assertEqual(len(names), len(set(names)))
            self.assertTrue(names)


class MapRefreshesBeyondItsRoots(unittest.TestCase):
    """A hook, skill or template entry is refreshed like a script's, so a change to it selects every module naming it."""

    HOOKS = "plugins/engineering-loop/hooks/claude-hooks.json"

    @staticmethod
    def refreshed(mapping):
        """Return the mapping as select_tests refreshes it: every key it holds is derived again."""
        return select_tests.updated(mapping, select_tests.derive(extra=mapping["paths"]))

    def test_every_module_that_names_the_hooks_file_is_in_its_entry(self):
        def reads(name):
            """Return the text of a test module, closing the file."""
            with open(os.path.join(ROOT, "tests", name), encoding="utf-8") as handle:
                return handle.read()

        named = sorted(name[:-3] for name in os.listdir(os.path.join(ROOT, "tests"))
                       if re.fullmatch(r"test_\w+\.py", name) and "claude-hooks.json" in reads(name))
        entry = select_tests.load_map()["paths"][self.HOOKS]
        self.assertEqual(sorted(set(named) - set(entry)), [])
        self.assertGreater(len(named), 4)

    def test_a_stale_entry_outside_the_roots_is_extended_not_replaced(self):
        mapping = {**MAPPING, "paths": {**MAPPING["paths"], self.HOOKS: ["test_loop_gate"]}}
        entry = self.refreshed(mapping)["paths"][self.HOOKS]
        self.assertIn("test_loop_gate", entry)
        self.assertIn("test_agent_hooks", entry)

    def test_a_path_the_map_does_not_hold_stays_unmapped_so_it_runs_the_whole_suite(self):
        refreshed = self.refreshed(MAPPING)["paths"]
        self.assertNotIn("plugins/engineering-loop/hooks/codex-hooks.json", refreshed)


class MapIsCurrent(unittest.TestCase):
    """tools/test_map/ is what --update-map writes now, so a new test that names a file cannot leave the map behind."""

    def test_the_committed_map_equals_a_fresh_update_map(self):
        fresh = select_tests.render(select_tests.updated(select_tests.load_map(), select_tests.derive(extra=select_tests.load_map()["paths"])))
        base = select_tests.MAP
        on_disk = {os.path.relpath(os.path.join(top, name), base).replace(os.sep, "/")
                   for top, _, names in os.walk(base) for name in names}
        stale = sorted(on_disk ^ set(fresh))
        for name in sorted(set(fresh) & on_disk):
            with open(os.path.join(base, *name.split("/")), encoding="utf-8", newline="") as handle:
                if handle.read() != fresh[name]:
                    stale.append(name)
        self.assertEqual(stale, [], f"{len(stale)} map files differ: run python3 tools/select_tests.py --update-map")


if __name__ == "__main__":
    unittest.main()
