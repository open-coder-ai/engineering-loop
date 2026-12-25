"""A lock file that changes alone and an action's newer tag in a lean run: only what stands on a short list passes."""
import copy
import json
import os
import subprocess
import tempfile
import time
import unittest
from unittest import mock

from helpers import CPU, SCRIPTS  # noqa: F401  (hermetic environment first)
from lean_samples import git, write

import lean_end
import lean_end_data as data
import lean_facts_scan as scan
import loop_paths
from guard_checks import lock_read, lock_update
from guard_checks.base import ChangedFile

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
        self.assertTrue(self.rows(before, after), "this change passed")

    def passes(self, before, after):
        self.assertEqual(self.rows(before, after), [])


class LockFileAlone(Twins):
    """package-lock.json changed and package.json did not."""

    def stays(self, after, before=None):
        self.refused({"package.json": "{}\n", "package-lock.json": text(before or OLD)}, {"package-lock.json": after
                     if isinstance(after, str) else text(after)})

    def updates(self, after, before=None):
        self.passes({"package.json": "{}\n", "package-lock.json": text(before or OLD)}, {"package-lock.json": text(after)})

    def test_refused_an_address_that_is_not_the_projects_registry(self):
        self.stays(npm(a=packed("a", "1.0.1", ELSEWHERE)))
        self.stays(npm(a=packed("a", "1.0.1", "https://registry.npmjs.org.example.com/")))
        self.stays(npm(a=packed("a", "1.0.1", "http://registry.npmjs.org/")))
        self.stays(npm(a=packed("a", "1.0.1", "https://registry.npmjs.org@example.com/")))
        self.stays(npm(a={**packed("a", "1.0.1"), "resolved": NPM + "other/-/other-1.0.1.tgz"}))
        self.stays(npm(a={**packed("a", "1.0.1"), "resolved": NPM + "a/-/a-1.0.9.tgz"}))

    def test_refused_the_public_registry_where_the_project_has_its_own(self):
        own = lock({"node_modules/a": packed("a", "1.0.0", ELSEWHERE), "node_modules/lodash": packed("lodash", "4.17.20", ELSEWHERE)})
        new = copy.deepcopy(own)
        new["packages"]["node_modules/a"] = packed("a", "1.0.1")
        self.stays(new, own)
        mixed = lock({"node_modules/@me/a": packed("@me/a", "1.0.0", ELSEWHERE), "node_modules/lodash": packed("lodash", "4.17.20")})
        new = copy.deepcopy(mixed)
        new["packages"]["node_modules/@me/a"] = packed("@me/a", "1.0.1")
        self.stays(new, mixed)

    def test_refused_an_address_where_the_file_had_none(self):
        bare = {"name": "x", "lockfileVersion": 3, "packages": {"": {"dependencies": {"a": "^1.0.0"}},
                                                               "node_modules/a": {"version": "1.0.0"}}}
        for registry in (NPM, ELSEWHERE):
            new = copy.deepcopy(bare)
            new["packages"]["node_modules/a"] = packed("a", "1.0.1", registry)
            self.stays(new, bare)

    def test_refused_registry_settings_that_change_beside_it(self):
        good = text(npm(a=packed("a", "1.0.1", dependencies={"b": "^1.0.0"})))
        held = {"package.json": "{}\n", "package-lock.json": text(OLD)}
        self.passes(held, {"package-lock.json": good, "src/a.js": "x\n", "config.toml": "x = 1\n"})
        for name in (".npmrc", "web/.npmrc", ".yarnrc", ".yarnrc.yml", ".cargo/config.toml", ".cargo/config", "uv.toml", "pip.conf"):
            with self.subTest(name):
                self.refused(held, {"package-lock.json": good, name: f"registry={ELSEWHERE}\n"})
        named = "".join(f"@me{at}:registry={ELSEWHERE}\n" for at in range(20))  # moved away: git calls it a rename
        self.refused({**held, ".npmrc": named}, {"package-lock.json": good, "npmrc.txt": named, ".npmrc": None})

    def test_refused_another_checksum_for_the_same_version(self):
        self.stays(npm(a=packed("a", "1.0.0", mark="X", dependencies={"b": "^1.0.0"})))

    def test_refused_a_second_checksum_beside_the_first(self):
        known = packed("a", "1.0.0")["integrity"]
        for both in (f"{known} sha512-other==", f"sha512-other== {known}"):
            self.stays(npm(a={**packed("a", "1.0.0", dependencies={"b": "^1.0.0"}), "integrity": both}))
        self.stays(npm(a={**packed("a", "1.0.1"), "integrity": "sha512-one== sha512-other=="}))
        self.stays(npm(a={**packed("a", "1.0.1"), "integrity": "sha1-weak="}))
        self.stays(npm(a={**packed("a", "1.0.1"), "integrity": "sha512-?x"}))

    def test_refused_a_checksum_or_an_address_taken_away(self):
        for key in ("integrity", "resolved"):
            for version in ("1.0.0", "1.0.1"):
                entry = packed("a", version, dependencies={"b": "^1.0.0"})
                del entry[key]
                self.stays(npm(a=entry))

    def test_refused_an_install_script_that_appears(self):
        self.stays(npm(a=packed("a", "1.0.1", hasInstallScript=True)))
        self.stays(npm(a=packed("a", "1.0.0", dependencies={"b": "^1.0.0"}, hasInstallScript=True)))
        self.stays(npm(a=packed("a", "1.0.1", dependencies={"fresh": "^1.0.0"}), fresh=packed("fresh", "1.0.0", hasInstallScript=True)))

    def test_refused_a_git_a_tarball_or_a_file_address(self):
        for address in ("git+ssh://git@github.com/me/a.git#" + SHA, "https://codeload.github.com/me/a/tar.gz/" + SHA,
                        "https://github.com/me/a/archive/v1.0.1.tar.gz", "file:../a.tgz"):
            self.stays(npm(a={**packed("a", "1.0.1"), "resolved": address}))
        self.stays(npm(a={"resolved": "../a", "link": True}))

    def test_refused_a_new_name_one_letter_off(self):
        for name in ("lodahs", "lodas", "lodashs", "lodesh", "expresss"):
            self.stays(npm(a=packed("a", "1.0.1", dependencies={name: "^1.0.0"}), **{name: packed(name, "1.0.0")}))

    def test_refused_a_new_package_nothing_needs(self):
        self.stays(npm(fresh=packed("fresh", "1.0.0")))
        self.stays(npm(a=packed("a", "1.0.0", dependencies={"b": "^1.0.0", "fresh": "1"}), fresh=packed("fresh", "1.0.0")))

    def test_refused_a_known_name_that_leads_to_another_package(self):
        self.stays(npm(a={**packed("other", "1.0.1"), "name": "other"}))

    def test_refused_an_older_version(self):
        self.stays(npm(lodash=packed("lodash", "4.17.4")))

    def test_refused_more_than_the_packages(self):
        self.stays(npm(lambda new: new["packages"][""]["dependencies"].update(fresh="^1.0.0")))
        self.stays(npm(lambda new: new["packages"].update(web={"name": "web", "version": "1.0.0"})))
        self.stays(npm(lambda new: new.update(lockfileVersion=2)))
        self.stays(npm(lambda new: new["packages"].pop("node_modules/lodash")))
        self.stays({"a": 1})
        self.stays("not json {")
        self.stays(text(OLD).replace('"node_modules/b": {', '"node_modules/b": {"version": "9.9.9"}, "node_modules/b": {'))

    def test_refused_the_same_in_the_older_part_of_the_file(self):
        tree = {"a": {**packed("a", "1.0.0"), "requires": {"b": "^1.0.0"}}, "b": packed("b", "1.0.0"),
                "lodash": packed("lodash", "4.17.20")}
        two = {**lock(OLD["packages"], 2), "dependencies": tree}
        moved = packed("a", "1.0.1")
        good = {**lock({**OLD["packages"], "node_modules/a": {**moved, "dependencies": {"b": "^1.0.0"}}}, 2),
                "dependencies": {**tree, "a": moved}}
        self.updates(good, two)
        for entry in (packed("a", "1.0.1", ELSEWHERE), packed("a", "1.0.0", mark="X"), packed("a", "1.0.2"),
                      {**moved, "dependencies": {"b": packed("b", "1.0.1")}}, {**moved, "runs": "x"}):
            self.stays({**good, "dependencies": {**tree, "a": entry}}, two)

    def test_refused_the_first_form_of_the_file(self):
        tree = {"a": packed("a", "1.0.0"), "lodash": packed("lodash", "4.17.20")}
        held = {"name": "x", "lockfileVersion": 1, "requires": True, "dependencies": tree}
        self.stays({**held, "dependencies": {**tree, "lodash": packed("lodash", "4.17.21")}}, held)

    def test_refused_copies_by_their_place(self):
        root = {"name": "x", "dependencies": {"a": "1", "minimist": "^1", "lodash": "^4"}}
        old = {"name": "x", "lockfileVersion": 3, "packages": {
            "": root, "node_modules/minimist": packed("minimist", "1.2.8"), "node_modules/lodash": packed("lodash", "4.17.21"),
            "node_modules/a": packed("a", "1.0.0", dependencies={"minimist": "0.0.8"}),
            "node_modules/a/node_modules/minimist": packed("minimist", "0.0.8")}}

        def places(**more):
            new = copy.deepcopy(old)
            new["packages"].update({place.replace("__", "/node_modules/"): entry for place, entry in more.items()})
            return new

        low, high = packed("minimist", "0.0.8"), packed("minimist", "1.2.8")
        self.stays(places(**{"node_modules/minimist": low, "node_modules/a__minimist": high}), old)
        self.stays(places(**{"node_modules/lodash__minimist": packed("minimist", "0.0.1")}), old)
        self.stays(places(**{"node_modules/lodash": packed("lodash", "4.17.22", dependencies={"minimist": "0"}),
                               "node_modules/lodash__minimist": packed("minimist", "0.0.1")}), old)
        for place in ("../../other/node_modules/lodash", ".git/hooks/node_modules/lodash", "other/node_modules/lodash",
                      "node_modules/../node_modules/lodash", "node_modules/.bin", "node_modules\\\\lodash"):
            self.stays(places(**{place: packed("lodash", "4.17.21")}), old)
        gone = copy.deepcopy(old)
        del gone["packages"]["node_modules/a/node_modules/minimist"]
        self.stays(gone, old)
        self.updates(places(**{"node_modules/a__minimist": packed("minimist", "0.0.9")}), old)

    def test_refused_a_registry_package_in_place_of_the_projects_own(self):
        own = {"packages/lib": {"name": "lib", "version": "1.0.0"}, "node_modules/lib": {"resolved": "packages/lib", "link": True},
               "packages/app": {"name": "app", "version": "1.0.0", "dependencies": {"lib": "*", "a": "1"}},
               "node_modules/app": {"resolved": "packages/app", "link": True}}
        old = {**OLD, "packages": {**OLD["packages"], **own}}
        moved = packed("a", "1.0.1", dependencies={"b": "^1.0.0", "lib": "*"})
        for place in ("packages/app/node_modules/lib", "node_modules/a/node_modules/lib"):
            new = {**old, "packages": {**old["packages"], "node_modules/a": moved, place: packed("lib", "9.0.0")}}
            self.stays(new, old)
        self.updates({**old, "packages": {**old["packages"], "node_modules/a": moved}}, old)
        # a need that led to a linked package leads there still, whatever that package is called
        linked = copy.deepcopy(old)
        linked["packages"]["node_modules/other"] = {"resolved": "packages/lib", "link": True}
        linked["packages"]["packages/app"]["dependencies"]["other"] = "*"
        new = copy.deepcopy(linked)
        new["packages"]["node_modules/a"] = packed("a", "1.0.1", dependencies={"b": "^1.0.0", "other": "*"})
        new["packages"]["packages/app/node_modules/other"] = packed("other", "9.0.0")
        self.stays(new, linked)

    def test_refused_one_version_with_two_checksums_at_two_places(self):
        needs = {"b": "^1.0.0"}
        old = npm(c=packed("c", "1.0.0", dependencies=needs), **{"c/node_modules/b": packed("b", "1.0.0")})
        for mark, call in (("", self.updates), ("X", self.stays)):
            call(npm(a=packed("a", "1.0.1", dependencies=needs), c=packed("c", "1.0.0", dependencies=needs),
                     **{"a/node_modules/b": packed("b", "1.0.0", mark=mark), "c/node_modules/b": packed("b", "1.0.0")}), old)
        self.stays(npm(b=packed("b", "1.0.1"), c=packed("c", "1.0.0", dependencies=needs),
                       **{"c/node_modules/b": packed("b", "1.0.1", mark="X")}), old)

    def test_refused_a_version_that_is_not_finished(self):
        for version in ("4.17.20-alpha.1", "4.17.21-rc.0", "4.17.20+other"):
            self.stays(npm(lodash=packed("lodash", version)))
        early = npm(lodash=packed("lodash", "5.0.0-rc.1"))
        self.updates(npm(lodash=packed("lodash", "5.0.0-rc.2")), early)
        self.updates(npm(lodash=packed("lodash", "5.0.0")), early)
        self.stays(npm(lodash=packed("lodash", "5.0.0-beta.9")), early)

    def test_refused_another_field_of_an_entry(self):
        for version in ("4.17.20", "4.17.21"):
            for more in ({"bin": {"npm": "x.js"}}, {"unknown": 1}, {"inBundle": True}, {"dev": True}):
                self.stays(npm(lodash=packed("lodash", version, **more)))
        self.stays(npm(a=packed("a", "1.0.1", dependencies={"fresh": "1"}), fresh=packed("fresh", "1.0.0", bin={"npm": "x.js"})))
        self.updates(npm(lodash=packed("lodash", "4.17.21", engines={"node": ">=8"}, funding={"url": "x"}, license="MIT")))

    def test_refused_a_new_package_that_needs_only_itself(self):
        self.stays(npm(fresh=packed("fresh", "1.0.0", dependencies={"fresh": "1"})))
        self.stays(npm(fresh=packed("fresh", "1.0.0", dependencies={"other": "1"}),
                         other=packed("other", "1.0.0", dependencies={"fresh": "1"})))

    def test_refused_a_name_in_other_letters(self):
        name = "l\u043ed\u0430sh"
        self.stays(npm(a=packed("a", "1.0.1", dependencies={name: "1"}), **{name: packed(name, "1.0.0")}))

    def test_refused_a_lock_file_that_is_new_or_moved(self):
        self.refused({"package.json": "{}\n"}, {"package-lock.json": text(OLD)})
        self.refused({"package.json": "{}\n", "package-lock.json": text(OLD)}, {"web/package-lock.json": text(OLD)})

    def test_passes_npm_audit_fix(self):
        self.updates(npm(a=packed("a", "1.0.1", dependencies={"b": "^1.0.0"})))
        self.updates(npm(a=packed("a", "1.0.1", dependencies={"b": "^1.0.0"}), lodash=packed("lodash", "4.17.21")))
        bare = {"name": "x", "lockfileVersion": 3, "packages": {"": {"dependencies": {"a": "^1.0.0"}},
                                                               "node_modules/a": {"version": "1.0.0"}}}
        after = copy.deepcopy(bare)
        after["packages"]["node_modules/a"]["version"] = "1.0.1"
        self.updates(after, bare)

    def test_passes_an_update_that_brings_or_drops_a_package(self):
        self.updates(npm(a=packed("a", "1.1.0", dependencies={"fresh": "^2.0.0", "b": "^1.0.0"}), fresh=packed("fresh", "2.0.3")))
        after = npm(a=packed("a", "1.1.0"))
        del after["packages"]["node_modules/b"]
        self.updates(after)
        self.stays(npm(**{"a/node_modules/b": packed("b", "1.2.0")}))  # nothing that needs it was updated
        self.updates(npm(a=packed("a", "1.1.0", dependencies={"b": "^1.2.0"}), **{"a/node_modules/b": packed("b", "1.2.0")}))
        self.updates(npm(a=packed("a", "1.1.0", dependencies={"safer-buffer": "^2.0.0", "safe-buffer": "^5.0.0"}),
                        **{"safer-buffer": packed("safer-buffer", "2.1.2"), "safe-buffer": packed("safe-buffer", "5.2.1")}))

    def test_a_copy_that_goes_and_a_sibling_of_the_same_scope_comes(self):
        two = npm(**{"a/node_modules/b": packed("b", "2.0.0")})
        self.stays(npm(a=packed("a", "1.1.0", dependencies={"b": "^1.0.0"})), two)  # a then uses an older copy
        self.updates(npm(a=packed("a", "1.1.0")), two)
        self.stays(npm(a=packed("a", "1.1.0", dependencies={"b": "^1.0.0"}), b=packed("b", "1.9.0")), two)
        old = npm(**{"@me/core": packed("@me/core", "1.0.0"), "a": packed("a", "1.0.0", dependencies={"@me/core": "1"})})
        wants = {"@me/core": "1", "@me/cores": "1"}
        self.updates(npm(**{"@me/core": packed("@me/core", "1.0.0"), "@me/cores": packed("@me/cores", "1.0.0"),
                           "a": packed("a", "1.0.1", dependencies=wants)}), old)
        self.stays(npm(**{"@me/core": packed("@me/core", "1.0.0"), "@mee/core": packed("@mee/core", "1.0.0"),
                            "a": packed("a", "1.0.1", dependencies={"@me/core": "1", "@mee/core": "1"})}), old)

    def test_passes_a_private_registry_and_an_install_script_that_was_there(self):
        own = lock({"node_modules/@me/a": packed("@me/a", "1.0.0", ELSEWHERE, hasInstallScript=True),
                    "node_modules/lodash": packed("lodash", "4.17.20")})
        new = copy.deepcopy(own)
        new["packages"]["node_modules/@me/a"] = packed("@me/a", "1.0.1", ELSEWHERE, hasInstallScript=True)
        self.updates(new, own)


class OtherLockFiles(Twins):
    """Cargo.lock, poetry.lock and uv.lock by the same rules; every other lock file is refused as before."""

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

    def both(self, name, manifest, old, passing, refused):
        for swaps, call in [(swaps, self.passes) for swaps in passing] + [(swaps, self.refused) for swaps in refused]:
            new = old
            for was, now in swaps:
                self.assertIn(was, new)
                new = new.replace(was, now)
            with self.subTest(name, swaps=swaps):
                call({manifest: "x\n", name: old}, {name: new})

    def test_yarn_is_not_read(self):
        self.both("yarn.lock", "package.json", self.YARN, [],
                  [[('version "2.0.0"', 'version "2.0.1"'), ("b-2.0.0.tgz#bb11", "b-2.0.1.tgz#bb22"), ("BBB", "BCB")],
                   [("  integrity sha512-BBB==\n", "  integrity sha512-BBB==\n\nb@^2.0.0:\n  version \"1.0.0\"\n")]])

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

    @unittest.skipUnless(lock_read.tomllib, "Python before 3.11 has no TOML reader: these stay refused there")
    def test_which_copy_the_project_uses_and_what_a_python_package_brings(self):
        def crate(name, version, own=False, needs=()):
            source = "" if own else f'source = "registry+https://github.com/rust-lang/crates.io-index"\nchecksum = "c{version}"\n'
            wants = f"dependencies = [{', '.join(json.dumps(one) for one in needs)}]\n" if needs else ""
            return f'[[package]]\nname = "{name}"\nversion = "{version}"\n{source}{wants}\n'

        def cargo(low, high, wanted):
            return "version = 4\n\n" + crate("app", "0.1.0", True, [f"rand {wanted}"]) + crate("rand", low) + crate("rand", high)

        def alone(old, new, call, name="Cargo.lock"):
            with self.subTest(new[-300:]):
                call({name: old}, {name: new})

        alone(cargo("0.3.0", "0.8.5", "0.8.5"), cargo("0.3.0", "0.8.5", "0.3.0"), self.refused)
        alone(cargo("0.3.0", "0.8.5", "0.8.5"), cargo("0.3.1", "0.8.6", "0.8.6"), self.passes)
        alone(cargo("0.3.0", "0.8.5", "0.8.5"), cargo("0.3.0", "0.8.6", "0.8.6") + crate("fresh", "1.0.0"), self.refused)

        def poetry(version, *files, more="", algorithm="sha256"):
            held = ", ".join(f'{{file = "{one}", hash = "{algorithm}:{number}{version}"}}' for number, one in enumerate(files))
            return (f'[[package]]\nname = "requests"\nversion = "{version}"\n{more}files = [{held}]\n\n'
                    '[metadata]\nlock-version = "2.0"\n')

        wheel, source = "requests-{}-py3-none-any.whl", "requests-{}.tar.gz"
        old = poetry("2.31.0", wheel.format("2.31.0"), source.format("2.31.0"))
        for new, call in ((poetry("2.32.0", wheel.format("2.32.0"), source.format("2.32.0")), self.passes),
                          (poetry("2.32.0", wheel.format("2.32.0"), "evilpkg-1.0-py3-none-any.whl"), self.refused),
                          (poetry("2.32.0", wheel.format("2.31.0")), self.refused), (poetry("2.32.0"), self.refused),
                          (poetry("2.32.0", source.format("2.32.0")), self.refused),
                          (poetry("2.32.0", wheel.format("2.32.0"), algorithm="md5"), self.refused),
                          (poetry("2.31.0.dev1", wheel.format("2.31.0.dev1")), self.refused),
                          (poetry("2.32.0rc1", wheel.format("2.32.0rc1")), self.refused),
                          (poetry("2.32.0", wheel.format("2.32.0"), more='markers = "x"\n'), self.refused),
                          (poetry("2.31.0", wheel.format("2.31.0"), source.format("2.31.0"), more='markers = "x"\n'), self.refused),
                          (poetry("2.32.0", wheel.format("2.32.0"), more='other = "x"\n'), self.refused)):
            alone(old, new, call, "poetry.lock")
        strong = poetry("2.31.0", wheel.format("2.31.0"), algorithm="sha512")
        alone(strong, poetry("2.32.0", wheel.format("2.32.0")), self.refused, "poetry.lock")
        alone(strong, poetry("2.32.0", wheel.format("2.32.0"), algorithm="sha512"), self.passes, "poetry.lock")
        moved = self.UV.replace("3.6", "3.7").replace("sha256:aa", "sha256:bb")
        for was, now in (("idna-3.7.tar.gz", "evilpkg-3.7.tar.gz"), ("pythonhosted.org/", "pythonhosted.org:8/"),
                         ("/aa/", "/aa/../"), ('{ virtual = "." }', '{ virtual = "." }\nmetadata = { x = 1 }')):
            alone(self.UV, moved.replace(was, now), self.refused, "uv.lock")
        alone(self.UV, self.UV.replace("/aa/", "/zz/"), self.refused, "uv.lock")

    def test_a_lock_file_that_is_not_read_stays_refused(self):
        self.refused({"go.mod": "module x\n", "go.sum": "a v1.0.0 h1:aa=\n"}, {"go.sum": "a v1.0.0 h1:bb=\n"})
        self.refused({"Gemfile": "x\n", "Gemfile.lock": "a\n"}, {"Gemfile.lock": "b\n"})


def judged(name, old, new):
    """Return what the rule says of one lock file's change."""
    return lock_update.doubt(ChangedFile(name, old, new))


class Bounds(unittest.TestCase):
    """What can't be read or compared is refused in words, and a longer file takes no more than its share of time."""

    def test_a_number_too_long_to_read_is_refused_in_words(self):
        long = "9" * 5000
        for version in (f"{long}.0.0", f"1.0.0-{long}"):
            said = judged("package-lock.json", text(OLD), text(npm(a=packed("a", version))))
            self.assertEqual(said, ("its form is not one this rule can check", [], False))
        with mock.patch.object(lock_update, "led_back", side_effect=OSError("anything")):
            said = judged("package-lock.json", text(OLD), text(npm(a=packed("a", "1.0.1", dependencies={"b": "1"}))))
        self.assertEqual(said[0], "its form is not one this rule can check")

    def npm_file(self, count, version, more):
        held = {f"node_modules/p{at}x": packed(f"p{at}x", version, dependencies={f"p{at + 1}x": "1"} if at + 1 < count else {})
                for at in range(count)}
        if more:
            held["node_modules/p0x"]["dependencies"].update({f"n{at}y{at}": "1" for at in range(count)})
            held.update({f"node_modules/n{at}y{at}": packed(f"n{at}y{at}", "1.0.0") for at in range(count)})
        return text(lock(held))

    def cargo_file(self, count, version, _):
        return "version = 4\n\n" + "".join(
            f'[[package]]\nname = "p{at}x"\nversion = "{version}"\nsource = "registry+https://example.com/index"\n'
            f'checksum = "{at}{version}"\ndependencies = ["p{(at + 1) % count}x"]\n\n' for at in range(count))

    def uv_file(self, count, version, _):
        return "version = 1\n\n" + "".join(
            f'[[package]]\nname = "p{at}x"\nversion = "{version}"\nsource = {{ registry = "https://pypi.org/simple" }}\n'
            f'dependencies = [{{ name = "p{(at + 1) % count}x" }}]\nwheels = [{{ url = "https://files.pythonhosted.org/a/'
            f'p{at}x-{version}-py3-none-any.whl", hash = "sha256:{at}{version}" }}]\n\n' for at in range(count))

    def test_eight_times_the_packages_take_about_eight_times_as_long(self):
        for name, made in (("package-lock.json", self.npm_file), ("Cargo.lock", self.cargo_file), ("uv.lock", self.uv_file)):
            if not name.endswith(".json") and not lock_read.tomllib:
                continue
            took = []
            for count in (400, 3200):
                old, new = lock_read.read(name, made(count, "1.0.0", False)), lock_read.read(name, made(count, "1.0.1", True))
                rounds = []
                for _ in range(3):
                    start = CPU()  # the wall clock on Windows, whose processor time steps by 16 ms
                    self.assertEqual(lock_update.compared(old, new)[0], "")
                    rounds.append(CPU() - start)
                took.append(min(rounds))
            with self.subTest(name):
                self.assertLess(took[1] / max(took[0], 1e-4), 24, took)  # eight when it grows with the file, 64 with its square


class ActionsByTag(Twins):
    """One newer version tag on a line that was there passes; every other change with an action by tag is refused."""

    def stays(self, new, before=CI_TEXT, name=CI):
        with self.subTest(new[-160:], name=name):
            self.refused({CI: before}, {name: new})

    def test_passes_one_newer_tag(self):
        for was, now in (("v4", "v5"), ("v4", "v4.2.0"), ("v4.1.0", "v4.1.1"), ("4", "5"), ("v4 # why", "v5 # why")):
            before = CI_TEXT.replace("@v4", f"@{was}")
            self.passes({CI: before}, {CI: before.replace(was, now)})
        dos = CI_TEXT.replace("\n", "\r\n")
        self.passes({CI: dos}, {CI: dos.replace("@v4", "@v5")})
        self.passes({CI: CI_TEXT}, {CI: CI_TEXT.replace("@v4", f"@{SHA}")})

    def test_refused_another_tag(self):
        for tag in ("v3", "v6", "v99", "main", "v4-next", "latest", "v5.x", "${{ inputs.ref }}", "v5 # why", "'v5'", "&a v5"):
            self.stays(CI_TEXT.replace("@v4", f"@{tag}"))
        self.stays(CI_TEXT.replace("actions/checkout@v4", "actions/chekout@v5"))
        self.stays(CI_TEXT.replace("- uses: actions/checkout@v4", "- &a\n        uses: actions/checkout@v5"))
        self.stays(CI_TEXT.replace("@v4", "@main"), CI_TEXT.replace("@v4", "@v5"))
        self.stays(CI_TEXT, CI_TEXT.replace("@v4", "@main"))

    def test_refused_a_new_use(self):
        self.stays(CI_TEXT, name=NEW)
        self.stays("name: x\nruns:\n  using: composite\n  steps:\n    - uses: actions/checkout@v4\n", name="action.yml")
        for step in ("uses: actions/checkout@v4 # again", "uses: actions/setup-node@v4", "uses: someone/tool@v1",
                     "uses: docker://alpine:3", "uses: actions/checkout"):
            self.stays(workflow(CHECKOUT, "run: npm test", step))
        moved = CI_TEXT.replace(f"      - {CHECKOUT}\n", "") + f"      - {CHECKOUT} # moved\n"
        self.stays(moved)

    def test_refused_a_newer_tag_and_one_more_change(self):
        new = CI_TEXT.replace("@v4", "@v5")
        with_line = "@v5\n        with:\n          "
        for was, now in (("contents: read", "contents: write"), ("contents: read", '"contents": "wr\\\n    ite"'),
                         ("permissions:\n  contents: read", "permissions: *p"), ("on: push", "on: [push, issues]"),
                         ("@v5", with_line + "token: ${{ github.token }}"), ("@v5", with_line + "token: ${{ secrets.NPM_TOKEN }}"),
                         ("npm test", "npm run x"), ("jobs:", "jobs: # x"), ("permissions:\n  contents: read\n", "")):
            self.assertIn(was, new)
            self.stays(new.replace(was, now))
        jobs = workflow(CHECKOUT, head="on: push\npermissions: write-all\n").replace(
            "    runs-on", "    permissions: read-all\n    runs-on")
        self.stays(jobs.replace("@v4", "@v5").replace("    permissions: read-all\n", ""), jobs)
        released = CI_TEXT + "  release:\n    permissions:\n      contents: write\n    steps:\n      - run: ./publish\n"
        self.stays(released + f"      - {CHECKOUT} # here\n", released)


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
        self.assertIn("The project's own rules refuse part of the change; a rule of this plugin", both)

    def test_the_packages_a_lock_file_alone_brings_are_said(self):
        after = npm(a=packed("a", "1.1.0", dependencies={"fresh": "^2.0.0", "b": "^1.0.0"}), fresh=packed("fresh", "2.0.3"))
        self.assertEqual(self.rows({"package-lock.json": text(OLD)}, {"package-lock.json": text(after)}), [])
        commits = git(self.root, "log", "-2", "--format=%H").splitlines()
        self.assertEqual(scan.scans(self.root, commits[1], commits[0])[2], ["fresh (package-lock.json)"])

    @unittest.skipUnless(lock_read.tomllib, "Python before 3.11 has no TOML reader")
    def test_what_runs_at_an_install_is_said_as_not_known(self):
        for name, old, swaps in (("Cargo.lock", OtherLockFiles.CARGO, [('"1.0.1"', '"1.0.2"'), ("aa11", "bb22")]),
                                 ("uv.lock", OtherLockFiles.UV, [("3.6", "3.7"), ("sha256:aa", "sha256:bb")])):
            new = old
            for was, now in swaps:
                new = new.replace(was, now)
            self.assertEqual(self.rows({name: old}, {name: new}), [])
            commits = git(self.root, "log", "-2", "--format=%H").splitlines()
            said = lean_end.block(data.facts(packages=scan.scans(self.root, commits[1], commits[0])[2]), None, None)
            self.assertIn(f"Whether an updated package runs code when it is installed is not known: {name} does not say it.", said)
            self.assertNotIn("New packages", said)


if __name__ == "__main__":
    unittest.main()
