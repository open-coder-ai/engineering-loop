# Text that a shell runs as a command
shell-command | CWE-78 | OWASP OS Command Injection, read 2026-12-24
How they get in: a value from outside holds `;` or `$()`, and a shell reads it as part of the command.
Build so: pass a list of arguments with no shell. Refuse a value that starts with `-`.
Attack test: `; id`, `$(id)`, `-oProxyCommand=id`: refused, nothing run. A name with a space passes.
Reviewer asks: does every outside value reach a program as one argument with no shell between?
In plain words: a visitor could run their own commands on the server.
