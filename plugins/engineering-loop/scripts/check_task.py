"""Run the four checks that follow every build task in one call: one line each, full text only on a failure."""
import argparse
import os
import subprocess
import sys

import loop_folder
from loop_md import console_replace

HERE = os.path.dirname(os.path.abspath(__file__))


def run(script, *args, repo):
    """Run one check script in the production repo; return (exit code, its output lines)."""
    try:
        result = subprocess.run([sys.executable, os.path.join(HERE, script), *args], capture_output=True, text=True,
                                encoding="utf-8",
                                errors="replace", cwd=repo, check=False, timeout=600)
    except subprocess.TimeoutExpired:
        return 2, [f"{script} did not finish in 600 seconds"]
    return result.returncode, (result.stdout + result.stderr).splitlines()


def snapshot_lock(spec_dir, repo, snapshot):
    """Return (exit code, lines) for the locked files as the named snapshot holds them; the live folder is not read."""
    import check_tests_locked
    try:
        held = check_tests_locked.locked_files(check_tests_locked.load_lock(spec_dir))
        files = loop_folder.stored(loop_folder.mode(repo)[1], snapshot)[1]
    except SystemExit:
        return 2, [f"cannot read snapshot {snapshot} or the lock, so the locked files were not checked in it"]
    bad = sorted(name for name, value in held.items() if (files.get(name) or {}).get("sha256") != value)
    if not bad:
        return 0, [f"tests locked: pass ({len(held)} locked file(s) unchanged in snapshot {snapshot})"]
    return 1, [f"tests locked: CHANGED ({len(bad)} of {len(held)} locked file(s) differ in snapshot {snapshot})"] + [
        f"- {name}" for name in bad]


def one_line(name, lines):
    """Return the single line a passing check shows; a diff check shows its packs and its security answer."""
    if name != "select_checks":
        rest = [line for line in lines[1:] if not line.strip().startswith("- note:")]
        more = f" (+{len(rest)} line(s): run the script alone to read them)" if rest else ""
        return (lines[0] if lines else "pass") + more
    packs = " ".join(line.split("pack:", 1)[1].strip() for line in lines if line.strip().startswith("pack:"))
    areas = lines[0].split(":", 1)[1].strip() if lines else "none"
    security = next((line for line in lines if line.startswith("security reviewer agent:")), "")
    added = "; ".join(line.strip() for line in lines if line.strip().startswith("added dependency"))
    return f"areas {areas}; packs: {packs or 'none'}; {security}".rstrip("; ") + (f"; {added}" if added else "")


def main(argv=None):
    """Run the three checks; exit 0 when all pass, 1 when one fails, 2 when one could not check."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec_dir", help="the spec folder in the specs repo")
    parser.add_argument("--task", required=True, help="task ID, for example T01")
    parser.add_argument("--base", required=True, help="the commit the task started from")
    parser.add_argument("--head", help="the task's last commit; omit to compare the working tree")
    parser.add_argument("--anchor", help="folder mode: the head hash you kept (folder_backend.py head); required there")
    parser.add_argument("--repo", default=".", help="the production repo (default: current directory)")
    parser.add_argument("--settings", help="the project's settings file (default: found through loop_paths.py)")
    parser.add_argument("--tail", type=int, default=0, help="on a failure print only the last N lines of its text")
    args = parser.parse_args(argv)
    repo, spec_dir = os.path.abspath(args.repo), os.path.abspath(args.spec_dir)
    plan = os.path.join(spec_dir, "plan.md")
    head = ["--head", args.head] if args.head else []
    extra = head + (["--settings", args.settings] if args.settings else [])
    folder = bool(loop_folder.mode(repo))
    lock_args = (["verify-lock", spec_dir, "--folder", repo] + (["--anchor", args.anchor] if args.anchor else [])
                 if folder else ["verify-lock", spec_dir, "--repo", repo] + head)
    checks = [
        ("verify-lock", "check_tests_locked.py", lock_args),
        ("sizing", "check_sizing.py", [plan, args.task, "--base", args.base, "--repo", repo] + head),
        ("select_checks", "select_checks.py", ["diff", "--base", args.base, "--plan", plan, "--task", args.task,
                                               "--repo", repo] + extra),
        ("tool-configs", "check_tool_configs.py", [plan, args.task, "--base", args.base, "--repo", repo] + head),
    ]
    worst = 0
    for name, script, arguments in checks:
        if name == "tool-configs" and folder:
            code, lines = 2, [("tool configs are compared with git only; this folder is in folder mode, "
                               "so none was checked")]
        else:
            code, lines = run(script, *arguments, repo=repo)
            if name == "verify-lock" and folder and args.head and code == 0:
                code, lines = snapshot_lock(spec_dir, repo, args.head)
        if code == 0:
            print(f"{name}: {one_line(name, lines)}")
            for line in lines[1:]:
                if line.strip().startswith("- note:"):
                    print(f"  {line.strip()}")
            continue
        worst = max(worst, 1 if code == 1 else 2)
        print(f"{name}: {'fail' if code == 1 else 'error'} (exit {code})")
        shown = lines[-args.tail:] if args.tail > 0 else lines
        if len(shown) < len(lines):
            print(f"  ({len(lines) - len(shown)} earlier line(s) left out: run {script} alone to read them)")
        for line in shown:
            print(f"  {line}")
    print(f"task {args.task}: {'all four checks passed' if not worst else 'not passed; read the lines above'}")
    return worst


if __name__ == "__main__":
    sys.exit(main())
