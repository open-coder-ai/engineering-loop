"""Scan a git range with the guardrail packs the index lists and print only what the change adds."""
import argparse
import collections
import json
import os
import sys

from guard_checks.base import DATA, GUARDRAILS, ChangedFile, Finding, compiled, data  # noqa: F401
from guard_checks.gitchange import changed_files
from guard_checks.secrets import secret_file_name, secret_pattern
from guard_checks.supply_chain import install_script, lockfile_without_manifest, unpinned_action
from guard_checks.text_checks import invisible_char, unconditional_test_skip
from loop_md import console_replace, stop

INDEX = os.path.join(GUARDRAILS, "packs.json")
MODES = ("report", "enforce")


REGISTRY = {
    "secrets/credential-pattern": secret_pattern,
    "secrets/secret-file-name": secret_file_name,
    "supply-chain/unpinned-action": unpinned_action,
    "supply-chain/install-script": install_script,
    "supply-chain/lockfile-without-manifest": lockfile_without_manifest,
    "text/invisible-character": invisible_char,
    "tests/unconditional-skip": unconditional_test_skip,
}


def baseline(change):
    """Return the change as it stood before: every file with its old text as the current one, nothing changed."""
    return [file._replace(kind="unchanged", new=None if file.kind == "added" else file.old, old_path=None)
            for file in change]


def added_findings(check, change, before):
    """Return what check finds in change that it does not already find in before, a second copy counting as new."""
    current = check(change)
    if not current:
        return []
    seen = collections.Counter((item.file, item.key or item.message) for item in check(before))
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
            if pack["mode"] not in MODES:
                raise ValueError(f"pack {pack['id']}: mode is report or enforce, not {pack['mode']!r}")
            unknown = [check for check in pack["checks"] if check not in REGISTRY]
            if unknown or not pack["checks"]:
                raise ValueError(f"pack {pack['id']}: unknown or no checks {unknown}; known: {sorted(REGISTRY)}")
            by_id[pack["id"]] = pack
    except (OSError, ValueError, KeyError, TypeError) as error:
        stop(f"{path} is not a valid pack index: {error}")
    return by_id


def scan(change, pack):
    """Return the findings a pack's checks add to a change, in the order the pack lists its checks."""
    before, found = baseline(change), []
    for check in pack["checks"]:
        found += added_findings(REGISTRY[check], change, before)
    return found


def level_of(item):
    """Return a finding's SARIF level: error for a blocker, warning for a minor one."""
    return "error" if item.severity == "blocker" else "warning"


def format_line(item):
    """Return a finding as one line of the loop's findings format (error is blocking, any other level non-blocking)."""
    label = "blocking" if level_of(item) == "error" else "non-blocking"
    where = f"{item.file}:{item.line}" if item.line else item.file
    return f"{label}: [{item.check}] {where}: {item.message}"


def as_result(pack, item):
    """Return a finding as a SARIF-shaped result: ruleId, level, message.text, a location (uri, startLine from 1)."""
    result = {"pack": pack["id"], "ruleId": item.check, "level": level_of(item), "message": {"text": item.message},
              "locations": [{"uri": item.file, "startLine": max(item.line, 1)}]}
    cwe = data("checks.json").get(item.check, {}).get("cwe")
    return {**result, "cwe": cwe} if cwe else result


def run_pack(change, pack):
    """Return (findings, outcome, error text): pass, fail (a blocker), skipped (no files) or error (a check crashed)."""
    if not change:
        return [], "skipped", None
    try:
        found = scan(change, pack)
    except Exception as error:  # a crashing check must end as an error outcome, not a pass
        return [], "error", f"{type(error).__name__}: {error}"
    return found, "fail" if any(item.severity == "blocker" for item in found) else "pass", None


def command_scan(args):
    """Scan base..head with the named packs and print the findings; return the exit code."""
    index = load_index(args.index)
    wanted = [name for name in args.packs.split(",") if name]
    unknown = [name for name in wanted if name not in index]
    if not wanted or unknown:
        stop(f"unknown or no packs {unknown or ''}; the index holds: {', '.join(sorted(index))}")
    change, skipped = changed_files(args.repo, args.base, args.head)
    results = [(index[name], *run_pack(change, index[name])) for name in dict.fromkeys(wanted)]
    everything = [item for _, items, _, _ in results for item in items]
    blockers = sum(item.severity == "blocker" for item in everything)
    enforced = sum(item.severity == "blocker" for pack, items, _, _ in results if pack["mode"] == "enforce"
                   for item in items)
    errors = [(pack["id"], why) for pack, _, outcome, why in results if outcome == "error"]
    code = 2 if errors else 1 if enforced else 0
    if args.format == "json":
        print(json.dumps({
            "packs": [{"id": pack["id"], "mode": pack["mode"], "outcome": outcome,
                       **({"error": why} if why else {})} for pack, _, outcome, why in results],
            "files": len(change), "skipped": dict(skipped),
            "results": [as_result(pack, item) for pack, items, _, _ in results for item in items],
            "blockers": blockers, "exit": code}, indent=2))
    else:
        for item in everything:
            print(format_line(item))
        if not everything:
            print(f"none: {len(change)} changed files scanned with {', '.join(p['id'] for p, *_ in results)}, "
                  "nothing new found")
        print(f"findings: {blockers} blocking, {len(everything) - blockers} non-blocking")
        print(f"guard_scan: {', '.join(p['id'] + '=' + p['mode'] + '/' + o for p, _, o, _ in results)}; skipped "
              f"{sum(skipped.values())} files ({dict(skipped)})", file=sys.stderr)
        for name, why in errors:
            print(f"error: pack {name} could not run: {why}", file=sys.stderr)
    return code


def command_packs(args):
    """Print the pack index: id, mode, title, purpose, checks and the words that propose it."""
    index = load_index(args.index)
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
    scanning = commands.add_parser("scan", help="scan base..head; exit 1 only for an enforce pack's blocker")
    scanning.add_argument("--repo", required=True)
    scanning.add_argument("--base", required=True)
    scanning.add_argument("--head", required=True)
    scanning.add_argument("--packs", required=True, help="comma-separated pack ids from the index")
    scanning.add_argument("--format", choices=("findings", "json"), default="findings")
    scanning.add_argument("--index", default=INDEX, help="a pack index file (default: the shipped one)")
    listing = commands.add_parser("packs", help="list the pack index")
    listing.add_argument("--format", choices=("text", "json"), default="text")
    listing.add_argument("--index", default=INDEX, help="a pack index file (default: the shipped one)")
    return parser


def main(argv=None):
    """Run the command and exit with its code."""
    console_replace()
    args = build_parser().parse_args(argv)
    sys.exit(command_scan(args) if args.command == "scan" else command_packs(args))


if __name__ == "__main__":
    main()
