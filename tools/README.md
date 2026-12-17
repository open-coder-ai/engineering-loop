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

It is best-effort: it reads shell commands, not what a script does once it runs, and it takes a relative path from
the test root.
