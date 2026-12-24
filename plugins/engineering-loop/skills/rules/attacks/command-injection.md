# Outside text that becomes a command or an option
command-injection | CWE-78 | OWASP OS Command Injection Defense, read 2026-12-23
How they get in: input holding `;` or `&` reaches a shell, or a value starting with `-` is read by the program as an option.
Build so: use a library call, or start a fixed program with an argument list and no shell. Check each outside argument against what is allowed; put `--` before it where supported.
Attack test: `a; id`, `$(id)`, `a & id`, `--help` and `-o/tmp/x` as the value: refused or taken as plain data; no second program, no new option. `my report (v2).txt` passes.
Reviewer asks: is every outside value a separate argument, with no shell and no way to act as an option?
In plain words: a stranger could run their own commands on your server.
