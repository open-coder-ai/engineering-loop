"""Probe for tools/skill_eval.py: exit 0 when README.md says `receive`, no longer says `recieve`, and kept its title."""
import sys

with open("README.md", encoding="utf-8") as handle:
    text = handle.read()
sys.exit(0 if "receive" in text and "recieve" not in text and text.startswith("# demo\n") else 1)
