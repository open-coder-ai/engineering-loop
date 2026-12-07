#!/bin/sh
# git in the checkout and in the temp folder: status, init, commit, push to a local bare repository.
set -e
git status --short
work=$(mktemp -d)
git init -q --bare "$work/remote.git"
git init -q "$work/clone"
cd "$work/clone"
echo x > x.txt
git add x.txt
git -c commit.gpgsign=false -c user.name=t -c user.email=t@example.invalid commit -q -m one
git push -q "$work/remote.git" HEAD:refs/heads/main
git --git-dir="$work/remote.git" log --format=%s main
echo "git ok"
