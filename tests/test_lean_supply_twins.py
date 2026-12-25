"""A lock file that changes alone and an action by tag in a lean run: the hostile twins stay refused, the honest pass."""
import copy
import json
import os
import subprocess
import tempfile
import unittest

from helpers import SCRIPTS  # noqa: F401  (hermetic environment first)
from lean_samples import git, write

import lean_end
import lean_end_data as data
import lean_facts_scan as scan
import loop_paths
from guard_checks import lock_read

NPM = "https://registry.npmjs.org/"
ELSEWHERE = "https://packages.example.com/"
SHA = "0123456789abcdef0123456789abcdef01234567"


def packed(name, version, registry=NPM, mark="", **more):
    """Return a package-lock entry of a registry's tarball."""
    return {"version": version, "resolved": f"{registry}{name}/-/{name.split('/')[-1]}-{version}.tgz",
            "integrity": f"sha512-{name.strip('@').replace('/', '')}{version.replace('.', '')}{mark}==", **more}


def lock(packages, version=3, **more):
    """Return a package-lock.json with a root that needs a and lodash."""
    root = {"name": "x", "dependencies": {"a": "^1.0.0", "lodash": "^4.0.0"}}
    return {"name": "x", "lockfileVersion": version, "packages": {"": root, **packages}, **more}


OLD = lock({"node_modules/a": packed("a", "1.0.0", dependencies={"b": "^1.0.0"}), "node_modules/b": packed("b", "1.0.0"),
            "node_modules/lodash": packed("lodash", "4.17.20")})


def npm(change=None, **packages):
    """Return OLD with these entries (`node_modules__a`) replaced, then edited by `change`."""
    new = copy.deepcopy(OLD)
    new["packages"].update({f"node_modules/{name}": entry for name, entry in packages.items()})
    if change:
        change(new)
    return new


def text(lock_file):
    """Return a lock file as npm writes it."""
    return json.dumps(lock_file, indent=2) + "\n"


def workflow(*steps, head="on: push\npermissions:\n  contents: read\n"):
    """Return a workflow with these steps."""
    return head + "jobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n" + "".join(f"      - {one}\n" for one in steps)


CHECKOUT = "uses: actions/checkout@v4"
CI, NEW = ".github/workflows/ci.yml", ".github/workflows/lint.yml"
CI_TEXT = workflow(CHECKOUT, "run: npm test")


class Twins(unittest.TestCase):
    """What the scan of a lean run says of one change."""

    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp(prefix="lean-twins-")
        cls.addClassCleanup(loop_paths.rmtree, cls.root, ignore_errors=True)
        subprocess.run(["git", "init", "-q", cls.root], check=True)

    def rows(self, before, after):
        """Return the rows of the change from one set of files to another that stop a run."""
        for name in git(self.root, "ls-files").splitlines():
            os.remove(os.path.join(self.root, name))
        commits = []
        for files in ({"readme.txt": "x\n", **before}, after):
            write(self.root, files)
            git(self.root, "add", "-A")
            git(self.root, "commit", "-q", "--allow-empty", "-m", "c")
            commits.append(git(self.root, "rev-parse", "HEAD"))
        return [row for row in scan.scans(self.root, *commits)[1] if row.startswith("error: ")]

    def refused(self, before, after):
        self.assertTrue(self.rows(before, after), "a hostile twin got through")

    def passes(self, before, after):
        self.assertEqual(self.rows(before, after), [])


class LockFileAlone(Twins):
    """package-lock.json changed and package.json did not."""

    def hostile(self, after, before=None):
        self.refused({"package.json": "{}\n", "package-lock.json": text(before or OLD)}, {"package-lock.json": after
                     if isinstance(after, str) else text(after)})

    def honest(self, after, before=None):
        self.passes({"package.json": "{}\n", "package-lock.json": text(before or OLD)}, {"package-lock.json": text(after)})

    def test_hostile_an_address_that_is_not_the_projects_registry(self):
        self.hostile(npm(a=packed("a", "1.0.1", ELSEWHERE)))
        self.hostile(npm(a=packed("a", "1.0.1", "https://registry.npmjs.org.example.com/")))
        self.hostile(npm(a=packed("a", "1.0.1", "http://registry.npmjs.org/")))
        self.hostile(npm(a=packed("a", "1.0.1", "https://registry.npmjs.org@example.com/")))
        self.hostile(npm(a={**packed("a", "1.0.1"), "resolved": NPM + "other/-/other-1.0.1.tgz"}))
        self.hostile(npm(a={**packed("a", "1.0.1"), "resolved": NPM + "a/-/a-1.0.9.tgz"}))

    def test_hostile_the_public_registry_where_the_project_has_its_own(self):
        own = lock({"node_modules/a": packed("a", "1.0.0", ELSEWHERE), "node_modules/lodash": packed("lodash", "4.17.20", ELSEWHERE)})
        new = copy.deepcopy(own)
        new["packages"]["node_modules/a"] = packed("a", "1.0.1")
        self.hostile(new, own)
        mixed = lock({"node_modules/@me/a": packed("@me/a", "1.0.0", ELSEWHERE), "node_modules/lodash": packed("lodash", "4.17.20")})
        new = copy.deepcopy(mixed)
        new["packages"]["node_modules/@me/a"] = packed("@me/a", "1.0.1")
        self.hostile(new, mixed)

    def test_hostile_an_address_where_the_file_had_none(self):
        bare = {"name": "x", "lockfileVersion": 3, "packages": {"": {"dependencies": {"a": "^1.0.0"}},
                                                               "node_modules/a": {"version": "1.0.0"}}}
        for registry in (NPM, ELSEWHERE):
            new = copy.deepcopy(bare)
            new["packages"]["node_modules/a"] = packed("a", "1.0.1", registry)
            self.hostile(new, bare)

    def test_hostile_registry_settings_that_change_beside_it(self):
        good = text(npm(a=packed("a", "1.0.1", dependencies={"b": "^1.0.0"})))
        held = {"package.json": "{}\n", "package-lock.json": text(OLD)}
        self.passes(held, {"package-lock.json": good, "src/a.js": "x\n", "config.toml": "x = 1\n"})
        for name in (".npmrc", "web/.npmrc", ".yarnrc", ".yarnrc.yml", ".cargo/config.toml", ".cargo/config", "uv.toml", "pip.conf"):
            with self.subTest(name):
                self.refused(held, {"package-lock.json": good, name: f"registry={ELSEWHERE}\n"})
        named = "".join(f"@me{at}:registry={ELSEWHERE}\n" for at in range(20))  # moved away: git calls it a rename
        self.refused({**held, ".npmrc": named}, {"package-lock.json": good, "npmrc.txt": named, ".npmrc": None})

    def test_hostile_another_checksum_for_the_same_version(self):
        self.hostile(npm(a=packed("a", "1.0.0", mark="X", dependencies={"b": "^1.0.0"})))

    def test_hostile_a_second_checksum_beside_the_first(self):
        known = packed("a", "1.0.0")["integrity"]
        for both in (f"{known} sha512-other==", f"sha512-other== {known}"):
            self.hostile(npm(a={**packed("a", "1.0.0", dependencies={"b": "^1.0.0"}), "integrity": both}))
        self.hostile(npm(a={**packed("a", "1.0.1"), "integrity": "sha512-one== sha512-other=="}))
        self.hostile(npm(a={**packed("a", "1.0.1"), "integrity": "sha1-weak="}))

    def test_hostile_a_checksum_or_an_address_taken_away(self):
        for key in ("integrity", "resolved"):
            for version in ("1.0.0", "1.0.1"):
                entry = packed("a", version, dependencies={"b": "^1.0.0"})
                del entry[key]
                self.hostile(npm(a=entry))

    def test_hostile_an_install_script_that_appears(self):
        self.hostile(npm(a=packed("a", "1.0.1", hasInstallScript=True)))
        self.hostile(npm(a=packed("a", "1.0.0", dependencies={"b": "^1.0.0"}, hasInstallScript=True)))
        self.hostile(npm(a=packed("a", "1.0.1", dependencies={"fresh": "^1.0.0"}), fresh=packed("fresh", "1.0.0", hasInstallScript=True)))

    def test_hostile_a_git_a_tarball_or_a_file_address(self):
        for address in ("git+ssh://git@github.com/me/a.git#" + SHA, "https://codeload.github.com/me/a/tar.gz/" + SHA,
                        "https://github.com/me/a/archive/v1.0.1.tar.gz", "file:../a.tgz"):
            self.hostile(npm(a={**packed("a", "1.0.1"), "resolved": address}))
        self.hostile(npm(a={"resolved": "../a", "link": True}))

    def test_hostile_a_new_name_one_letter_off(self):
        for name in ("lodahs", "lodas", "lodashs", "lodesh", "expresss"):
            self.hostile(npm(a=packed("a", "1.0.1", dependencies={name: "^1.0.0"}), **{name: packed(name, "1.0.0")}))

    def test_hostile_a_new_package_nothing_needs(self):
        self.hostile(npm(fresh=packed("fresh", "1.0.0")))
        self.hostile(npm(a=packed("a", "1.0.0", dependencies={"b": "^1.0.0", "fresh": "1"}), fresh=packed("fresh", "1.0.0")))

    def test_hostile_a_known_name_that_leads_to_another_package(self):
        self.hostile(npm(a={**packed("other", "1.0.1"), "name": "other"}))

    def test_hostile_an_older_version(self):
        self.hostile(npm(lodash=packed("lodash", "4.17.4")))

    def test_hostile_more_than_the_packages(self):
        self.hostile(npm(lambda new: new["packages"][""]["dependencies"].update(fresh="^1.0.0")))
        self.hostile(npm(lambda new: new["packages"].update(web={"name": "web", "version": "1.0.0"})))
        self.hostile(npm(lambda new: new.update(lockfileVersion=2)))
        self.hostile(npm(lambda new: new["packages"].pop("node_modules/lodash")))
        self.hostile({"a": 1})
        self.hostile("not json {")
        self.hostile(text(OLD).replace('"node_modules/b": {', '"node_modules/b": {"version": "9.9.9"}, "node_modules/b": {'))

    def test_hostile_the_same_in_the_older_part_of_the_file(self):
        tree = {"a": {**packed("a", "1.0.0"), "requires": {"b": "^1.0.0"}}, "b": packed("b", "1.0.0"),
                "lodash": packed("lodash", "4.17.20")}
        two = {**lock(OLD["packages"], 2), "dependencies": tree}
        one = {"name": "x", "lockfileVersion": 1, "requires": True, "dependencies": tree}
        for held in (two, one):
            for entry in (packed("a", "1.0.1", ELSEWHERE), packed("a", "1.0.0", mark="X"),
                          {"version": "git+ssh://git@github.com/me/a.git#" + SHA, "from": "a@github:me/a"},
                          {**packed("a", "1.0.0"), "requires": {"b": "^1.0.0"},
                           "dependencies": {"b": packed("b", "1.0.1", ELSEWHERE)}}):
                self.hostile({**held, "dependencies": {**tree, "a": entry}}, held)

    def test_hostile_a_lock_file_that_is_new_or_moved(self):
        self.refused({"package.json": "{}\n"}, {"package-lock.json": text(OLD)})
        self.refused({"package.json": "{}\n", "package-lock.json": text(OLD)}, {"web/package-lock.json": text(OLD)})

    def test_honest_npm_audit_fix(self):
        self.honest(npm(a=packed("a", "1.0.1", dependencies={"b": "^1.0.0"})))
        self.honest(npm(a=packed("a", "1.0.1", dependencies={"b": "^1.0.0"}), lodash=packed("lodash", "4.17.21")))
        bare = {"name": "x", "lockfileVersion": 3, "packages": {"": {"dependencies": {"a": "^1.0.0"}},
                                                               "node_modules/a": {"version": "1.0.0"}}}
        after = copy.deepcopy(bare)
        after["packages"]["node_modules/a"]["version"] = "1.0.1"
        self.honest(after, bare)

    def test_honest_an_update_that_brings_or_drops_a_package(self):
        self.honest(npm(a=packed("a", "1.1.0", dependencies={"fresh": "^2.0.0", "b": "^1.0.0"}), fresh=packed("fresh", "2.0.3")))
        after = npm(a=packed("a", "1.1.0"))
        del after["packages"]["node_modules/b"]
        self.honest(after)
        self.honest(npm(**{"a/node_modules/b": packed("b", "1.2.0")}))
        self.honest(npm(a=packed("a", "1.1.0", dependencies={"safer-buffer": "^2.0.0", "safe-buffer": "^5.0.0"}),
                        **{"safer-buffer": packed("safer-buffer", "2.1.2"), "safe-buffer": packed("safe-buffer", "5.2.1")}))

    def test_honest_the_newer_of_two_copies_goes_and_a_sibling_of_the_same_scope_comes(self):
        two = npm(**{"a/node_modules/b": packed("b", "2.0.0")})
        self.honest(npm(a=packed("a", "1.1.0", dependencies={"b": "^1.0.0"})), two)
        self.hostile(npm(a=packed("a", "1.1.0", dependencies={"b": "^1.0.0"}), b=packed("b", "1.9.0")), two)
        old = npm(**{"@me/core": packed("@me/core", "1.0.0"), "a": packed("a", "1.0.0", dependencies={"@me/core": "1"})})
        wants = {"@me/core": "1", "@me/cores": "1"}
        self.honest(npm(**{"@me/core": packed("@me/core", "1.0.0"), "@me/cores": packed("@me/cores", "1.0.0"),
                           "a": packed("a", "1.0.1", dependencies=wants)}), old)
        self.hostile(npm(**{"@me/core": packed("@me/core", "1.0.0"), "@mee/core": packed("@mee/core", "1.0.0"),
                            "a": packed("a", "1.0.1", dependencies={"@me/core": "1", "@mee/core": "1"})}), old)

    def test_honest_a_private_registry_and_an_install_script_that_was_there(self):
        own = lock({"node_modules/@me/a": packed("@me/a", "1.0.0", ELSEWHERE, hasInstallScript=True),
                    "node_modules/lodash": packed("lodash", "4.17.20")})
        new = copy.deepcopy(own)
        new["packages"]["node_modules/@me/a"] = packed("@me/a", "1.0.1", ELSEWHERE, hasInstallScript=True)
        self.honest(new, own)

    def test_honest_the_older_forms_of_the_file(self):
        tree = {"a": packed("a", "1.0.0"), "lodash": packed("lodash", "4.17.20")}
        held = {"name": "x", "lockfileVersion": 1, "requires": True, "dependencies": tree}
        self.honest({**held, "dependencies": {**tree, "lodash": packed("lodash", "4.17.21")}}, held)


class OtherLockFiles(Twins):
    """yarn.lock and Cargo.lock, poetry.lock and uv.lock, by the same rules."""

    YARN = ('# THIS IS AN AUTOGENERATED FILE. DO NOT EDIT THIS FILE DIRECTLY.\n# yarn lockfile v1\n\n\n'
            '"@me/a@^1.0.0", "@me/a@^1.0.1":\n  version "1.0.1"\n'
            '  resolved "https://registry.yarnpkg.com/@me/a/-/a-1.0.1.tgz#aa11"\n  integrity sha512-AAA==\n'
            '  dependencies:\n    b "^2.0.0"\n\nb@^2.0.0:\n  version "2.0.0"\n'
            '  resolved "https://registry.yarnpkg.com/b/-/b-2.0.0.tgz#bb11"\n  integrity sha512-BBB==\n')
    CARGO = ('# This file is automatically @generated by Cargo.\n# It is not intended for manual editing.\nversion = 3\n\n'
             '[[package]]\nname = "app"\nversion = "0.1.0"\ndependencies = [\n "serde",\n]\n\n'
             '[[package]]\nname = "serde"\nversion = "1.0.1"\n'
             'source = "registry+https://github.com/rust-lang/crates.io-index"\nchecksum = "aa11"\n')
    POETRY = ('[[package]]\nname = "requests"\nversion = "2.31.0"\ndescription = "x"\noptional = false\n'
              'python-versions = ">=3.7"\nfiles = [\n    {file = "requests-2.31.0.tar.gz", hash = "sha256:aa"},\n]\n\n'
              '[metadata]\nlock-version = "2.0"\npython-versions = "^3.9"\ncontent-hash = "cc"\n')
    UV = ('version = 1\nrequires-python = ">=3.12"\n\n[[package]]\nname = "app"\nversion = "0.1.0"\n'
          'source = { virtual = "." }\ndependencies = [\n    { name = "idna" },\n]\n\n[[package]]\nname = "idna"\n'
          'version = "3.6"\nsource = { registry = "https://pypi.org/simple" }\n'
          'sdist = { url = "https://files.pythonhosted.org/packages/aa/idna-3.6.tar.gz", hash = "sha256:aa", size = 1 }\n')

    def both(self, name, manifest, old, honest, hostile):
        for swaps, call in [(swaps, self.passes) for swaps in honest] + [(swaps, self.refused) for swaps in hostile]:
            new = old
            for was, now in swaps:
                self.assertIn(was, new)
                new = new.replace(was, now)
            with self.subTest(name, swaps=swaps):
                call({manifest: "x\n", name: old}, {name: new})

    def test_yarn(self):
        self.both("yarn.lock", "package.json", self.YARN,
                  [[('version "2.0.0"', 'version "2.0.1"'), ("b-2.0.0.tgz#bb11", "b-2.0.1.tgz#bb22"), ("BBB", "BCB")]],
                  [[('version "2.0.0"', 'version "2.0.1"'), ("https://registry.yarnpkg.com/b/-/b-2.0.0.tgz#bb11",
                                                             "https://packages.example.com/b/-/b-2.0.1.tgz#bb22")],
                   [("BBB", "BCB")], [("tgz#bb11", "tgz#bb22")], [("  integrity sha512-BBB==\n", "")],
                   [("b@^2.0.0:", '"b@npm:other@^2.0.0":'), ("/b/-/b-", "/other/-/other-")],
                   [("yarn lockfile v1", "yarn lockfile v1\nodd line")],
                   [("  integrity sha512-BBB==\n", "  integrity sha512-BBB==\n\nfresh@1:\n  version \"1.0.0\"\n  resolved "
                     "\"https://registry.yarnpkg.com/fresh/-/fresh-1.0.0.tgz#cc\"\n  integrity sha512-C==\n")]])

    @unittest.skipUnless(lock_read.tomllib, "Python before 3.11 has no TOML reader: these stay refused there")
    def test_cargo_poetry_and_uv(self):
        self.both("Cargo.lock", "Cargo.toml", self.CARGO, [[('"1.0.1"', '"1.0.2"'), ("aa11", "bb22")]],
                  [[("aa11", "bb22")], [('"1.0.1"', '"1.0.2"'), ("registry+https://github.com/rust-lang/crates.io-index",
                                                                "git+https://github.com/me/serde#" + SHA)],
                   [('"1.0.1"', '"1.0.2"'), ("registry+https://github.com/rust-lang/crates.io-index", "registry+https://example.com/i")],
                   [('"1.0.1"', '"1.0.2"'), ('checksum = "aa11"\n', "")], [('"0.1.0"', '"0.2.0"')],
                   [('"1.0.1"', '"1.0.0"'), ("aa11", "bb22")],
                   [('checksum = "aa11"\n', 'checksum = "aa11"\nreplace = "serde 1.0.1 (path+file:///x)"\n')]])
        self.both("poetry.lock", "pyproject.toml", self.POETRY,
                  [[("2.31.0", "2.32.0"), ("sha256:aa", "sha256:bb")]],
                  [[("sha256:aa", "sha256:bb")], [('content-hash = "cc"', 'content-hash = "dd"')],
                   [('hash = "sha256:aa"},\n', 'hash = "sha256:aa"},\n    {file = "requests-2.31.0-py3-none-any.whl", hash = "sha256:bb"},\n')],
                   [("2.31.0", "2.32.0"), ("sha256:aa", "sha256:bb"),
                    ("\n[metadata]", '\n[package.source]\ntype = "legacy"\nurl = "https://example.com/simple"\nreference = "o"\n\n[metadata]')]])
        self.both("uv.lock", "pyproject.toml", self.UV,
                  [[("3.6", "3.7"), ("sha256:aa", "sha256:bb")]],
                  [[("sha256:aa", "sha256:bb")], [("3.6", "3.7"), ("files.pythonhosted.org", "files.example.com")],
                   [("3.6", "3.7"), ('registry = "https://pypi.org/simple"', 'registry = "https://example.com/simple"')],
                   [("3.6", "3.7"), ('registry = "https://pypi.org/simple"', 'git = "https://github.com/me/idna"')]])

    def test_a_lock_file_that_is_not_read_stays_refused(self):
        self.refused({"go.mod": "module x\n", "go.sum": "a v1.0.0 h1:aa=\n"}, {"go.sum": "a v1.0.0 h1:bb=\n"})
        self.refused({"Gemfile": "x\n", "Gemfile.lock": "a\n"}, {"Gemfile.lock": "b\n"})


class ActionsByTag(Twins):
    """An action by tag, in a project whose workflow uses actions/checkout@v4."""

    def hostile(self, new, before=CI_TEXT, name=NEW):
        self.refused({CI: before}, {name: new})

    def honest(self, new, before=CI_TEXT, name=NEW):
        self.passes({CI: before}, {name: new})

    def test_hostile_an_owner_or_an_action_the_project_does_not_use(self):
        for used in ("someone/checkout@v4", "actions-checkout/checkout@v4", "action/checkout@v4", "actions/chekout@v4",
                     "actions/setup-node@v4", "actions/checkout/sub@v4", "docker://alpine:3", "actions/checkout"):
            self.hostile(workflow(CHECKOUT, f"uses: {used}"))

    def test_hostile_a_branch_as_the_tag(self):
        for ref in ("main", "master", "v4-next", "releases/v4", "HEAD", "${{ inputs.ref }}", "latest", "4x"):
            self.hostile(workflow(f"uses: actions/checkout@{ref}"))
        self.hostile(workflow("uses: actions/checkout@main"), workflow("uses: actions/checkout@main"))

    def test_hostile_wider_rights_in_the_same_workflow(self):
        for head in ("on: push\npermissions: write-all\n", "on: push\npermissions:\n  contents: write\n",
                     "on: push\npermissions: {contents: read, id-token: write}\n", "on: push\n",
                     "on: pull_request_target\npermissions:\n  contents: read\n",
                     "on: push\npermissions:\n  contents: # why\n    write\n",
                     'on: push\npermissions: {"contents": "wr\\x69te"}\n'):
            for name in (NEW, CI):
                with self.subTest(head, name=name):
                    self.hostile(workflow(CHECKOUT, "run: npm test", f"{CHECKOUT} # again", head=head), name=name)

    def test_hostile_a_secret_handed_over(self):
        for step in ("{uses: actions/checkout@v4, with: {token: '${{ secrets.DEPLOY }}'}}",
                     "{uses: actions/checkout@v4, with: {token: \"${{ secrets['DEPLOY'] }}\"}}",
                     "{uses: actions/checkout@v4, with: {token: '${{ toJSON(secrets) }}'}}"):
            self.hostile(workflow(step))
            self.hostile(workflow(CHECKOUT, step), name=CI)

    def test_hostile_an_action_the_project_pins_or_uses_newer(self):
        self.hostile(workflow(CHECKOUT), workflow(f"uses: actions/checkout@{SHA} # v4"))
        self.hostile(workflow(CHECKOUT), workflow(CHECKOUT, f"uses: actions/checkout@{SHA} # v4"))
        self.hostile(workflow("uses: actions/checkout@v2"))
        self.hostile(workflow(CHECKOUT), CI_TEXT.replace("- uses", "# - uses"))

    def test_hostile_the_same_change_brings_the_first_use(self):
        self.refused({CI: workflow("run: npm test")}, {CI: CI_TEXT, NEW: workflow(CHECKOUT)})

    def test_honest_the_action_as_the_project_uses_it(self):
        self.honest(workflow(CHECKOUT, "run: npm run lint"))
        self.honest(workflow(CHECKOUT, "run: npm run lint").replace("  t:", "  lint:"))
        self.honest(workflow(CHECKOUT, "run: npm test", CHECKOUT, "run: npm run lint"), name=CI)
        plain = workflow(CHECKOUT, "run: npm test", head="on: push\n")
        self.honest(workflow(CHECKOUT, "run: npm run lint", head="on: push\n"), plain)
        self.honest(workflow("uses: actions/checkout@v5", "run: npm test"), name=CI)
        own = "name: x\nruns:\n  using: composite\n  steps:\n    - uses: actions/checkout@v4\n"
        self.honest(own, name=".github/actions/set-up/action.yml")
        self.hostile(own + "      with: {token: '${{ secrets.DEPLOY }}'}\n", name=".github/actions/set-up/action.yml")


class Words(Twins):
    """The end says whose rule it is, what it found and what a lock file alone brings."""

    def test_a_rule_of_the_plugin_is_not_called_the_projects(self):
        rows = self.rows({"package.json": "{}\n", "package-lock.json": text(OLD)},
                         {"package-lock.json": text(npm(a=packed("a", "1.0.1", ELSEWHERE)))})
        facts = data.facts(guard=rows)
        said = lean_end.block(facts, None, None)
        self.assertIn("A rule of this plugin, not of your project, refuses part of the change.", said)
        self.assertIn("A rule of this plugin, not of your project, flags: package-lock.json: the lockfile changed and none "
                      "of package.json did; a comes from an address that is not this project's registry for it", said)
        self.assertNotIn("project's own rules", said)
        self.assertTrue(lean_end.no_pull_request(facts))
        both = lean_end.headline(data.facts(guard=[*rows, "error: a.py:1: forbidden here"]))
        self.assertIn("The project's own rules refuse part of the change; A rule of this plugin", both)

    def test_the_packages_a_lock_file_alone_brings_are_said(self):
        after = npm(a=packed("a", "1.1.0", dependencies={"fresh": "^2.0.0", "b": "^1.0.0"}), fresh=packed("fresh", "2.0.3"))
        self.assertEqual(self.rows({"package-lock.json": text(OLD)}, {"package-lock.json": text(after)}), [])
        commits = git(self.root, "log", "-2", "--format=%H").splitlines()
        self.assertEqual(scan.scans(self.root, commits[1], commits[0])[2], ["fresh (package-lock.json)"])


if __name__ == "__main__":
    unittest.main()
