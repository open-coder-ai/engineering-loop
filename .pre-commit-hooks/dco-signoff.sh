#!/usr/bin/env bash
# Adds the `Signed-off-by` trailer to a commit message when it is missing, mirroring what
# `git commit -s` does. Wired as a pre-commit `commit-msg` hook so a contributor never
# discovers the sign-off requirement through a CI rejection.
set -euo pipefail

msg_file="$1"

if grep -q "^Signed-off-by: .\+<.\+@.\+>" "$msg_file"; then
  # A trailer already exists (this identity's, or another's, e.g. a co-author amend): don't duplicate.
  exit 0
fi

# The committer identity as `git commit -s` takes it: GIT_COMMITTER_NAME and _EMAIL first, then git config.
ident="$(git -c user.useConfigOnly=true var GIT_COMMITTER_IDENT 2>/dev/null || true)"
ident="${ident% * *}"  # drop the timestamp and the time zone
if ! printf '%s' "$ident" | grep -q "^.\+ <.\+@.\+>$"; then
  echo "dco-signoff: set 'git config user.name' and 'user.email' first" >&2
  exit 1
fi

# interpret-trailers places the trailer above the comment block, so `git commit -v` keeps it.
git interpret-trailers --in-place --if-exists addIfDifferent --trailer "Signed-off-by: $ident" "$msg_file"
