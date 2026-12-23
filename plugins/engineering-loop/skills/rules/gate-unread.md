# Commands the gate cannot read

Part of the gate's text. The index by refusal is `gate-layers.md`.

- Unread constructs (`gate_unread.py`, `gate_reads.py`, `gate_reads_uses.py`, `gate_reads_forms.py`). In a known production repo or a dry-run sandbox, on every
  branch, and in any folder of an item session, it refuses the whole command, unread, when it has a process
  substitution `<(...)` or `>(...)` (unquoted), or a command substitution `$(...)` or backtick (unquoted, in double
  quotes, or in the body of a heredoc whose delimiter is not quoted) that it does not read, whatever the program
  (`git merge-base $(python -c ...)`, `python -m unittest $(...)`, `git -C <repo> rev-parse <(...)`). It reads a
  substitution that is one command, or a pipeline (`|`) of commands, each from this list: `cat`, `head`, `tail`, `wc`,
  `pwd`, `date` (only `+FORMAT`, `-u`, `-d STRING`), `nproc`, `basename`, `dirname`, `printf`, `echo`, `whoami`, `uname`, `which`,
  `type`, `command -v`, `mktemp` (no option but `-d` and `-t`, and a template only under `/tmp` or `/var/tmp`, or a
  bare name with `-t`), `cut`, `tr` and `grep`, `sort` and `uniq` (no `-o`, `--output` or `--compress-program`, no
  output file), and git `rev-parse`, `log`, `show`, `status`, `describe`, `merge-base`, `rev-list`,
  `ls-files`, `symbolic-ref` (one operand at most), `branch --show-current` and `config --get KEY`, with git's options
  only from a fixed list (`-N`, `-n`, `-q`, `-s`, `--oneline`, `--format=`, `--pretty=`, `--show-toplevel`,
  `--abbrev-ref` and the like; no `-c` before git's subcommand, `--exec-path`, `--output` or `--ext-diff`). It has no redirect but a
  heredoc with a quoted delimiter into `cat`, no `;`, `&&`, `||` or `&`, and no nested substitution; each command in it
  is also judged on its own. A command with more than 200 live substitutions (`$(`, backtick, `<(`, `>(`, quoted
  heredocs and single quotes not counted) is refused at once, in the hook's one line for a command over its time,
  because each one is a command the gate runs the rules on; a hand-written command holds fewer than 20. Where the
  output lands:
  - A value the gate computes itself, in the folder the command starts in, is written in literally and the command is
    judged as written: `pwd`, `nproc`, `git rev-parse --show-toplevel`, `--abbrev-ref HEAD`, `--git-dir` and
    `--show-prefix`, git `branch --show-current`, git `symbolic-ref --short HEAD`, and `basename` or `dirname` of a
    literal word. It may land anywhere: `git push -u origin "$(git branch --show-current)"` is judged as a push of
    that branch, `cd "$(git rev-parse --show-toplevel)"` as a cd there, `make -j$(nproc)` with the count. A value after
    a `cd`, `pushd` or `popd` earlier in the same command, or one that is empty or not plain text, is refused.
  - Any other read substitution may land only as a whole argument of `echo` or `printf` (not `printf -v`) whose
    command's output goes nowhere else (no pipe, no `>`, `>>` or `&>`, not in a `(...)` subshell), as the value of a
    commit or tag message (`-m`, `--message`), as the `--body`, `-b`, `--title` or `-t` of `gh pr create`, `edit` or
    `comment` or `gh issue create` or `comment`. `git commit -m "$(cat <<'EOF' ... EOF)"` passes. Anywhere else (a
    ref, a refspec, a flag, the program word, a `-C` folder, a config key or value, a path, a redirect's file, a
    here-string's word (`<<<`, which lands on stdin), `eval` text, part of a longer word) it is refused:
    `git push origin "$(cat b.txt)"`, `eval "$(cat x)"`, `echo "$(cat x)" | sh`. The script of a `sh -c`, an `eval`
    or a `trap` is read by the same rules, and a name shadowed outside it stays shadowed inside it.
  - A `for NAME in $(...)` list is read only when it is git's own path listing (git's `ls-files`,
    `diff --name-only` or `--name-status`, `ls-tree --name-only`, with literal arguments or pathspec globs),
    the loop's output is not piped, redirected or in a subshell, the body holds no other loop, and `$NAME` is never
    the program a command in the body runs (first, or after `env`, `command`, `exec`, `xargs` and the like). The
    variable is then a word the gate cannot read in the body (`git push origin $f` is refused).
  - A substitution that stands for its words is judged as those words: `$(which X)` or `$(command -v X)` with a
    literal name X, as the program word (first, or after a launcher such as `unshare`, `env`, `sudo` and their
    options), is read as X, so `$(which git) push --force` is judged as `git push --force`, and anywhere else the
    landing rule applies; `date` with no argument, `nproc`, and `wc -l`, `-c` or `-w` at the end of a pipe print a
    fixed shape (letters, digits, spaces, colons) and are read as a placeholder of it anywhere, `eval` text included;
    `date` with one `+FORMAT` of conversions and separators only (no literal letter but `T`), with `-u` or `-d STRING`
    (a `--since="$(date -d yesterday +%F)"` of a log, a `-b "loop/$(date +%s)"` branch name), and `mktemp` in its
    allowed forms print a fixed shape (digits, names, separators, a path under the temporary folder) and are read as
    a placeholder of it anywhere, so `d=$(mktemp -d)` passes;
    `$(echo WORDS)`, plain `echo` with no option and WORDS of literals and `$VAR` or `${VAR}`, is read as WORDS
    (`cd "$(echo $R)"` as `cd "$R"`). `date` with an option that is not `-u` or `-d`, a format with a literal letter
    (`date +git`), `wc` with a file, and `echo` with an option or any other construct stay plain readers.
  - `name=$(READER)` (a lowercase name, the substitution the whole value, the assignment's output going nowhere else)
    is read: the text is held in a variable the gate cannot read, so a later command that runs `$name`, passes it
    to a shell, `eval`, a wrapper (`env`, `xargs`, `find`, `sudo`, `command` and the like), `git` or `gh`, pipes it on, or
    comes before the assignment, makes the whole command refused. A name that git, a shell or a proxy reads
    (`GIT_*`, `PATH`, `http_proxy`, any capital name) is not read.
  - An argument: git's own path listing (as for a `for` list) is read as one path where it is a whole argument of
    `git add`, or of `git diff`, `log`, `show`, `blame`, `status`, `ls-files`, `rm`, `restore`, `checkout` or `reset`
    after `--` (a path named like an option cannot reach one); a gh `pr`, `issue` or `run` `list` is read as one
    number where it is a whole argument of `gh pr view`, `checks` or `diff`, `gh issue view`, or `gh run view` or
    `watch`. Both only where the output goes nowhere else (no pipe, no redirect). Every other command, `git push`,
    `commit`, `config`, `-c` before the subcommand and `gh api` included, keeps refusing a substitution as an argument.
  - `$((...))` is read when it holds only numbers and operators, and names a variable only when the same command text
    set it to a plain number first (`n=0; ... n=$((n+1))`): bash evaluates a variable's value again inside arithmetic. `git merge-base A B` with literal A and B, and
    `git rev-parse REV` (with only `--verify`, `-q` or `--short`) of a literal REV, print a hash, read as a
    placeholder of one anywhere: `git diff $(git merge-base HEAD origin/main)` passes.
  - None of this holds in a command that can change what a name runs or how a word splits: one that defines a
    function (`name()`, `function name`) or an alias, runs `source` or `.`, `enable`, `hash`, `shopt`, `set -o` or
    `set +o`, or assigns or exports `PATH`, `BASH_ENV`, `ENV` or `IFS`, or names an exported function (an `env`
    argument, assignment or `export` with `BASH_FUNC_`, `%%` or a `() {` value). There every substitution is refused
    unread.
    The check reads the command's text with heredoc bodies and comments taken out, so a quoted message that mentions
    them refuses too.

  Text in single quotes, in `$'...'`, after a `#` comment or in a heredoc with a quoted delimiter (`<<'EOF'`) is
  literal and passes. It also refuses `sh`, `bash`, `dash`, `zsh` or `ksh -c SCRIPT` given words after the script
  (`sh -c 'exec "$@"' _ git commit --no-verify`), which the script reads as `$0`, `$1` or `"$@"`, directly or behind
  a wrapper (`timeout`, `env`), and a shell that reads its script from another program's output
  (`{ cat x; } | sh`), a here-string (`sh <<<...`), a file named by a variable, or a file the same command wrote
  (`exec >f; ...; bash f`, `echo x > f; sh < f`), unless one `printf` or `echo` of literal words wrote it, which is
  read as that script (`printf 'echo hi' > r.sh && bash r.sh` passes). `xargs` running `sh`, `bash`, `dash`, `zsh`
  or `eval` (also behind `env` or `command`) is refused: its script or words come from input the gate does not read
  (an `xargs wc -l` fed by git's `ls-files` passes). `at` and `batch`, which run a script from stdin or a file later
  and outside the hook, are refused where the loop works, as `xargs sh` is (`at -l`, `-d`, `-r` and `-c` pass). The
  command string of `nix-shell --run|--command`, `npx -c|--call` and `npm exec -c|--call`, and the command after
  `direnv exec <dir>` (judged in that folder), are read as `sh -c` text and a wrapper are. A shell fed a heredoc, or one file the gate reads (`sh < f`, `cat f | sh`),
  is read as that script, and is silent when the file does not exist. In an item session all of this holds in every
  folder, a repo the loop does not know included, and so does the refusal of an `eval`, `trap` or shell `-c` whose
  script is only a word the gate cannot read (`eval $f`, `bash -c "$f"`, `trap $f EXIT`). Not refused: a variable whose value is code a later expansion runs (an arithmetic subscript
  `a[$x]`, `${x@P}`), a script file a shell runs that the command did not write, and any of these in a folder the
  loop does not know in a person's own session.
