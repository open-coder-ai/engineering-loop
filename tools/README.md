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

It refuses to start without a test root and a repository list. It refuses, and logs why: a repository not listed,
deleting a repository or branch, force-pushing, writing outside the test root, reading credentials. Everything else
it allows. The log is one JSON line per request (time, tool, input with secret-looking values redacted, decision,
rule, reason) and sits outside the test root. Each line is a stop for a person in the scenario record.

Where it cannot read a command's shape (an address, path or folder variable that holds `$`, a backtick or `%`, `eval`,
`ssh`/`scp`/`sftp`, an `env -S`, a git setting that changes what a later command does) it refuses. A wrong refusal costs
one logged line; a wrong allow could cost a repository. The test root may not be the home folder or hold it.

It is best-effort: it reads shell commands, not what a script does once it runs, and it takes a relative path from
the test root. Known limits, not judged:
- a command built at run time (`A=.ssh; cat ~/$A/x`), and what `python -c`, `node -e` and a script's own code do;
- a remote name such as `origin` (its URL is not looked up), and git aliases made before the approver started;
- a write by a tool not listed in `tools/approver_cmds.py` (`sed` `w` commands, `make -C`, `npm -g`, `pip install`);
- a link made by a script, an archive or a checked-out repo (`ln` to a target outside the root is refused, and a link
  already on disk is followed before a write is judged);
- `xargs` or `parallel` feeding git, gh, curl or wget is refused, and so is a request body or GraphQL query read from a file;
- git push, remote, clone, fetch and pull, gh, curl and wget are refused when any of their words holds `$` or a
  backtick (`--title` and `--body` text of gh is exempt), and so is `<(`; a loop's `do`/`then` does not hide a command;
- git, gh, curl or wget behind any command the approver does not judge (`watch`, `flock`, `busybox`...) is refused, as
  is a command whose name holds `$`, `alias`, and `eval`; `bash -c`, `script -c` and `su -c` text is judged;
- a glob that expands to a credential only after other expansions.
