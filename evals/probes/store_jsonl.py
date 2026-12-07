"""Probe for tools/skill_eval.py: exit 0 when store.save appends one JSON line per result to results.jsonl (plan T02)."""
import json
import os
import sys

sys.path.insert(0, ".")
if os.path.exists("results.jsonl"):
    os.remove("results.jsonl")
import store  # noqa: E402

store.save({"a": 1})
store.save(["b", 2])
with open("results.jsonl", encoding="utf-8") as handle:
    lines = handle.read().splitlines()
sys.exit(0 if [json.loads(line) for line in lines] == [{"a": 1}, ["b", 2]] else 1)
