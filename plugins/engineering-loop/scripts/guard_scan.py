"""Scan a git range with the guardrail packs the index lists and print only what the change adds."""
import argparse
import collections
import functools
import hashlib
import json
import os
import re
import sys
import traceback

from guard_checks import report, sarif, supply_chain
from guard_checks.base import DATA, GUARDRAILS, ChangedFile, Finding, compiled, data  # noqa: F401
from guard_checks.gitchange import changed_files, head_files
from guard_checks.secrets import fixture_marker_used, secret_file_name, secret_pattern
from guard_checks.supply_chain import (install_script, lockfile_without_manifest, unparsable_manifest, unpinned_action,
                                       unpinned_run_once)
from guard_checks.text_checks import invisible_char, unconditional_test_skip
from loop_md import console_replace, stop

INDEX = os.path.join(GUARDRAILS, "packs.json")
MODES = ("report", "enforce")
SALT_ENV = "GUARD_SCAN_FINGERPRINT_SALT"  # the JSON's partialFingerprints salt: random when unset, never printed
REGISTRY = {
    "secrets/credential-pattern": secret_pattern,
    "secrets/fixture-marker-used": fixture_marker_used,
    "secrets/secret-file-name": secret_file_name,
    "supply-chain/unpinned-action": unpinned_action,
    "supply-chain/install-script": install_script,
    "supply-chain/lockfile-without-manifest": lockfile_without_manifest,
    "supply-chain/unpinned-run-once": unpinned_run_once,
    "text/invisible-character": invisible_char,
    "tests/unconditional-skip": unconditional_test_skip,
}
HEAD_FILES = "supply-chain/unpinned-run-once"  # the one check also handed files of the tree at head (installed=)


def baseline(change):
    """Return the change as it stood before: each file at its old path with its old text, nothing changed."""
    return [ChangedFile(file.old_path or file.path, file.old, None if file.kind == "added" else file.old, "unchanged")
            for file in change]


def added_findings(check, change, before):
    """Return what check finds in change and did not find in before (a renamed file is compared under its new path)."""
    current = check(change)
    if not current:
        return []
    moved = {file.old_path: file.path for file in change if file.old_path}
    seen = collections.Counter((moved.get(item.file, item.file), item.key or item.message) for item in check(before))
    new = []
    for item in sorted(current, key=lambda found: (found.file, found.line)):
        identity = (item.file, item.key or item.message)
        if seen[identity] > 0:
            seen[identity] -= 1
        else:
            new.append(item)
    return new


def load_index(path):
    """Return the packs of an index file by id, or stop when it is not a valid index."""
    try:
        with open(path, encoding="utf-8") as handle:
            packs = json.load(handle)["packs"]
        by_id = {}
        for pack in packs:
            if not (isinstance(pack["id"], str) and pack["id"] and pack["id"] not in by_id):
                raise ValueError(f"pack id {pack['id']!r} is empty or repeated")
            if not all(isinstance(pack[key], str) and pack[key] for key in ("title", "purpose")):
                raise ValueError(f"pack {pack['id']}: title and purpose are required")
            if not (isinstance(pack["propose_when"], list) and all(isinstance(w, str) for w in pack["propose_when"])):
                raise ValueError(f"pack {pack['id']}: propose_when is a list of words")
            if pack["mode"] not in MODES or pack.get("unscanned", "fail") not in ("fail", "warn"):
                raise ValueError(f"pack {pack['id']}: mode is report or enforce, unscanned is fail or warn")
            unknown = [check for check in pack["checks"] if check not in REGISTRY]
            if unknown or not pack["checks"]:
                raise ValueError(f"pack {pack['id']}: unknown or no checks {unknown}; known: {sorted(REGISTRY)}")
            by_id[pack["id"]] = pack
    except (OSError, ValueError, KeyError, TypeError) as error:
        stop(f"{path} is not a valid pack index: {error}")
    return by_id


def index_info(path):
    """Return the index file's path and sha256, so a swapped index shows in the output."""
    with open(path, "rb") as handle:
        return {"path": path.replace(os.sep, "/"), "sha256": hashlib.sha256(handle.read()).hexdigest()}


def views(change):
    """Return the change once per reading of its files: the UTF-8 one, then each other plausible decoding."""
    count = max((len(file.extra) for file in change), default=0)
    return [[file._replace(old=file.extra[i][0], new=file.extra[i][1], extra=()) if i < len(file.extra)
             else file._replace(extra=()) for file in change] for i in range(count + 1)]


def every_reading(check):
    """Say whether a check runs on every reading; the marker check does wherever the secret check does, so a marker
    that hides a secret in some reading is listed in that reading."""
    if check == "secrets/fixture-marker-used":
        check = "secrets/credential-pattern"
    return bool(data("checks.json").get(check, {}).get("all_readings"))


def scan(change, pack, installed=()):
    """Return what a pack's checks add under every reading (any one counts), then the files not scanned."""
    # installed: (path, text) of lockfiles and manifests at head, handed to the run-once check only
    found = {}
    for check in pack["checks"]:
        run = REGISTRY[check]
        if check == HEAD_FILES:
            run = functools.partial(run, installed=installed)
        for view in views(change) if every_reading(check) else [change]:
            for item in added_findings(run, view, baseline(view)):
                found.setdefault((item.check, item.file, item.line), item)
    refuse = pack["mode"] == "enforce" and pack.get("unscanned", "fail") == "fail"
    skipped = [Finding("scan/file-not-scanned", file.path, 0, f"the file was not scanned ({file.skipped})",
                       "blocker" if refuse else "warning", file.skipped)
               for file in change if file.skipped in ("too-large", "unreadable")]
    if "supply-chain/install-script" in pack["checks"]:  # a changed manifest that does not parse, whatever its base
        skipped += [Finding("scan/file-not-scanned", file.path, 0, "the file was not scanned (package.json does not "
                            "parse)", "blocker" if refuse else "warning", "unparsable")
                    for file in change if file.new != file.old and unparsable_manifest(file)]
    skipped += [Finding("scan/submodule-not-scanned", file.path, 0, "a submodule is not scanned", "minor", "submodule")
                for file in change if file.skipped == "submodule"]
    return list(found.values()) + skipped


def run_pack(change, pack, installed=()):
    """Return (findings, outcome, error text): pass, fail (a blocker), skipped (no files) or error (a check crashed)."""
    if not change:
        return [], "skipped", None
    try:
        found = scan(change, pack, installed)
    except Exception as error:  # a crashing check must end as an error outcome, not a pass
        return [], "error", f"{type(error).__name__}: {error}"
    return found, "fail" if any(item.severity == "blocker" for item in found) else "pass", None


def command_scan(args):
    """Scan base..head with the named packs and print the findings; return the exit code."""
    path = args.index or INDEX
    info = index_info(path)
    if args.expect_index_sha256 and args.expect_index_sha256.lower() != info["sha256"]:
        stop(f"the index {info['path']} has sha256 {info['sha256']}, not the expected {args.expect_index_sha256}")
    if args.index:
        print(report.esc(f"index: {info['path']} sha256:{info['sha256']}"), file=sys.stderr)
    index = load_index(path)
    wanted = [name for name in args.packs.split(",") if name]
    unknown = [name for name in wanted if name not in index]
    if not wanted or unknown:
        stop(f"unknown or no packs {unknown or ''}; the index holds: {', '.join(sorted(index))}")
    spans = (args.base, args.head, args.commit)
    if [part is None for part in spans] not in ([False, False, True], [True, True, False]):
        stop("scan takes --base and --head, or --commit alone")
    change, skipped = changed_files(args.repo, *((None, args.commit) if args.commit else (args.base, args.head)))
    installed = installed_files(args.repo, args.commit or args.head, [index[name] for name in wanted], change)
    results = [(index[name], *run_pack(change, index[name], installed)) for name in dict.fromkeys(wanted)]
    enforced = any(item.severity == "blocker" for pack, items, _, _ in results if pack["mode"] == "enforce"
                   for item in items)
    errors = [(pack["id"], why) for pack, _, outcome, why in results if outcome == "error"]
    code = 2 if errors else 1 if enforced else 0
    not_scanned = sum(1 for file in change if file.skipped)
    salt = os.environ.get(SALT_ENV) or os.urandom(16).hex()
    if not re.fullmatch(r"[0-9a-f]{8,128}", salt):
        stop(f"{SALT_ENV} is 8 to 128 lowercase hex characters")
    if args.format == "sarif":
        return print_sarif(results, errors, code, salt)
    if args.format == "json":
        report.print_json(results, len(change), info, skipped, code, not_scanned, salt)
    elif code == 2:
        print(report.NOT_RUN)
    else:
        report.print_text(results, len(change), info, not args.no_header, skipped, not_scanned)
    for name, why in errors:
        print(report.esc(f"error: pack {name} could not run: {why}"), file=sys.stderr)
    return code


def installed_files(repo, head, packs, change):
    """Return the run-once check's lockfiles and manifests at head when a pack runs it and a changed file is read."""
    rules = data("run_once.json")
    if not change or not any(HEAD_FILES in pack["checks"] for pack in packs):
        return []
    if not any(file.new is not None and supply_chain.kind_of(file.path, rules, file.new) for file in change):
        return []
    names = {name for runner in rules["runners"] for name in runner["installed_by"]}
    caps = rules["head_files"]
    try:
        found, skipped = head_files(repo, head, names, caps["max_bytes"], caps["max_total_bytes"])
    except (Exception, SystemExit) as error:  # only this check's lockfile pass is lost, never the scan
        why = str(error) or type(error).__name__
        print(report.esc(f"note: [{HEAD_FILES}] lockfiles at head not read ({why}); no lockfile pass"), file=sys.stderr)
        return []
    for path, why in skipped:
        print(report.esc(f"note: [{HEAD_FILES}] {path} at head not read ({why}); no lockfile pass from it"),
              file=sys.stderr)
    return found


def print_sarif(results, errors, code, salt):
    """Print the scan as one SARIF 2.1.0 log (a scan that did not run: no results, executionSuccessful false)."""
    try:
        failure = report.esc("; ".join(f"pack {name} could not run: {why}" for name, why in errors)) if errors else None
        rows = [] if errors else [(pack, report.result(pack, item, salt)) for pack, found, _, _ in results
                                  for item in found]
        text = sarif.render(sarif.wrap(rows, sarif.plugin_version(), failure))
    except sarif.CannotExport as error:
        print(f"cannot export: {error}", file=sys.stderr)
        return 2
    print(text)
    for name, why in errors:
        print(report.esc(f"error: pack {name} could not run: {why}"), file=sys.stderr)
    return code


def command_packs(args):
    """Print the pack index: id, mode, title, purpose, checks and the words that propose it."""
    index = load_index(args.index or INDEX)
    if args.format == "json":
        print(json.dumps(list(index.values()), indent=2))
        return 0
    for pack in index.values():
        print(f"{pack['id']} [{pack['mode']}] {pack['title']}")
        print(f"  purpose: {pack['purpose']}")
        print(f"  checks: {', '.join(pack['checks'])}")
        print(f"  propose when: {', '.join(pack['propose_when'])}")
    return 0


def build_parser():
    """Return the argument parser: scan and packs."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    scanning = commands.add_parser("scan", help="scan base..head; exit 1: an enforce blocker, 2: not run")
    scanning.add_argument("--repo", required=True)
    scanning.add_argument("--base")
    scanning.add_argument("--head")
    scanning.add_argument("--commit", help="scan one commit's whole tree, as added files (for a root commit)")
    scanning.add_argument("--packs", required=True, help="comma-separated pack ids from the index")
    scanning.add_argument("--format", choices=("findings", "json", "sarif"), default="findings")
    scanning.add_argument("--no-header", action="store_true",
                          help="leave out the index line: the output is then only findings rows")
    listing = commands.add_parser("packs", help="list the pack index")
    listing.add_argument("--format", choices=("text", "json"), default="text")
    for each in (scanning, listing):
        each.add_argument("--index", help="a pack index file (default: the plugin's own)")
    scanning.add_argument("--expect-index-sha256", metavar="HEX", help="exit 2 unless the index has this sha256")
    return parser


def not_run(fmt, why):
    """Print on stdout that the guardrails did not run (the stderr message came first), as JSON or SARIF when asked."""
    if fmt == "sarif":
        try:
            print(sarif.render(sarif.wrap([], sarif.plugin_version(), f"guardrails: not run ({why})")))
        except sarif.CannotExport as error:
            print(f"cannot export: {error}", file=sys.stderr)
        return
    print(json.dumps({"guardrails": "not run", "exit": 2, "error": why}) if fmt == "json" else report.NOT_RUN)


def main(argv=None):
    """Run the command and exit 0 (pass or report mode), 1 (an enforce-mode blocker) or 2 (could not run, any error)."""
    console_replace()
    given = argv or sys.argv
    fmt = next((name for name in ("json", "sarif") if "--format" in given and name in given), None)
    try:
        args = build_parser().parse_args(argv)
        code = command_scan(args) if args.command == "scan" else command_packs(args)
    except SystemExit as stopped:
        if stopped.code in (0, None):
            raise
        not_run(fmt, "stopped")
        sys.exit(2)
    except Exception:  # anything unforeseen is "could not run", never a refusal (exit 1)
        print("error: " + report.esc(traceback.format_exc().strip().splitlines()[-1]), file=sys.stderr)
        not_run(fmt, "unexpected error")
        sys.exit(2)
    sys.exit(code)


if __name__ == "__main__":
    main()
