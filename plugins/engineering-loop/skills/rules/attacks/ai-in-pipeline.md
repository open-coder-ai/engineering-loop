# A stranger's text that steers your pipeline's agent
ai-in-pipeline | CWE-1427 | GitHub secure use, Claude, Codex and Gemini action docs, read 2026-12-23
How they get in: orders hidden in their issue or pull request make your agent use your secrets, token or shell.
Build so: keep the default write-access check. An agent that strangers can start gets one narrow task: a token with only that write, no other secrets, no open shell. Never trust a fork's agent settings.
Attack test: `allowed_non_write_users: "*"` with `contents: write`; `allow-users: "*"` with `safety-strategy: unsafe`; an issue body piped to an agent holding a deploy key: each refused. Issue triage for strangers with only `issues: write` passes.
Reviewer asks: where a stranger can start the agent or feed it unasked, is its job without other secrets, broad write access and open shell?
In plain words: anyone who can open an issue could steal your keys or change your code.
