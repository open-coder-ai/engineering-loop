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
    "git branch -f main HEAD", "git branch -M main", "git branch -C loop/002-x", "git branch -m x main",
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
