"""Gate differential harness, the full run: compare the gate with real bash and git on every corpus command.

Needs Linux, root and unshare(1); it never runs a real git push (see diff_runner). Usage, from the repo root:

    sudo python3 tests/gate_differential/run.py [--scripts DIR] [--only GROUP] [--results FILE] [--write-expected]

It prints a summary (counts per class) and writes one JSON line per command to --results. --write-expected
rewrites expected.json, the oracle verdicts that tests/test_gate_differential.py checks the gate against.
"""
import argparse
import concurrent.futures
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import diff_classes  # noqa: E402
import diff_corpus  # noqa: E402
import diff_corpus_confirm  # noqa: E402
import diff_fixture  # noqa: E402
import diff_gate  # noqa: E402
import diff_oracle  # noqa: E402
import diff_runner  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(HERE)), "plugins", "engineering-loop", "scripts")
EXPECTED = os.path.join(HERE, "expected.json")
WHOLE = ("prior", "config", "fetch", "new-shell", "new-git", "new-review", "commit-option", "commit-dirty", "quoting", "comment",
         "continuation", "expansion", "program-word", "remote", "confirm")


def classify(refused, reason, result):
    """Name the comparison: agree, missed (git does a refused thing the gate allowed) or a kind of false refusal."""
    if refused == result["oracle"]:
        return "agree"
    if result["oracle"]:
        return "missed"
    notes = result["notes"]
    if any("git refuses" in note or "refuses:" in note for note in notes):
        return "false-refusal:git-errors"
    if not result["argv"]:
        return "false-refusal:no-git-ran"
    if "dry run" in notes:
        return "false-refusal:dry-run"
    if diff_classes.by_design(reason) or diff_classes.conservative(result["cmd"]):
        return "false-refusal:by-design"
    return "false-refusal"


def decisive(result):
    """Say whether the oracle's verdict on a command is one a test can hold the gate to."""
    return result["argv"] and result["bash_exit"] != "timeout" and not any(
        "refuses" in note or note == "dry run" for note in result["notes"])


def chosen(result):
    """Say whether a command goes into expected.json: every one of the small groups, every tenth of the large."""
    return decisive(result) and (result["group"].split(":")[0] in WHOLE or result["id"] % 10 == 0)


def one(item, fixtures, work, scripts, scratch):
    """Run one corpus item through bash and the oracle, then through the gate."""
    fx = fixtures[item["fixture"]]
    command = item["cmd"].replace("@T@", scratch).replace("@P@", fx["prod"])
    records, code, err = diff_runner.run(command, fx, work)
    refused, reasons, notes = diff_oracle.judge(records, fx)
    calls = [record["argv"] if record["tool"] == "git" else ["<gh>", *record["argv"]] for record in records
             if record["tool"] == "git" or record["tool"] == "gh" and record["argv"][:1] == ["api"]]
    result = {**item, "bash_exit": code, "stderr": err[-200:], "argv": calls,
              "oracle": refused, "notes": notes, "oracle_reasons": [  # no machine path in a committed file
                  text.replace(scratch, "@T@").replace(fx["prod"], "@P@").replace(work, "@W@") for text in reasons]}
    verdict, reason = diff_gate.verdict(scripts, fx, command)
    result["gate"] = {"refused": verdict, "reason": reason[:600], "class": classify(verdict, reason, result)}
    return result


def setup(work):
    """Build the clean and dirty fixtures, the stand-ins and the scratch files the corpus names."""
    builtins, externals = diff_runner.prepare(work)
    fixtures = {}
    for state in ("clean", "dirty"):
        fx = diff_fixture.build(os.path.join(work, "fx", state), state == "dirty")
        fixtures[state] = {**fx, "builtins": builtins, "externals": externals}
    scratch = os.path.join(work, "t")
    for folder in ("a1find", "a1h"):
        os.makedirs(os.path.join(scratch, folder), exist_ok=True)
    for name, text in {"a1msg": "x\n", "a1ps": "x\n", **diff_corpus_confirm.SCRATCH_FILES}.items():
        with open(os.path.join(scratch, name), "w", encoding="utf-8") as handle:
            handle.write(text)
    return fixtures, scratch


def main():
    """Run the corpus, print the summary, write the results and, when asked, expected.json."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scripts", default=SCRIPTS)
    parser.add_argument("--only")
    parser.add_argument("--results")
    parser.add_argument("--write-expected", action="store_true")
    args = parser.parse_args()
    if not sys.platform.startswith("linux") or os.geteuid() != 0 or not shutil.which("unshare"):
        print("the full run needs Linux, root and unshare(1); tests/test_gate_differential.py is the fast check")
        return 2
    work = tempfile.mkdtemp(prefix="gate-differential-")
    fixtures, scratch = setup(work)
    corpus = [item for item in diff_corpus.build() if args.only is None or item["group"].startswith(args.only)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda item: one(item, fixtures, work, args.scripts, scratch), corpus))
    path = args.results or os.path.join(work, "results.jsonl")
    with open(path, "w", encoding="utf-8") as handle:
        handle.writelines(json.dumps(result) + "\n" for result in results)
    counts = {}
    for result in results:
        counts[result["gate"]["class"]] = counts.get(result["gate"]["class"], 0) + 1
    print(json.dumps({"commands": len(results), "git_calls": sum(len(r["argv"]) for r in results),
                      "oracle_refused": sum(r["oracle"] for r in results), "classes": counts, "results": path},
                     indent=1))
    if args.write_expected:
        rows = [{"group": r["group"], "fixture": r["fixture"], "cmd": r["cmd"], "refused": r["oracle"],
                 "why": (r["oracle_reasons"] or [""])[0][:200]} for r in results if chosen(r)]
        with open(EXPECTED, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(rows, handle, indent=0, ensure_ascii=False)
            handle.write("\n")
        print(f"wrote {len(rows)} commands to expected.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
