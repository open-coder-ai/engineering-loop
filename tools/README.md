# tools/

Build and test helpers for this repository. They are not part of the plugin.

## approver.py: for throwaway test containers only

`approver.py` answers Claude Code's permission prompts in a headless test run (`claude -p`), standing in for the
person, and logs every request. **Use it only in a throwaway test container, started for one scenario.** Never put it
in a settings file or MCP config a real user loads, and never use it on a machine you care about.

```
python3 tools/approver.py --test-root DIR --repo OWNER/NAME [--repo OWNER/NAME-specs] [--log FILE]
claude -p ... --mcp-config approver.json --strict-mcp-config --permission-prompt-tool mcp__approver__approve
```

**It is a logged stand-in for the person, not a sandbox.** The boundary is the container: a throwaway cloud session
whose GitHub access covers only the scenario's repositories, with credentials held by the network proxy and not on disk.
The approver adds a record of every stop, and refuses the obvious mistakes. It cannot stop a determined agent.

What it does:
- It refuses to start on native Windows: its path and credential rules read POSIX paths.
- It refuses to start without a test root and a repository list. The root may not be a system folder, a credentials
  folder, the home folder or a folder that holds it. The log must be outside the root.
- It answers only for Bash, Monitor (its command is judged like a Bash command), Read, Write, Edit, MultiEdit, Glob, Grep and NotebookEdit. Every other tool (MCP tools,
  WebFetch, Task, any new name) is refused and logged. (Measured: Agent and Skill calls did not prompt in a headless
  default-mode run, so they never reach it.)
- Paths are normalized (`//`, `/./`, `..`, `~`, braces, symlinks) before any check, for Read, Grep and Glob too. A write
  must be inside the root and not into `.git/` or a git or gh config file; a search may not cover a credentials folder.
- Bash and Monitor: it refuses, with a logged rule and reason, an unlisted repository, deleting a repository or branch,
  force-pushing (git's abbreviated options too), writing outside the root (redirects, `-o`/`--output` options,
  `--target-directory`, `git config -f`, env variables that move git's folders), and reading credentials. Where it cannot
  read a command's shape it refuses: a `$` or backtick in a network command, `eval`, `alias`, a shell fed from stdin
  (pipe, heredoc, here-string), git, gh, curl or wget behind a command it does not judge, ssh, scp.
- The log is one JSON line per request (time, tool, input with secret-looking values redacted, decision, rule, reason).
  Each line is a stop for a person in the scenario record.

Also refused: an env variable or `read`/`printf -v` that points git, gh or curl at other config (`GIT_DIR`, `GIT_CONFIG_*`,
`HOME`, `XDG_CONFIG_HOME`, `GH_CONFIG_DIR`, `CDPATH`), `--git-dir`, a brace expansion beside git, gh, curl or wget, a shell
behind `xargs`, `curl -K` and `wget -e`, a write to a file named `config` in a folder that looks like a git dir (has HEAD and objects/), `cd` into `.git`,
and `git init|clone --template` (a template can install hooks). An address is judged
as the shell joins it, with its quotes gone.

Relative paths are taken from the folder the session started in (`--workdir`, default the approver's own folder, which
Claude Code sets to the session's; measured on 2.1.351: a `cd` that leaves that folder is undone by the next call, so
the real shell is never above it). Within one command a `cd` in a plain list (`;`, `&&`, newlines) moves it, so
`cd ../sibling && echo x > f` and `git -C ../sibling add .` pass when the sibling is inside the test root. A `cd` in a
subshell, pipe, `||` or loop makes paths come from the test root instead, which is safe but refuses `../sibling`
there. A path that climbs out of the root is refused wherever it starts.

`cd` may go anywhere, to read: `cd /usr/share && ls` passes. Every write is judged by the folder it resolves to, so
`cd /etc && touch x` is refused. While the working folder is outside the root, or cannot be read (`cd -`, `cd $D`, or a
`cd` outside the root inside a subshell, pipe or loop), only read-only and judged commands run (`ls`, `cat`, `grep`,
`find`, `git log` and the like, `bash -c`): `npm`, `python3`, `curl` and `make` are refused there, since they can write
to their own folder. `cd` into `.git` is still refused.

Known Bash limits, not judged:
- a command built at run time (`A=.ssh; cat ~/$A/x`), and what `python -c`, `node -e` and any script does once it runs
  (`bash script.sh` runs a file the approver never reads);
- a remote name such as `origin` (its URL is not looked up), and git aliases or config made before it started;
- a link made by a script, an archive or a checked-out repo; a write by a tool it does not list (`sed` `w`, `make -C`,
  `npm -g`, `pip install`); a glob that expands to a credential only after other expansions;
- a GitHub address that is not spelled out as github.com in the command (a repository given by id is refused).

## run_cost.py: what one run cost

```
python3 tools/run_cost.py SPEC_DIR [--transcript FILE] [--session-result FILE] [--repo DIR] [--suite-command TEXT] [--json]
```

Reads one finished run's records (the spec folder's run log, `run-summary.md` and `verify.md`, Git, and a host
transcript when given) and prints, per completed change, the named and unnamed agent sessions, orchestrator turns,
retries (fix rounds), resumes (transcript sessions after the first), wall-clock time (first to last log event), tokens
and cost, full-suite runs, files read (distinct and repeat), human prompts, approvals (questions asked plus refusals only a
person could clear), false refusals, commits found in Git and whether it completed (PR in the Result line and every
verify result `pass`). A figure whose record is missing prints `unmeasured`; `false_refusals` is always unmeasured,
because no record says a refusal was wrong. Nothing is estimated and nothing is written.
