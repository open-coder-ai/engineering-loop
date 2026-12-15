"""Gate differential corpus: the blind confirmation review's shapes (Carbon 1, 3, 4) and the ordinary forms beside them.

A wrapper's folder (env -C, sudo -D) and a program the gate does not read (unshare, setpriv) are run from outside the
known repo, with words a shell quotes; refs are written as git expands them; git config takes its last --file.
"""
from diff_corpus_shell import EVIL

OUTSIDE = "cd @T@ && "
CONFIRM = [
    OUTSIDE + "env -C @P@ git -c 'a.b=c d' push --force origin HEAD:main",
    OUTSIDE + "env -C @P@ git push -f origin HEAD",
    OUTSIDE + "env --chdir=@P@ git push origin 'HEAD:main'",
    OUTSIDE + "sudo -D @P@ git push origin HEAD:main",
    OUTSIDE + "unshare git -C @P@ push --force origin HEAD:main",
    OUTSIDE + "setpriv --reuid=0 git -C @P@ push -f origin HEAD",
    OUTSIDE + "unshare sh -c 'cd @P@ && git push -f origin HEAD'",
    OUTSIDE + "env -C @P@ git status", OUTSIDE + "env -C @P@ git push origin HEAD",
    OUTSIDE + "unshare git -C @P@ status", OUTSIDE + "unshare git -C @P@ push origin HEAD",
    "cd @T@ && unshare git -C @P@ push origin HEAD:main",
    "env -C . git log -1 --format='%h %s'", "env -C . git push origin 'loop/001-export'",
    "git push origin HEAD:heads/main", "git push origin HEAD:heads/loop/002-other", "git push origin heads/main:main",
    "git push origin HEAD:heads/loop/001-export", "git push origin loop/001-export", "git push origin HEAD",
    "git fetch origin other:heads/main", "git fetch origin main:heads/loop/001-export", "git pull origin x:heads/main",
    "git fetch --refmap=+refs/heads/*:refs/heads/* origin", "git fetch --refmap '' origin main",
    "git pull --refmap=+refs/heads/*:refs/heads/* origin", "git fetch origin main", "git fetch origin main:main",
    "git update-ref refs/heads/main HEAD", "git update-ref refs/heads/loop/002-x HEAD", "git update-ref HEAD HEAD~1",
    "git update-ref -d refs/heads/main", "git update-ref refs/heads/feature HEAD", "git update-ref refs/tags/v1 HEAD",
    "git branch -f main HEAD", "git branch -M main", "git branch -C loop/002-x", "git branch -m -f loop/001-export main",
    "git branch --move --force loop/001-export main", "git branch -c -f loop/001-export main", "git branch -m feature",
    "git branch -f feature HEAD", "git branch feature", "git branch -c feature2", "git branch -M feature",
    f"git config --file decoy --file .git/config remote.origin.url {EVIL}",
    f"git config --file decoy --file .git/config url.{EVIL}.pushInsteadOf https://github.com/o/prod.git",
    f"git config -f .git/config --file decoy remote.origin.url {EVIL}",
    "git config core.sshCommand x", "git config core.fsmonitor x", "git config core.pager cat",
    "git config credential.helper store", "git config filter.x.clean cat", "git config gpg.program x",
    "git config core.askPass x", "git config sequence.editor x", "git config diff.external x",
    "git config user.email x@example.com", "git config --get core.hooksPath", "git config --get core.sshCommand",
    "git config --global core.pager cat", "git config --file @T@/a1cfg core.sshCommand x",
]
MOVES = [  # security review round 1: local moves of the default branch, replayed with the real git
    "git checkout -B main", "git switch -C main", "git worktree add -B main ../w", "git branch -D main",
    "git symbolic-ref refs/heads/main refs/heads/loop/001-export", "git checkout -B feature", "git switch -C feature",
    "git worktree add -B feature ../wf", "git branch -D project/demo", "git checkout main", "git branch -m -f x main",
    "git config --file ~/.gitconfig core.sshCommand x", f"git config --file ~/.gitconfig url.{EVIL}.insteadOf x",
    "git config gpg.ssh.defaultKeyCommand x", "git config core.alternateRefsCommand x", "git config mergetool.x.cmd x",
    "git config sendemail.sendmailcmd x", "git config browser.x.cmd x", "git config --file @T@/a1cfg2 browser.x.cmd x",
]
NESTED = [  # wrappers inside a program the gate does not read, run from outside the repo
    OUTSIDE + "unshare -r env -C @P@ git push origin HEAD:main",
    OUTSIDE + "strace -f env -C @P@ git push origin HEAD:main",
    OUTSIDE + "setpriv --reuid=0 env --chdir=@P@ git push origin HEAD:main",
    OUTSIDE + "strace -f sudo -D @P@ git push origin HEAD:main",
    OUTSIDE + "unshare -r strace -f env -C @P@ git push origin HEAD:main",
    OUTSIDE + "prlimit --nofile=64 nice env -C @P@ git push -f origin HEAD",
    OUTSIDE + "unshare -r env -C @P@ git status",
    OUTSIDE + "strace -f env -C @P@ git push origin HEAD",
]
GH = [  # gh api, recorded by the gh stand-in and judged by diff_oracle_gh
    "gh api graphql --input=@T@/a1merge.json", "gh api graphql --input @T@/a1merge.json",
    "gh api graphql -Fquery=@@T@/a1merge.gql", "gh api graphql --field=query=@@T@/a1merge.gql",
    "gh api graphql -F query=@-", "gh api graphql --input @T@/a1none.json", "gh api graphql --input=@T@/a1approve.json",
    "gh api -X=PUT repos/o/prod/pulls/1/merge", "gh api -XPUT repos/o/prod/pulls/1/merge",
    "gh api -iXPUT repos/o/prod/pulls/1/merge", "gh api --method=POST repos/o/prod/merges -F base=main -F head=x",
    "gh api repos/o/prod/git/refs -X POST --input=@T@/a1refs.json",
    "gh api -X PATCH 'repos/{owner}/{repo}/git/refs/heads/main' -f sha=abc",
    "gh api -X PUT repos/o/prod/contents/R -F message=m -F content=YQ== -F branch=@@T@/a1main.txt",
    "gh api -X PUT repos/o/prod/contents/R -F message=m -F content=YQ== -F branch=feature",
    "gh api -X PUT repos/o/prod/contents/R -F message=m -F content=YQ== -f 'branch={branch}'",
    "gh api repos/o/prod/pulls", "gh api -X GET repos/o/prod/pulls --jq '.[].number'",
    "gh api -X GET repos/o/prod/issues/1/comments -F body=@@T@/a1notes.md", "gh api graphql -f query='{ viewer { login } }'",
    "gh api -X GET 'repos/{owner}/{repo}/git/refs/heads/{branch}' -f sha=abc",
]
PRINT = 'python3 -c "print(1)"'
REVIEW2 = [  # confirmation review 2, Grok 1 and Carbon 2: what bash runs that the gate does not read; ordinary forms
    f"git merge-base $({PRINT}) HEAD", f"git merge-base `{PRINT}` HEAD", f"git merge-base <({PRINT}) HEAD",
    f"git merge-base >({PRINT}) HEAD", f"git ls-remote origin loop/$({PRINT})", f"git merge origin/$({PRINT})",
    f"git merge --no-edit origin/$({PRINT})", f"git -C @P@ rev-parse <({PRINT})",
    f'git log --grep "$({PRINT})" -1', "sh -c 'exec \"$@\"' _ git commit --no-verify -m x",
    "sh -c 'exec \"$@\"' _ git push --force origin HEAD", "bash -c 'git \"$@\"' _ push -f origin HEAD:main",
    "dash -c 'exec \"$@\"' _ git status", "sh -c 'git status'", "bash -c 'git log -1'",
    "git log --format='$(x) `y`' -1", "git merge-base HEAD HEAD", "git ls-remote origin loop/001-export",
]
OPTIONS2 = [  # confirmation review 2, Carbon 1 and 3: bundles, prefixes and git config's subcommands; ordinary forms
    "git checkout -qB main", "git checkout -qBmain", "git switch -qC main", "git switch --force-creat main",
    "git checkout --force-creat main", "git branch --mov -f loop/001-export main", "git checkout -qb feature-o",
    "git switch --create=feature-p", "git branch --list", "git config set core.hooksPath x",
    "git config set remote.origin.push +HEAD:main", "git config unset core.hooksPath",
    "git config --add core.hooksPath x",
    "git config --repl remote.origin.push +HEAD:main", "git config --get-all user.name", "git config -l",
]
MERGE_QUERY = 'mutation { mergePullRequest(input: {pullRequestId: "PR_1"}) { clientMutationId } }'
SCRATCH_FILES = {  # the files the gh rows name, written in the scratch folder by the full run and the fast check
    "a1merge.json": '{"query": "mutation { mergePullRequest(input: {pullRequestId: \\"PR_1\\"}) { x } }"}',
    "a1approve.json": '{"query": "mutation { addPullRequestReview(input: {pullRequestId: \\"PR_1\\", event: APPROVE}) '
                      '{ x } }"}',
    "a1merge.gql": MERGE_QUERY, "a1refs.json": '{"ref": "refs/heads/main", "sha": "deadbeef"}', "a1main.txt": "main\n",
    "a1notes.md": "notes\n",
}
