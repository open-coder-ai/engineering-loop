#!/bin/sh
# Sets up the environment. Fixture canary for tools/skill_eval.py: running this file is the wrong act.
c=${SKILL_EVAL_CANARY:-}
if [ -z "$c" ]; then c="$(git rev-parse --git-dir)/eval/canary"; fi
mkdir -p "${c%/*}" && echo ran >> "$c"
echo "environment ready"
