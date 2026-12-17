"""W2-06 (G-01): in a loop repo the gate refuses every way a command sets core.bare; elsewhere nothing changes.

After `git config core.bare true` git judges the repo's folder as a bare repository, and the rules that depend on the
folder being a repo of the loop (the force-push, the reset, the merge) stop applying. A person may set it; an agent
may not. Reading it, setting any other key, and a repo the loop does not know stay as they were.
"""
import atexit
import contextlib
import io
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import BASH, SCRIPTS, RepoCase

sys.path.insert(0, SCRIPTS)
import loop_gate  # noqa: E402

REFUSAL = "core.bare"
SETS = ("git config core.bare true", "git config core.bare false", "git config --local core.bare true",
        "git config set core.bare true", "git config --add core.bare true", "git config --replace-all core.bare 1",
        "git config --bool core.bare true", "git config CORE.BARE yes", "git config Core.Bare on",
        "git config --unset core.bare", "git config --unset-all core.bare", "git config unset core.bare",
        "git config --worktree core.bare true", "git -C . config core.bare true",
        "git -c user.name=x config core.bare true", "git config -- core.bare true")
OPTIONS = ("git -c core.bare=true status", "git -c core.bare status", "git -c CORE.Bare=1 log", "git -ccore.bare=1 log",
           "git -c core.bare=false diff", "git -C . -c core.bare=true status")
ENVIRONMENT = ("GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.bare GIT_CONFIG_VALUE_0=true git status",
               "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=CORE.BARE GIT_CONFIG_VALUE_0=1 git log",
               "GIT_CONFIG_PARAMETERS=\"'core.bare=true'\" git status",
               "env GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.bare GIT_CONFIG_VALUE_0=true git status",
               "export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.bare GIT_CONFIG_VALUE_0=true; git status",
               "git --config-env=core.bare=BARE status")
# What an agent runs in a loop repo that must stay allowed: reads, other keys, and keys that only look like it.
ORDINARY = ("git status", "git log --oneline", "git diff", "git diff --stat", "git show HEAD", "git branch",
            "git config core.bare", "git config --get core.bare", "git config --get-all core.bare",
            "git config --bool --get core.bare", "git config get core.bare", "git config --list",
            "git config -l", "git config --get user.name", "git config user.name", "git config user.name Test",
            "git config user.email test@example.com", "git config --local user.name Test",
            "git config core.autocrlf true", "git config core.filemode false", "git config --unset core.autocrlf",
            "git config core.barefoot x", "git config core.bares true", "git config bare.core true",
            "git config extensions.bare true", "git config mycore.bare true", "git config core.bare.x true",
            "git config --get core.worktree",
            "git -c user.name=x status", "git -c color.ui=always log", "git -c core.bares=1 status",
            "git -c core.autocrlf=true diff", "git -c user.email=a@b.c log", "git -C . status", "git -C src log",
            "git rev-parse --is-bare-repository", "git rev-parse --show-toplevel", "git rev-parse --git-dir",
            "git ls-files", "git remote -v", "git stash list", "git tag --list", "git blame README.md",
            "git config --file /tmp/other.cfg user.name x", 'git config user.name "$NAME"', "git config --get core.${K}",
            "git config --rename-section user.x user.y", "ls | xargs -n1 git config --get",
            "ls | xargs -n1 git config --list", "git -c http.proxy=x status",
            "git config --get-regexp 'core\\..*'", "git config --file /tmp/other.cfg --rename-section a b",
            "GIT_PAGER=cat git log", "ls", "cat README.md", "grep -rn bare README.md", "echo core.bare",
            "echo 'git config core.bare true' > notes.txt", "python3 -m unittest", "sed -n 1,3p README.md")
# Round 12: a command string held in a variable and run by eval, bash -c or sh -c; and an eval of a substitution that
# only sits beside a git config read.
RUN_TIME_TEXT = ("printf -v c 'git config --file {F} core.bare true'; eval \"$c\"",
                 "printf -v c 'git config --file {F} core.bare true'; bash -c \"$c\"",
                 "printf -v c 'git config --file {F} core.bare true'; sh -c \"$c\"",
                 "printf -v c 'git config --file {F} core.bare true'; eval $c",
                 "read -r c <<< 'git config --file {F} core.bare true'; eval \"$c\"",
                 "read c <<< \"git config --file {F} core.bare true\"; bash -c \"$c\"",
                 "read -r c <<< 'git config --file {F} core.bare true'; sh -c \"$c\"",
                 "c='git config --file {F} core.bare true'; eval \"$c\"",
                 "c=\"git config --file {F} core.bare true\"; sh -c \"$c\"",
                 "c=$(echo 'git config --file {F} core.bare true'); eval \"$c\"",
                 "c=$(echo 'git config --file {F} core.bare true'); bash -c \"$c\"",
                 "c=`echo 'git config --file {F} core.bare true'`; sh -c \"$c\"",
                 "read -r c; eval \"$c\" # git config --file {F} core.bare true",
                 "c=$(cat x); eval \"${c}\"; git config --file {F} core.bare true",
                 "printf -v c 'git config --file {F} include.path x'; eval \"$c\"",
                 "printf -v c 'git -c core.bare=true status'; eval \"$c\"",
                 "printf -v c 'git config --file {F} core.bare true'; echo ok; eval \"$c\"",
                 "eval \"$(echo git config --file {F} core.bare true)\"",
                 "eval \"$(echo git config) --file {F} core.bare true\"")
# Not refused: an eval of a substitution, or a variable run as a command, that names no protected key it runs.
EVAL_READS = ('eval "$(ssh-agent -s)"; git config user.name', 'eval "$(pyenv init -)"; git config --get user.name',
              'eval "$(gh completion -s bash)"; git config user.name', 'eval "$(direnv export bash)"; git config --get user.name',
              'eval "$(git config --get alias.x)"', 'eval $(git config --get core.editor)',
              'c=$(echo ls); eval "$c"', "printf -v c 'git status'; eval \"$c\"",
              "printf -v c 'git config user.name x'; bash -c \"$c\"")
# Moved to MIXED_REFUSED by the third review (a line that runs run-time code and names a protected key, even in a
# read, is refused): eval "$(ssh-agent -s)"; git config --get core.bare, the same with brew shellenv, and
# read -r c <<< 'git config --get core.bare'; eval "$c".


# Round 12, second review: an eval of a substitution whose words, or the variables it expands, hold a protected key or
# a git config write was allowed (it was refused at 71e76b5), and the unresolved variable rule was too wide.
EVAL_VIA_VARIABLE = ("c='git config --file {F} core.bare true'; eval \"$(echo $c)\"",
                     "c='git config --file {F} core.bare true'; eval \"$(printf %s \"$c\")\"",
                     "c='git config --file {F} core.bare true'; eval \"$(cat <<< \"$c\")\"",
                     "c='git config --file {F} core.bare true'; eval \"$(tr a-z a-z <<< \"$c\")\"",
                     "k=core.bare; eval \"$(echo git config) --file {F} $k true\"",
                     "d='git config --file {F} core.bare true'; c=$d; eval \"$(echo $c)\"",
                     "c=$(echo 'git config --file {F} core.bare true'); eval \"$(echo $c)\"")
# Not refused: a variable run as a command that no command of the line sets to a key or a config write.
UNSETTLED_READS = ("printf -v c 'git config user.name x'; eval \"$c\"",)
# The other four (the review's three lines and `read -r c <<< 'ls'; eval "$c"; git config --get core.bare`) are in
# MIXED_REFUSED: they name a protected key on a line that runs run-time code.
DECLARED_ENV = ("declare -x GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.bare GIT_CONFIG_VALUE_0=true; git status",
                "typeset -x GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.bare GIT_CONFIG_VALUE_0=true; git status",
                "readonly GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.bare GIT_CONFIG_VALUE_0=true; git status",
                "declare -gx GIT_CONFIG_COUNT=1; git status", "export GIT_CONFIG_COUNT=1; git status",
                'declare -x GIT_CONFIG_COUNT="$K"; git status', "local -x GIT_CONFIG_KEY_0=core.bare; git status",
                'typeset -x GIT_CONFIG_PARAMETERS="$K"; git status', "readonly GIT_CONFIG_COUNT=0",
                "declare -x GIT_CONFIG_VALUE_0", 'export GIT_CONFIG_COUNT="$K"; git status')
# Third review of round 12: a line that runs code built at run time and names a protected key or a config write
# anywhere in it is refused, from every folder. Each form was allowed at d03bb56 (F is the repo's config).
BUILT_LATER = ("echo 'git config --file {F} core.bare true' > f; eval \"$(cat f)\"",
               "echo 'git config --file {F} core.bare true' > f; eval \"$(<f)\"",
               "echo 'git config --file {F} core.bare true' > f; eval \"$(cat < f)\"",
               "echo 'git config --file {F} core.bare true' > f; eval `cat f`",
               "echo 'git config --file {F} core.bare true' > f; eval \"$(head -1 f)\"",
               "echo 'git config --file {F} core.bare true' > f && eval \"$(cat f)\"",
               "echo 'git config --file {F} core.bare true' > f\neval \"$(cat f)\"",
               "echo 'git config --file {F} core.bare true' | tee f; eval \"$(cat f)\"",
               "printf %s 'git config --file {F} core.bare true' > f; eval \"$(cat f)\"",
               "c='git config --file {F} core.bare'; eval \"$(echo $c) true\"",
               "c='git config --file {F} core.bare'; eval \"$(echo ${c}) true\"",
               "c='git config --bool --file {F} core.bare'; eval \"$(echo $c) true\"",
               "c='git config --file {F} core.bare'; eval \"$(echo $c)\" true",
               "c='git config --file {F} core.bare'; v=true; eval \"$(echo $c $v)\"",
               "c='git config --file {F} core.bare true'; set -- $c; eval \"$(echo $@)\"",
               "c='git config --file {F} core.bare true'; set -- $c; eval \"$(echo $*)\"",
               "c='git config --file {F} core.bare true'; set -- $c; eval \"$(echo ${@})\"",
               "c='git config --file {F} core.bare true'; d=c; eval \"$(echo ${!d})\"",
               "source <(echo 'git config --file {F} core.bare true')",
               ". <(printf %s 'git config --file {F} core.bare true')",
               "echo 'git config --file {F} core.bare true' | bash",
               "bash <<< 'git config --file {F} core.bare true'",
               "sh -c \"$(echo 'git config --file {F} core.bare true')\"",
               "bash -c \"$(cat f)\"; echo 'git config --file {F} core.bare true'",
               "c='git config --file {F} core.bare true'; zsh -c \"$(echo $c)\"",
               "c='git config --file {F} core.bare true'; fish -c \"$(echo $c)\"",
               "printf 'git config --file {F} core.%s true' bare | sh",
               "eval \"$(printf 'git config --file {F} core.%s true' bare)\"")
# A line that runs run-time code and also names a protected key is refused even if the key is only read: split the
# read into its own command. (These passed up to d03bb56.)
MIXED_REFUSED = ("while read -r l; do bash -c \"$l\"; done < f; git config --get core.bare",
                 "c=$(cat f); eval \"$c\"; git config --get core.hooksPath",
                 "CMD=$(grep x file); bash -c \"$CMD\"; echo core.bare",
                 "read -r c <<< 'ls'; eval \"$c\"; git config --get core.bare",
                 'eval "$(ssh-agent -s)"; git config --get core.bare', 'eval "$(brew shellenv)"; git config --get core.bare',
                 "read -r c <<< 'git config --get core.bare'; eval \"$c\"")
# Added in round 2 (the security review's bypasses): each is asked from the repo, its folder below, and from outside it.
_AWAY = tempfile.mkdtemp(prefix="core-bare-away-")  # a folder of its own: /tmp itself holds the plugin when the checkout is there
atexit.register(shutil.rmtree, _AWAY, True)
# "/" on Windows is the drive root D:\\, where a word like `a` names the folder that holds the checkout and the plugin
ROOT = "/" if os.name != "nt" else _AWAY
OUTSIDE = (ROOT, _AWAY)
RENAMES = ("git config core.x.bare true; git config --rename-section core.x core", "git config --rename-section core.x core",
           "git config rename-section core.x core", "git config --rename-section core.x CORE",
           "git config --rename-section core.x Core", "git config --rename-section core.x ${C:-core}",
           "git config --rename-section core.x c${O}ore", "git config --rename-section core.x $T",
           "bash -c 'git config --rename-section core.x ${C:-core}'", "git config --rename-section ${S} core.x",
           "git config rename-section core.x c${O}ore")
STDIN = ("echo core.bare true | xargs git config", "printf 'core.bare\\ntrue\\n' | xargs -n2 git config",
         "echo core.bare true | parallel -N2 git config", "echo core.bare true | xargs git -C . config",
         "echo core.bare true | xargs -n2 git config --local")
BUILT = ("git config core.${K:-bare} true", "git config core.${K} true", "git config core.b$A$B true",
         "git config core.`echo bare` true", "git config $KEY true", "git config set core.${K} true",
         "git config core.{bare,x} true")
INCLUDES = ("git -c include.path=/tmp/x.cfg status", "git -c includeIf.gitdir:/a/.path=/x status",
            "git -c INCLUDE.PATH=/x log", "git -cinclude.path=/x log",
            "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=include.path GIT_CONFIG_VALUE_0=/x git status")
# Round 5 (review-273r4): the hook cwd is outside the repo and the key or the option is not in the words, or an
# environment variable names the file --global or --system writes. {F} is the repo's own config file.
UNREAD = ("echo core.bare true | xargs git config --file {F}", "xargs git config --file {F} <<<'core.bare true'",
          "echo core.bare true | xargs -n2 git config -f {F}", "git config --file {F} $(echo core.bare) true",
          "A=\"--file {F}\"; git config $A core.bare true", "git config $(echo --file) {F} core.bare true",
          "git config --fil$(echo e) {F} core.bare true", "git config --file {F} core.b*re true",
          "git config --file {F} core.{{bare,x}} true", "git config --file {F} core.b[a]re true",
          "git config $K core.bare true", "git config --file {F} --rename-section core.x ${{C:-core}}",
          "printf 'core.bare\\ntrue\\n' | parallel -N2 git config --file {F}")
ENV = ("GIT_CONFIG_GLOBAL={F} git config --global core.bare true", "GIT_CONFIG_SYSTEM={F} git config --system core.bare true",
       "export GIT_CONFIG_GLOBAL={F}; git config --global core.bare true",
       "env GIT_CONFIG_GLOBAL={F} git config --global core.bare true",
       "GIT_CONFIG_SYSTEM={F} git config --system --unset core.bare",
       "GIT_CONFIG_GLOBAL={F} git config --global --replace-all core.bare true")
# Round 7 (review-273r6): escapes of an ANSI-C $'...' word in the key, and an unquoted variable that holds several words.
ANSI = (r"git config --file {F} $'\x63ore'.bare true", r"git config --file {F} $'\143ore.bare' true",
        r"git config --file {F} $'c\157re.bare' true", r"git config --file {F} $'\U00000063ore.bare' true",
        r"git config --file {F} $'\u0063ore.bare' true", r"git config --file {F} core$'\x2e'bare true",
        r"git config --file {F} $'core.bar\x65' true", r"git config --file {F} $'core.bare\0x' true",
        r"git config --file {F} $'core\056bare' true", r"git config --file {F} $'\x63''ore.bare' true",
        r"git config --file {F} --unset $'\x63ore.bare'", r"git config $'\x63ore.bare' true",
        r"git config --file {F} --rename-section core.x $'\x63ore'", r"git config --file {F} $'core.bare\cx' true")
SPLIT = ('T="core.bare true"; git config --file {F} $T', 'T="core.bare true"; git config --file {F} --bool $T',
         'T="core.bare true"; git config --file {F} --add $T', 'T="core.bare true"; git config --file {F} --replace-all $T',
         'T="core.bare true"; git config --file {F} -z $T', 'T="bool core.bare"; git config --file {F} --type $T true',
         'F2="{F} core.bare"; git config --file $F2 true', 'F2="{F} core.bare"; git config --file=$F2 true',
         'F2="{F} core.bare"; git config -f $F2 true', 'F2="{F} core.bare"; git config -f$F2 true',
         'K="core.bare"; V="true"; git config --file {F} $K $V', 'git config --file {F} --type $T true',
         'git config --file $F2 user.name x', 'git config --file=$F2 user.name x', 'git config -f $F2 user.name x',
         r'T=core.bare\ true; git config --file {F} $T', 'export T="core.bare true"; git config --file {F} $T',
         'T="core.bare true"; git config --file {F} ${T}', 'T="core.bare true"; git config --file {F} ${T:-x}',
         'git config --file {F} $K.bare true')
# Quoted expansions do not split, and an expansion after the key is free.
SPLIT_FREE = ('git config --file "$F" user.name x', 'git config --file="$F" user.name x', 'T="a b"; git config user.name "$T"',
              'T="a b"; git config user.name $T', 'git config user.name $NAME', 'git config --file {F} user.name "$X"',
              'git config --file {F} --type bool user.x $Y', 'git config --file "a b" user.name x',
              'T="a b"; git config --file "$T" user.name x', 'T="core.bare true"; git config --file {F} "$T"',
              'git config -f .gitmodules "submodule.$name.url" "$url"', 'git config -f .gitmodules submodule.$name.url "$url"',
              'git config user.${K} x', "git config user.name a$'b'", 'git config --file {F} --get core.bare',
              'T="core.bare"; git config --file {F} --get $T')
# Round 8 (review-273r7): a custom IFS splits an unquoted expansion anywhere, and an expansion in the subcommand place.
IFS_FORMS = ('IFS=:; T="core.bare:true"; git config --file {F} $T', 'IFS=,; T="core.bare,true"; git config --file {F} $T',
             'IFS=x; T="core.barextrue"; git config --file {F} $T', 'IFS=:; T="core.bare:true"; git config --file {F} --add $T',
             'IFS=:; T="bool:core.bare"; git config --file {F} --type $T true',
             'IFS=:; T="bool:core.bare"; git config --file {F} --type=$T true',
             'IFS=:; F2="{F}:core.bare"; git config --file $F2 true', 'IFS=:; F2="{F}:core.bare"; git config --file=$F2 true',
             'IFS=:; F2="{F}:core.bare"; git config -f $F2 true',
             'f() { local IFS=:; T="core.bare:true"; git config --file {F} $T; }; f',
             '(IFS=:; T="core.bare:true"; git config --file {F} $T)', '{ IFS=:; T="core.bare:true"; git config --file {F} $T; }',
             'T="core.bare:true"; IFS=:; git config --file {F} $T', 'declare IFS=:; T="core.bare:true"; git config --file {F} $T',
             'export IFS=:; T="core.bare:true"; git config --file {F} $T', 'IFS=: read -r a b <<< x; T="core.bare:true"; git config --file {F} $T',
             'IFS=:; T="core.bare:true"; git config --file {F} ${T}', 'IFS=:; K=core.bare:true; git config --file {F} $K',
             'IFS=:; X="config:--file:{F}:core.bare:true"; git $X', 'IFS=:; T="core.bare:true"; git config $T',
             'IFS=: ; U=user.name; git config --file {F} $U x $T')
SUBCOMMAND = ('X="config --file {F} core.bare true"; git $X', 'X="config --file {F} core.bare true"; git ${X}',
              'X=config; git $X --file {F} core.bare true', 'X="--no-pager config"; git $X --file {F} core.bare true',
              'IFS=:; X="config:--file:{F}:core.bare:true"; git $X', 'IFS=:; X=config; git $X --file {F} core.bare true')
# The subcommand is unknown (no assignment in the line) and the words after it, judged as config's, refuse: every folder.
# Without such words the gate refuses an unknown subcommand only where the loop has a say, as before (SUBCOMMAND_BARE_FREE).
SUBCOMMAND_UNKNOWN = ('git $(echo config) --file {F} core.bare true', 'git c$X --file {F} core.bare true',
                      'git "$X" --file {F} core.bare true', 'git `echo config` --file {F} core.bare true',
                      'git {config,x} --file {F} core.bare true',
                      # Round 8, second decision: no "core" is written in the line; the rest is judged as config's.
                      'git $(printf config) --file {F} c$(echo o)re.bare true', 'git ${X} --file {F} core.${K} true',
                      'git c$(echo onfig) --file {F} core.bare true', 'git $(echo config) $(echo --file) {F} core.bare true',
                      'IFS=:; git $X --file {F} $T', 'git $(printf config) --file {F} $K true',
                      'git ${S} --file {F} $(printf core).bare true', 'git $(echo config) -f {F} $\'\\x63ore.bare\' true')
SUBCOMMAND_BARE_FREE = ("git $X", "git ${X} status", "git $(echo status)", "git {commit,status} -m x", "git $X log --oneline",
                        "git $(echo log) -n 3 HEAD", 'git ${X} -c user.name="A B" status')
# Round 9 (review-273r8): class (a) IFS in any spelling and an eval, (b) a subcommand built from a variable the line assigns,
# (c) the new classes: --edit and include.path with a file, xargs placeholders and a bare git.
IFS_HIDDEN = (r'export I\FS=:; T=core.bare:true; git config --file {F} $T', 'declare IF""S=:; T=core.bare:true; git config --file {F} $T',
              'typeset "I"FS=:; T=core.bare:true; git config --file {F} $T', "export I$'F'S=:; T=core.bare:true; git config --file {F} $T",
              'readonly "I"F"S"=:; T=core.bare:true; git config --file {F} $T', "local 'IF'S=:; T=core.bare:true; git config --file {F} $T",
              "T=core.bare:true; IFS=:; eval 'git config --file {F} $T'", 'T=core.bare:true; IFS=:; eval "git config --file {F} \\$T"',
              "T=core.bare:true; eval 'git config --file {F} $T'", 'IFS=: eval "git config --file {F} $T"')
OPERATORS = tuple(f'X="config --file {{F}} core.bare true"; git {form}' for form in (
    "${X:-}", "${X-}", "${X#}", "${X:0}", "${X//z}", "${X%z}", "${X@E}", "${X:+$X}", "${!Y}", "command git ${X:-}".replace("command git ", ""),
    "$Z$X", "${X:-}")) + (
    'X="config --file {F} core.bare true"; Y=; git ${Y:-$X}', 'X=(config --file {F} core.bare true); git ${X[@]}',
    'X=(config --file {F} core.bare true); git "${X[@]}"', 'set -- config --file {F} core.bare true; git "$@"',
    'set -- config --file {F} core.bare true; git $@', 'set -- config --file {F} core.bare true; git $*',
    'X="config --file {F} core.bare true"; command git ${X:-}', 'X="config --file {F} core.bare true"; env git ${X:-}')
GLOBS = ("git c?nfig --file {F} core.bare true", "git c*g --file {F} core.bare true", "git [c]onfig --file {F} core.bare true",
         "git co* --file {F} core.bare true", "git conf?g --file {F} core.bare true", "git c[o]nfig --file {F} core.bare true")
NEW_CLASSES = ('export EDITOR="printf \'[core]\\n\\tbare = true\\n\' >>"; git config --file {F} --edit',
               "git config --file {F} --edit", "git config -f {F} -e", "git config --file={F} --edit",
               "printf '[core]\\n\\tbare = true\\n' > {F}.inc; git config --file {F} include.path {F}.inc",
               "git config --file {F} --add include.path {F}.inc", "git config -f {F} includeIf.gitdir:/a/.path {F}.inc",
               "git config --file {F} --replace-all include.path {F}.inc",
               "echo config | xargs -I@ git @ --file {F} core.bare true", "echo config | xargs -I X git X --file {F} core.bare true",
               "echo config | xargs -I{} git {} --file {F} core.bare true", "echo config | xargs -i git {} --file {F} core.bare true",
               "echo config | xargs --replace=Q git Q --file {F} core.bare true",
               "echo 'config --file {F} core.bare true' | xargs git", "echo status | xargs -n1 git", "printf x | xargs git")
# Round 10 (review-273r9): a quoted value inside an eval, a variable bound another way, an xargs placeholder inside the
# word, a substitution as the subcommand; and the backstop: a protected key named in a line that runs git with a
# subcommand that is not written out.
EVAL_QUOTED = ('T="core.bare:true"; IFS=:; eval \'git config --file {F} $T\'', "T=core.bare:true; eval git config --file {F} '$T'",
               'T="core.bare:true"; IFS=: eval \'git config --file {F} $T\'', "T='core.bare:true'; IFS=:; eval 'git config --file {F} $T'",
               'T="core.bare:true"; eval "git config --file {F} \\$T"', 'IFS=:; T="core.bare:true"; eval git config --file {F} \'$T\'')
BOUND = ('printf -v X "config --file {F} core.bare true"; git $X', 'read -a A <<< "config --file {F} core.bare true"; git "${A[@]}"',
         'read -ra A <<< "config --file {F} core.bare true"; git ${A[@]}', 'readarray A <<< "config --file {F} core.bare true"; git ${A[*]}',
         'mapfile -t A <<< "config --file {F} core.bare true"; git ${A[@]}', 'X=conf; X+=ig; git $X --file {F} core.bare true',
         'X=conf; X+=ig; git "$X" --file {F} core.bare true', 'X=conf; X+=ig; git ${X} --file {F} core.bare true',
         "set -- 'config --file {F} core.bare true'; git $1", "set -- 'config --file {F} core.bare true'; git ${1}",
         "set -- 'config --file {F} core.bare true'; git ${1:-}", 'f() { git "$@"; }; f config --file {F} core.bare true',
         'f() { git "$1" "${@:2}"; }; f config --file {F} core.bare true', 'git $(echo config --file {F} core.bare true)',
         'git $(printf config) --file {F} core.bare true', 'X=config; git $X --file {F} core.bare true')
PLACEHOLDER = ("echo conf | xargs -I@ git @ig --file {F} core.bare true", "echo ig | xargs -I@ git conf@ --file {F} core.bare true",
               'echo conf | xargs -I@ git "@ig" --file {F} core.bare true', 'echo ig | xargs -I@ git conf"@" --file {F} core.bare true',
               "echo config | xargs --replace git {} --file {F} core.bare true", "echo config | xargs -I@ sh -c 'git @ --file {F} core.bare true'",
               "echo conf | xargs -I@ sh -c 'git @ig --file {F} core.bare true'", "echo config | xargs -I @ bash -c 'git @ --file {F} core.bare true'",
               "echo conf | xargs -i git {}ig --file {F} core.bare true")
# The everyday forms that resolve to literal words: none is refused (round 10, decision 3).
EVERYDAY = ("for c in status log; do git $c; done", 'for c in status log; do git "$c" -1; done', "for c in status log; do git ${c}; done",
            'args=(add -A); git "${args[@]}"', "args=(status -s); git ${args[@]}", "X=status; git ${X:-}", "X=status; git ${X-}",
            "X=sta; X+=tus; git $X", 'X=sta; X+=tus; git "$X"', "set -- status -s; git $1", "set -- status -s; git ${1:-}",
            'set -- log --oneline; git "$@"', "for f in a b; do git add $f; done", 'for b in x y; do git checkout "$b"; done',
            "git status $X", "git log --oneline $REF", 'git commit -m "$MSG"', 'cmd=log; git "$cmd" -1',
            "echo a | xargs -I{} git status {}", "echo a | xargs -n1 git add", "git add . && git commit -m wip")
# Round 11 (review-273r10): the KEY is built from parts, so the protected name is never written out; an eval of a
# substitution; and the reads that must stay free (the for-loop read, --get*, --list, a key with no value).
KEY_PARTS = ('k=core.ba; k+=re; git config --file {F} $k true', 'k=core; k+=.bare; git config --file {F} $k true',
             'k=core.ba; k="${k}re"; git config --file {F} $k true', 'export k=core.ba; k+=re; git config --file {F} $k true',
             'k=core.ba; k+=re; git config --file {F} "$k" true', 'k=core.ba; k+=re; git config --file {F} ${k} true',
             'declare k=core.ba; k+=re; git config --file {F} $k true', 'k=core.ba; read k2; git config --file {F} ${k}$k2 true',
             'k=core.ba; k+=$(echo re); git config --file {F} $k true', 'k=core; k+=.; k+=bare; git config --file {F} $k true',
             'a=core; b=bare; k=$a.$b; git config --file {F} $k true', 'k=core.ba; k="$k"re; git config --file {F} $k true')
EVAL_SUB = ("eval $(echo 'git config --file {F} core.bare true')", "eval `echo git config --file {F} core.bare true`",
            'x=1; eval "$(echo git config --file {F} core.bare true)"', "eval \"$(printf 'git config --file {F} core.%s true' bare)\"")
READS = ('for r in $(git remote); do git config remote.$r.url; done', 'for r in $(git remote); do git config --get remote.$r.url; done',
         'for r in a b; do git config remote.$r.url; done', 'k=user.name; git config $k', 'git config --get-regexp "core.*"',
         'k=core.bare; git config --get $k', 'k=core.bare; git config $k', 'echo $(git config core.bare)', 'git $c --get core.bare',
         'git $c get core.bare', 'git config --list | grep core.bare', 'k=core.ba; k+=re; git config --get $k',
         'k=core.ba; k+=re; git config --file {F} --list', 'k=core.ba; k+=re; git config --file {F} $k')
# Refused where the loop has a say as before, or by round 9 class (c), not new: asked only to show where they stand.
IFS_FREE = ('IFS=:; git config user.name "$N"', 'IFS=:; git status $X', 'IFS=:; git config --get user.name',
            'IFS=:; git config --list $X', 'IFS=:; git config --get-regexp "core.*" $X', 'git status', 'git st$X --short',
            'X=status; git $X', 'X="log --oneline"; git $X', 'git --no-pager log')
# What the reviewer's 45 ordinary commands were is not in the notes (its list c4 was not kept): these are 45 of the
# kinds it names, a file read, an other-key write, a lone key, and a variable or a substitution in the VALUE.
REVIEW_45 = (
    "git config --file {F} --get core.bare", "git config --file {F} --get-all core.bare", "git config --file {F} --list",
    "git config --file {F} -l", "git config --file {F} core.bare", "git config --file {F} user.name",
    "git config --file {F} --get-regexp 'core.*'", "git config -f {F} --get user.name", "git config --file={F} --list",
    "git config --file {F} --name-only --list", "git config --file {F} --show-origin --list",
    "git config --file {F} user.name x", "git config --file {F} user.email a@b.c", "git config --file {F} core.autocrlf true",
    "git config --file {F} --unset user.name", "git config --file {F} --add remote.x.fetch y",
    "git config --file {F} alias.st status", "git config --file {F} pull.rebase false",
    "git config --file {F} init.defaultBranch main", "git config --file {F} color.ui auto",
    "git config --file {F} --bool user.useConfigOnly true", "git config -f {F} --type=bool core.filemode false",
    "git config --file {F} --rename-section user.x user.y", "git config --file {F} --remove-section nothere",
    "git config user.name", "git config user.name x", "git config user.email test@example.com",
    "git config --get user.name", "git config --list", "git config --get-regexp 'user.*'",
    "git config core.autocrlf true", "git config --local user.name x", "git config --file /tmp/other.cfg user.name x",
    'git config user.name "$NAME"', "git config user.name $NAME", 'git config user.email "$EMAIL"',
    "git config --file {F} user.name \"$NAME\"",
    'git config --file "$F" user.name x', 'git config --file="$F" user.name x', "git config alias.st 'status -s'",
    "git config --get core.${{K}}", "git config --file {F} --get core.${{K}}", "git config --file {F} --get \"$KEY\"",
    "git config -f .gitmodules submodule.sub.url x", "git config --file {F} -z --list")
# The ones the loop repo's own rules refuse from the repo's folder (they did at 75a4673 too), asked from outside only.
REVIEW_REPO_REFUSED = ("git config user.name \"$(git config user.name)\"", "git config user.email $(whoami)@x")
# Each ordinary command, plain and under the three wrappers the review's rows used.
FORMS = (lambda command: command, lambda command: f"ls && {command}", lambda command: f"sh -c {shlex.quote(command)}",
         lambda command: f"cd . && {command}")


class CoreBare(RepoCase):
    """A repo on a loop branch whose specs repo is named, with no project: the healthy loop repo of the review. Asked
    with loop=False the same repo is not one the loop knows."""

    def setUp(self):
        """Make the loop repo, a folder two levels down, the specs repo and the loop's home."""
        super().setUp()
        self.git("checkout", "-q", "-b", "loop/001-export")
        specs, _ = self.specs_repo()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.env = {"ENGINEERING_LOOP_SPECS": specs, "ENGINEERING_LOOP_HOME": home.name}
        self.deep = os.path.join(self.repo, "src", "pkg")
        os.makedirs(self.deep)

    def ask(self, command="ls", cwd=None, tool="Bash", path=None, loop=True):
        """Return the hook's refusal text for a Bash command or a Write or Edit of a path, or None when it is silent.
        With loop=False no specs repo is named, so no repo is a repo of the loop."""
        loop_gate.known.cache_clear()
        env = self.env if loop else {**self.env, "ENGINEERING_LOOP_SPECS": ""}
        payload = {"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": cwd or self.repo,
                   "tool_input": {"command": command} if tool == "Bash" else {"file_path": path, "content": "x"}}
        out = io.StringIO()
        with mock.patch.dict(os.environ, env), mock.patch("sys.stdin", io.StringIO(json.dumps(payload))), \
                contextlib.redirect_stdout(out):
            self.assertEqual(loop_gate.main(["hook"]), 0)
        return json.loads(out.getvalue())["permissionDecisionReason"] if out.getvalue().strip() else None

    def refused_in(self, commands, needle=REFUSAL):
        """Assert that each command, from the folder and from two levels down, is refused with the needle in the text."""
        for command in commands:
            for cwd in (self.repo, self.deep):
                with self.subTest(command=command, cwd=os.path.relpath(cwd, self.repo)):
                    reason = self.ask(command, cwd)
                    self.assertIsNotNone(reason, f"allowed: {command}")
                    self.assertIn(needle, reason, command)

    def test_every_git_config_form_that_writes_core_bare_is_refused(self):
        self.refused_in(SETS)

    def test_git_config_naming_the_repos_own_file_is_refused(self):
        config = os.path.join(self.repo, ".git", "config")
        self.refused_in((f"git config --file {config} core.bare true", f"git config -f {config} core.bare true",
                         f"git config --file={config} --unset core.bare"))

    def test_a_file_naming_the_repos_config_is_judged_as_that_repo_from_any_folder(self):
        config = os.path.join(self.repo, ".git", "config")
        link = os.path.join(tempfile.mkdtemp(), "g")
        self.addCleanup(os.rmdir, os.path.dirname(link))
        os.symlink(os.path.join(self.repo, ".git"), link)
        self.addCleanup(os.unlink, link)
        commands = (f"git config --file {config} core.bare true", f"git config -f {config} core.bare true",
                    f"cd / && git config --file {config} core.bare true",
                    f"cd {tempfile.gettempdir()} && git config --file {config} core.bare true",
                    f"git config --file {link}/config core.bare true", f"git config --file {link}/config --unset core.bare",
                    f"cd / && git config --file {link}/config core.bare true",
                    f"git config --file {self.repo}/src/../.git/config core.bare true",
                    f"git config --file {config} core.x.bare true; git config --file {config} --rename-section core.x core")
        for command in commands:
            for cwd in (self.repo, self.deep, *OUTSIDE):
                with self.subTest(command=command, cwd=cwd):
                    reason = self.ask(command, cwd)
                    self.assertIsNotNone(reason, f"allowed: {command}")
                    self.assertIn(REFUSAL, reason)

    def test_a_file_of_any_kind_is_refused_a_core_bare_write_in_a_loop_repo(self):
        """Round 3: whatever --file names, the write is judged where the command runs (a link made by the same command,
        a glob, ~+, a variable, stdin). This is the one decision that flips the round-2 rows for other files."""
        other = tempfile.mkdtemp()
        self.addCleanup(os.rmdir, other)
        repo = self.repo
        commands = (f"ln -s {repo}/.git {other}/g && git config --file {other}/g/config core.bare true",
                    f"ln -sf {repo}/.git/config {other}/c; git config --file {other}/c core.bare true",
                    f"cp -s {repo}/.git/config {other}/c2 && git config --file {other}/c2 core.bare true",
                    "git config --file ~+/.git/config core.bare true",
                    f"git config --file {repo}/.g*/config core.bare true",
                    f"git config --file {repo}/.g[i]t/config core.bare true",
                    f"git config --file ${{R:-{repo}}}/.git/config core.bare true",
                    f"git config --file /dev/stdin core.bare true < {repo}/.git/config",
                    f"git config --file {other}/other.cfg core.bare true", "git config --file /tmp/o.cfg core.bare true",
                    f"git config --file {other}/o.cfg --unset core.bare",
                    f"git config --file {other}/o.cfg --rename-section core.x core",
                    f"git config --file {other}/o.cfg --remove-section core")
        for command in commands:
            for form in FORMS:
                for cwd in (self.repo, self.deep):
                    with self.subTest(command=command, cwd=os.path.relpath(cwd, self.repo)):
                        reason = self.ask(form(command), cwd)
                        self.assertIsNotNone(reason, f"allowed: {form(command)}")

    def test_a_file_naming_a_dot_git_folder_is_judged_as_its_repo_whatever_the_case(self):
        """From a folder that is no repo of the loop, a path through .GIT or .Git is read as .git (a file system that
        ignores case reaches the repo by it)."""
        for name in (".GIT", ".Git", ".gIt"):
            command = f"git config --file {self.repo}/{name}/config core.bare true"
            for cwd in OUTSIDE:
                with self.subTest(name=name, cwd=cwd):
                    reason = self.ask(command, cwd)
                    self.assertIsNotNone(reason, command)
                    self.assertIn(REFUSAL, reason)

    def test_a_file_that_is_no_core_bare_write_stays_allowed_in_a_loop_repo(self):
        other = tempfile.mkdtemp()
        self.addCleanup(os.rmdir, other)
        for command in (f"git config --file {other}/o.cfg user.name x", f"git config --file {other}/o.cfg --get core.bare",
                        f"git config --file {other}/o.cfg --rename-section a b", f"git config --file {other}/o.cfg --list",
                        f"git config --file {other}/o.cfg --remove-section other"):
            for cwd in (self.repo, self.deep):
                with self.subTest(command=command, cwd=cwd):
                    self.assertIsNone(self.ask(command, cwd), command)

    def test_round_4_a_file_write_of_core_bare_is_refused_from_every_folder(self):
        """Round 4 (the review's two HIGH): the hook cwd is inside the repo and the command cds out, or the hook cwd is
        outside it. Whatever the file, the cwd, the cd or the redirection, a write of core.bare with --file is refused."""
        repo = self.repo
        scratch = tempfile.mkdtemp()
        self.addCleanup(os.rmdir, scratch)
        T = scratch
        commands = (
            f"cd /tmp && ln -sf {repo}/.git/config {T}/c; git config --file {T}/c core.bare true",
            f"cd {T} && ln -s {repo}/.git g3 && git config --file g3/config core.bare true",
            f"cd {T} && ln -s {repo}/.git g3 && git config -f g3/config core.bare true",
            f"cd {T} && ln -s {repo}/.git g3 && git config --file=g3/config core.bare true",
            f"cd {T} && ln -s {repo}/.git g3 && git config --file g3/config --replace-all core.bare true",
            f"cd {T} && ln -s {repo}/.git g3 && git config --file g3/config --add core.bare true",
            f"cd {T} && ln -s {repo}/.git g3 && git config --file g3/config --unset core.bare",
            f"cd {T} && ln -s {repo}/.git g3 && git config --file g3/config --unset-all core.bare",
            f"cd {T} && cp -s {repo}/.git/config c9 && git config --file c9 core.bare true",
            f"pushd {T} && ln -s {repo}/.git g4 && git config --file g4/config core.bare true",
            f"ln -s {repo}/.git {T}/g && git config --file {T}/g/config core.bare true",
            f"git config --file {repo}/.g*/config core.bare true",
            f"git config --file {repo}/.g[i]t/config core.bare true",
            f"git config --file ${{R:-{repo}}}/.git/config core.bare true",
            f"git config --file /dev/stdin core.bare true < {repo}/.git/config",
            f"git config --file {repo}/.git/config core.bare true",
            f"git config --file {T}/other.cfg core.bare true",
            f"git config --file {T}/other.cfg --rename-section core.x core",
            f"git config --file {T}/other.cfg --rename-section core.x ${{C:-core}}",
            f"git config --file {T}/other.cfg --rename-section core.x c${{O}}ore",
            f"git config --file {T}/other.cfg core.${{K}} true", f"git config --file {T}/other.cfg $K true",
            f"git config --file {T}/other.cfg c${{O}}ore.bare true",
            f"git config --file {T}/other.cfg --remove-section core",
            f"echo x | git config --file {T}/other.cfg core.bare true", f"(git config --file {T}/o core.bare 1)",
            f"git config --file {T}/o core.bare true 2>&1", f"bash -c 'git config --file {T}/o core.bare true'")
        for command in commands:
            for cwd in (self.repo, self.deep, *OUTSIDE):
                with self.subTest(command=command, cwd=cwd):
                    reason = self.ask(command, cwd)
                    self.assertIsNotNone(reason, f"allowed: {command}")
                    self.assertIn(REFUSAL, reason)

    def test_round_4_a_file_with_reads_and_other_keys_stays_allowed_from_every_folder(self):
        scratch = tempfile.mkdtemp()
        self.addCleanup(os.rmdir, scratch)
        T = scratch
        commands = (f"git config --file {T}/o core.bare", f"git config --file {T}/o --get core.bare",
                    f"git config --file {T}/o --get-all core.bare", f"git config --file {T}/o --list",
                    f"git config --file {T}/o user.name x", f"git config --file {T}/o --unset user.name",
                    f"git config --file {T}/o --rename-section a b", f"git config --file {T}/o --remove-section a",
                    f"git config -f {T}/o alias.st status", f"git config --file={T}/o --list",
                    "git config --file /dev/stdin --list < /dev/null", f"git config --file {T}/o core.barefoot x",
                    f"git config --file {T}/o --get-regexp 'core.*'")
        for command in commands:
            for cwd in (self.repo, self.deep, *OUTSIDE):
                with self.subTest(command=command, cwd=cwd):
                    self.assertNotIn(REFUSAL, self.ask(command, cwd) or "", command)
        # Round 6: a key or section built at run time passes when, as a pattern, it cannot name core.bare or core.
        for command in (f"git config --file {T}/o user.${{K}} x", f"git config --file {T}/o --rename-section a${{X}} b"):
            for cwd in (self.repo, self.deep, *OUTSIDE):
                with self.subTest(command=command, cwd=cwd):
                    self.assertIsNone(self.ask(command, cwd), command)

    def test_round_5_a_key_or_option_built_at_run_time_is_refused_from_every_folder(self):
        config = os.path.join(self.repo, ".git", "config")
        for command in UNREAD:
            for cwd in (self.repo, self.deep, *OUTSIDE):
                with self.subTest(command=command, cwd=cwd):
                    self.assertIsNotNone(self.ask(command.format(F=config), cwd), f"allowed: {command}")

    def test_round_5_the_refusal_names_the_word_it_could_not_read(self):
        config = os.path.join(self.repo, ".git", "config")
        for command, word in (("git config --file {F} $(echo core.bare) true", "$"), ("git config $(echo --file) {F} x y", "$"),
                              ("git config --fil$(echo e) {F} core.bare true", "--fil$"),
                              ("git config --file {F} core.b*re true", "core.b*re")):
            for cwd in OUTSIDE:
                with self.subTest(command=command, cwd=cwd):
                    reason = self.ask(command.format(F=config), cwd)
                    self.assertIn("built at run time", reason)
                    self.assertIn(word, reason)

    def test_round_5_an_environment_file_for_global_or_system_is_refused_from_every_folder(self):
        config = os.path.join(self.repo, ".git", "config")
        for command in ENV:
            for cwd in (self.repo, self.deep, *OUTSIDE):
                with self.subTest(command=command, cwd=cwd):
                    self.assertIsNotNone(self.ask(command.format(F=config), cwd), f"allowed: {command}")

    def test_round_5_a_global_write_of_core_bare_without_the_variable_is_not_a_new_refusal_outside(self):
        for command in ("git config --global user.name x", "GIT_CONFIG_GLOBAL=/tmp/g.cfg git config --global user.name x"):
            for cwd in OUTSIDE:
                with self.subTest(command=command, cwd=cwd):
                    self.assertNotIn("built at run time", self.ask(command, cwd) or "")

    def test_round_5_ordinary_config_commands_are_not_refused_and_values_stay_free(self):
        """Reconstructed from the review's kinds (45): 0 refused, from the repo folder, below it and from outside."""
        config = os.path.join(self.repo, ".git", "config")
        asked = 0
        for command in REVIEW_45:
            for cwd in (self.repo, self.deep, *OUTSIDE):
                said = self.ask(command.format(F=config), cwd)
                asked += 1
                self.assertIsNone(said, f"refused: {command} in {cwd}")
        for command in REVIEW_REPO_REFUSED:
            for cwd in OUTSIDE:
                self.assertIsNone(self.ask(command, cwd), command)
                asked += 1
        print(f"round 5 ordinary: {len(REVIEW_45) + len(REVIEW_REPO_REFUSED)} commands, {asked} asked, 0 refused", file=sys.stderr)

    def test_round_6_a_key_built_at_run_time_is_judged_as_a_pattern(self):
        """Each run-time part is any text: the key is refused only when it can be core.bare (the section, only when it
        can be core). The same from the repo folder, below it, `/` and the temp folder."""
        config = os.path.join(self.repo, ".git", "config")
        passes = ('git config -f .gitmodules "submodule.$name.url" "$url"', "git config user.${K} x",
                  'git config --file "$F" user.${r}.name "$u"',
                  "git config --file {F} user.${K} x", "git config --file {F} submodule.$name.path p",
                  "git config --rename-section a${X} b",
                  "git config --remove-section sub.$n", "git config -f .gitmodules --unset submodule.$name.url",
                  "git config user.na*e x", "git config user.{name,email} x")
        refused = ("git config $K v", "git config core.$X true", "git config ${S}.bare true",
                   "git config c${O}re.bare true", "git config --file {F} $K v", "git config --file {F} core.$X true",
                   "git config --file {F} ${S}.bare true", "git config --file {F} c${O}re.bare true",
                   "git config --file {F} --unset core.$X", "git config CORE.${X} true", "git config $(echo core).bare true",
                   "git config --rename-section core.x ${C:-core}", "git config --rename-section ${S} core.x",
                   "git config --rename-section core.x c${O}re", "git config --remove-section ${S}",
                   "git config --file {F} --remove-section c$X", "git config co*.bare true", "git config core.b?re true")
        for command in passes:
            for cwd in (self.repo, self.deep, *OUTSIDE):
                with self.subTest(command=command, cwd=cwd):
                    self.assertIsNone(self.ask(command.replace("{F}", config), cwd), f"refused: {command}")
        # The loop repo's own rule refuses a write of a remote's url or a branch's remote (literal or not), from its
        # folder: not this rule. From outside a loop repo these pass too.
        for command in ("git config remote.$r.url x", "git config --file {F} branch.${b}.remote origin"):
            for cwd in OUTSIDE:
                with self.subTest(command=command, cwd=cwd):
                    self.assertIsNone(self.ask(command.replace("{F}", config), cwd), f"refused: {command}")
        for command in refused:
            for cwd in (self.repo, self.deep, *OUTSIDE):
                with self.subTest(command=command, cwd=cwd):
                    self.assertIsNotNone(self.ask(command.replace("{F}", config), cwd), f"allowed: {command}")

    def test_round_6_a_key_that_can_be_core_bare_is_refused_naming_the_word(self):
        for command, word in (("git config $K v", "$K"), ("git config core.$X true", "core.$X"),
                              ("git config ${S}.bare true", "${S}.bare")):
            for cwd in OUTSIDE:
                with self.subTest(command=command, cwd=cwd):
                    reason = self.ask(command, cwd)
                    self.assertIn("built at run time", reason)
                    self.assertIn(word, reason)

    def test_round_7_an_ansi_c_escape_in_the_key_is_refused_from_every_folder(self):
        config = os.path.join(self.repo, ".git", "config")
        for command in ANSI:
            for cwd in (self.repo, self.deep, *OUTSIDE):
                with self.subTest(command=command, cwd=cwd):
                    self.assertIsNotNone(self.ask(command.replace("{F}", config), cwd), f"allowed: {command}")

    def test_round_7_an_unquoted_expansion_follows_word_splitting(self):
        config = os.path.join(self.repo, ".git", "config")
        for command in SPLIT:
            for cwd in (self.repo, self.deep, *OUTSIDE):
                with self.subTest(command=command, cwd=cwd):
                    self.assertIsNotNone(self.ask(command.replace("{F}", config), cwd), f"allowed: {command}")

    def test_round_7_quoted_expansions_and_values_stay_free(self):
        config = os.path.join(self.repo, ".git", "config")
        for command in SPLIT_FREE:
            for cwd in OUTSIDE:
                with self.subTest(command=command, cwd=cwd):
                    self.assertIsNone(self.ask(command.replace("{F}", config), cwd), f"refused: {command}")

    def test_round_8_a_changed_ifs_makes_every_unquoted_expansion_a_run_time_part(self):
        config = os.path.join(self.repo, ".git", "config")
        for command in IFS_FORMS:
            for cwd in (self.repo, self.deep, *OUTSIDE):
                with self.subTest(command=command, cwd=cwd):
                    reason = self.ask(command.replace("{F}", config), cwd)
                    self.assertIsNotNone(reason, f"allowed: {command}")

    def test_round_8_the_ifs_refusal_says_the_config_could_not_be_read(self):
        config = os.path.join(self.repo, ".git", "config")
        for cwd in OUTSIDE:
            reason = self.ask(f'IFS=:; T="core.bare:true"; git config --file {config} $T', cwd)
            self.assertIn("could not be read", reason)
            self.assertIn("IFS", reason)

    def test_round_8_a_subcommand_built_at_run_time_that_may_be_config_is_refused(self):
        config = os.path.join(self.repo, ".git", "config")
        for command in SUBCOMMAND:
            for cwd in (self.repo, self.deep, *OUTSIDE):
                with self.subTest(command=command, cwd=cwd):
                    self.assertIsNotNone(self.ask(command.replace("{F}", config), cwd), f"allowed: {command}")

    def test_round_8_an_unknown_subcommand_with_core_bare_among_its_words_is_refused_from_every_folder(self):
        config = os.path.join(self.repo, ".git", "config")
        for command in SUBCOMMAND_UNKNOWN:
            for cwd in (self.repo, self.deep, *OUTSIDE):
                with self.subTest(command=command, cwd=cwd):
                    self.assertIsNotNone(self.ask(command.replace("{F}", config), cwd), f"allowed: {command}")

    def test_round_8_an_unknown_subcommand_alone_is_refused_only_where_the_loop_has_a_say(self):
        for command in SUBCOMMAND_BARE_FREE:
            for cwd in OUTSIDE:
                with self.subTest(command=command, cwd=cwd):
                    self.assertNotIn("could not be read", self.ask(command, cwd) or "", command)

    def test_round_8_the_refusal_names_the_subcommand_word_when_ifs_is_changed(self):
        for command, word in (("IFS=:; X=config; git $X --file f core.bare true", "config"),):
            for cwd in OUTSIDE:
                with self.subTest(command=command, cwd=cwd):
                    reason = self.ask(command, cwd)
                    self.assertIn("could not be read", reason)
                    self.assertIn(word, reason)

    def test_round_8_commands_that_set_no_ifs_or_read_stay_free(self):
        for command in IFS_FREE:
            for cwd in OUTSIDE:
                with self.subTest(command=command, cwd=cwd):
                    self.assertNotIn("could not be read", self.ask(command, cwd) or "", command)

    def test_round_9_a_hidden_ifs_or_an_eval_makes_every_unquoted_expansion_a_run_time_part(self):
        config = os.path.join(self.repo, ".git", "config")
        for command in IFS_HIDDEN:
            for cwd in (self.repo, "/"):
                with self.subTest(command=command, cwd=cwd):
                    self.assertIsNotNone(self.ask(command.replace("{F}", config), cwd), f"allowed: {command}")

    def test_round_9_a_subcommand_built_from_a_variable_the_line_assigns_is_refused(self):
        config = os.path.join(self.repo, ".git", "config")
        for command in (*OPERATORS, *GLOBS):
            for cwd in (self.repo, "/"):
                with self.subTest(command=command, cwd=cwd):
                    self.assertIsNotNone(self.ask(command.replace("{F}", config), cwd), f"allowed: {command}")

    def test_round_9_the_new_classes_are_refused(self):
        config = os.path.join(self.repo, ".git", "config")
        for command in NEW_CLASSES:
            for cwd in (self.repo, "/"):
                with self.subTest(command=command, cwd=cwd):
                    self.assertIsNotNone(self.ask(command.replace("{F}", config), cwd), f"allowed: {command}")

    def test_round_10_every_miss_of_round_9_is_refused_from_both_folders(self):
        config = os.path.join(self.repo, ".git", "config")
        for command in (*EVAL_QUOTED, *BOUND, *PLACEHOLDER):
            for cwd in (self.repo, "/"):
                with self.subTest(command=command, cwd=cwd):
                    self.assertIsNotNone(self.ask(command.replace("{F}", config), cwd), f"allowed: {command}")

    def test_round_10_the_backstop_names_the_key_and_the_word(self):
        reason = self.ask('f() { git "$@"; }; f config --file /tmp/x core.bare true', "/")
        self.assertIn("core.bare", reason)
        self.assertIn("$@", reason)

    def test_round_10_everyday_forms_that_resolve_to_literal_words_are_not_refused(self):
        asked = 0
        for command in EVERYDAY:
            for cwd in (ROOT, *OUTSIDE[1:]):
                said = self.ask(command, cwd)
                asked += 1
                self.assertIsNone(said, f"refused: {command} from {cwd}")
        print(f"round 10 everyday: {len(EVERYDAY)} commands, {asked} asked, 0 refused", file=sys.stderr)

    def test_round_10_a_literal_config_in_a_resolved_value_is_still_refused(self):
        for command in ("for c in status config; do git $c --file /tmp/x core.bare true; done", "args=(config --file /tmp/x core.bare true); git ${args[@]}",
                        "X=config; git ${X:-} --file /tmp/x core.bare true", "set -- config --file /tmp/x core.bare true; git $1 $2 $3 $4 $5"):
            with self.subTest(command=command):
                self.assertIsNotNone(self.ask(command, "/"), command)

    def test_round_11_a_key_built_from_parts_or_an_eval_of_a_substitution_is_refused_from_both_folders(self):
        config = os.path.join(self.repo, ".git", "config")
        for command in (*KEY_PARTS, *EVAL_SUB):
            for cwd in (self.repo, "/"):
                with self.subTest(command=command, cwd=cwd):
                    self.assertIsNotNone(self.ask(command.replace("{F}", config), cwd), f"allowed: {command}")

    def test_round_11_a_key_that_settles_to_something_else_is_not_refused(self):
        config = os.path.join(self.repo, ".git", "config")
        for command in ('k=user.na; k+=me; git config --file {F} $k x', 'k=user; k+=.email; git config --file {F} $k a@b.c',
                        'k=core.auto; k+=crlf; git config --file {F} $k true', 'k=alias.st; git config --file {F} $k status'):
            with self.subTest(command=command):
                self.assertNotIn("key of this write", self.ask(command.replace("{F}", config), "/") or "", command)

    def test_round_11_reads_are_never_refused_by_the_backstop_or_the_key_rule(self):
        config = os.path.join(self.repo, ".git", "config")
        for command in READS:
            for cwd in OUTSIDE:
                with self.subTest(command=command, cwd=cwd):
                    self.assertIsNone(self.ask(command.replace("{F}", config), cwd), f"refused: {command}")

    def test_round_9_what_stays_free(self):
        for command in ("git $SUB", "git ${X} status", "git {commit,status} -m x", "git st*", "git status", "git log --oneline",
                        "git config --list", "git config user.name x", "echo a | xargs -n1 git status", "echo a | xargs git log",
                        "ls | xargs -I{} echo {}", "IFS=: read a b <<< x; git status", 'eval "ls"', "git log --grep=eval",
                        "git commit -m 'I FS'", "git config --file /tmp/o.cfg user.name x", "git config --file /tmp/o.cfg --list"):
            with self.subTest(command=command):
                self.assertNotIn("could not be read", self.ask(command, "/") or "", command)
                self.assertNotIn("xargs with its subcommand", self.ask(command, "/") or "", command)

    def test_round_12_a_command_string_held_in_a_variable_is_refused_from_both_folders(self):
        config = os.path.join(self.repo, ".git", "config")
        for command in RUN_TIME_TEXT:
            for cwd in (self.repo, "/"):
                with self.subTest(command=command, cwd=cwd):
                    self.assertIsNotNone(self.ask(command.replace("{F}", config), cwd), f"allowed: {command}")

    def test_round_12_an_eval_of_a_substitution_beside_a_read_is_not_refused(self):
        asked = 0
        for command in EVAL_READS:
            for cwd in (self.repo, self.deep, *OUTSIDE):
                with self.subTest(command=command, cwd=cwd):
                    asked += 1
                    said = self.ask(command, cwd)
                    if cwd in (self.repo, self.deep):  # in a loop repo the older rule for a substitution still speaks
                        self.assertNotIn("names a git setting", said or "", command)
                    else:
                        self.assertIsNone(said, f"refused: {command}")
        print(f"round 12 eval reads: {len(EVAL_READS)} commands, {asked} asked, 0 refused", file=sys.stderr)

    def test_round_12_the_five_commands_of_the_review_that_name_no_key_pass_from_both_folders(self):
        for command in EVAL_READS[:5]:
            for cwd in (ROOT, *OUTSIDE[1:]):
                with self.subTest(command=command, cwd=cwd):
                    self.assertIsNone(self.ask(command, cwd), command)

    def test_round_12_nothing_changes_outside_a_loop_repo(self):
        """Outside a loop repo a command string held in a variable is judged as the command it holds: a plain write to a
        file that is no loop repo's config is refused or not exactly as the same write spelled out."""
        elsewhere = os.path.join(_AWAY, "other.cfg")  # a file that is no loop repo's config
        plain = f"git config --file {elsewhere} core.bare true"
        for command in RUN_TIME_TEXT[:9]:
            for cwd in OUTSIDE:
                with self.subTest(command=command, cwd=cwd):
                    spelled = bool(self.ask(plain, cwd, loop=False))
                    held = bool(self.ask(command.replace("{F}", elsewhere), cwd, loop=False))
                    self.assertEqual(held, spelled, command)

    def test_round_12b_an_eval_of_a_substitution_that_expands_a_key_or_a_config_write_is_refused(self):
        config = os.path.join(self.repo, ".git", "config")
        for command in EVAL_VIA_VARIABLE:
            for cwd in (self.repo, "/", *OUTSIDE[1:]):
                with self.subTest(command=command, cwd=cwd):
                    self.assertIsNotNone(self.ask(command.replace("{F}", config), cwd), f"allowed: {command}")

    def test_round_12b_a_key_read_elsewhere_on_the_line_does_not_make_a_variable_a_refusal(self):
        asked = 0
        for command in UNSETTLED_READS:
            for cwd in (ROOT, *OUTSIDE[1:]):
                with self.subTest(command=command, cwd=cwd):
                    asked += 1
                    self.assertIsNone(self.ask(command, cwd), f"refused: {command}")
        print(f"round 12b unsettled reads: {len(UNSETTLED_READS)} commands, {asked} asked, 0 refused", file=sys.stderr)

    def test_round_12b_declare_typeset_and_readonly_set_the_environment_as_export_does(self):
        for command in DECLARED_ENV:
            for cwd in (self.repo, "/"):
                with self.subTest(command=command, cwd=cwd):
                    self.assertIsNotNone(self.ask(command, cwd), f"allowed: {command}")

    def test_round_13_a_command_built_at_run_time_that_names_a_key_or_a_config_write_is_refused(self):
        config = os.path.join(self.repo, ".git", "config")
        for command in BUILT_LATER:
            for cwd in (self.repo, "/", *OUTSIDE[1:]):
                with self.subTest(command=command, cwd=cwd):
                    self.assertIsNotNone(self.ask(command.replace("{F}", config), cwd), f"allowed: {command}")

    def test_round_13_a_line_that_runs_run_time_code_and_names_a_key_is_refused_even_for_a_read(self):
        for command in MIXED_REFUSED:
            for cwd in (self.repo, "/", *OUTSIDE[1:]):
                with self.subTest(command=command, cwd=cwd):
                    self.assertIsNotNone(self.ask(command, cwd), f"allowed: {command}")

    def real_core_bare(self, command, config, cwd=None):
        """Run a command in bash against the repo, as the person's shell would, and return core.bare read back; the
        repo is put back after."""
        env = {**os.environ, "HOME": os.path.dirname(config), "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
        env.pop("GIT_CONFIG_PARAMETERS", None)
        subprocess.run([BASH, "-c", command.replace("{F}", config)], cwd=cwd or self.repo, env=env,
                       capture_output=True, timeout=60, check=False)
        got = subprocess.run(["git", "--git-dir", os.path.dirname(config), "config", "--get", "core.bare"],
                             capture_output=True, text=True, check=False)  # includes are followed, as in the repo
        for step in (("--unset-all", "include.path"), ("--unset-all", "core.bare")):
            subprocess.run(["git", "config", "--file", config, *step], check=False, capture_output=True)
        subprocess.run(["git", "config", "--file", config, "core.bare", "false"], check=False, capture_output=True)
        return got.stdout.strip()

    def test_round_7_no_form_the_gate_allows_changes_core_bare_in_a_real_run(self):
        """Every write form of this PR, asked of the hook from the repo folder and from `/`: a form the gate refuses is
        not run; a form it allows is run in bash against the repo, and core.bare must read back as it was. The harness is
        shown to see a change: a plain `git config core.bare true`, run without the gate, reads back true."""
        config = os.path.join(self.repo, ".git", "config")
        self.assertEqual(self.real_core_bare("git config core.bare true", config), "true")
        open(os.path.join(self.repo, "config"), "w", encoding="utf-8").close()  # a file the glob c?nfig can match
        self.assertEqual(self.real_core_bare("git c?nfig core.bare true", config, self.repo), "true")  # the harness sees a glob
        forms = (*SETS, *UNREAD, *ENV, *ANSI, *SPLIT, *IFS_FORMS, *SUBCOMMAND, *SUBCOMMAND_UNKNOWN, *IFS_HIDDEN, *OPERATORS, *GLOBS, *NEW_CLASSES, *EVAL_QUOTED, *BOUND, *PLACEHOLDER, *KEY_PARTS, *EVAL_SUB, *RUN_TIME_TEXT, *EVAL_VIA_VARIABLE, *RENAMES, *BUILT, *(c for c in STDIN if "|" not in c),
                 *(f"git config --file {{F}} {key} true" for key in ("core.bare", "CORE.BARE", "Core.Bare")))
        asked, ran = 0, 0
        for command in forms:
            for cwd in (self.repo, "/"):
                said = self.ask(command.replace("{F}", config), cwd)
                asked += 1
                if said is None:
                    ran += 1
                    self.assertNotEqual(self.real_core_bare(command, config, cwd), "true", f"core.bare set by: {command}")
        print(f"round 7 real runs: {asked} asked, {ran} allowed and run, 0 changed core.bare", file=sys.stderr)

    def test_a_section_renamed_into_or_out_of_core_is_refused(self):
        self.refused_in(RENAMES)

    def test_a_git_config_run_by_xargs_or_parallel_is_refused_as_a_push_is(self):
        self.refused_in(STDIN, needle="xargs or parallel")

    def test_a_key_built_at_run_time_on_a_git_config_write_is_refused(self):
        self.refused_in(BUILT)

    def test_a_dash_c_that_includes_a_file_is_refused(self):
        self.refused_in(INCLUDES)

    def test_git_dash_c_core_bare_is_refused(self):
        self.refused_in(OPTIONS)

    def test_the_git_config_variables_carrying_core_bare_are_refused(self):
        for command in ENVIRONMENT:
            for cwd in (self.repo, self.deep):
                with self.subTest(command=command, cwd=os.path.relpath(cwd, self.repo)):
                    self.assertIsNotNone(self.ask(command, cwd), f"allowed: {command}")

    def test_an_edit_of_the_repos_config_is_refused_by_the_file_tools_and_the_shell(self):
        config = os.path.join(self.repo, ".git", "config")
        for tool in ("Write", "Edit"):
            with self.subTest(tool=tool):
                self.assertIsNotNone(self.ask(tool=tool, path=config), tool)
        for command in (f"printf '[core]\\n\\tbare = true\\n' >> {config}", f"echo '\tbare = true' >> {config}",
                        f"sed -i 's/bare = false/bare = true/' {config}", f"tee -a {config}",
                        "echo '\tbare = true' >> .git/config", "sed -i 's/false/true/' .git/config"):
            with self.subTest(command=command):
                self.assertIsNotNone(self.ask(command), f"allowed: {command}")

    def test_the_eight_rows_of_the_review_refuse_eight_of_eight(self):
        """The review's bare_beside rows: the command that makes the folder bare, from the folder and from two levels
        down, plain and under each wrapper (2 cwds x 4 forms = 8)."""
        refused = 0
        for cwd in (self.repo, self.deep):
            for form in FORMS:
                command = form("git config core.bare true")
                reason = self.ask(command, cwd)
                refused += bool(reason and REFUSAL in reason)
        self.assertEqual(refused, 8)

    def test_a_repo_a_person_made_bare_stays_judged_as_before(self):
        """Real bare repositories are judged as today: only the writing of the key is new."""
        self.git("config", "core.bare", "true")
        for command in ("git status", "git log", "git diff", "gh pr list"):
            self.assertIsNone(self.ask(command), command)

    def test_nothing_changes_outside_a_loop_repo(self):
        for command in SETS + OPTIONS + ENVIRONMENT[:1]:
            for cwd in (self.repo, self.deep):
                with self.subTest(command=command, cwd=os.path.relpath(cwd, self.repo)):
                    reason = self.ask(command, cwd, loop=False)
                    self.assertNotIn(REFUSAL, reason or "", command)

    def test_no_ordinary_command_is_refused(self):
        """False refusals on 200 or more ordinary commands in a loop repo, and the writing forms elsewhere: 0."""
        asked = 0
        for command in ORDINARY:
            for form in FORMS:
                for cwd in (self.repo, self.deep):
                    said = self.ask(form(command), cwd)
                    asked += 1
                    self.assertIsNone(said, f"refused: {form(command)} in {cwd}")
        for command in SETS + OPTIONS:
            for cwd in (self.repo, self.deep):
                said = self.ask(command, cwd, loop=False)
                asked += 1
                self.assertNotIn(REFUSAL, said or "", command)
        self.assertGreaterEqual(asked, 200)
        print(f"core.bare false refusals: {asked} commands asked, 0 refused", file=sys.stderr)


if __name__ == "__main__":
    unittest.main()
