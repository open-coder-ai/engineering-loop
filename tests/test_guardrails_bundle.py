"""Tests that the guardrails lock and pack index agree, and that guardrails.py resolves and verifies the policies."""
import contextlib
import copy
import hashlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import guardrails  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")
FOLDER = os.path.join(PLUGIN, "guardrails")
spec = importlib.util.spec_from_file_location("build_packaging", os.path.join(ROOT, "tools", "build_packaging.py"))
packaging = importlib.util.module_from_spec(spec)
spec.loader.exec_module(packaging)
COMMIT = "a" * 40
MARKET = "demo-market"


def load(*parts):
    """Return the parsed JSON file at the path."""
    with open(os.path.join(*parts), encoding="utf-8") as handle:
        return json.load(handle)


def digest(data):
    """Return the sha256 hex digest of bytes."""
    return hashlib.sha256(data).hexdigest()


def pack_references(text, ids):
    """Return the pack ids a text names as a pack: after a `Guardrails:` label, or quoted on a guardrail line."""
    found = set()
    for line in text.splitlines():
        for item in ids:
            word = r"(?<![\w-])" + re.escape(item) + r"(?![\w-])"
            label = re.search(r"Guardrails:[^\n]*" + word, line)
            quote = r"[\"'`]" + re.escape(item) + r"[\"'`]"
            quoted = re.search(r"guardrail", line, re.IGNORECASE) and re.search(quote, line)
            if label or quoted:
                found.add(item)
    return found


def policy_files(name):
    """Return the {path: bytes} of a small fake policy plugin."""
    return {".claude-plugin/plugin.json": json.dumps({"name": name, "version": "1.2.3"}).encode(),
            "hooks/hooks.json": b"{}\n", f"scripts/{name}.py": f"print({name!r})\n".encode()}


def make_lock(names=("pol-one", "pol-two")):
    """Return (lock, {policy: {path: bytes}}) for fake policies."""
    contents = {name: policy_files(name) for name in names}
    policies = {name: {"folder": f"claude/{name}", "version": "1.2.3",
                       "files": {rel: digest(data) for rel, data in files.items()}} for name, files in contents.items()}
    lock = {"schema": 1, "source": {"repository": "demo/plugins", "commit": COMMIT, "marketplace": MARKET},
            "catalog": {"ref": "b" * 40, "release": "v0"}, "policies": policies}
    return lock, contents


def make_packs(names=("pol-one", "pol-two")):
    """Return a pack index of two packs over the fake policies."""
    return [{"id": "demo-a", "title": "Demo A", "purpose": "Stops the first kind of wrong action.",
             "propose_when": "Always.", "policies": [names[0]]},
            {"id": "demo-b", "title": "Demo B", "purpose": "Stops the second kind of wrong action.",
             "propose_when": "Never.", "policies": list(names)}]


def archive(contents, extra=(), top="plugins-" + COMMIT):
    """Return a tar.gz of {policy: files} under a top folder, plus extra (name, TarInfo type, linkname, data)."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for name, files in contents.items():
            for rel, data in files.items():
                member = tarfile.TarInfo(f"{top}/claude/{name}/{rel}")
                member.size = len(data)
                tar.addfile(member, io.BytesIO(data))
        for name, kind, link, data in extra:
            member = tarfile.TarInfo(name)
            member.type, member.linkname, member.size = kind, link, len(data)
            tar.addfile(member, io.BytesIO(data))
    return buffer.getvalue()


def write_tree(folder, files):
    """Write {relative path: bytes} under folder."""
    for rel, data in files.items():
        path = os.path.join(folder, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(data)


def git(folder, *args):
    """Run git in a folder as a throwaway identity and return its stdout."""
    result = subprocess.run(["git", "-C", folder, "-c", "user.name=t", "-c", "user.email=t@example.com",
                             "-c", "commit.gpgsign=false", *args], capture_output=True, text=True, check=True)
    return result.stdout.strip()


class Lock(unittest.TestCase):
    """The committed lock and index against tools/guardrails.json."""

    def setUp(self):
        self.definition = load(ROOT, "tools", "guardrails.json")
        self.lock = load(FOLDER, "lock.json")
        self.index = load(FOLDER, "packs.json")

    def test_the_lock_covers_every_policy_of_every_pack_and_nothing_is_vendored(self):
        self.assertEqual(packaging.guardrails_problems(), [])
        self.assertTrue(self.index["packs"])
        for pack in self.index["packs"]:
            self.assertTrue(pack["policies"], pack["id"])
            for item in pack["policies"]:
                entry = self.lock["policies"][item]
                self.assertEqual(entry["folder"], f"claude/{item}")
                self.assertIn("hooks/hooks.json", entry["files"])
        self.assertEqual(sorted(self.lock["policies"]), sorted(packaging.pack_ids(self.definition)))
        self.assertEqual(sorted(os.listdir(FOLDER)), ["lock.json", "packs.json"])
        self.assertEqual(self.lock["source"]["commit"], self.definition["source"]["commit"])
        self.assertRegex(self.lock["source"]["commit"], r"^[0-9a-f]{40}$")
        self.assertEqual(guardrails.load_lock()["source"], self.lock["source"])

    def test_a_missing_or_extra_policy_or_an_unsafe_path_fails_the_check(self):
        for change in ("drop", "extra", "path", "hash", "pin", "folder"):
            lock = copy.deepcopy(self.lock)
            first = next(iter(lock["policies"]))
            if change == "drop":
                del lock["policies"][first]
            elif change == "extra":
                lock["policies"]["unlisted"] = lock["policies"][first]
            elif change == "path":
                lock["policies"][first]["files"]["../escape"] = "0" * 64
            elif change == "hash":
                lock["policies"][first]["files"]["hooks/hooks.json"] = "xyz"
            elif change == "pin":
                lock["source"]["commit"] = "main"
            else:
                lock["policies"][first]["folder"] = "claude/other"
            with tempfile.TemporaryDirectory() as tmp:
                write_tree(tmp, {"lock.json": json.dumps(lock).encode(), "packs.json": json.dumps(self.index).encode()})
                self.assertTrue(packaging.guardrails_problems(self.definition, tmp), change)

    def test_a_changed_pin_or_index_fails_the_check(self):
        moved = copy.deepcopy(self.definition)
        moved["source"]["commit"] = "0" * 40
        self.assertTrue(packaging.guardrails_problems(moved))
        with tempfile.TemporaryDirectory() as tmp:
            write_tree(tmp, {"lock.json": json.dumps(self.lock).encode(), "packs.json": b"{}"})
            self.assertIn("packs.json is not what tools/guardrails.json generates",
                          packaging.guardrails_problems(folder=tmp))

    def test_a_pack_added_to_the_data_needs_no_code_change_but_the_lock_must_cover_it(self):
        more = copy.deepcopy(self.definition)
        more["packs"].append({"id": "extra-pack", "title": "Extra", "purpose": "Another pack.",
                              "propose_when": "The brief names it.", "policies": ["not-in-lock"]})
        self.assertEqual(packaging.pack_index(more)["packs"][-1]["id"], "extra-pack")
        self.assertEqual(packaging.pack_index(more)["packs"][:-1], self.index["packs"])
        self.assertIn("the lock does not cover the policy not-in-lock", packaging.guardrails_problems(more))
        with self.assertRaises(ValueError):
            packaging.pack_index({**more, "packs": more["packs"] + [more["packs"][-1]]})

    def test_the_lock_is_generated_from_a_checkout_at_the_pinned_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            git(tmp, "init", "-q")
            lock, contents = make_lock()
            for name, files in contents.items():
                write_tree(os.path.join(tmp, "claude", name), files)
            write_tree(tmp, {".claude-plugin/marketplace.json": json.dumps({"name": MARKET}).encode(),
                             "generated_from.yaml": b'catalog:\n  repository: x/y\n  ref: "' + b"b" * 40 + b'"\n'})
            git(tmp, "add", "-A")
            git(tmp, "commit", "-q", "-m", "x")
            commit = git(tmp, "rev-parse", "HEAD")
            definition = {"catalog": {"ref": "b" * 40, "release": "v0"}, "source": {"repository": "demo/plugins",
                          "commit": commit}, "packs": make_packs()}
            built = packaging.build_lock(definition, tmp)
            self.assertEqual(built["source"], {"repository": "demo/plugins", "commit": commit, "marketplace": MARKET})
            self.assertEqual(built["policies"], lock["policies"])
            definition["catalog"]["ref"] = "c" * 40
            with self.assertRaises(ValueError):
                packaging.build_lock(definition, tmp)
            definition["catalog"]["ref"] = "b" * 40
            definition["packs"][1]["policies"].append("pol-three")
            with self.assertRaises(ValueError):
                packaging.build_lock(definition, tmp)


class Cache(unittest.TestCase):
    """A cached policy folder is used only when every file matches the lock."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = self.tmp.name
        self.lock, self.contents = make_lock()
        self.folder = os.path.join(self.home, "guardrails", guardrails.lock_id(self.lock), "pol-one")
        write_tree(self.folder, self.contents["pol-one"])

    def test_a_correct_tree_is_accepted(self):
        self.assertEqual(guardrails.cached(self.lock, self.home, "pol-one"), [])

    def test_an_edited_extra_or_missing_file_or_a_link_is_refused(self):
        target = os.path.join(self.folder, "scripts", "pol-one.py")
        with open(target, "ab") as handle:
            handle.write(b"# edited\n")
        self.assertEqual(guardrails.cached(self.lock, self.home, "pol-one"), ["scripts/pol-one.py differs from the lock"])
        write_tree(self.folder, self.contents["pol-one"])
        write_tree(self.folder, {"scripts/extra.py": b"x = 1\n"})
        self.assertEqual(guardrails.cached(self.lock, self.home, "pol-one"), ["scripts/extra.py is not in the lock"])
        os.remove(os.path.join(self.folder, "scripts", "extra.py"))
        os.remove(target)
        self.assertEqual(guardrails.cached(self.lock, self.home, "pol-one"), ["scripts/pol-one.py is missing"])
        if hasattr(os, "symlink"):
            try:
                os.symlink(os.path.join(self.folder, "hooks", "hooks.json"), target)
            except OSError:
                self.skipTest("symlinks are not allowed here")
            self.assertIn("scripts/pol-one.py is a link", guardrails.cached(self.lock, self.home, "pol-one"))

    def test_an_absent_policy_folder_is_not_cached(self):
        self.assertEqual(guardrails.cached(self.lock, self.home, "pol-two"), ["folder is missing"])


class Extraction(unittest.TestCase):
    """Only the lock's files leave the archive, safely and with matching hashes; otherwise nothing is kept."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = self.tmp.name
        self.lock, self.contents = make_lock()

    def attempt(self, data):
        """Fetch both policies from data into the cache; return the Refused text or None."""
        try:
            guardrails.fetch_into_cache(self.lock, ["pol-one", "pol-two"], self.home, lambda url: data)
        except guardrails.Refused as error:
            return str(error)
        return None

    def assert_nothing_kept(self):
        """Fail when any cached policy, lock folder or stage is left."""
        root = os.path.join(self.home, "guardrails")
        left = [name for name in os.listdir(root) if name != guardrails.lock_id(self.lock)]
        self.assertEqual(left, [])
        for name in ("pol-one", "pol-two"):
            self.assertFalse(os.path.exists(os.path.join(root, guardrails.lock_id(self.lock), name)), name)

    def test_a_good_archive_is_written_and_only_listed_files_are_kept(self):
        extra = (f"plugins-{COMMIT}/claude/pol-one/unlisted.txt", tarfile.REGTYPE, "", b"not in the lock"),
        self.assertIsNone(self.attempt(archive(self.contents, extra)))
        self.assertEqual([guardrails.cached(self.lock, self.home, n) for n in self.contents], [[], []])

    def test_a_path_with_dot_dot_or_an_absolute_path_is_refused(self):
        for name in (f"plugins-{COMMIT}/../escape.txt", f"/etc/{COMMIT}/claude/pol-one/x", "C:/x/y", "a\\b"):
            data = archive(self.contents, ((name, tarfile.REGTYPE, "", b"x"),))
            self.assertIn("member path", self.attempt(data) or "", name)
            self.assert_nothing_kept()

    def test_a_symlink_or_hard_link_member_is_refused(self):
        for kind in (tarfile.SYMTYPE, tarfile.LNKTYPE):
            data = archive(self.contents, ((f"plugins-{COMMIT}/claude/pol-one/link", kind, "/etc/passwd", b""),))
            self.assertIn("link", self.attempt(data) or "")
            self.assert_nothing_kept()

    def test_a_hash_mismatch_or_a_missing_or_repeated_file_is_refused_and_leaves_no_partial_cache(self):
        bad = copy.deepcopy(self.contents)
        bad["pol-two"]["scripts/pol-two.py"] = b"print('tampered')\n"
        self.assertIn("sha256", self.attempt(archive(bad)) or "")
        self.assert_nothing_kept()
        short = copy.deepcopy(self.contents)
        del short["pol-two"]["hooks/hooks.json"]
        self.assertIn("lacks", self.attempt(archive(short)) or "")
        self.assert_nothing_kept()
        twice = ((f"plugins-{COMMIT}/claude/pol-one/hooks/hooks.json", tarfile.REGTYPE, "", b"{}\n"),)
        self.assertIn("twice", self.attempt(archive(self.contents, twice)) or "")
        self.assert_nothing_kept()
        self.assertIn("could not be read", self.attempt(b"not a tarball") or "")
        self.assert_nothing_kept()

    def test_a_mismatch_does_not_disturb_a_cache_that_was_already_verified(self):
        self.assertIsNone(self.attempt(archive(self.contents)))
        bad = copy.deepcopy(self.contents)
        bad["pol-one"]["hooks/hooks.json"] = b"[]"
        self.assertTrue(self.attempt(archive(bad)))
        self.assertEqual(guardrails.cached(self.lock, self.home, "pol-one"), [])

    def test_the_download_is_https_on_the_fixed_host_with_a_cap(self):
        for url in ("http://github.com/a/b/archive/x.tar.gz", "https://example.com/a.tar.gz", "file:///etc/passwd"):
            with self.assertRaises(guardrails.Refused):
                guardrails.download(url)
        self.assertEqual(guardrails.archive_url(self.lock), f"https://github.com/demo/plugins/archive/{COMMIT}.tar.gz")
        redirect = guardrails.Redirects()
        for bad in ("http://github.com/x", "https://evil.example/x"):
            with self.assertRaises(guardrails.Refused):
                redirect.redirect_request(None, None, 302, "Found", {}, bad)


class Installed(unittest.TestCase):
    """An enabled Chock plugin on this machine counts, read only; none, a disabled or a foreign one does not."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.config = os.path.join(self.tmp.name, "claude")
        self.lock, _ = make_lock()

    def install(self, name, market=MARKET, version="1.2.3", enabled=True, record=False):
        """Make a fake installed plugin in Claude Code's cache layout and enable it in settings.json."""
        folder = os.path.join(self.config, "plugins", "cache", market, name, version)
        write_tree(folder, {**policy_files(name), ".claude-plugin/plugin.json":
                            json.dumps({"name": name, "version": version}).encode()})
        os.makedirs(self.config, exist_ok=True)
        path = os.path.join(self.config, "settings.json")
        settings = load(path) if os.path.exists(path) else {"enabledPlugins": {}}
        settings["enabledPlugins"][f"{name}@{market}"] = enabled
        write_tree(self.config, {"settings.json": json.dumps(settings).encode()})
        if record:
            write_tree(self.config, {"plugins/installed_plugins.json": json.dumps(
                {"version": 2, "plugins": {f"{name}@{market}": [{"scope": "user", "installPath": folder,
                                                                 "version": version}]}}).encode()})
        return folder

    def find(self, name, repo=None):
        """Return guardrails.installed for a policy against the fake config folder."""
        enabled = guardrails.enabled_plugins(self.config, repo)
        return guardrails.installed(self.lock, self.config, repo, enabled, name)

    def test_a_fake_plugin_tree_is_found_through_the_cache_and_through_the_recorded_install_path(self):
        self.install("pol-one", version="1.2.3")
        self.install("pol-one", version="1.10.0")
        found = self.find("pol-one")
        self.assertEqual((found["name"], found["version"]), ("pol-one", "1.10.0"))
        self.install("pol-two", record=True)
        self.assertEqual(self.find("pol-two")["version"], "1.2.3")

    def test_no_claude_folder_at_all_is_tolerated(self):
        self.assertIsNone(self.find("pol-one"))
        self.assertEqual(guardrails.enabled_plugins(self.config, self.tmp.name), set())

    def test_a_disabled_foreign_or_hookless_plugin_does_not_count(self):
        self.install("pol-one", enabled=False)
        self.install("pol-two", market="other-market")
        self.assertIsNone(self.find("pol-one"))
        self.assertIsNone(self.find("pol-two"))
        self.install("pol-one")
        os.remove(os.path.join(self.config, "plugins", "cache", MARKET, "pol-one", "1.2.3", "hooks", "hooks.json"))
        self.assertIsNone(self.find("pol-one"))

    def test_a_repo_setting_can_enable_and_a_broken_settings_file_is_tolerated(self):
        self.install("pol-one", enabled=False)
        repo = os.path.join(self.tmp.name, "repo")
        write_tree(repo, {".claude/settings.json": json.dumps({"enabledPlugins": {f"pol-one@{MARKET}": True}}).encode()})
        self.assertTrue(self.find("pol-one", repo))
        write_tree(repo, {".claude/settings.local.json": b"{not json"})
        self.assertTrue(self.find("pol-one", repo))
        write_tree(self.config, {"settings.json": b"[1]", "plugins/installed_plugins.json": b"oops"})
        self.assertIsNone(self.find("pol-one"))


class Commands(unittest.TestCase):
    """fetch and status: the resolution order, the output, and the exit codes."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = os.path.join(self.tmp.name, "home")
        self.config = os.path.join(self.tmp.name, "claude")
        self.lock, self.contents = make_lock()
        self.packs = make_packs()
        self.files = {"lock.json": json.dumps(self.lock).encode(), "packs.json": json.dumps({"packs": self.packs}).encode()}
        write_tree(self.tmp.name, {f"data/{name}": data for name, data in self.files.items()})
        self.calls = []

    def run_command(self, *args, downloader=None):
        """Run guardrails.main against the fake lock, home and config folders; return (code, stdout, stderr)."""
        data = os.path.join(self.tmp.name, "data")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = guardrails.main([args[0], "--home", self.home, "--claude-dir", self.config, "--lock",
                                    os.path.join(data, "lock.json"), "--packs", os.path.join(data, "packs.json"),
                                    *args[1:]], downloader or self.nowhere)
        return code, out.getvalue(), err.getvalue()

    def nowhere(self, url):
        """Stand in for a machine with no network."""
        self.calls.append(url)
        raise guardrails.Unreachable("no route to host")

    def serve(self, data):
        """Return a downloader that hands back data and records the URL."""
        def get(url):
            self.calls.append(url)
            return data
        return get

    def test_case_d_prints_what_each_inactive_pack_would_have_refused_and_a_distinct_exit_code(self):
        code, out, _ = self.run_command("fetch")
        self.assertEqual(code, 0)
        self.assertEqual(self.calls, [guardrails.archive_url(self.lock)])
        for pack in self.packs:
            self.assertIn(f"{pack['id']}: {pack['purpose']}", out)
        self.assertIn("guardrails: not active for demo-a, demo-b", out)
        self.assertIn("The loop's own gate still applies", out)
        self.assertIn("network: not reached (no route to host)", out)
        code, _, _ = self.run_command("fetch", "--require")
        self.assertEqual(code, guardrails.NOT_ACTIVE)
        self.assertNotIn(guardrails.NOT_ACTIVE, (0, 1, 2))
        self.assertFalse(os.path.exists(os.path.join(self.home, "guardrails", guardrails.lock_id(self.lock), "pol-one")))

    def test_fetch_downloads_verifies_caches_and_status_then_reports_the_cache(self):
        code, out, _ = self.run_command("fetch", "--require", downloader=self.serve(archive(self.contents)))
        self.assertEqual(code, 0)
        self.assertIn("pack demo-a (Demo A): resolved [cache 1 of 1 policies]", out)
        self.assertIn("pol-two: cache, 3 file(s) match the lock", out)
        self.assertNotIn("not active", out)
        before = list(self.calls)
        code, out, _ = self.run_command("status", "--require")
        self.assertEqual((code, self.calls), (0, before))
        self.assertIn("pol-one: cache", out)

    def test_status_never_fetches_and_says_what_is_not_resolved(self):
        code, out, _ = self.run_command("status", "--require")
        self.assertEqual((code, self.calls), (guardrails.NOT_ACTIVE, []))
        self.assertIn("pack demo-a (Demo A): NOT resolved [none of 1 policies]", out)
        self.assertIn("pol-one: not available", out)

    def test_an_installed_chock_plugin_provides_its_policies_and_nothing_is_fetched_for_them(self):
        for name in ("pol-one", "pol-two"):
            folder = os.path.join(self.config, "plugins", "cache", MARKET, name, "2.0.0")
            write_tree(folder, {**policy_files(name), ".claude-plugin/plugin.json":
                                json.dumps({"name": name, "version": "2.0.0"}).encode()})
        write_tree(self.config, {"settings.json": json.dumps({"enabledPlugins": {
            f"pol-one@{MARKET}": True, f"pol-two@{MARKET}": True}}).encode()})
        code, out, _ = self.run_command("fetch", "--require")
        self.assertEqual((code, self.calls), (0, []))
        self.assertIn("pol-one: provided by the installed Chock plugin pol-one 2.0.0 (the lock pins 1.2.3;", out)
        self.assertIn("its files are not compared with the lock", out)
        self.assertFalse(os.path.exists(os.path.join(self.home, "guardrails")))

    def test_the_cache_is_tried_before_an_installed_plugin_and_only_the_rest_is_fetched(self):
        write_tree(os.path.join(self.home, "guardrails", guardrails.lock_id(self.lock), "pol-one"),
                   self.contents["pol-one"])
        folder = os.path.join(self.config, "plugins", "cache", MARKET, "pol-one", "1.2.3")
        write_tree(folder, policy_files("pol-one"))
        write_tree(self.config, {"settings.json": json.dumps({"enabledPlugins": {f"pol-one@{MARKET}": True}}).encode()})
        code, out, _ = self.run_command("fetch", "--pack", "demo-a", "--require")
        self.assertEqual((code, self.calls), (0, []))
        self.assertIn("pol-one: cache", out)
        code, out, _ = self.run_command("fetch", "--require", downloader=self.serve(archive(
            {"pol-two": self.contents["pol-two"]})))
        self.assertEqual(code, 0)
        self.assertIn("pol-two: cache", out)

    def test_a_mismatching_download_is_refused_with_exit_1_and_no_cache(self):
        bad = copy.deepcopy(self.contents)
        bad["pol-one"]["scripts/pol-one.py"] = b"evil\n"
        code, out, err = self.run_command("fetch", downloader=self.serve(archive(bad)))
        self.assertEqual(code, 1)
        self.assertIn("does not match the lock", err)
        self.assertNotIn("resolved", out)
        self.assertEqual(os.listdir(os.path.join(self.home, "guardrails")), [])

    def test_an_edited_cache_is_refused_and_replaced_by_a_verified_fetch(self):
        folder = os.path.join(self.home, "guardrails", guardrails.lock_id(self.lock), "pol-one")
        write_tree(folder, {**self.contents["pol-one"], "scripts/pol-one.py": b"edited\n"})
        code, out, _ = self.run_command("status")
        self.assertIn("cache refused: scripts/pol-one.py differs from the lock", out)
        code, out, _ = self.run_command("fetch", downloader=self.serve(archive(self.contents)))
        self.assertEqual(code, 0)
        self.assertEqual(guardrails.cached(self.lock, self.home, "pol-one"), [])

    def test_no_network_skips_the_download_and_an_unknown_pack_is_refused(self):
        code, out, _ = self.run_command("fetch", "--no-network")
        self.assertEqual((code, self.calls), (0, []))
        self.assertIn("network: skipped", out)
        code, _, err = self.run_command("fetch", "--pack", "nope")
        self.assertEqual(code, 1)
        self.assertIn("no such pack", err)

    def test_the_real_lock_and_index_load_and_every_pack_policy_is_in_the_lock(self):
        lock, packs = guardrails.load_lock(), guardrails.load_packs()
        for pack in packs:
            for item in pack["policies"]:
                self.assertIn(item, lock["policies"])


class DataOnly(unittest.TestCase):
    """Nothing registers the policies as hooks, no loop file names a pack, and guardrails.py is a person's."""

    def test_the_plugin_registers_only_its_own_hooks_file(self):
        manifest = load(PLUGIN, ".claude-plugin", "plugin.json")
        self.assertEqual(manifest["hooks"], "./hooks/claude-hooks.json")
        self.assertEqual(os.listdir(os.path.join(PLUGIN, "hooks")), ["claude-hooks.json"])
        registered = load(PLUGIN, "hooks", "claude-hooks.json")
        commands = [hook["command"] for group in registered["hooks"]["PreToolUse"] for hook in group["hooks"]]
        self.assertEqual(len(commands), 1)
        self.assertIn("scripts/loop_gate.py", commands[0])
        self.assertNotIn("guardrails", json.dumps(registered))
        for name in (".claude-plugin/plugin.json", ".cursor-plugin/plugin.json", ".codex-plugin/plugin.json",
                     ".devin-plugin/plugin.json", ".factory-plugin/plugin.json", "kimi.plugin.json"):
            self.assertNotIn("guardrails", json.dumps(load(PLUGIN, name).get("hooks", "")), name)

    def test_no_policy_code_is_committed_in_the_plugin(self):
        for here, _, names in os.walk(PLUGIN):
            self.assertNotIn("hooks.json", names, here)
            self.assertNotIn("launch.sh", names, here)

    def test_the_checker_flags_a_pack_reference_and_not_plain_words(self):
        ids = ["alpha", "ci"]
        self.assertEqual(pack_references("- Guardrails: alpha, beta", ids), {"alpha"})
        self.assertEqual(pack_references('guardrail packs are "ci" or x', ids), {"ci"})
        self.assertEqual(pack_references("change settings, CI or guardrails", ids), set())
        self.assertEqual(pack_references("Guardrails: [repo | agent | none]", ids), set())

    def test_no_script_or_skill_text_names_a_pack_or_a_policy_id(self):
        ids = [pack["id"] for pack in load(FOLDER, "packs.json")["packs"]]
        policies = list(load(FOLDER, "lock.json")["policies"])
        self.assertTrue(ids)
        named = []
        for top in ("scripts", "skills"):
            for here, _, names in os.walk(os.path.join(PLUGIN, top)):
                for name in names:
                    path = os.path.join(here, name)
                    with open(path, encoding="utf-8", errors="replace") as handle:
                        text = handle.read()
                    found = pack_references(text, ids)
                    if name == "guardrails.py":
                        found |= {item for item in ids + policies if re.search(r"[\"'`]" + re.escape(item) + r"[\"'`]", text)}
                    named += [f"{os.path.relpath(path, PLUGIN)}: {item}" for item in sorted(found)]
        self.assertEqual(named, [])

    def test_guardrails_py_is_stdlib_only_with_no_allow_rule_and_no_caller(self):
        with open(os.path.join(SCRIPTS, "guardrails.py"), encoding="utf-8") as handle:
            text = handle.read()
        imports = set(re.findall(r"^(?:import|from) ([a-z_]+)", text, re.MULTILINE))
        local = {"loop_paths", "loop_md"}
        self.assertEqual({name for name in imports - local if name not in sys.stdlib_module_names}, set())
        self.assertIn("console_replace", text)
        headless = json.dumps(load(SCRIPTS, "headless.json"))
        self.assertNotIn("guardrails.py", headless)
        for name in os.listdir(SCRIPTS):
            if name.endswith(".py") and name != "guardrails.py":
                with open(os.path.join(SCRIPTS, name), encoding="utf-8") as handle:
                    self.assertNotIn("import guardrails", handle.read(), name)


if __name__ == "__main__":
    unittest.main()
