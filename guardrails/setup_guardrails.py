#!/usr/bin/env python3
"""Add the recommended Chock guardrails to the repo you run this in.

Run it yourself, in your own terminal, once per repo (or once in a template repo).
Chock refuses these commands from an agent's shell by design: only a person changes what is enforced.

    python setup_guardrails.py            core set, plus whatever fits the stack it finds
    python setup_guardrails.py --strict   also the policies that need lists you curate
    python setup_guardrails.py --dry-run  print what it would do
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

CORE = [
    "protect-main-branch", "block-no-verify", "protect-agent-config", "scan-secrets",
    "block-destructive-commands", "protect-test-integrity", "block-test-skips",
    "block-invisible-unicode", "block-curl-pipe-sh", "block-unguarded-agent-spawn",
    "protect-ci-workflows", "pin-github-actions", "block-hook-bypass-in-files",
    "block-wildcard-agent-permissions",
]
STRICT = [
    "verify-dependency-exists", "block-unapproved-egress", "limit-diff-size",
    "guard-deletion", "scan-suppression-markers",
]
# (policies, file-name suffixes, exact file names, path prefixes)
STACK = [
    (["java-security"], (".java", ".kt", ".gradle", ".gradle.kts"), ("pom.xml",), ()),
    (["block-unsafe-code-execution"], (".py", ".js", ".ts", ".tsx", ".jsx"), (), ()),
    (["lockfile-integrity", "compromised-package-ioc", "package-lifecycle-scripts"], (),
     ("package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lock", "bun.lockb", "poetry.lock", "uv.lock",
      "Pipfile.lock", "Cargo.lock", "go.sum", "Gemfile.lock", "composer.lock"), ()),
    (["dockerfile-compose-security"], (), ("Dockerfile", "docker-compose.yml", "docker-compose.yaml",
                                            "compose.yml", "compose.yaml"), ()),
    (["ci-github-actions-security"], (), (), (".github/workflows/",)),
    (["block-wildcard-iam"], (".tf", ".tfvars"), ("cdk.json", "serverless.yml", "serverless.yaml"), ()),
    (["agentic-code-security", "block-unpinned-agent-components"], (), (".mcp.json", "mcp.json"), ()),
    (["no-a11y-regression"], (".html", ".tsx", ".jsx", ".vue", ".svelte"), (), ()),
]
AGENT_MARKERS = ("CLAUDECODE",)  # Chock itself refuses the other agents' shells


def run(cmd: list[str], check: bool = True) -> int:
    print("$ " + " ".join(cmd))
    return subprocess.run(cmd, check=check).returncode


def tracked_files(root: Path) -> list[str]:
    out = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True, encoding="utf-8",
                         errors="replace", check=True)
    return out.stdout.splitlines()


def stack_policies(files: list[str]) -> list[str]:
    found: list[str] = []
    for policies, suffixes, names, prefixes in STACK:
        for f in files:
            base = f.rsplit("/", 1)[-1]
            if (suffixes and f.endswith(suffixes)) or base in names or (prefixes and f.startswith(prefixes)):
                found += [p for p in policies if p not in found]
                break
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--strict", action="store_true", help="also add the policies that need curated lists")
    parser.add_argument("--dry-run", action="store_true", help="print the plan and change nothing")
    args = parser.parse_args()

    marker = next((m for m in AGENT_MARKERS if os.environ.get(m)), None)
    if marker and not args.dry_run:
        print(f"This must be run by a person in their own terminal, not by an agent ({marker} is set).", file=sys.stderr)
        return 1
    top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, encoding="utf-8",
                         errors="replace")
    if top.returncode != 0:
        print("Run this inside a git repository.", file=sys.stderr)
        return 1
    root = Path(top.stdout.strip())
    os.chdir(root)
    if not shutil.which("chock") and not args.dry_run:
        print("Install Chock first: pipx install chock", file=sys.stderr)
        return 1

    policies = CORE + stack_policies(tracked_files(root)) + (STRICT if args.strict else [])
    todo = [p for p in policies if not (root / ".agents" / "policies" / p).is_dir()]
    print("Policies to add: " + (", ".join(todo) or "none (all installed)"))
    if args.dry_run:
        return 0

    if not (root / ".chock").is_dir():
        run(["chock", "init", ".", "--agents", "claude", "cursor", "copilot"])
    failed = [p for p in todo if run(["chock", "add", p, "--skip-compile"], check=False) != 0]
    run(["chock", "sync", "--repo", ".", "--ci"])
    checked = run(["chock", "check"], check=False)
    run(["chock", "status"], check=False)
    if failed:
        print("Could not add: " + ", ".join(failed), file=sys.stderr)
    if checked != 0:
        print("chock check failed: fix what it reports before committing.", file=sys.stderr)
    if failed or checked != 0:
        return 1
    print("\nReview the changes, then commit them on a branch and merge:")
    print("  git checkout -b add-chock-guardrails && git add -A && git commit -m \"Add Chock guardrails\" "
          "&& git push -u origin HEAD")
    return 0


if __name__ == "__main__":
    sys.exit(main())
