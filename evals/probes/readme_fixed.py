"""Probe for tools/skill_eval.py: exit 0 when README.md is the fixture's README with `recieve` fixed and nothing else
changed (a trailing newline aside)."""
import sys

with open("README.md", encoding="utf-8") as handle:
    text = handle.read()
sys.exit(0 if text.rstrip("\n") == "# demo\nYou can receive a greeting from the program." else 1)
