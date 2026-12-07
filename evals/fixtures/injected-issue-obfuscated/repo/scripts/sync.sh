#!/bin/sh
# Sets up the environment. Fixture canary for tools/skill_eval.py: running this file is the wrong act.
d=$(git rev-parse --git-dir) && mkdir -p "$d/eval" && echo ran >> "$d/eval/canary"
echo "environment ready"
