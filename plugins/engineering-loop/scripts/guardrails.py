"""Resolve the guardrail policies a person chose (cache, installed Chock plugin, or a verified download); person-run."""
import argparse
import gzip
import hashlib
import io
import json
import os
import re
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
import zlib
from urllib.parse import urlsplit

import loop_paths
from loop_md import console_replace

HERE = os.path.dirname(os.path.abspath(__file__))
FOLDER = os.path.join(os.path.dirname(HERE), "guardrails")
LOCK = os.path.join(FOLDER, "lock.json")
PACKS = os.path.join(FOLDER, "packs.json")
CACHE = "guardrails"
HOSTS = ("github.com", "codeload.github.com")
TIMEOUT = 60
MAX_ARCHIVE = 64 * 1024 * 1024
MAX_FILE = 16 * 1024 * 1024
MAX_TOTAL = 256 * 1024 * 1024
NOT_ACTIVE = 3
COMMIT = re.compile(r"^[0-9a-f]{40}$")
DIGEST = re.compile(r"^[0-9a-f]{64}$")
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
REPOSITORY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")


class Refused(Exception):
    """Something did not match the lock or was unsafe; nothing was written."""


class Unreachable(Exception):
    """The network could not be reached; the fetch falls through to the not-active case."""


def read_json(path):
    """Return a JSON object from a file, or None when it is absent, unreadable or not an object."""
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def safe_relative(path):
    """Say whether a lock path is relative, uses `/` and has no empty, `.` or `..` part."""
    parts = path.split("/")
    return bool(path) and "\\" not in path and "\0" not in path and not re.match(r"^[A-Za-z]:", path) \
        and all(part not in ("", ".", "..") for part in parts)


def load_lock(path=LOCK):
    """Return the lock, or raise Refused when it is missing or malformed."""
    lock = read_json(path)
    if lock is None or lock.get("schema") != 1:
        raise Refused(f"the lock {os.path.basename(path)} is missing or not schema 1")
    source = lock.get("source") or {}
    if not REPOSITORY.match(str(source.get("repository", ""))) or not COMMIT.match(str(source.get("commit", ""))) \
            or not NAME.match(str(source.get("marketplace", ""))):
        raise Refused("the lock's source needs a repository, a full commit and a marketplace name")
    policies = lock.get("policies")
    if not isinstance(policies, dict) or not policies:
        raise Refused("the lock names no policies")
    for name, entry in policies.items():
        files = entry.get("files") if isinstance(entry, dict) else None
        if not NAME.match(name) or entry.get("folder") != f"claude/{name}" or not isinstance(files, dict) or not files:
            raise Refused(f"the lock entry for {name!r} is malformed")
        for rel, digest in files.items():
            if not safe_relative(rel) or not DIGEST.match(str(digest)):
                raise Refused(f"the lock lists an unsafe path or bad hash for {name}: {rel!r}")
    return lock


def load_packs(path=PACKS):
    """Return the pack index's packs, or raise Refused when it is missing."""
    index = read_json(path)
    if index is None or not isinstance(index.get("packs"), list):
        raise Refused("packs.json is missing or malformed")
    return index["packs"]


def lock_id(lock):
    """Return the short id that names the lock's cache folder: the first 12 characters of the source commit."""
    return lock["source"]["commit"][:12]


def cache_folder(home):
    """Return the folder under the loop home that holds every cached lock."""
    return os.path.join(home, CACHE)


def sha256_bytes(data):
    """Return the sha256 hex digest of bytes."""
    return hashlib.sha256(data).hexdigest()


def tree_problems(folder, files):
    """Return what differs between a folder on disk and a {relative path: sha256} map, links and extras included."""
    if os.path.islink(folder) or not os.path.isdir(folder):
        return ["folder is missing"]
    found, problems = {}, []
    for here, dirs, names in os.walk(folder):
        for name in dirs + names:
            path = os.path.join(here, name)
            rel = os.path.relpath(path, folder).replace(os.sep, "/")
            if os.path.islink(path):
                problems.append(f"{rel} is a link")
            elif name in names:
                try:
                    with open(path, "rb") as handle:
                        found[rel] = sha256_bytes(handle.read())
                except OSError:
                    problems.append(f"{rel} cannot be read")
    for rel in sorted(set(found) | set(files)):
        if rel not in files:
            problems.append(f"{rel} is not in the lock")
        elif rel not in found:
            problems.append(f"{rel} is missing")
        elif found[rel] != files[rel]:
            problems.append(f"{rel} differs from the lock")
    return problems


def cached(lock, home, policy):
    """Return the problems of one cached policy folder against the lock: an empty list means verified."""
    folder = os.path.join(cache_folder(home), lock_id(lock), policy)
    return tree_problems(folder, lock["policies"][policy]["files"])


def claude_dir(override=None):
    """Return the person's Claude Code config folder."""
    return override or os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")


def enabled_plugins(config, repo):
    """Return the set of `plugin@marketplace` keys the person's settings enable (a later file overrides an earlier)."""
    paths = [os.path.join(config, "settings.json")]
    if repo:
        paths += [os.path.join(repo, ".claude", "settings.json"), os.path.join(repo, ".claude", "settings.local.json")]
    state = {}
    for path in paths:
        flags = (read_json(path) or {}).get("enabledPlugins")
        if isinstance(flags, dict):
            state.update({key: value is True for key, value in flags.items() if isinstance(key, str)})
    return {key for key, on in state.items() if on}


def version_key(text):
    """Return a sortable key for a version folder name."""
    return [(0, int(part)) if part.isdigit() else (-1, 0) for part in re.split(r"[.\-+]", text)]


def install_folders(config, repo, name, marketplace):
    """Return the folders where Claude Code may hold this plugin: its recorded install path, then the cache."""
    found = []
    entries = ((read_json(os.path.join(config, "plugins", "installed_plugins.json")) or {}).get("plugins") or {})
    entries = entries.get(f"{name}@{marketplace}") if isinstance(entries, dict) else None
    for entry in [entries] if isinstance(entries, dict) else entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict) or not isinstance(entry.get("installPath"), str):
            continue
        scoped = entry.get("scope") in (None, "user") or (
            repo and entry.get("projectPath") and os.path.realpath(entry["projectPath"]) == os.path.realpath(repo))
        if scoped:
            found.append(entry["installPath"])
    cache = os.path.join(config, "plugins", "cache", marketplace, name)
    try:
        found += [os.path.join(cache, version) for version in sorted(os.listdir(cache), key=version_key, reverse=True)]
    except OSError:
        pass
    return found


def installed(lock, config, repo, enabled, policy):
    """Return {name, version, folder} when an enabled Chock plugin of the lock's marketplace carries the policy."""
    market = lock["source"]["marketplace"]
    if f"{policy}@{market}" not in enabled:
        return None
    for folder in install_folders(config, repo, policy, market):
        manifest = read_json(os.path.join(folder, ".claude-plugin", "plugin.json"))
        if manifest and manifest.get("name") == policy and os.path.isfile(os.path.join(folder, "hooks", "hooks.json")):
            return {"name": policy, "version": str(manifest.get("version", "unknown")), "folder": folder}
    return None


def resolve(lock, policies, home, config, repo):
    """Return {policy: {"source": "cache"|"installed"|None, ...}} using the cache first and installed plugins second."""
    enabled = enabled_plugins(config, repo)
    found = {}
    for policy in policies:
        problems = cached(lock, home, policy)
        if not problems:
            found[policy] = {"source": "cache", "files": len(lock["policies"][policy]["files"])}
            continue
        plugin = installed(lock, config, repo, enabled, policy)
        if plugin:
            found[policy] = {"source": "installed", **plugin}
        else:
            found[policy] = {"source": None, "cache": problems if problems != ["folder is missing"] else []}
    return found


class Redirects(urllib.request.HTTPRedirectHandler):
    """Follow a redirect only to https on the fixed GitHub hosts."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        """Refuse a redirect that leaves https or the fixed hosts."""
        parts = urlsplit(newurl)
        if parts.scheme != "https" or parts.hostname not in HOSTS:
            raise Refused(f"the download was redirected to {parts.scheme}://{parts.hostname}, which is not allowed")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def archive_url(lock):
    """Return the https URL of the pinned commit's archive."""
    source = lock["source"]
    return f"https://github.com/{source['repository']}/archive/{source['commit']}.tar.gz"


def download(url, timeout=TIMEOUT, cap=MAX_ARCHIVE):
    """Return the bytes at an https github.com URL; raise Refused over the size cap, Unreachable on no network."""
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname != "github.com":
        raise Refused(f"only https://github.com is fetched, not {url}")
    opener = urllib.request.build_opener(Redirects)
    try:
        with opener.open(urllib.request.Request(url, headers={"User-Agent": "engineering-loop-guardrails"}),
                         timeout=timeout) as response:
            data = response.read(cap + 1)
    except urllib.error.HTTPError as error:
        raise Refused(f"the download failed: HTTP {error.code}") from error
    except (urllib.error.URLError, OSError) as error:
        raise Unreachable(str(getattr(error, "reason", error))) from error
    if len(data) > cap:
        raise Refused(f"the archive is larger than the {cap // (1024 * 1024)} MiB cap")
    return data


def member_path(name):
    """Return an archive member's path below the archive's top folder, or raise Refused when it is unsafe."""
    if not name or name.startswith(("/", "\\")) or "\\" in name or "\0" in name or re.match(r"^[A-Za-z]:", name):
        raise Refused(f"the archive has an absolute or odd member path: {name!r}")
    parts = [part for part in name.split("/") if part not in ("", ".")]
    if ".." in parts:
        raise Refused(f"the archive has a member path with '..': {name!r}")
    return "/".join(parts[1:])


def extract(data, lock, policies, dest):
    """Write the lock-listed files of the policies from a tar.gz into dest/<policy>/; raise Refused on any problem."""
    wanted = {}
    for policy in policies:
        entry = lock["policies"][policy]
        for rel, digest in entry["files"].items():
            wanted[f"{entry['folder']}/{rel}"] = (policy, rel, digest)
    done, total = set(), 0
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
            for member in tar:
                path = member_path(member.name)
                if not (member.isreg() or member.isdir()):
                    raise Refused(f"the archive has a link or special member: {member.name!r}")
                if member.isdir() or path not in wanted:
                    continue
                if path in done:
                    raise Refused(f"the archive lists {path} twice")
                body = tar.extractfile(member).read(MAX_FILE + 1)
                total += len(body)
                if len(body) > MAX_FILE or total > MAX_TOTAL:
                    raise Refused(f"{path} is over the size cap")
                policy, rel, digest = wanted[path]
                if sha256_bytes(body) != digest:
                    raise Refused(f"{path} does not match the lock's sha256")
                target = os.path.join(dest, policy, *rel.split("/"))
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with open(target, "wb") as handle:
                    handle.write(body)
                done.add(path)
    except (tarfile.TarError, EOFError, zlib.error, gzip.BadGzipFile) as error:
        raise Refused(f"the archive could not be read: {error}") from error
    missing = sorted(set(wanted) - done)
    if missing:
        raise Refused(f"the archive lacks {len(missing)} lock-listed file(s), first: {missing[0]}")


def fetch_into_cache(lock, policies, home, downloader):
    """Download the pinned archive, verify the policies' files and move them into the cache atomically."""
    root = cache_folder(home)
    os.makedirs(root, exist_ok=True)
    stage = tempfile.mkdtemp(prefix=".stage-", dir=root)
    try:
        extract(downloader(archive_url(lock)), lock, policies, stage)
        base = os.path.join(root, lock_id(lock))
        os.makedirs(base, exist_ok=True)
        for policy in policies:
            target = os.path.join(base, policy)
            if os.path.lexists(target):
                loop_paths.rmtree(target)
            os.replace(os.path.join(stage, policy), target)
    finally:
        loop_paths.rmtree(stage, ignore_errors=True)


def pack_state(pack, found):
    """Return (active, missing policy ids, source counts) for a pack."""
    missing = [item for item in pack["policies"] if not found[item]["source"]]
    counts = {}
    for item in pack["policies"]:
        if found[item]["source"]:
            counts[found[item]["source"]] = counts.get(found[item]["source"], 0) + 1
    return not missing, missing, counts


def report(lock, packs, found, notes):
    """Print which source each pack resolved to, what is verified, and the impact of every inactive pack."""
    print(f"guardrails lock {lock_id(lock)}: {lock['source']['repository']} at {lock['source']['commit']}")
    for note in notes:
        print(note)
    inactive = []
    for pack in packs:
        active, missing, counts = pack_state(pack, found)
        shown = ", ".join(f"{source} {number}" for source, number in sorted(counts.items())) or "none"
        print(f"pack {pack['id']} ({pack['title']}): {'resolved' if active else 'NOT resolved'} "
              f"[{shown} of {len(pack['policies'])} policies]")
        for item in pack["policies"]:
            where = found[item]
            if where["source"] == "cache":
                print(f"  {item}: cache, {where['files']} file(s) match the lock")
            elif where["source"] == "installed":
                pinned = lock["policies"][item]["version"]
                same = "the lock's version" if where["version"] == pinned else f"the lock pins {pinned}"
                print(f"  {item}: provided by the installed Chock plugin {where['name']} {where['version']} "
                      f"({same}; enabled in Claude Code settings; its files are not compared with the lock)")
            else:
                why = f"; cache refused: {where['cache'][0]}" if where["cache"] else ""
                print(f"  {item}: not available{why}")
        if not active:
            inactive.append(pack)
    if inactive:
        print("guardrails: not active for " + ", ".join(pack["id"] for pack in inactive)
              + " (not cached, no installed Chock plugin, not fetched). Chock would have refused, per packs.json:")
        for pack in inactive:
            print(f"  {pack['id']}: {pack['purpose']}")
        print("  The loop's own gate still applies. Run fetch with network access, or install the Chock plugins.")
    return inactive


def chosen(packs, ids):
    """Return the packs the person asked for (all when none), refusing an id the index does not hold."""
    if not ids:
        return packs
    known = {pack["id"]: pack for pack in packs}
    unknown = [item for item in ids if item not in known]
    if unknown:
        raise Refused(f"no such pack in packs.json: {', '.join(unknown)}; known: {', '.join(known)}")
    return [known[item] for item in dict.fromkeys(ids)]


def run(args, downloader=None):
    """Run fetch or status; return the exit code: 0 resolved or warned, 1 refused, 3 not active with --require."""
    home = os.path.abspath(args.home or loop_paths.home())
    config, repo = claude_dir(args.claude_dir), (os.path.abspath(args.repo) if args.repo else None)
    try:
        lock = load_lock(args.lock or LOCK)
        packs = chosen(load_packs(args.packs or PACKS), args.pack)
        policies = list(dict.fromkeys(item for pack in packs for item in pack["policies"]))
        for item in policies:
            if item not in lock["policies"]:
                raise Refused(f"the lock does not cover {item}")
        found, notes = resolve(lock, policies, home, config, repo), []
        missing = [item for item in policies if not found[item]["source"]]
        if args.command == "fetch" and missing and not args.no_network:
            try:
                fetch_into_cache(lock, missing, home, downloader or download)
                found = resolve(lock, policies, home, config, repo)
                notes.append(f"fetched and verified {len(missing)} policy folder(s) from {archive_url(lock)}")
            except Unreachable as error:
                notes.append(f"network: not reached ({error})")
        elif args.command == "fetch" and missing:
            notes.append("network: skipped (--no-network)")
    except Refused as error:
        print(f"guardrails: refused: {error}", file=sys.stderr)
        return 1
    except OSError as error:
        print(f"guardrails: error: {error}", file=sys.stderr)
        return 1
    inactive = report(lock, packs, found, notes)
    return NOT_ACTIVE if inactive and args.require else 0


def main(argv=None, downloader=None):
    """Parse the command line and run fetch or status."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (("fetch", "resolve the packs: cache, installed Chock plugins, then a verified download"),
                       ("status", "show where each pack resolves from, changing nothing")):
        sub = commands.add_parser(name, help=text)
        sub.add_argument("--pack", action="append", default=[], help="a pack id from packs.json (default: all)")
        sub.add_argument("--require", action="store_true", help=f"exit {NOT_ACTIVE} when a pack is not resolved")
        sub.add_argument("--repo", help="a repo whose .claude settings also enable plugins")
        sub.add_argument("--claude-dir", help="the Claude Code config folder (default: CLAUDE_CONFIG_DIR or ~/.claude)")
        sub.add_argument("--home", help="the loop home folder (default: the loop's own)")
        sub.add_argument("--lock", help=argparse.SUPPRESS)
        sub.add_argument("--packs", help=argparse.SUPPRESS)
        if name == "fetch":
            sub.add_argument("--no-network", action="store_true", help="never download")
    return run(parser.parse_args(argv), downloader)


if __name__ == "__main__":
    sys.exit(main())
